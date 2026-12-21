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

  it('rejects broken running balances and invalid transaction rows', () => {
    expect(() => parseIciciRows([...headers, salary, [...debit.slice(0, -1), '29875.00']])).toThrow(
      'Running balances do not reconcile',
    )
    expect(() =>
      parseIciciRows([...headers, salary, ['', '', '02/11/2026', '', 'bad row']]),
    ).toThrow('Unexpected transaction row')
  })
})
