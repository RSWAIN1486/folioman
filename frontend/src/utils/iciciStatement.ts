import * as XLSX from 'xlsx'
import { cellToString } from './parseTabular'

const HEADERS = [
  's no',
  'transaction date',
  'transaction remarks',
  'withdrawal amountinr',
  'deposit amountinr',
  'balanceinr',
]
const normalize = (value: unknown) =>
  cellToString(value).toLowerCase().replace(/[.()]/g, '').replace(/\s+/g, ' ')

type Entry = { date: string; amount: string; balance: string; description: string }

function dateOnly(value: unknown): string {
  const str = cellToString(value)
  const parts = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(str)
  const iso = parts ? `${parts[3]}-${parts[2].padStart(2, '0')}-${parts[1].padStart(2, '0')}` : str
  const date = new Date(`${iso}T00:00:00Z`)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso) || isNaN(+date) || date.toISOString().slice(0, 10) !== iso)
    throw new Error('Invalid transaction date')
  return iso
}

function paise(value: unknown, optional = false): number {
  const text = cellToString(value)
  if (!text && optional) return 0
  if (!/^-?(?:\d+|\d{1,3}(?:,\d{2,3})+,\d{3}|\d{1,3},\d{3})(?:\.\d{1,2})?$/.test(text))
    throw new Error('Invalid amount or balance')
  const number = Math.round(Number(text.replace(/,/g, '')) * 100)
  if (!Number.isSafeInteger(number)) throw new Error('Amount or balance is too large')
  return number
}

export function parseIciciRows(rows: unknown[][]) {
  const header = rows.findIndex((row) => HEADERS.every((name) => row.map(normalize).includes(name)))
  if (header < 0)
    throw new Error('Expected an ICICI transaction-history workbook with running balances.')

  const accountRow = rows.slice(0, header).find((row) => normalize(row[0]) === 'account number')
  const accountNumber = accountRow
    ?.slice(1)
    .map(cellToString)
    .find(Boolean)
    ?.match(/^(\d{12})(?!\d)/)?.[1]
  if (!accountNumber)
    throw new Error('Could not identify the ICICI account in the workbook header.')

  const [serial, date, description, debit, credit, balance] = HEADERS.map((name) =>
    rows[header].map(normalize).indexOf(name),
  )
  const ledger: { entry: Entry; delta: number; running: number }[] = []
  for (let i = header + 1; i < rows.length; i++) {
    const row = rows[i]
    if (row.every((cell) => !cellToString(cell))) continue
    if (
      ledger.length &&
      /^\D*legends?\b/i.test(cellToString(row[serial])) &&
      row.slice(1).every((cell) => !cellToString(cell))
    )
      break

    try {
      if (row.every((cell, index) => index === description || !cellToString(cell))) {
        const previous = ledger.at(-1)
        if (!previous) throw new Error('Unexpected remarks row')
        previous.entry.description += ` ${cellToString(row[description])}`
        continue
      }
      if (!/^\d+$/.test(cellToString(row[serial]))) throw new Error('Unexpected transaction row')
      const withdrawal = paise(row[debit], true)
      const deposit = paise(row[credit], true)
      if (withdrawal < 0 || deposit < 0 || Boolean(withdrawal) === Boolean(deposit))
        throw new Error('Expected either a withdrawal or a deposit')
      const delta = deposit - withdrawal
      const running = paise(row[balance])
      ledger.push({
        delta,
        running,
        entry: {
          date: dateOnly(row[date]),
          amount: (delta / 100).toFixed(2),
          balance: (running / 100).toFixed(2),
          description: cellToString(row[description]),
        },
      })
    } catch (err) {
      throw new Error(
        `Row ${i + 1}: ${err instanceof Error ? err.message : 'Cannot read transaction'}.`,
      )
    }
  }
  if (!ledger.length || ledger.length > 3000) throw new Error('Expected 1 to 3,000 transactions.')
  if (ledger.some((row) => row.entry.description.length > 1000))
    throw new Error('A transaction description exceeds 1,000 characters.')
  const reconciles = () =>
    ledger
      .slice(1)
      .every(
        (row, i) =>
          ledger[i].entry.date <= row.entry.date && ledger[i].running + row.delta === row.running,
      )
  if (!reconciles()) {
    ledger.reverse()
    if (!reconciles())
      throw new Error('Running balances do not reconcile. Check for missing rows or filters.')
  }
  const first = ledger[0]
  const last = ledger[ledger.length - 1]
  return {
    accountNumber,
    opening: ((first.running - first.delta) / 100).toFixed(2),
    closing: last.entry.balance,
    entries: ledger.map((row) => row.entry),
  }
}

export async function parseIciciStatement(file: File) {
  if (!/\.xlsx$/i.test(file.name) || file.size > 2 * 1024 * 1024)
    throw new Error('Choose an ICICI .xlsx workbook under 2 MB.')
  const bytes = new Uint8Array(await file.arrayBuffer())
  if (bytes[0] !== 0x50 || bytes[1] !== 0x4b) throw new Error('This file is not an XLSX workbook.')
  const workbook = XLSX.read(bytes, { type: 'array', cellDates: true })
  if (!workbook.SheetNames.length) throw new Error('The workbook is empty.')
  return parseIciciRows(
    XLSX.utils.sheet_to_json<unknown[]>(workbook.Sheets[workbook.SheetNames[0]], {
      header: 1,
      raw: true,
      defval: '',
    }),
  )
}
