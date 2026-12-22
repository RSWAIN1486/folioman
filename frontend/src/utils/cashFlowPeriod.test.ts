import { describe, expect, it } from 'vitest'
import type { Schemas } from '@/api/client'
import { aggregateCashFlow, calendarRange, shiftMonth } from './cashFlowPeriod'

describe('Cash Flow periods', () => {
  it('uses calendar boundaries and steps across years', () => {
    expect(shiftMonth('2026-12-01', 1)).toBe('2027-01-01')
    expect(shiftMonth('2026-01-01', -1)).toBe('2025-12-01')
    expect(calendarRange('2026-08-01', 'quarterly')).toEqual({
      start: '2026-07-01',
      end: '2026-09-01',
    })
    expect(calendarRange('2026-08-01', 'half-yearly').end).toBe('2026-12-01')
    expect(calendarRange('2026-08-01', 'yearly').start).toBe('2026-01-01')
  })

  it('adds cents and combines matching tags only inside the selected range', () => {
    function row(month: string): Schemas['MonthlyOverviewRow'] {
      return {
        month,
        first_posted: month,
        last_posted: month,
        income: '500.01',
        spending: '401.02',
        invested: '100.00',
        left_over: '-1.01',
        salary_adjusted: false,
        highlights: { spending: [{ tag: 'Rent', amount: '401.02' }] },
        excluded_highlights: { spending: [{ tag: 'Car', amount: '9.00' }] },
      }
    }
    const months = ['2026-12-01', '2026-11-01', '2026-10-01'].map(row)
    const range = {
      start: '2026-10-01',
      end: '2026-11-01',
    }
    const result = aggregateCashFlow(months, range, 800)
    expect(result).toMatchObject({
      income: 1000.02,
      spending: 802.04,
      left_over: -2.02,
      first_posted: '2026-10-01',
      last_posted: '2026-11-01',
      highlights: { spending: [{ tag: 'Rent', amount: 802.04 }] },
      excluded_highlights: { spending: [{ tag: 'Car', amount: 18 }] },
    })
    expect(aggregateCashFlow(months, range, 803)?.highlights.spending).toEqual([])
    expect(
      aggregateCashFlow(months, { ...range, end: range.start }, 800)?.highlights.spending,
    ).toEqual([])
  })
})
