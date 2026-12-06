import { computed, getCurrentScope, onScopeDispose, ref, watch, type Ref } from 'vue'
import { api, type Schemas } from '@/api/client'
import type { AllocationSlice } from '@/components/charts/AllocationDonut.vue'
import type { ValuePoint } from '@/components/charts/PortfolioValueChart.vue'
import type { ValueMarker } from '@/charts/valueMarkers'
import { toIntegrityStatus, type IntegrityStatus } from '@/integrity/status'
import { useIntegrityStore } from '@/stores/integrity'
import { useUiStore } from '@/stores/ui'
import { formatDate } from '@/utils/format'
import { usePortfolioReturns } from './usePortfolioReturns'
export type { PeriodReturn, ReturnWindowKey } from './usePortfolioReturns'

const POLL_MS = 5000
const POLL_MAX_TICKS = 120 // ~10 min cap
import {
  ASSET_META,
  RANGES,
  assetColor,
  assetLabel,
  categoryColor,
  num,
  portfolioValueWindow,
  rampColor,
  shortAmc,
  toSlices,
  type RangeKey,
} from '@/utils/portfolio'

export type { RangeKey }

export type DashboardAsset = 'both' | 'mf' | 'stocks'

type DashboardTransaction = Schemas['TransactionOut']
export interface DashboardValueMarker extends ValueMarker {
  securityId: number
}

export interface HoldingRow {
  securityId: number
  name: string
  securityType: string // 'mf' | 'equity' | 'etf' | … — the asset-class grouping key
  assetClass: string // display label for securityType (Mutual funds, Stocks, …)
  color: string // asset-class swatch colour (var(--fm-asset-*))
  value: number
  units: number
  invested: number | null // cost basis in ₹; null when unknown (eCAS snapshot)
  gain: number | null // value − invested, in ₹; null when cost basis is unknown
  returnPct: number | null // percent; null when cost basis is unknown
  integrity: IntegrityStatus
}

// A stock on the Stocks tab: a holding plus its ticker, current/average price,
// 1-day move. Mirrors FundRow but framed for equities (price instead of NAV).
export interface StockRow extends HoldingRow {
  symbol: string // exchange ticker (e.g. RELIANCE); falls back to name when empty
  price: number | null // current price the shares are valued at (latest close)
  avgCost: number | null // average cost per share = invested / units
  dayChangeAmount: number | null // 1-day INR change for this holding
  dayChangePercent: number | null // 1-day % move
}

// A fund on the MF breakdown page: a holding plus its grouping keys and XIRR.
export interface FundRow extends HoldingRow {
  amc: string
  category: string
  xirr: number | null // percent; null when not computable
  // Per-scheme secondary-line details (NAV / Avg cost-per-unit / 1-day move).
  nav: number | null // current NAV the units are valued at
  avgNav: number | null // average cost per unit = invested / units
  dayChangeAmount: number | null // 1-day INR change for this holding
  dayChangePercent: number | null // 1-day % NAV move
}

export interface DashboardSummary {
  netWorth: number
  invested: number
  totalReturnAmount: number
  totalReturnPercent: number
  dayChangeAmount: number | null // intraday INR change; null without 2 NAV points
  dayChangePercent: number | null
  xirr: number | null
  asOf: string
  // total_inr is a last-known value (statement close / last computed day), not a
  // live valuation at as_of — e.g. NAVs not fetched yet. as_of is that value's date.
  isProvisional: boolean
  // The prices backing the total are old (the feed hasn't run for >1 trading day).
  // navsAsOf is the freshest NAV date, formatted for the "NAVs as of …" subtitle.
  navsStale: boolean
  navsAsOf: string
  allocation: AllocationSlice[] // by asset class (the "All" view; MF-only for now)
  allocationByCategory: AllocationSlice[] // equity vs debt
  allocationByAmc: AllocationSlice[] // by fund house
  allocationByFund: AllocationSlice[] // one slice per mutual fund, by invested amount
  valueSeries: ValuePoint[]
  // Every priced holding, mapped for the asset-class summary + the asset-class page.
  holdings: HoldingRow[]
  topHoldings: HoldingRow[]
  funds: FundRow[] // priced mutual funds only, for the MF breakdown's grouped list
  // MF-only allocation for the "Mutual funds" tab (excludes stocks/other assets,
  // which we don't support yet — they stay in net worth + the All→Asset class view).
  mfByCategory: AllocationSlice[]
  mfByAmc: AllocationSlice[]
  mfTotal: number
  mfInvestedTotal: number // Σ invested (cost basis) of MF holdings — the Funds donut centre
  // Stocks tab: equity holdings + their summed value (excludes MFs/other assets).
  stocks: StockRow[]
  stockTotal: number
  holdingsCount: number // priced holdings tracked (hero KPI)
}

const EMPTY: DashboardSummary = {
  netWorth: 0,
  invested: 0,
  totalReturnAmount: 0,
  totalReturnPercent: 0,
  dayChangeAmount: null,
  dayChangePercent: null,
  xirr: null,
  asOf: '—',
  isProvisional: false,
  navsStale: false,
  navsAsOf: '',
  allocation: [],
  allocationByCategory: [],
  allocationByAmc: [],
  allocationByFund: [],
  valueSeries: [],
  holdings: [],
  topHoldings: [],
  funds: [],
  mfByCategory: [],
  mfByAmc: [],
  mfTotal: 0,
  mfInvestedTotal: 0,
  stocks: [],
  stockTotal: 0,
  holdingsCount: 0,
}

// Map a backend allocation breakdown into donut slices. With `cap`, keep the
// largest `cap` buckets and fold the remainder into a neutral "Others" slice so
// a long tail (many AMCs) doesn't overflow the legend.
/**
 * Live per-investor dashboard data. Pulls the headline summary
 * (`GET /investors/{id}/summary`) and the net-worth series
 * (`GET /investors/{id}/value-series`). Asset changes reload both; time ranges
 * window the loaded series.
 * Per-holding integrity is joined from `useIntegrity`. Fails soft to zeros so the
 * shell still renders if a request errors (e.g. no backend in dev).
 */
export function useDashboard(investorId: Ref<number>) {
  const asset = ref<DashboardAsset>('both')
  const summaryData = ref<Schemas['InvestorSummaryOut'] | null>(null)
  const series = ref<Schemas['ValueSeriesPoint'][]>([])
  const transactions = ref<DashboardTransaction[]>([])
  const transactionsLoaded = ref(false)
  const range = ref<RangeKey>('All')
  const loading = ref(false)
  const refreshingPrices = ref(false)
  // Day-wise valuation readiness — gates the net-worth chart (the headline numbers
  // stay ungated, backed by the provisional value until the worker finishes).
  const valuationStatus = ref<string>('ready')
  const valuationReady = computed(() => valuationStatus.value === 'ready')
  const ui = useUiStore()
  let pollTimer: ReturnType<typeof setInterval> | null = null
  let scopeVersion = 0
  const assetQuery = () => (asset.value === 'both' ? {} : { asset: asset.value })

  // Per-holding integrity is read from the shared integrity store, so an
  // acknowledge on the Integrity page reflects here without a refetch.
  const integrityStore = useIntegrityStore()
  const integrityBySecurity = computed(() => {
    const map = new Map<number, IntegrityStatus>()
    for (const row of integrityStore.rowsFor(investorId.value)) map.set(row.securityId, row.status)
    return map
  })
  const rollup = computed(() =>
    integrityStore.rollupFor(investorId.value, (row) => {
      switch (asset.value) {
        case 'mf':
          return row.securityType === 'mf'
        case 'stocks':
          return row.securityType === 'equity' || row.securityType === 'foreign_equity'
        default:
          return true
      }
    }),
  )

  async function loadSummary(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/investors/{investor_id}/summary', {
      params: { path: { investor_id: investorId.value }, query: assetQuery() },
    })
    if (version === scopeVersion) summaryData.value = data ?? null
  }

  // One fetch of the WHOLE trend at daily granularity. The range buttons + the
  // chart's zoom slider window it client-side, so the slider's overview always spans
  // full history and switching ranges needs no network. The chart down-samples
  // (LTTB) for render: a smoothed overview when zoomed out, finer detail on zoom in.
  async function loadSeries(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/investors/{investor_id}/value-series', {
      params: {
        path: { investor_id: investorId.value },
        query: { from: RANGES.All.from(), granularity: 'daily', ...assetQuery() },
      },
    })
    if (version === scopeVersion) series.value = data?.points ?? []
  }

  async function loadTransactions(): Promise<void> {
    const version = scopeVersion
    transactionsLoaded.value = false
    const { data } = await api.GET('/api/investors/{investor_id}/transactions', {
      params: { path: { investor_id: investorId.value }, query: assetQuery() },
    })
    if (version !== scopeVersion) return
    transactions.value = data ?? []
    transactionsLoaded.value = !!data
  }

  async function loadStatus(): Promise<void> {
    const version = scopeVersion
    const { data } = await api.GET('/api/investors/{investor_id}/valuation-status', {
      params: { path: { investor_id: investorId.value } },
    })
    if (version === scopeVersion) valuationStatus.value = data?.status ?? 'ready'
  }

  function stopPolling(): void {
    if (pollTimer) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  // While valuation is computing, poll the status; when it flips to ready, reload
  // the (now precise) series + headline and toast the user.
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
        await Promise.all([loadSummary(), loadSeries()])
        ui.notify({ severity: 'success', summary: 'Portfolio valuation ready' })
      } else if (ticks >= POLL_MAX_TICKS) {
        stopPolling()
      }
    }, POLL_MS)
  }

  async function loadAll(): Promise<void> {
    const version = scopeVersion
    loading.value = true
    stopPolling()
    try {
      await Promise.all([
        loadSummary(),
        loadSeries(),
        loadTransactions(),
        loadStatus(),
        integrityStore.load(investorId.value),
      ])
    } finally {
      if (version === scopeVersion) loading.value = false
    }
    if (version !== scopeVersion) return
    if (!valuationReady.value) startPolling()
  }

  async function refreshPrices(): Promise<boolean> {
    refreshingPrices.value = true
    const wasWaiting = !valuationReady.value
    stopPolling()
    try {
      const res = await api.POST('/api/navs/refresh', {})
      if (res.error || !res.data) throw new Error('refresh failed')
      await Promise.all([loadSummary(), loadSeries(), loadStatus()])
      if (!valuationReady.value) startPolling()
      if (res.data.errors > 0) {
        ui.notify({
          severity: 'warn',
          summary: 'Price refresh finished',
          detail: `${res.data.updated} updated, ${res.data.errors} feed errors.`,
        })
      } else if (res.data.updated > 0) {
        const skipped =
          res.data.skipped > 0 ? ` ${res.data.skipped} unchanged or without a feed.` : ''
        ui.notify({
          severity: 'success',
          summary: 'Prices refreshed',
          detail: `${res.data.updated} securities updated.${skipped}`,
        })
      } else {
        ui.notify({
          severity: 'info',
          summary: 'No new prices found',
          detail:
            res.data.skipped > 0
              ? `${res.data.skipped} securities were unchanged or have no live feed.`
              : 'Your tracked prices were already current.',
        })
      }
      return true
    } catch {
      ui.notify({
        severity: 'error',
        summary: 'Refresh failed',
        detail: 'Could not fetch the latest prices right now.',
      })
      if (wasWaiting) startPolling()
      return false
    } finally {
      refreshingPrices.value = false
    }
  }

  // Range is now a client-side zoom window over the already-fetched full series —
  // no refetch. `valueWindow` (below) turns it into the chart's zoom bounds.
  function setRange(next: RangeKey): void {
    range.value = next
  }

  // The [from, to] the chart should zoom to for the active preset; null = full
  // range (All), i.e. show everything with no window.
  const valueWindow = computed(() => portfolioValueWindow(range.value))

  watch(
    [investorId, asset],
    () => {
      scopeVersion += 1
      summaryData.value = null
      series.value = []
      transactions.value = []
      void loadAll()
    },
    { immediate: true, flush: 'sync' },
  )
  if (getCurrentScope()) onScopeDispose(stopPolling)

  // The net-worth line; trim the leading all-zero stretch before the first holding.
  const fullValueSeries = computed<ValuePoint[]>(() =>
    series.value.map((p) => ({
      date: p.date,
      current: num(p.value_inr),
      invested: num(p.invested_inr),
    })),
  )

  const valueSeries = computed<ValuePoint[]>(() => {
    const points = fullValueSeries.value
    const firstReal = points.findIndex((p) => p.current !== 0 || p.invested !== 0)
    return firstReal > 0 ? points.slice(firstReal) : points
  })

  const valueMarkers = computed<DashboardValueMarker[]>(() =>
    transactions.value
      .filter((txn) => txn.transaction_type === 'buy' || txn.transaction_type === 'sell')
      .map((txn) => ({
        date: txn.date,
        type: txn.transaction_type as 'buy' | 'sell',
        amount:
          txn.amount == null ? num(txn.units) * num(txn.nav_or_price) : Math.abs(num(txn.amount)),
        securityId: txn.security_id,
      })),
  )

  const returns = usePortfolioReturns(
    fullValueSeries,
    transactions,
    computed(() => transactionsLoaded.value && summaryData.value !== null),
    computed(() => summaryData.value?.day_change_inr),
    valuationReady,
  )

  const summary = computed<DashboardSummary>(() => {
    const s = summaryData.value
    if (!s) return { ...EMPTY, valueSeries: valueSeries.value }

    const netWorth = num(s.total_inr)
    // Invested = FIFO cost basis of held units, from the latest series point.
    const invested =
      asset.value === 'both'
        ? (valueSeries.value.at(-1)?.invested ?? 0)
        : (s.holdings ?? []).reduce((total, holding) => total + num(holding.invested_inr), 0)
    const totalReturnAmount = netWorth - invested
    const totalReturnPercent = invested > 0 ? (totalReturnAmount / invested) * 100 : 0

    // Portfolio day-change: the API gives the absolute INR move; derive the
    // percent against the prior value (net worth minus today's move).
    const dayChangeAmount = s.day_change_inr == null ? null : num(s.day_change_inr)
    const priorValue = dayChangeAmount == null ? null : netWorth - dayChangeAmount
    const dayChangePercent =
      dayChangeAmount != null && priorValue ? (dayChangeAmount / priorValue) * 100 : null

    // The "Mutual funds" tab is fund-only: stocks/demat holdings (unsupported yet)
    // shouldn't sit under a fund category. Derive its list + donut from MF holdings.
    const mfHoldings = (s.holdings ?? []).filter((h) => h.security_type === 'mf')
    const mfMix = (key: (h: (typeof mfHoldings)[number]) => string | null | undefined) => {
      const m = new Map<string, number>()
      for (const h of mfHoldings) {
        if (h.value_inr == null) continue
        m.set(key(h) || 'Other', (m.get(key(h) || 'Other') ?? 0) + num(h.value_inr))
      }
      return [...m.entries()]
        .sort((a, b) => b[1] - a[1])
        .map(([label, value]) => ({ label, value_inr: String(value) }))
    }

    // "Funds" donut: one slice per mutual fund, by INVESTED amount (cost basis),
    // not market value. Holdings without a known cost basis (e.g. a
    // snapshot-only import) can't contribute an invested figure, so they're out.
    const mfInvestedRows: { label: string; value_inr: string }[] = []
    for (const h of mfHoldings) {
      if (h.invested_inr == null) continue
      mfInvestedRows.push({ label: h.name, value_inr: h.invested_inr })
    }

    return {
      netWorth,
      invested,
      totalReturnAmount,
      totalReturnPercent,
      dayChangeAmount,
      dayChangePercent,
      xirr: s.xirr == null ? null : s.xirr * 100, // fraction → percent for the card
      asOf: `as of ${formatDate(s.as_of)}${s.is_provisional ? ' · provisional' : ''}`,
      isProvisional: s.is_provisional,
      navsStale: s.navs_stale ?? false,
      navsAsOf: s.navs_as_of ? formatDate(s.navs_as_of) : '',
      allocation: (s.asset_mix ?? []).map<AllocationSlice>((row) => ({
        name: assetLabel(row.security_type),
        value: num(row.value_inr),
        color: ASSET_META[row.security_type]?.color,
      })),
      allocationByCategory: toSlices(s.category_mix ?? [], categoryColor),
      // Cap fund-house slices so the donut legend stays readable; the tail rolls
      // into a neutral "Others" slice (backend already orders buckets value-desc).
      allocationByAmc: toSlices(s.amc_mix ?? [], (_label, i) => rampColor(i), 6, shortAmc),
      // Cap so a long fund tail never drowns the ring; the tail rolls into "Others".
      allocationByFund: toSlices(mfInvestedRows, (_label, i) => rampColor(i), 8),
      valueSeries: valueSeries.value,
      // Every priced holding → the asset-class summary on the dashboard and the
      // per-security list on the asset-class page. Carries cost basis for class sums.
      holdings: (s.holdings ?? []).map<HoldingRow>((h) => ({
        securityId: h.security_id,
        name: h.name,
        securityType: h.security_type,
        assetClass: assetLabel(h.security_type),
        color: assetColor(h.security_type),
        value: num(h.value_inr),
        units: num(h.units),
        invested: h.invested_inr == null ? null : num(h.invested_inr),
        gain: h.invested_inr == null ? null : num(h.value_inr) - num(h.invested_inr),
        returnPct: h.return_pct == null ? null : h.return_pct * 100,
        integrity: integrityBySecurity.value.get(h.security_id) ?? toIntegrityStatus(''),
      })),
      topHoldings: (s.top_holdings ?? []).map<HoldingRow>((h) => ({
        securityId: h.security_id,
        name: h.name,
        securityType: h.security_type,
        assetClass: assetLabel(h.security_type),
        color: assetColor(h.security_type),
        value: num(h.value_inr),
        units: num(h.units),
        invested: null,
        gain: null,
        returnPct: h.return_pct == null ? null : h.return_pct * 100,
        integrity: integrityBySecurity.value.get(h.security_id) ?? toIntegrityStatus(''),
      })),
      funds: mfHoldings.map<FundRow>((h) => ({
        securityId: h.security_id,
        name: h.name,
        securityType: h.security_type,
        assetClass: assetLabel(h.security_type),
        color: assetColor(h.security_type),
        amc: shortAmc(h.amc || 'Other'),
        category: h.category || 'Other',
        value: num(h.value_inr),
        units: num(h.units),
        invested: h.invested_inr == null ? null : num(h.invested_inr),
        returnPct: h.return_pct == null ? null : h.return_pct * 100,
        xirr: h.xirr == null ? null : h.xirr * 100,
        gain: h.invested_inr == null ? null : num(h.value_inr) - num(h.invested_inr),
        nav: h.latest_nav == null ? null : num(h.latest_nav),
        avgNav:
          h.invested_inr == null || num(h.units) === 0 ? null : num(h.invested_inr) / num(h.units),
        dayChangeAmount: h.day_change_inr == null ? null : num(h.day_change_inr),
        dayChangePercent: h.day_change_pct == null ? null : h.day_change_pct * 100,
        integrity: integrityBySecurity.value.get(h.security_id) ?? toIntegrityStatus(''),
      })),
      mfByCategory: toSlices(
        mfMix((h) => h.category),
        categoryColor,
      ),
      mfByAmc: toSlices(
        mfMix((h) => h.amc),
        (_label, i) => rampColor(i),
        6,
        shortAmc,
      ),
      mfTotal: mfHoldings.reduce((sum, h) => sum + num(h.value_inr), 0),
      mfInvestedTotal: mfHoldings.reduce(
        (sum, h) => sum + (h.invested_inr == null ? 0 : num(h.invested_inr)),
        0,
      ),
      stocks: (s.holdings ?? [])
        .filter((h) => h.security_type === 'equity')
        .map<StockRow>((h) => ({
          securityId: h.security_id,
          name: h.name,
          symbol: h.symbol || '',
          securityType: h.security_type,
          assetClass: assetLabel(h.security_type),
          color: assetColor(h.security_type),
          units: num(h.units),
          value: num(h.value_inr),
          invested: h.invested_inr == null ? null : num(h.invested_inr),
          price: h.latest_nav == null ? null : num(h.latest_nav),
          avgCost:
            h.invested_inr == null || num(h.units) === 0
              ? null
              : num(h.invested_inr) / num(h.units),
          returnPct: h.return_pct == null ? null : h.return_pct * 100,
          gain: h.invested_inr == null ? null : num(h.value_inr) - num(h.invested_inr),
          dayChangeAmount: h.day_change_inr == null ? null : num(h.day_change_inr),
          dayChangePercent: h.day_change_pct == null ? null : h.day_change_pct * 100,
          integrity: integrityBySecurity.value.get(h.security_id) ?? toIntegrityStatus(''),
        })),
      stockTotal: (s.holdings ?? [])
        .filter((h) => h.security_type === 'equity')
        .reduce((sum, h) => sum + num(h.value_inr), 0),
      holdingsCount: s.holdings_count ?? s.holdings?.length ?? 0,
    }
  })

  return {
    asset,
    summary,
    rollup,
    loading,
    refreshingPrices,
    range,
    ...returns,
    valueMarkers,
    setRange,
    valueWindow,
    reload: loadAll,
    refreshPrices,
    valuationReady,
    valuationStatus,
  }
}
