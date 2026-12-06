import { computed, ref, type Ref } from 'vue'
import type { AllocationSlice } from '@/components/charts/AllocationDonut.vue'
import type { ValuePoint } from '@/components/charts/PortfolioValueChart.vue'
import { num } from '@/utils/portfolio'

export type ReturnWindowKey =
  | '1D'
  | '1W'
  | '1M'
  | '3M'
  | '6M'
  | '1Y'
  | '3Y'
  | '5Y'
  | '7Y'
  | '10Y'
  | 'All'

export interface ReturnWindowOption {
  label: string
  value: ReturnWindowKey
}

export interface PeriodReturn {
  amount: number
  percent: number | null
  annualized: boolean
  fromDate: string
  toDate: string
  direction: 'gain' | 'loss' | 'flat'
  isAllTime: boolean
}

const RETURN_WINDOW_OPTIONS: ReturnWindowOption[] = [
  { label: '1 day', value: '1D' },
  { label: '1 week', value: '1W' },
  { label: '1 month', value: '1M' },
  { label: '3 months', value: '3M' },
  { label: '6 months', value: '6M' },
  { label: '1 year', value: '1Y' },
  { label: '3 years', value: '3Y' },
  { label: '5 years', value: '5Y' },
  { label: '7 years', value: '7Y' },
  { label: '10 years', value: '10Y' },
  { label: 'All time', value: 'All' },
]

export interface PortfolioCashActivity {
  date: string
  transaction_type: string
  amount: string | null
  units?: string
  nav_or_price?: string
  cost_basis_complete?: boolean
}
type SignedFlow = { date: string; amount: number }

const _CASH_IN_TYPES = new Set(['buy', 'transfer_in'])
const _CASH_OUT_TYPES = new Set(['sell', 'transfer_out', 'dividend'])

function _parseIsoDate(iso: string): Date {
  const [year, month, day] = iso.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day))
}

function _toIsoDate(d: Date): string {
  return d.toISOString().slice(0, 10)
}

function _addDays(iso: string, days: number): string {
  const d = _parseIsoDate(iso)
  d.setUTCDate(d.getUTCDate() + days)
  return _toIsoDate(d)
}

function _addMonths(iso: string, months: number): string {
  const d = _parseIsoDate(iso)
  const year = d.getUTCFullYear()
  const month = d.getUTCMonth()
  const day = d.getUTCDate()
  const targetMonth = month + months
  const firstOfTarget = new Date(Date.UTC(year, targetMonth, 1))
  const lastDay = new Date(
    Date.UTC(firstOfTarget.getUTCFullYear(), firstOfTarget.getUTCMonth() + 1, 0),
  )
  firstOfTarget.setUTCDate(Math.min(day, lastDay.getUTCDate()))
  return _toIsoDate(firstOfTarget)
}

function _addYears(iso: string, years: number): string {
  return _addMonths(iso, years * 12)
}

function _daysBetween(startIso: string, endIso: string): number {
  return Math.round(
    (_parseIsoDate(endIso).getTime() - _parseIsoDate(startIso).getTime()) / 86400000,
  )
}

function _shiftReturnWindow(endIso: string, window: ReturnWindowKey): string {
  switch (window) {
    case '1D':
      return _addDays(endIso, -1)
    case '1W':
      return _addDays(endIso, -7)
    case '1M':
      return _addMonths(endIso, -1)
    case '3M':
      return _addMonths(endIso, -3)
    case '6M':
      return _addMonths(endIso, -6)
    case '1Y':
      return _addYears(endIso, -1)
    case '3Y':
      return _addYears(endIso, -3)
    case '5Y':
      return _addYears(endIso, -5)
    case '7Y':
      return _addYears(endIso, -7)
    case '10Y':
      return _addYears(endIso, -10)
    case 'All':
      return endIso
  }
}

function transactionCash(txn: PortfolioCashActivity): number {
  return txn.amount == null ? num(txn.units) * num(txn.nav_or_price) : num(txn.amount)
}

function _signedFlow(txn: PortfolioCashActivity): SignedFlow | null {
  if (txn.cost_basis_complete === false) return null
  const cash = transactionCash(txn)
  if (_CASH_IN_TYPES.has(txn.transaction_type)) return { date: txn.date, amount: cash }
  if (_CASH_OUT_TYPES.has(txn.transaction_type) && cash) return { date: txn.date, amount: -cash }
  return null
}

function _signedFlows(
  transactions: PortfolioCashActivity[],
  fromDate: string,
  toDate: string,
): SignedFlow[] {
  return transactions
    .filter((txn) => txn.date > fromDate && txn.date <= toDate)
    .flatMap<SignedFlow>((txn) => {
      const flow = _signedFlow(txn)
      return flow ? [flow] : []
    })
}

function _lifetimeSignedFlows(transactions: PortfolioCashActivity[], toDate: string): SignedFlow[] {
  return transactions
    .filter((txn) => txn.date <= toDate)
    .flatMap<SignedFlow>((txn) => {
      const flow = _signedFlow(txn)
      return flow ? [flow] : []
    })
}

type CashFlow = { date: string; amount: number }

function _yearFraction(startIso: string, endIso: string): number {
  return _daysBetween(startIso, endIso) / 365
}

function _npv(rate: number, flows: CashFlow[]): number {
  const startIso = flows[0]?.date
  if (!startIso) return 0
  return flows.reduce(
    (sum, flow) => sum + flow.amount / (1 + rate) ** _yearFraction(startIso, flow.date),
    0,
  )
}

function _npvDerivative(rate: number, flows: CashFlow[]): number {
  const startIso = flows[0]?.date
  if (!startIso) return 0
  return flows.reduce((sum, flow) => {
    const years = _yearFraction(startIso, flow.date)
    return sum + (-years * flow.amount) / (1 + rate) ** (years + 1)
  }, 0)
}

function _bisectXirr(
  flows: CashFlow[],
  tolerance: number,
  low = -0.999999,
  high = 100,
): number | null {
  let fLow = _npv(low, flows)
  let fHigh = _npv(high, flows)
  if (fLow > 0 === fHigh > 0) return null
  for (let i = 0; i < 200; i += 1) {
    const mid = (low + high) / 2
    const fMid = _npv(mid, flows)
    if (Math.abs(fMid) < tolerance || (high - low) / 2 < tolerance) return mid
    if (fMid > 0 === fLow > 0) {
      low = mid
      fLow = fMid
    } else {
      high = mid
      fHigh = fMid
    }
  }
  return (low + high) / 2
}

function _computeXirr(flows: CashFlow[]): number | null {
  if (flows.length < 2) return null
  const dated = [...flows].sort((a, b) => a.date.localeCompare(b.date))
  const hasInflow = dated.some((flow) => flow.amount > 0)
  const hasOutflow = dated.some((flow) => flow.amount < 0)
  if (!hasInflow || !hasOutflow) return null
  const tolerance = 1e-7
  let rate = 0.1
  for (let i = 0; i < 100; i += 1) {
    const npv = _npv(rate, dated)
    if (Math.abs(npv) < tolerance) return rate
    const derivative = _npvDerivative(rate, dated)
    if (Math.abs(derivative) < tolerance) break
    let nextRate = rate - npv / derivative
    if (nextRate <= -0.999999) nextRate = -0.999999
    if (Math.abs(nextRate - rate) < tolerance) return nextRate
    rate = nextRate
  }
  return _bisectXirr(dated, tolerance)
}

function _cashflowsFromTransactions(
  flows: SignedFlow[],
  presentDate: string,
  presentValue: number,
): CashFlow[] {
  const byDate = new Map<string, number>()
  for (const flow of [...flows].sort((a, b) => a.date.localeCompare(b.date))) {
    byDate.set(flow.date, (byDate.get(flow.date) ?? 0) + flow.amount)
  }
  const cashflows = [...byDate.entries()].map(([date, amount]) => ({ date, amount: -amount }))
  cashflows.push({ date: presentDate, amount: presentValue })
  return cashflows
}

function _direction(value: number): 'gain' | 'loss' | 'flat' {
  return value > 0 ? 'gain' : value < 0 ? 'loss' : 'flat'
}

function _sumFlows(flows: SignedFlow[]): number {
  return flows.reduce((sum, flow) => sum + flow.amount, 0)
}

function _lastChangedPoint(points: ValuePoint[]): ValuePoint | null {
  const latest = points.at(-1)
  if (!latest) return null
  for (let i = points.length - 2; i >= 0; i -= 1) {
    const point = points[i]
    if (point.current !== latest.current || point.invested !== latest.invested) return point
  }
  return points.at(-2) ?? null
}

// Keep the cash-flow math identical for investor and family portfolios.
export function usePortfolioReturns(
  series: Ref<ValuePoint[]>,
  transactions: Ref<PortfolioCashActivity[]>,
  transactionsLoaded: Ref<boolean>,
  dayChange: Ref<string | null | undefined>,
  valuationReady: Ref<boolean>,
) {
  const returnWindow = ref<ReturnWindowKey>('1D')
  function setReturnWindow(next: ReturnWindowKey): void {
    returnWindow.value = next
  }

  const lifetimeFlows = computed(() => {
    const latest = series.value.at(-1)
    return transactionsLoaded.value && latest
      ? _lifetimeSignedFlows(transactions.value, latest.date)
      : []
  })
  const allTimeInvested = computed<number | null>(() =>
    lifetimeFlows.value.length > 0 ? _sumFlows(lifetimeFlows.value) : null,
  )

  // Both yearly charts use the same complete ledger flows and valuation cutoff
  // as the all-time invested card, including withdrawals and cash dividends.
  const netInvestedByYear = computed(() => {
    const byYear = new Map<string, number>()
    for (const flow of lifetimeFlows.value) {
      const year = flow.date.slice(0, 4)
      byYear.set(year, (byYear.get(year) ?? 0) + flow.amount)
    }
    return byYear
  })
  const investedByYear = computed<AllocationSlice[]>(() =>
    [...netInvestedByYear.value]
      .filter(([, value]) => value !== 0)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([name, value]) => ({ name, value })),
  )

  const returnsByYear = computed<AllocationSlice[]>(() => {
    const points = series.value
    const first = points[0]
    const flows = lifetimeFlows.value
    if (!valuationReady.value || !first || !flows.length) return []

    const netByYear = netInvestedByYear.value
    const closingByYear = new Map<string, ValuePoint>()
    for (const point of points) closingByYear.set(point.date.slice(0, 4), point)

    const firstYear = first.date.slice(0, 4)
    const slices: AllocationSlice[] = []
    for (const [year, close] of closingByYear) {
      const prior = closingByYear.get(String(Number(year) - 1))
      // The series normally starts on the first ledger day. Include that day's
      // flows against a zero opening value. Don't assume zero if the series is
      // truncated and the ledger shows earlier activity.
      if (!prior && (year !== firstYear || flows.some((flow) => flow.date < first.date))) continue
      const value = close.current - (prior?.current ?? 0) - (netByYear.get(year) ?? 0)
      if (Math.abs(value) >= 0.005) slices.push({ name: year, value })
    }
    return slices
  })

  const allTimeReturn = computed<PeriodReturn | null>(() => {
    const latest = series.value.at(-1)
    const invested = allTimeInvested.value
    if (!latest || invested === null) return null
    const amount = latest.current - invested
    return {
      amount,
      percent: invested > 0 ? (amount / invested) * 100 : null,
      annualized: false,
      fromDate: lifetimeFlows.value[0]?.date ?? latest.date,
      toDate: latest.date,
      direction: _direction(amount),
      isAllTime: true,
    }
  })

  const selectedReturn = computed<PeriodReturn | null>(() => {
    const latest = series.value.at(-1)
    if (!latest) return null
    if (returnWindow.value === 'All') return allTimeReturn.value
    if (returnWindow.value === '1D') {
      if (dayChange.value == null) return null
      const amount = num(dayChange.value)
      const priorValue = latest.current - amount
      const start = _lastChangedPoint(series.value)
      return {
        amount,
        percent: priorValue > 0 ? (amount / priorValue) * 100 : null,
        annualized: false,
        fromDate: start?.date ?? latest.date,
        toDate: latest.date,
        direction: _direction(amount),
        isAllTime: false,
      }
    }
    if (!transactionsLoaded.value) return null

    const targetStart = _shiftReturnWindow(latest.date, returnWindow.value)
    const earliest = series.value[0]
    if (!earliest) return null
    if (targetStart < earliest.date) return allTimeReturn.value

    const start = [...series.value].reverse().find((point) => point.date <= targetStart)
    if (!start || start.date >= latest.date) return null

    const flows = _signedFlows(transactions.value, start.date, latest.date)
    const netInvested = _sumFlows(flows)
    const amount = latest.current - start.current - netInvested
    const annualizedRate = _computeXirr(
      _cashflowsFromTransactions(
        start.current > 0 ? [{ date: start.date, amount: start.current }, ...flows] : flows,
        latest.date,
        latest.current,
      ),
    )
    return {
      amount,
      percent: annualizedRate == null ? null : annualizedRate * 100,
      annualized: true,
      fromDate: start.date,
      toDate: latest.date,
      direction: _direction(amount),
      isAllTime: false,
    }
  })

  return {
    returnWindow,
    returnWindowOptions: RETURN_WINDOW_OPTIONS,
    setReturnWindow,
    allTimeInvested,
    allTimeReturn,
    investedByYear,
    returnsByYear,
    selectedReturn,
  }
}
