import type { Schemas } from '@/api/client'

export type PeriodMode = 'monthly' | 'quarterly' | 'half-yearly' | 'yearly' | 'custom'
export type MonthRange = { start: string; end: string }
type Overview = Schemas['MonthlyOverviewRow']

const lengths = { monthly: 1, quarterly: 3, 'half-yearly': 6, yearly: 12 }

export function shiftMonth(month: string, offset: number): string {
  const [year, number] = month.split('-').map(Number)
  const shifted = year * 12 + number - 1 + offset
  return `${String(Math.floor(shifted / 12)).padStart(4, '0')}-${String((shifted % 12) + 1).padStart(2, '0')}-01`
}

export function calendarRange(month: string, mode: Exclude<PeriodMode, 'custom'>): MonthRange {
  const length = lengths[mode]
  const start = shiftMonth(month, -((Number(month.slice(5, 7)) - 1) % length))
  return { start, end: shiftMonth(start, length - 1) }
}

export function aggregateCashFlow(months: Overview[], { start, end }: MonthRange, threshold = 0) {
  const rows = months.filter(({ month }) => start <= month && month <= end)
  if (!rows.length) return null
  const sum = (key: 'income' | 'spending' | 'invested' | 'left_over') =>
    rows.reduce((total, row) => total + Math.round(Number(row[key]) * 100), 0) / 100
  const tags = (key: 'highlights' | 'excluded_highlights') => {
    const group = (bucket: 'income' | 'spending' | 'invested') => {
      const totals = new Map<string, number>()
      for (const row of rows) {
        for (const { tag, amount } of row[key]?.[bucket] ?? []) {
          totals.set(tag, (totals.get(tag) ?? 0) + Math.round(Number(amount) * 100))
        }
      }
      return [...totals]
        .filter(([, amount]) => key === 'excluded_highlights' || amount >= threshold * 100)
        .sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
        .map(([tag, amount]) => ({ tag, amount: amount / 100 }))
    }
    return { income: group('income'), spending: group('spending'), invested: group('invested') }
  }
  const posted = rows.filter((row) => row.first_posted)
  return {
    income: sum('income'),
    spending: sum('spending'),
    invested: sum('invested'),
    left_over: sum('left_over'),
    first_posted: posted.at(-1)?.first_posted,
    last_posted: posted[0]?.last_posted,
    salary_adjusted: rows.some((row) => row.salary_adjusted),
    highlights: tags('highlights'),
    excluded_highlights: tags('excluded_highlights'),
  }
}
