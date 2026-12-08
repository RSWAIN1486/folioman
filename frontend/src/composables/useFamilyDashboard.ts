import { computed, getCurrentScope, onScopeDispose, ref, watch, type Ref } from 'vue'
import { api, type Schemas } from '@/api/client'
import type { AllocationSlice } from '@/components/charts/AllocationDonut.vue'
import type { ValuePoint } from '@/components/charts/PortfolioValueChart.vue'
import type { ValueMarker } from '@/charts/valueMarkers'
import type { IntegrityRollup } from '@/integrity/status'
import { useRosterStore } from '@/stores/roster'
import { useUiStore } from '@/stores/ui'

const POLL_MS = 5000
const POLL_MAX_TICKS = 120 // ~10 min cap
const RECHECK_MS = 5 * 60 * 1000
import { formatDate, formatInvestmentDuration } from '@/utils/format'
import {
  ASSET_META,
  RANGES,
  assetLabel,
  categoryColor,
  fundValueSlices,
  holdingValueSlices,
  isStock,
  num,
  portfolioValueWindow,
  toSlices,
  type RangeKey,
} from '@/utils/portfolio'
import { usePortfolioReturns } from './usePortfolioReturns'
import { usePriceRefresh } from './usePriceRefresh'

export type { RangeKey }

export interface FamilyHoldingRow {
  securityId: number
  name: string
  securityType: string
  assetClass: string
  value: number | null
  units: number
  returnPct: number | null
  investorIds: number[]
}

export interface FamilyMember {
  id: number
  name: string
  totalInr: number
  investmentDuration: string | null
}

export interface FamilySummary {
  total: number
  investorCount: number
  folioCount: number
  holdingsCount: number
  invested: number
  dayChangeAmount: number | null
  dayChangePercent: number | null
  xirr: number | null
  asOf: string
  latestPriceDate: string | null
  allocation: AllocationSlice[]
  valueSeries: ValuePoint[]
  topHoldings: FamilyHoldingRow[]
}

const EMPTY: FamilySummary = {
  total: 0,
  investorCount: 0,
  folioCount: 0,
  holdingsCount: 0,
  invested: 0,
  dayChangeAmount: null,
  dayChangePercent: null,
  xirr: null,
  asOf: '—',
  latestPriceDate: null,
  allocation: [],
  valueSeries: [],
  topHoldings: [],
}

function toHolding(h: Schemas['FamilyHoldingValueRow']): FamilyHoldingRow {
  return {
    securityId: h.security_id,
    name: h.name,
    securityType: h.security_type,
    assetClass: assetLabel(h.security_type),
    value: h.value_inr === null ? null : num(h.value_inr),
    units: num(h.units),
    returnPct: h.return_pct == null ? null : h.return_pct * 100,
    investorIds: h.investor_ids ?? [],
  }
}

/**
 * Live combined-portfolio data for the family page: the server-side aggregate
 * (`/families/{id}/aggregate`), the full family net-worth series and cash activity,
 * and a per-member breakdown
 * (each investor's total, for the drill-in cards). Fails soft to zeros.
 */
export function useFamilyDashboard(familyId: Ref<number>) {
  const aggregate = ref<Schemas['FamilyAggregateOut'] | null>(null)
  const series = ref<Schemas['ValueSeriesPoint'][]>([])
  const cashActivity = ref<Schemas['FamilyCashActivityRow'][]>([])
  const cashActivityLoaded = ref(false)
  const members = ref<FamilyMember[]>([])
  const range = ref<RangeKey>('All')
  const loading = ref(false)
  const valuationStatus = ref<string>('ready')
  const valuationReady = computed(() => valuationStatus.value === 'ready')
  const roster = useRosterStore()
  const ui = useUiStore()
  let pollTimer: ReturnType<typeof setInterval> | null = null
  let scopeVersion = 0
  let syncInProgress = false

  async function loadAggregate(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/families/{family_id}/aggregate', {
      params: { path: { family_id: familyId.value } },
    })
    if (version === scopeVersion && data) aggregate.value = data
  }

  async function loadSeries(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/families/{family_id}/value-series', {
      params: {
        path: { family_id: familyId.value },
        query: { from: RANGES.All.from(), granularity: 'daily' },
      },
    })
    if (version === scopeVersion && data) series.value = data.points ?? []
  }

  async function loadCashActivity(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/families/{family_id}/cash-activity', {
      params: { path: { family_id: familyId.value } },
    })
    if (version !== scopeVersion || !data) return
    cashActivity.value = data
    cashActivityLoaded.value = true
  }

  // Members come from the cached roster; each member's total is its own summary.
  async function loadMembers(): Promise<void> {
    const version = scopeVersion
    await roster.ensureLoaded()
    const list = roster.investors.filter((i) => i.familyId === familyId.value)
    const details = await Promise.all(
      list.map(async (m) => {
        const { data } = await api.GET('/api/investors/{investor_id}/summary', {
          params: { path: { investor_id: m.id } },
        })
        const previous = members.value.find((member) => member.id === m.id)
        return {
          id: m.id,
          name: m.name,
          totalInr: data ? num(data.total_inr) : (previous?.totalInr ?? 0),
          investmentDuration: data
            ? formatInvestmentDuration(data.first_invested_on, data.as_of)
            : (previous?.investmentDuration ?? null),
        }
      }),
    )
    if (version === scopeVersion) members.value = details
  }

  async function loadStatus(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/families/{family_id}/valuation-status', {
      params: { path: { family_id: familyId.value } },
    })
    if (version === scopeVersion && data) valuationStatus.value = data.status
  }

  function stopPolling(): void {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  function startPolling(): void {
    stopPolling()
    const version = scopeVersion
    let ticks = 0
    pollTimer = setInterval(async () => {
      ticks += 1
      await loadStatus()
      if (version !== scopeVersion) return
      if (valuationReady.value) {
        stopPolling()
        await Promise.all([loadAggregate(), loadSeries(), loadCashActivity(), loadMembers()])
        if (version === scopeVersion)
          ui.notify({ severity: 'success', summary: 'Portfolio valuation ready' })
      } else if (ticks >= POLL_MAX_TICKS) {
        stopPolling()
      }
    }, POLL_MS)
  }

  async function loadAll({ background = false } = {}): Promise<void> {
    const version = ++scopeVersion
    syncInProgress = true
    if (!background) loading.value = true
    stopPolling()
    try {
      await Promise.all([
        loadAggregate(),
        loadSeries(),
        loadCashActivity(),
        loadMembers(),
        loadStatus(),
      ])
    } finally {
      if (version === scopeVersion) {
        syncInProgress = false
        loading.value = false
      }
    }
    if (version === scopeVersion && !valuationReady.value) startPolling()
  }

  const { refreshPrices, refreshingPrices } = usePriceRefresh(loadAll)

  function setRange(next: RangeKey): void {
    range.value = next
  }

  watch(
    familyId,
    () => {
      aggregate.value = null
      series.value = []
      cashActivityLoaded.value = false
      cashActivity.value = []
      members.value = []
      range.value = 'All'
      void loadAll()
    },
    { immediate: true },
  )
  if (getCurrentScope()) {
    // The server can publish new prices after this page has already become ready.
    // Re-read valuations, not the external feeds, when returning or staying open.
    function recheck(): void {
      if (
        document.visibilityState !== 'visible' ||
        !navigator.onLine ||
        syncInProgress ||
        refreshingPrices.value ||
        pollTimer !== null
      )
        return
      void loadAll({ background: true }).catch(() => {
        // Keep the last values if the connection drops; the next recheck retries.
      })
    }

    const timer =
      typeof window !== 'undefined' ? window.setInterval(recheck, RECHECK_MS) : undefined
    if (timer !== undefined) {
      document.addEventListener('visibilitychange', recheck)
      window.addEventListener('focus', recheck)
      window.addEventListener('online', recheck)
    }
    onScopeDispose(() => {
      scopeVersion += 1
      stopPolling()
      if (timer !== undefined) {
        window.clearInterval(timer)
        document.removeEventListener('visibilitychange', recheck)
        window.removeEventListener('focus', recheck)
        window.removeEventListener('online', recheck)
      }
    })
  }

  const fullValueSeries = computed<ValuePoint[]>(() =>
    series.value.map((p) => ({
      date: p.date,
      current: num(p.value_inr),
      invested: num(p.invested_inr),
    })),
  )
  const valueSeries = computed(() => {
    const points = fullValueSeries.value
    const firstReal = points.findIndex((p) => p.current !== 0 || p.invested !== 0)
    return firstReal > 0 ? points.slice(firstReal) : points
  })
  const returns = usePortfolioReturns(
    fullValueSeries,
    cashActivity,
    computed(() => valuationReady.value && cashActivityLoaded.value && aggregate.value !== null),
    computed(() => (valuationReady.value ? aggregate.value?.day_change_inr : null)),
    valuationReady,
  )
  const valueMarkers = computed<ValueMarker[]>(() =>
    cashActivity.value.flatMap((row) =>
      row.transaction_type === 'buy' || row.transaction_type === 'sell'
        ? [
            {
              date: row.date,
              type: row.transaction_type,
              amount: Math.abs(num(row.amount)),
              count: row.count,
            },
          ]
        : [],
    ),
  )
  const currentHoldings = computed(
    () => aggregate.value?.holdings ?? aggregate.value?.top_holdings ?? [],
  )
  const stockRows = computed(() => currentHoldings.value.filter((h) => isStock(h.security_type)))
  const allocationByFund = computed(() => fundValueSlices(currentHoldings.value))
  // undefined hides the tab; [] means stocks are held but none are priced.
  const allocationByStock = computed(() =>
    stockRows.value.length ? holdingValueSlices(stockRows.value) : undefined,
  )
  const stockHoldings = computed(() => stockRows.value.map(toHolding))
  const fundHoldings = computed(() =>
    currentHoldings.value.filter((h) => h.security_type === 'mf').map(toHolding),
  )
  const allocationByCategory = computed(() =>
    toSlices(aggregate.value?.category_mix ?? [], categoryColor),
  )
  const rollup = computed<IntegrityRollup>(() => {
    const a = aggregate.value
    return {
      total: a?.integrity_unit_count ?? 0,
      taxReady: a?.tax_ready_count ?? 0,
      verified: a?.tax_ready_count ?? 0,
      mismatch: a?.needs_attention_count ?? 0,
      needsAttention: a?.needs_attention_count ?? 0,
      snapshot: a?.snapshot_count ?? 0,
      acknowledged: a?.acknowledged_count ?? 0,
    }
  })

  const summary = computed<FamilySummary>(() => {
    const a = aggregate.value
    if (!a) return { ...EMPTY, valueSeries: valueSeries.value }

    const total = num(a.total_inr)
    const dayChangeAmount = a.day_change_inr == null ? null : num(a.day_change_inr)
    const priorValue = dayChangeAmount == null ? null : total - dayChangeAmount
    const dayChangePercent =
      dayChangeAmount != null && priorValue ? (dayChangeAmount / priorValue) * 100 : null

    return {
      total,
      investorCount: a.investor_count,
      folioCount: a.folio_count ?? 0,
      holdingsCount: a.holdings_count ?? a.top_holdings.length,
      invested: valueSeries.value.at(-1)?.invested ?? 0,
      dayChangeAmount,
      dayChangePercent,
      xirr: a.xirr == null ? null : a.xirr * 100,
      asOf: `as of ${formatDate(a.as_of)}`,
      latestPriceDate: a.navs_as_of ? formatDate(a.navs_as_of) : null,
      allocation: (a.asset_mix ?? []).map<AllocationSlice>((row) => ({
        name: assetLabel(row.security_type),
        value: num(row.value_inr),
        color: ASSET_META[row.security_type]?.color,
      })),
      valueSeries: valueSeries.value,
      topHoldings: (a.top_holdings ?? []).map(toHolding),
    }
  })

  return {
    summary,
    members,
    loading,
    refreshPrices,
    refreshingPrices,
    range,
    setRange,
    valueWindow: computed(() => portfolioValueWindow(range.value)),
    valueMarkers,
    allocationByFund,
    allocationByStock,
    stockHoldings,
    fundHoldings,
    allocationByCategory,
    rollup,
    ...returns,
    reload: loadAll,
    valuationReady,
    valuationStatus,
  }
}
