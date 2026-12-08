import { describe, expect, it } from 'vitest'
import { formatInr, formatInrCompact, formatInvestmentDuration, formatMonthYear } from './format'

describe('formatInrCompact', () => {
  it('rounds crores and lakhs to L/Cr', () => {
    expect(formatInrCompact(5_000_000)).toBe('₹50L')
    expect(formatInrCompact(31_300_000)).toBe('₹3.13Cr')
    expect(formatInrCompact(1_250_000)).toBe('₹12.5L')
    expect(formatInrCompact(100_000)).toBe('₹1L')
    expect(formatInrCompact(10_000_000)).toBe('₹1Cr')
  })

  it('falls back to the exact figure below ₹1 lakh', () => {
    expect(formatInrCompact(99_999)).toBe(formatInr(99_999))
    expect(formatInrCompact(0)).toBe(formatInr(0))
  })

  it('keeps the sign for negatives', () => {
    expect(formatInrCompact(-5_000_000)).toBe('−₹50L')
  })

  it('accepts Decimal-as-string input', () => {
    expect(formatInrCompact('31300000')).toBe('₹3.13Cr')
  })
})

describe('formatMonthYear', () => {
  it('renders month + year, no day', () => {
    expect(formatMonthYear('2025-06-15')).toBe('Jun 2025')
  })
  it('is empty for null/invalid', () => {
    expect(formatMonthYear(null)).toBe('')
    expect(formatMonthYear('not-a-date')).toBe('')
  })
})

describe('formatInvestmentDuration', () => {
  it.each([
    ['2015-09-03', '2026-12-08', '11y 3m 5d'],
    ['2024-02-29', '2025-02-28', '1y 0m 0d'],
    ['2025-01-31', '2025-03-01', '0y 1m 1d'],
    ['2025-12-28', '2026-01-02', '0y 0m 5d'],
    ['2026-12-08', '2026-12-08', '0y 0m 0d'],
    ['2026-12-09', '2026-12-08', null],
    [null, '2026-12-08', null],
  ])('formats the elapsed calendar time from %s to %s', (start, end, expected) => {
    expect(formatInvestmentDuration(start, end)).toBe(expected)
  })
})
