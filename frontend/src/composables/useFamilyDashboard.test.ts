import { describe, it, expect, vi, beforeEach } from 'vitest'
import { effectScope, ref } from 'vue'
import { createPinia, setActivePinia } from 'pinia'

// Route api.GET by path: the aggregate + value-series, the roster (families /
// investors) for the member list, and each member's summary for their total.
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@/api/client', () => ({ api: { GET: get, POST: post } }))

import { useUiStore } from '@/stores/ui'
import { useFamilyDashboard } from './useFamilyDashboard'

const AGG = {
  family_id: 1,
  as_of: '2025-06-01',
  investor_count: 2,
  folio_count: 4,
  total_inr: '8000',
  stale_count: 0,
  day_change_inr: '80', // prior 7920 → ~1.0101%
  xirr: 0.2,
  asset_mix: [{ security_type: 'mf', value_inr: '8000' }],
  category_mix: [{ label: 'Equity', value_inr: '8000' }],
  holdings_count: 1,
  top_holdings: [
    {
      security_id: 1,
      name: 'Fund A',
      security_type: 'mf',
      units: '100',
      investor_ids: [10, 11],
      value_inr: '8000',
      return_pct: 0.6,
    },
  ],
}
const SERIES = [
  { date: '2025-01-01', value_inr: '0', invested_inr: '0', stale: false }, // trimmed
  { date: '2025-06-01', value_inr: '8000', invested_inr: '5000', stale: false },
]
const ACTIVITY = [
  { date: '2025-02-01', transaction_type: 'buy', amount: '5000', count: 2 },
  { date: '2025-05-01', transaction_type: 'sell', amount: '600', count: 1 },
  { date: '2025-05-02', transaction_type: 'dividend', amount: '100', count: 1 },
  { date: '2025-06-02', transaction_type: 'buy', amount: '999', count: 1 },
]
const INVESTORS = [
  { id: 10, name: 'Rajesh', family_id: 1 },
  { id: 11, name: 'Priya', family_id: 1 },
  { id: 20, name: 'Solo', family_id: null },
]

function routeGet(path: string, init?: { params?: { path?: { investor_id?: number } } }) {
  if (path === '/api/families/') return Promise.resolve({ data: [{ id: 1, name: 'Sharma' }] })
  if (path === '/api/investors/') return Promise.resolve({ data: INVESTORS })
  if (path.endsWith('/aggregate'))
    return Promise.resolve({
      data: {
        ...AGG,
        holdings: AGG.top_holdings.map((row) => ({ ...row, invested_inr: '5000' })),
      },
    })
  if (path.endsWith('/cash-activity')) return Promise.resolve({ data: ACTIVITY })
  if (path.endsWith('/value-series')) return Promise.resolve({ data: { points: SERIES } })
  if (path.endsWith('/summary')) {
    const id = init?.params?.path?.investor_id
    return Promise.resolve({
      data: {
        total_inr: id === 10 ? '5000' : '3000',
        as_of: '2025-06-01',
        first_invested_on: id === 10 ? '2020-02-01' : '2022-05-20',
      },
    })
  }
  return Promise.resolve({ data: null })
}

const flush = () => new Promise((r) => setTimeout(r, 0))

describe('useFamilyDashboard', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    get.mockReset()
    post.mockReset()
    get.mockImplementation((path: string, init: never) => routeGet(path, init))
  })

  it('uses the acquisition and valuation dates for each family member separately', async () => {
    const vm = useFamilyDashboard(ref(1))
    await flush()

    expect(
      vm.members.value.map(({ name, investmentDuration }) => [name, investmentDuration]),
    ).toEqual([
      ['Rajesh', '5y 4m 0d'],
      ['Priya', '3y 0m 12d'],
    ])
  })

  it('refreshes the account prices and reloads combined values, chart data, and member totals', async () => {
    const vm = useFamilyDashboard(ref(1))
    await flush()
    vm.setRange('3M')
    post.mockImplementation(async () => {
      get.mockImplementation((path: string, init: never) => {
        if (path.endsWith('/aggregate'))
          return Promise.resolve({ data: { ...AGG, total_inr: '9000' } })
        if (path.endsWith('/value-series'))
          return Promise.resolve({
            data: { points: [...SERIES.slice(0, 1), { ...SERIES[1], value_inr: '9000' }] },
          })
        if (path.endsWith('/summary')) return Promise.resolve({ data: { total_inr: '4500' } })
        return routeGet(path, init)
      })
      return { data: { updated: 2, errors: 0, skipped: 0 } }
    })

    const request = vm.refreshPrices()
    expect(vm.refreshingPrices.value).toBe(true)
    await expect(vm.refreshPrices()).resolves.toBe(false)
    await expect(request).resolves.toBe(true)
    expect(post).toHaveBeenCalledExactlyOnceWith('/api/navs/refresh', {})
    expect(vm.summary.value.total).toBe(9000)
    expect(vm.summary.value.valueSeries.at(-1)?.current).toBe(9000)
    expect(vm.members.value.map((m) => m.totalInr)).toEqual([4500, 4500])
    expect(vm.range.value).toBe('3M')
    expect(vm.refreshingPrices.value).toBe(false)
  })

  it('keeps the existing family data if the refresh fails', async () => {
    const vm = useFamilyDashboard(ref(1))
    await flush()
    get.mockClear()
    post.mockResolvedValue({ error: { detail: 'Price feeds unavailable' } })

    await expect(vm.refreshPrices()).resolves.toBe(false)
    expect(vm.summary.value.total).toBe(8000)
    expect(vm.refreshingPrices.value).toBe(false)
    expect(get).not.toHaveBeenCalled()
    expect(useUiStore().drainToasts()).toContainEqual(
      expect.objectContaining({ severity: 'error', summary: 'Refresh failed' }),
    )
  })

  it('picks up scheduled backend valuations when the page regains focus without refreshing feeds', async () => {
    const scope = effectScope()
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    try {
      const vm = scope.run(() => useFamilyDashboard(ref(1)))!
      await flush()
      vm.setRange('3M')
      expect(vm.summary.value.total).toBe(8000)

      get.mockImplementation((path: string, init: never) =>
        path.endsWith('/aggregate')
          ? Promise.resolve({ data: { ...AGG, total_inr: '9000', navs_as_of: '2025-06-01' } })
          : routeGet(path, init),
      )
      window.dispatchEvent(new Event('focus'))
      window.dispatchEvent(new Event('focus'))
      expect(vm.loading.value).toBe(false)
      await flush()

      expect(vm.summary.value.total).toBe(9000)
      expect(vm.summary.value.latestPriceDate).toBeTruthy()
      expect(vm.range.value).toBe('3M')
      expect(post).not.toHaveBeenCalled()
      expect(get.mock.calls.filter(([path]) => path.endsWith('/aggregate'))).toHaveLength(2)

      scope.stop()
      get.mockClear()
      window.dispatchEvent(new Event('focus'))
      expect(get).not.toHaveBeenCalled()
    } finally {
      scope.stop()
      visibility.mockRestore()
    }
  })

  it('rechecks a visible ready dashboard periodically and preserves its balance on failure', async () => {
    const scope = effectScope()
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    vi.useFakeTimers()
    try {
      const vm = scope.run(() => useFamilyDashboard(ref(1)))!
      await vi.advanceTimersByTimeAsync(0)
      expect(vm.summary.value.total).toBe(8000)

      get.mockResolvedValueOnce({ error: { detail: 'Unavailable' } })
      await vi.advanceTimersByTimeAsync(300_000)
      expect(vm.summary.value.total).toBe(8000)

      get.mockResolvedValueOnce({ data: { ...AGG, total_inr: '9000' } })
      await vi.advanceTimersByTimeAsync(300_000)
      expect(vm.summary.value.total).toBe(9000)
      expect(post).not.toHaveBeenCalled()
    } finally {
      scope.stop()
      vi.useRealTimers()
      visibility.mockRestore()
    }
  })

  it('maps the combined aggregate into the family view-model', async () => {
    const { summary } = useFamilyDashboard(ref(1))
    await flush()
    await flush()

    const s = summary.value
    expect(s.total).toBe(8000)
    expect(s.investorCount).toBe(2)
    expect(s.folioCount).toBe(4)
    expect(s.xirr).toBeCloseTo(20)
    expect(s.dayChangeAmount).toBe(80)
    expect(s.dayChangePercent).toBeCloseTo((80 / 7920) * 100)
    expect(s.allocation[0]).toMatchObject({ name: 'Mutual funds', value: 8000 })
    expect(s.topHoldings[0]).toMatchObject({ name: 'Fund A', returnPct: 60, investorIds: [10, 11] })
  })

  it('trims the leading all-zero point from the combined series', async () => {
    const { summary } = useFamilyDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.valueSeries).toHaveLength(1)
    expect(summary.value.valueSeries[0].date).toBe('2025-06-01')
  })

  it('lists the family members with their individual totals', async () => {
    const { members } = useFamilyDashboard(ref(1))
    await flush()
    await flush()
    await flush()

    // Only family 1's investors (10, 11) — the solo investor (20) is excluded.
    expect(members.value.map((m) => m.id).sort()).toEqual([10, 11])
    const rajesh = members.value.find((m) => m.id === 10)
    expect(rajesh).toMatchObject({ name: 'Rajesh', totalInr: 5000 })
  })

  it('starts at All and reuses the daily history for shorter ranges and cash-flow returns', async () => {
    const vm = useFamilyDashboard(ref(1))
    await flush()

    expect(vm.range.value).toBe('All')
    expect(vm.valueWindow.value).toBeNull()
    expect(get).toHaveBeenCalledWith('/api/families/{family_id}/value-series', {
      params: { path: { family_id: 1 }, query: { from: '2000-01-01', granularity: 'daily' } },
    })
    const requests = get.mock.calls.length
    vm.setRange('1M')
    expect(vm.valueWindow.value).not.toBeNull()
    expect(get.mock.calls).toHaveLength(requests)

    expect(vm.allTimeInvested.value).toBe(4300)
    expect(vm.allTimeReturn.value).toMatchObject({ amount: 3700, annualized: false })
    expect(vm.allTimeReturn.value?.percent).toBeCloseTo((3700 / 4300) * 100)
    expect(vm.selectedReturn.value).toMatchObject({ amount: 80, annualized: false })
    expect(vm.investedByYear.value).toEqual([{ name: '2025', value: 4300 }])
    expect(vm.returnsByYear.value).toEqual([{ name: '2025', value: 3700 }])
    expect(vm.allocationByFund.value[0]).toMatchObject({ name: 'Fund A', value: 8000 })
    expect(vm.allocationByCategory.value[0]).toMatchObject({ name: 'Equity', value: 8000 })
    expect(vm.valueMarkers.value[0]).toMatchObject({ type: 'buy', count: 2 })
    expect(vm.allocationByStock.value).toBeUndefined()
  })

  it('shows combined stock values and holders even for stocks outside the overall top holdings', async () => {
    const unpriced = {
      ...AGG.top_holdings[0],
      security_id: 4,
      name: 'Unpriced stock',
      security_type: 'equity',
      value_inr: null,
      return_pct: null,
      investor_ids: [11],
    }
    const holdings = [
      ...AGG.top_holdings,
      {
        ...unpriced,
        security_id: 2,
        name: 'Stock A',
        value_inr: '4500',
        invested_inr: '3000',
        investor_ids: [10, 11],
      },
      {
        ...unpriced,
        security_id: 3,
        name: 'International stock',
        security_type: 'foreign_equity',
        value_inr: '500',
      },
      unpriced,
    ]
    get.mockImplementation((path: string, init: never) =>
      path.endsWith('/aggregate')
        ? Promise.resolve({ data: { ...AGG, holdings: [...holdings] } })
        : routeGet(path, init),
    )
    const vm = useFamilyDashboard(ref(1))
    await flush()

    expect(vm.summary.value.topHoldings.map((h) => h.name)).toEqual(['Fund A'])
    expect(vm.fundHoldings.value.map((h) => h.name)).toEqual(['Fund A'])
    expect(vm.stockHoldings.value).toMatchObject([
      { name: 'Stock A', investorIds: [10, 11], value: 4500 },
      { name: 'International stock', investorIds: [11], value: 500 },
      { name: 'Unpriced stock', investorIds: [11], value: null },
    ])
    expect(vm.allocationByStock.value).toMatchObject([
      { name: 'Stock A', value: 4500 },
      { name: 'International stock', value: 500 },
    ])

    holdings.splice(1, 2) // The family still holds a stock but has no usable price.
    await vm.reload()
    expect(vm.allocationByStock.value).toEqual([])
    expect(vm.stockHoldings.value).toHaveLength(1)
  })
})
