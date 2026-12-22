import { describe, expect, it } from 'vitest'
import { parseIciciRows } from './iciciStatement'

const headers = [
  ['Transaction history'],
  ['Account Number', '', '000000001234 (INR) - Synthetic account'],
  [
    'S No.',
    'Value Date',
    'Transaction Date',
    'Cheque Number',
    'Transaction Remarks',
    'Withdrawal Amount(INR)',
    'Deposit Amount(INR)',
    'Balance(INR)',
  ],
]
const salary = ['1', '01/11/2026', '01/11/2026', '', 'SALARY', '0.00', '25,000.00', '30,000.00']
const debit = ['2', '02/11/2026', '02/11/2026', '', 'UPI', '125.01', '', '29,874.99']

describe('ICICI transaction history', () => {
  it('reads the header and signed values, joining wrapped remarks and ignoring the legend', () => {
    expect(
      parseIciciRows([...headers, salary, debit, ['', '', '', '', 'MERCHANT'], ['Legends']]),
    ).toEqual({
      accountNumber: '000000001234',
      opening: '5000.00',
      closing: '29874.99',
      entries: [
        { date: '2026-11-01', amount: '25000.00', balance: '30000.00', description: 'SALARY' },
        { date: '2026-11-02', amount: '-125.01', balance: '29874.99', description: 'UPI MERCHANT' },
      ],
    })
  })

  it('normalizes a newest-first statement to chronological order', () => {
    expect(parseIciciRows([...headers, debit, salary]).entries[0].description).toBe('SALARY')
  })

  it('repairs a swapped same-day debit and credit without changing dates or amounts', () => {
    const credit = ['2', '02/11/2026', '02/11/2026', '', 'CREDIT', '0', '125.01', '30000.00']
    const last = ['4', '02/11/2026', '02/11/2026', '', 'FINAL', '20', '0', '29980.00']
    const rows = [salary, credit, debit, last]
    for (const order of [rows, [...rows].reverse()]) {
      const result = parseIciciRows([...headers, ...order])
      expect(result.entries.map((entry) => [entry.description, entry.amount])).toEqual([
        ['SALARY', '25000.00'],
        ['UPI', '-125.01'],
        ['CREDIT', '125.01'],
        ['FINAL', '-20.00'],
      ])
      expect(result.opening).toBe('5000.00')
      expect(result.closing).toBe('29980.00')
    }
  })

  it('rejects a same-day repair when two complete balance sequences are possible', () => {
    const credit = ['3', '02/11/2026', '02/11/2026', '', 'CREDIT', '0', '20', '30020.00']
    const offset = ['4', '02/11/2026', '02/11/2026', '', 'OFFSET', '20', '0', '30000.00']
    const refund = ['5', '02/11/2026', '02/11/2026', '', 'REFUND', '0', '125.01', '30000.00']
    expect(() => parseIciciRows([...headers, salary, offset, debit, credit, refund])).toThrow(
      'Running balances do not reconcile',
    )
  })

  it('rejects broken running balances and invalid transaction rows', () => {
    expect(() => parseIciciRows([...headers, salary, [...debit.slice(0, -1), '29875.00']])).toThrow(
      'Running balances do not reconcile',
    )
    expect(() =>
      parseIciciRows([...headers, salary, ['', '', '02/11/2026', '', 'bad row']]),
    ).toThrow('Unexpected transaction row')
  })
})
