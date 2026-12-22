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
type LedgerRow = { entry: Entry; delta: number; running: number }

function repairDay(rows: LedgerRow[], opening: number): LedgerRow[] | null {
  const byOpening = new Map<number, LedgerRow[]>()
  for (const row of rows) {
    const balance = row.running - row.delta
    const choices = byOpening.get(balance) ?? []
    choices.push(row)
    byOpening.set(balance, choices)
  }
  const path: LedgerRow[] = []
  const used = new Set<LedgerRow>()
  const stack = [{ choices: byOpening.get(opening) ?? [], index: 0 }]
  let solution: LedgerRow[] | null = null
  // A balance can repeat after a reversal. Accept only one complete path, with a search limit.
  for (let steps = 0; stack.length && steps < 30_000; steps++) {
    const frame = stack[stack.length - 1]
    if (path.length === rows.length) {
      if (solution) return null
      solution = [...path]
    }
    if (path.length === rows.length || frame.index >= frame.choices.length) {
      stack.pop()
      const last = path.pop()
      if (last) used.delete(last)
      continue
    }
    const row = frame.choices[frame.index++]
    if (used.has(row)) continue
    path.push(row)
    used.add(row)
    stack.push({ choices: byOpening.get(row.running) ?? [], index: 0 })
  }
  return stack.length ? null : solution
}

function reconcileLedger(ledger: LedgerRow[]): LedgerRow[] | null {
  const ordered: LedgerRow[] = []
  let previous: LedgerRow | undefined
  for (let start = 0; start < ledger.length; ) {
    const day = ledger[start].entry.date
    if (previous && previous.entry.date > day) return null
    let end = start + 1
    while (end < ledger.length && ledger[end].entry.date === day) end++
    const rows = ledger.slice(start, end)
    const opening = previous?.running
    const matches = (row: LedgerRow, balance: number) => row.running - row.delta === balance
    const inOrder = rows.every((row, i) => {
      const balance = i ? rows[i - 1].running : opening
      return balance === undefined || matches(row, balance)
    })
    if (inOrder) {
      ordered.push(...rows)
    } else {
      // Only repair a day anchored by the previous day's closing balance.
      if (opening === undefined) return null
      const repaired = repairDay(rows, opening)
      if (!repaired) return null
      ordered.push(...repaired)
    }
    previous = ordered.at(-1)
    start = end
  }
  return ordered
}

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
  const ledger: LedgerRow[] = []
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
  const ordered = reconcileLedger(ledger) ?? reconcileLedger([...ledger].reverse())
  if (!ordered)
    throw new Error('Running balances do not reconcile. Check for missing rows or filters.')
  const first = ordered[0]
  const last = ordered[ordered.length - 1]
  return {
    accountNumber,
    opening: ((first.running - first.delta) / 100).toFixed(2),
    closing: last.entry.balance,
    entries: ordered.map((row) => row.entry),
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
