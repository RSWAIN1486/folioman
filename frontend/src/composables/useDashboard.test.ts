import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'
import { createPinia, setActivePinia } from 'pinia'

// Route api.GET by path so both useDashboard (summary + value-series) and the
// integrity store it reads resolve against fixtures.
const { get, post, notify } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), notify: vi.fn() }))
vi.mock('@/api/client', () => ({ api: { GET: get, POST: post } }))
// The composable toasts via the ui store; stub it.
vi.mock('@/stores/ui', () => ({ useUiStore: () => ({ notify }) }))

import { useDashboard } from './useDashboard'

const SUMMARY = {
  total_inr: '7500',
  holdings_count: 1,
  tax_ready_count: 1,
  needs_attention_count: 0,
  snapshot_count: 0,
  stale_count: 0,
  last_import_at: null,
  day_change_inr: '75', // prior value 7425 → +1.0101%
  xirr: 0.1849,
  as_of: '2025-06-01',
  asset_mix: [{ security_type: 'mf', value_inr: '7500' }],
  category_mix: [
    { label: 'Equity', value_inr: '6000' },
    { label: 'Debt', value_inr: '1500' },
  ],
  amc_mix: [
    { label: 'HDFC MF', value_inr: '4000' },
    { label: 'Axis MF', value_inr: '3500' },
  ],
  top_holdings: [
    {
      security_id: 1,
      name: 'Fund A',
      security_type: 'mf',
      units: '100',
      value_inr: '7500',
      return_pct: 0.65,
    },
  ],
  holdings: [
    {
      security_id: 1,
      name: 'Fund A',
      security_type: 'mf',
      amc: 'HDFC Mutual Fund',
      category: 'Equity',
      units: '100',
      value_inr: '7500',
      invested_inr: '5000',
      return_pct: 0.65,
      xirr: 0.21,
    },
    {
      security_id: 2,
      name: 'RELIANCE INDUSTRIES LIMITED EQUITY SHARES',
      security_type: 'equity',
      symbol: 'RELIANCE',
      units: '10',
      value_inr: '14000',
      invested_inr: '10000',
      latest_nav: '1400',
      return_pct: 0.4,
      day_change_inr: '120',
      day_change_pct: 0.0086,
    },
  ],
}
// A leading all-zero point (before the first holding) that must be trimmed.
const SERIES = [
  { date: '2025-01-01', value_inr: '0', invested_inr: '0', stale: false },
  { date: '2025-02-01', value_inr: '1200', invested_inr: '1000', stale: false },
  { date: '2025-03-01', value_inr: '3000', invested_inr: '1500', stale: false },
  { date: '2025-05-29', value_inr: '7425', invested_inr: '1000', stale: false },
  { date: '2025-05-30', value_inr: '7500', invested_inr: '1000', stale: false },
  { date: '2025-05-31', value_inr: '7500', invested_inr: '1000', stale: false },
  { date: '2025-06-01', value_inr: '7500', invested_inr: '1000', stale: false },
]
const TXNS = [
  {
    id: 1,
    investor_id: 1,
    security_id: 1,
    folio_id: 1,
    date: '2025-04-15',
    transaction_type: 'buy',
    units: '10',
    nav_or_price: '100',
    amount: '1000',
    fees: '0',
    stamp_duty: '0',
    brokerage: '0',
    currency: 'INR',
    source: 'manual',
    narration: '',
  },
]
const INTEGRITY = [
  {
    security: { id: 1, name: 'Fund A', isin: 'INF0001', symbol: '', security_type: 'mf' },
    folio: { id: 1, number: 'F1', broker: '', folio_type: 'mf' },
    status: 'full_history',
    tax_safe: true,
    units_from_holdings: null,
    units_from_transactions: '100',
    issues: [],
    last_reconciled_at: null,
  },
]

function routeGet(path: string) {
  if (path.endsWith('/summary')) return Promise.resolve({ data: SUMMARY })
  if (path.endsWith('/value-series')) return Promise.resolve({ data: { points: SERIES } })
  if (path.endsWith('/transactions')) return Promise.resolve({ data: TXNS })
  if (path.endsWith('/integrity')) return Promise.resolve({ data: INTEGRITY })
  return Promise.resolve({ data: null })
}

const flush = () => new Promise((r) => setTimeout(r, 0))

describe('useDashboard', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    get.mockReset()
    post.mockReset()
    notify.mockReset()
    get.mockImplementation((path: string) => routeGet(path))
  })

  it('loads a coherent asset view and ignores late responses from a prior selection', async () => {
    let resolveStocks!: (result: { data: typeof SUMMARY }) => void
    get.mockImplementation((path: string, params: { params: { query?: { asset?: string } } }) => {
      const asset = params.params.query?.asset
      if (asset === 'stocks' && path.endsWith('/summary')) {
        return new Promise((resolve) => (resolveStocks = resolve))
      }
      if (asset === 'mf' && path.endsWith('/summary')) {
        return Promise.resolve({ data: { ...SUMMARY, holdings: [SUMMARY.holdings[0]] } })
      }
      return routeGet(path)
    })
    const { asset, summary, valueMarkers, allTimeInvested, loading } = useDashboard(ref(1))
    await flush()
    expect(asset.value).toBe('both')
    expect(summary.value.holdings).toHaveLength(2)

    asset.value = 'stocks'
    expect(loading.value).toBe(true)
    expect(summary.value.valueSeries).toEqual([])
    asset.value = 'mf'
    await flush()
    resolveStocks({ data: { ...SUMMARY, total_inr: '14000' } })
    await flush()

    expect(loading.value).toBe(false)
    expect(summary.value.netWorth).toBe(7500)
    expect(summary.value.invested).toBe(5000)
    expect(summary.value.holdings.map((h) => h.securityType)).toEqual(['mf'])
    expect(valueMarkers.value.map((m) => m.securityId)).toEqual([1])
    expect(allTimeInvested.value).toBe(1000)
    for (const endpoint of ['summary', 'value-series', 'transactions']) {
      expect(get).toHaveBeenCalledWith(
        `/api/investors/{investor_id}/${endpoint}`,
        expect.objectContaining({
          params: expect.objectContaining({ query: expect.objectContaining({ asset: 'mf' }) }),
        }),
      )
    }
  })

  it('maps the live summary + series into the dashboard view-model', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    const s = summary.value
    expect(s.netWorth).toBe(7500)
    // invested = FIFO cost basis from the latest series point.
    expect(s.invested).toBe(1000)
    expect(s.totalReturnAmount).toBe(6500)
    expect(s.totalReturnPercent).toBe(650)
    // xirr fraction → percent for the card.
    expect(s.xirr).toBeCloseTo(18.49)
    expect(s.asOf).toContain('as of')
    // day-change: absolute from the API, percent derived against the prior value.
    expect(s.dayChangeAmount).toBe(75)
    expect(s.dayChangePercent).toBeCloseTo((75 / 7425) * 100)
  })

  it('trims the leading all-zero stretch from the value series', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.valueSeries).toHaveLength(6)
    expect(summary.value.valueSeries[0].date).toBe('2025-02-01')
  })

  it('opens the value chart on all-time history and maps trade markers', async () => {
    const { range, valueWindow, valueMarkers } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(range.value).toBe('All')
    expect(valueWindow.value).toBeNull()
    expect(valueMarkers.value).toEqual([
      { date: '2025-04-15', type: 'buy', amount: 1000, securityId: 1 },
    ])
  })

  it('builds allocation + top holdings and joins per-holding integrity', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.allocation[0]).toMatchObject({ name: 'Mutual funds', value: 7500 })
    expect(summary.value.allocation[0].color).toBeTruthy()
    const top = summary.value.topHoldings[0]
    expect(top).toMatchObject({
      securityId: 1,
      name: 'Fund A',
      assetClass: 'Mutual funds',
      units: 100,
    })
    expect(top.integrity).toBe('full_history')
    expect(top.returnPct).toBeCloseTo(65) // 0.65 fraction → percent
  })

  it('maps the per-fund list for the MF breakdown (grouping keys, XIRR, integrity)', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.funds).toHaveLength(1)
    const fund = summary.value.funds[0]
    expect(fund).toMatchObject({ securityId: 1, name: 'Fund A', category: 'Equity' })
    expect(fund.amc).toBe('HDFC') // AMC boilerplate trimmed
    expect(fund.xirr).toBeCloseTo(21) // 0.21 fraction → percent
    expect(fund.returnPct).toBeCloseTo(65)
    expect(fund.gain).toBe(2500) // value 7500 − invested 5000, for the movers strip
    expect(fund.integrity).toBe('full_history') // joined from the integrity store
  })

  it('maps equity holdings into the stocks list (ticker, price, avg cost, 1D)', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.stocks).toHaveLength(1) // only equities; the MF stays out
    expect(summary.value.stockTotal).toBe(14000)
    const stock = summary.value.stocks[0]
    expect(stock).toMatchObject({ securityId: 2, symbol: 'RELIANCE', units: 10, value: 14000 })
    expect(stock.price).toBe(1400) // latest_nav = current price
    expect(stock.avgCost).toBe(1000) // invested 10000 / 10 shares
    expect(stock.gain).toBe(4000) // value 14000 − invested 10000
    expect(stock.returnPct).toBeCloseTo(40)
    expect(stock.dayChangeAmount).toBe(120)
    expect(stock.dayChangePercent).toBeCloseTo(0.86)
    expect(summary.value.funds).toHaveLength(1) // MF list unaffected
  })

  it('maps category + AMC allocation breakdowns into coloured slices', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    const byCat = summary.value.allocationByCategory
    expect(byCat.map((s) => s.name)).toEqual(['Equity', 'Debt'])
    expect(byCat[0]).toMatchObject({ value: 6000 })
    expect(byCat.every((s) => !!s.color)).toBe(true)

    const byAmc = summary.value.allocationByAmc
    // AMC boilerplate suffixes are trimmed for the legend ("HDFC MF" → "HDFC").
    expect(byAmc.map((s) => s.name)).toEqual(['HDFC', 'Axis'])
    expect(byAmc.every((s) => !!s.color)).toBe(true)
  })

  it('maps per-fund allocation by current value without changing invested totals', async () => {
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    const byFund = summary.value.allocationByFund
    expect(byFund.map((s) => s.name)).toEqual(['Fund A']) // equity holding stays out
    expect(byFund[0]).toMatchObject({ value: 7500 })
    expect(byFund[0].color).toBeTruthy()
    expect(summary.value.mfInvestedTotal).toBe(5000)
  })

  it('groups net investment and cash-flow-adjusted returns by calendar year', async () => {
    const txns = [
      { ...TXNS[0], date: '2024-12-30', amount: '1000' },
      { ...TXNS[0], date: '2025-01-01', amount: '400' },
      { ...TXNS[0], date: '2025-01-02', transaction_type: 'transfer_in', amount: null }, // 10 × 100
      { ...TXNS[0], date: '2025-02-01', transaction_type: 'sell', amount: '500' },
      { ...TXNS[0], date: '2025-03-01', transaction_type: 'dividend', amount: '50' },
      { ...TXNS[0], date: '2025-04-01', cost_basis_complete: false, amount: '300' },
      { ...TXNS[0], date: '2026-02-01', transaction_type: 'transfer_out', amount: '600' },
      { ...TXNS[0], date: '2026-06-02', amount: '800' }, // after the latest valuation
    ]
    const points = [
      { date: '2024-12-30', value_inr: '1000' },
      { date: '2024-12-31', value_inr: '1200' },
      { date: '2025-01-01', value_inr: '1600' },
      { date: '2025-12-31', value_inr: '1900' },
      { date: '2026-06-01', value_inr: '1600' },
    ]
    get.mockImplementation((path: string) => {
      if (path.endsWith('/transactions')) return Promise.resolve({ data: txns })
      if (path.endsWith('/value-series')) return Promise.resolve({ data: { points } })
      return routeGet(path)
    })

    const { investedByYear, returnsByYear, allTimeInvested, allTimeReturn, setRange } =
      useDashboard(ref(1))
    await flush()
    setRange('1M') // annual slices don't follow the value chart's zoom

    expect(investedByYear.value).toEqual([
      { name: '2024', value: 1000 },
      { name: '2025', value: 850 },
      { name: '2026', value: -600 },
    ])
    expect(allTimeInvested.value).toBe(1250)
    expect(investedByYear.value.reduce((sum, slice) => sum + slice.value, 0)).toBe(
      allTimeInvested.value,
    )
    expect(returnsByYear.value).toEqual([
      { name: '2024', value: 200 },
      { name: '2025', value: -150 }, // 1900 − 1200 − (400 + 1000 − 500 − 50)
      { name: '2026', value: 300 }, // 1600 − 1900 + 600 withdrawn
    ])
    expect(allTimeReturn.value?.amount).toBe(350)
  })

  it('shows no annual returns without complete ledger history', async () => {
    get.mockImplementation((path: string) =>
      path.endsWith('/transactions')
        ? Promise.resolve({ data: [{ ...TXNS[0], cost_basis_complete: false }] })
        : routeGet(path),
    )
    const { investedByYear, returnsByYear } = useDashboard(ref(1))
    await flush()

    expect(investedByYear.value).toEqual([])
    expect(returnsByYear.value).toEqual([])
  })

  it('includes priced funds without cost basis and groups the smallest current values', async () => {
    const many = Array.from({ length: 10 }, (_, i) => ({
      ...SUMMARY.holdings[0],
      security_id: 100 + i,
      name: `Fund ${i}`,
      invested_inr: i === 9 ? null : String(900 - i * 100),
      value_inr: String(100 + i * 100),
    }))
    get.mockImplementation((path: string) =>
      path.endsWith('/summary')
        ? Promise.resolve({
            data: {
              ...SUMMARY,
              holdings: [
                ...many,
                { ...many[0], security_id: 200, name: 'Unpriced', value_inr: null },
              ],
            },
          })
        : routeGet(path),
    )
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    const byFund = summary.value.allocationByFund
    expect(byFund).toHaveLength(9) // top 8 funds + Others
    expect(byFund[0]).toMatchObject({ name: 'Fund 9', value: 1000 })
    expect(byFund[8]).toMatchObject({ name: 'Others', value: 300 })
    expect(byFund.reduce((sum, slice) => sum + slice.value, 0)).toBe(5500)
  })

  it('caps the AMC breakdown to the top 6 and folds the tail into "Others"', async () => {
    // 9 buckets, value-desc 900..100; top 6 kept, tail (300+200+100) → Others.
    const many = Array.from({ length: 9 }, (_, i) => ({
      label: `AMC ${i}`,
      value_inr: String(900 - i * 100),
    }))
    get.mockImplementation((path: string) =>
      path.endsWith('/summary')
        ? Promise.resolve({ data: { ...SUMMARY, amc_mix: many } })
        : routeGet(path),
    )
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    const byAmc = summary.value.allocationByAmc
    expect(byAmc).toHaveLength(7)
    expect(byAmc[6]).toMatchObject({ name: 'Others', value: 600 })
  })

  it('shows null xirr (not 0) when the backend has no rate', async () => {
    get.mockImplementation((path: string) => {
      if (path.endsWith('/summary')) return Promise.resolve({ data: { ...SUMMARY, xirr: null } })
      return routeGet(path)
    })
    const { summary } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.xirr).toBeNull()
  })

  it('refreshes prices on demand and reloads the dashboard summary', async () => {
    post.mockResolvedValue({ data: { updated: 1, skipped: 0, errors: 0, freshness: {} } })

    const { summary, refreshPrices, refreshingPrices } = useDashboard(ref(1))
    await flush()
    await flush()

    get.mockImplementation((path: string) =>
      path.endsWith('/summary')
        ? Promise.resolve({ data: { ...SUMMARY, total_inr: '8100', day_change_inr: '90' } })
        : routeGet(path),
    )

    expect(refreshingPrices.value).toBe(false)
    await expect(refreshPrices()).resolves.toBe(true)
    expect(post).toHaveBeenCalledWith('/api/navs/refresh', {})
    expect(summary.value.netWorth).toBe(8100)
    expect(refreshingPrices.value).toBe(false)
    expect(notify).toHaveBeenCalledWith(
      expect.objectContaining({ severity: 'success', summary: 'Prices refreshed' }),
    )
  })

  it('computes selected return windows from the value series plus in-window cashflows', async () => {
    const { selectedReturn, setReturnWindow } = useDashboard(ref(1))
    await flush()
    await flush()

    setReturnWindow('3M')
    await flush()

    expect(selectedReturn.value?.amount).toBeCloseTo(3500)
    expect(selectedReturn.value?.percent).not.toBeNull()
    expect(selectedReturn.value?.annualized).toBe(true)
    expect(selectedReturn.value?.direction).toBe('gain')
  })

  it('uses the backend trading-day delta for the 1D window across a flat weekend', async () => {
    const { selectedReturn, setReturnWindow } = useDashboard(ref(1))
    await flush()
    await flush()

    setReturnWindow('1D')
    await flush()

    expect(selectedReturn.value?.amount).toBe(75)
    expect(selectedReturn.value?.percent).toBeCloseTo((75 / 7425) * 100)
    expect(selectedReturn.value?.annualized).toBe(false)
  })

  it('uses absolute gain over net lifetime investment for the all-time window', async () => {
    const { allTimeInvested, selectedReturn, setReturnWindow } = useDashboard(ref(1))
    await flush()
    await flush()

    setReturnWindow('All')
    await flush()

    expect(allTimeInvested.value).toBe(1000)
    expect(selectedReturn.value?.amount).toBe(6500)
    expect(selectedReturn.value?.percent).toBeCloseTo(650)
    expect(selectedReturn.value?.annualized).toBe(false)
    expect(selectedReturn.value?.isAllTime).toBe(true)
  })

  it('computes all-time gain from lifetime cashflows instead of held cost basis alone', async () => {
    get.mockImplementation((path: string) => {
      if (path.endsWith('/summary')) {
        return Promise.resolve({ data: { ...SUMMARY, total_inr: '8000', xirr: 0.1 } })
      }
      if (path.endsWith('/value-series')) {
        return Promise.resolve({
          data: {
            points: [
              { date: '2025-01-01', value_inr: '0', invested_inr: '0', stale: false },
              { date: '2025-06-01', value_inr: '8000', invested_inr: '5000', stale: false },
            ],
          },
        })
      }
      if (path.endsWith('/transactions')) {
        return Promise.resolve({
          data: [
            { ...TXNS[0], id: 10, date: '2025-01-02', transaction_type: 'buy', amount: '10000' },
            { ...TXNS[0], id: 11, date: '2025-04-01', transaction_type: 'sell', amount: '4000' },
          ],
        })
      }
      if (path.endsWith('/integrity')) return Promise.resolve({ data: INTEGRITY })
      return Promise.resolve({ data: null })
    })

    const { allTimeInvested, allTimeReturn, summary } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(summary.value.invested).toBe(5000) // still-held cost basis is a different metric
    expect(allTimeInvested.value).toBe(6000) // 10000 bought - 4000 withdrawn
    expect(allTimeReturn.value?.amount).toBe(2000)
    expect(allTimeReturn.value?.percent).toBeCloseTo((2000 / 6000) * 100)
    expect(allTimeReturn.value?.annualized).toBe(false)
  })

  it('nets buys, withdrawals, and cash dividends but ignores incomplete history', async () => {
    get.mockImplementation((path: string) => {
      if (path.endsWith('/summary')) {
        return Promise.resolve({ data: { ...SUMMARY, total_inr: '12000' } })
      }
      if (path.endsWith('/value-series')) {
        return Promise.resolve({
          data: {
            points: [
              { date: '2025-06-01', value_inr: '12000', invested_inr: '5000', stale: false },
            ],
          },
        })
      }
      if (path.endsWith('/transactions')) {
        return Promise.resolve({
          data: [
            { ...TXNS[0], id: 10, transaction_type: 'buy', amount: '10000' },
            { ...TXNS[0], id: 11, transaction_type: 'sell', amount: '4000' },
            { ...TXNS[0], id: 12, transaction_type: 'buy', amount: '2000' },
            { ...TXNS[0], id: 13, transaction_type: 'dividend', amount: '1000' },
            {
              ...TXNS[0],
              id: 14,
              transaction_type: 'buy',
              amount: '9000',
              cost_basis_complete: false,
            },
          ],
        })
      }
      return routeGet(path)
    })

    const { allTimeInvested, allTimeReturn } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(allTimeInvested.value).toBe(7000)
    expect(allTimeReturn.value?.amount).toBe(5000)
    expect(allTimeReturn.value?.percent).toBeCloseTo((5000 / 7000) * 100)
  })

  it('does not substitute held cost basis when lifetime transactions are missing', async () => {
    get.mockImplementation((path: string) =>
      path.endsWith('/transactions') ? Promise.resolve({ data: [] }) : routeGet(path),
    )

    const { allTimeInvested, allTimeReturn } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(allTimeInvested.value).toBeNull()
    expect(allTimeReturn.value).toBeNull()
  })

  it('does not divide by a zero or negative net contribution', async () => {
    get.mockImplementation((path: string) =>
      path.endsWith('/transactions')
        ? Promise.resolve({
            data: [
              { ...TXNS[0], id: 10, transaction_type: 'buy', amount: '1000' },
              { ...TXNS[0], id: 11, transaction_type: 'sell', amount: '1000' },
            ],
          })
        : routeGet(path),
    )

    const { allTimeInvested, allTimeReturn } = useDashboard(ref(1))
    await flush()
    await flush()

    expect(allTimeInvested.value).toBe(0)
    expect(allTimeReturn.value?.percent).toBeNull()

    get.mockImplementation((path: string) =>
      path.endsWith('/transactions')
        ? Promise.resolve({
            data: [
              { ...TXNS[0], id: 10, transaction_type: 'buy', amount: '1000' },
              { ...TXNS[0], id: 11, transaction_type: 'sell', amount: '1500' },
            ],
          })
        : routeGet(path),
    )
    const negative = useDashboard(ref(1))
    await flush()
    await flush()

    expect(negative.allTimeInvested.value).toBe(-500)
    expect(negative.allTimeReturn.value?.percent).toBeNull()
  })
})
