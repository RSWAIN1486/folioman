<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import MultiSelect from 'primevue/multiselect'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'
import CashFlowTransactions from '@/components/CashFlowTransactions.vue'
import { useWriteLock } from '@/composables/useWriteLock'
import { useUiStore } from '@/stores/ui'
import { formatDate, formatInr, formatMonthYear } from '@/utils/format'
import {
  aggregateCashFlow,
  calendarRange,
  shiftMonth,
  type PeriodMode,
} from '@/utils/cashFlowPeriod'

const route = useRoute()
const ui = useUiStore()
const { readOnly } = useWriteLock()
const accounts = ref<Schemas['BankAccountOut'][]>([])
const accountId = ref<number | null>(null)
const months = ref<Schemas['MonthlyOverviewRow'][]>([])
const highlightThreshold = ref(10_000)
const month = ref<string | null>(null)
const mode = ref<PeriodMode>('monthly')
const customStart = ref('')
const customEnd = ref('')
const periodOptions = [
  { label: 'Monthly', value: 'monthly' },
  { label: 'Quarterly', value: 'quarterly' },
  { label: 'Half-yearly', value: 'half-yearly' },
  { label: 'Yearly', value: 'yearly' },
  { label: 'Custom range', value: 'custom' },
]
const loading = ref(true)
const error = ref('')
const clearOpen = ref(false)
const clearMonths = ref<string[]>([])
const clearing = ref(false)
const clearError = ref('')
type Bar = 'income' | 'spending' | 'invested' | 'left' | 'excluded'
const drilldown = ref<{ accountId: number; month: string; endMonth: string; bar: Bar }>()
function openTransactions(bar: Bar) {
  if (accountId.value !== null && range.value)
    drilldown.value = {
      accountId: accountId.value,
      month: range.value.start,
      endMonth: range.value.end,
      bar,
    }
}
function refreshTotals() {
  if (drilldown.value) void loadOverview(drilldown.value.accountId, month.value)
}
let request = 0

const accountOptions = computed(() =>
  accounts.value.map((account) => ({
    label: `${account.investor_name} · ICICI •••• ${account.last_four}`,
    value: account.id,
  })),
)
const newest = computed(() => months.value[0]?.month)
const oldest = computed(() => months.value.at(-1)?.month)
const range = computed(() => {
  if (mode.value !== 'custom') return month.value ? calendarRange(month.value, mode.value) : null
  const valid = /^\d{4}-(0[1-9]|1[0-2])$/
  if (
    !valid.test(customStart.value) ||
    !valid.test(customEnd.value) ||
    customStart.value > customEnd.value
  )
    return null
  return { start: customStart.value + '-01', end: customEnd.value + '-01' }
})
const periodLabel = computed(() => {
  const value = range.value
  if (!value) return ''
  if (mode.value === 'yearly') return value.start.slice(0, 4)
  return value.start === value.end
    ? formatMonthYear(value.start)
    : `${formatMonthYear(value.start)} to ${formatMonthYear(value.end)}`
})
function stepPeriod(direction: -1 | 1) {
  if (!range.value || mode.value === 'custom' || !oldest.value || !newest.value) return
  const next = shiftMonth(direction < 0 ? range.value.start : range.value.end, direction)
  month.value = next < oldest.value ? oldest.value : next > newest.value ? newest.value : next
}
function chooseMode(value: PeriodMode) {
  if (value === 'custom' && range.value) {
    customStart.value = range.value.start.slice(0, 7)
    customEnd.value = range.value.end.slice(0, 7)
  }
  mode.value = value
}
const postedMonthOptions = computed(() =>
  months.value
    .filter(({ first_posted }) => first_posted !== null)
    .map(({ month }) => ({ label: formatMonthYear(month), value: month })),
)
const selectedAccount = computed(() =>
  accountOptions.value.find(({ value }) => value === accountId.value),
)
const current = computed(
  () => range.value && aggregateCashFlow(months.value, range.value, highlightThreshold.value),
)
const bars = computed(() => {
  const row = current.value
  if (!row) return []
  const items: { key: Exclude<Bar, 'excluded'>; label: string; value: number }[] = [
    { key: 'income', label: 'Income', value: Number(row.income) },
    { key: 'spending', label: 'Spending', value: Number(row.spending) },
    { key: 'invested', label: 'Invested', value: Number(row.invested) },
    { key: 'left', label: 'Left over', value: Number(row.left_over) },
  ]
  const min = Math.min(0, ...items.map(({ value }) => value))
  const max = Math.max(0, ...items.map(({ value }) => value))
  const span = max - min || 1
  const percent = new Intl.NumberFormat('en-IN', { style: 'percent', maximumFractionDigits: 0 })
  return items.map((item) => ({
    ...item,
    highlights: item.key === 'left' ? [] : (row.highlights?.[item.key] ?? []),
    exclusions: item.key === 'left' ? [] : (row.excluded_highlights?.[item.key] ?? []),
    valueText: formatInr(item.value),
    percent: Number(row.income) > 0 ? percent.format(item.value / Number(row.income)) : '—',
    zero: span === 1 && max === min ? 0 : (-min / span) * 100,
    start: ((Math.min(0, item.value) - min) / span) * 100,
    height: (Math.abs(item.value) / span) * 100,
  }))
})
const taggedBars = computed(() =>
  bars.value.filter((bar) => bar.highlights.length || bar.exclusions.length),
)

async function loadOverview(id: number, preferredMonth: string | null = null) {
  const version = ++request
  months.value = []
  month.value = null
  loading.value = true
  error.value = ''
  try {
    const [overview, settings] = await Promise.all([
      api.GET('/api/cash-flow/accounts/{account_id}/overview', {
        params: { path: { account_id: id } },
      }),
      api.GET('/api/cash-flow/highlight-settings'),
    ])
    const rows = unwrap(overview, 'Could not load cash flow')
    const { threshold } = unwrap(settings, 'Could not load the highlight threshold')
    if (version !== request) return
    highlightThreshold.value = threshold
    months.value = rows
    month.value =
      preferredMonth &&
      rows.length &&
      rows[rows.length - 1].month <= preferredMonth &&
      preferredMonth <= rows[0].month
        ? preferredMonth
        : (rows[0]?.month ?? null)
  } catch (err) {
    if (version === request)
      error.value = err instanceof Error ? err.message : 'Could not load cash flow.'
  } finally {
    if (version === request) loading.value = false
  }
}

function openClearMonths() {
  clearError.value = ''
  const period = range.value
  clearMonths.value =
    period && mode.value === 'monthly'
      ? postedMonthOptions.value
          .filter(({ value }) => period.start <= value && value <= period.end)
          .map(({ value }) => value)
      : []
  clearOpen.value = true
}

async function removeMonths() {
  const id = accountId.value
  if (id === null || !clearMonths.value.length || clearing.value || readOnly.value) return
  clearing.value = true
  clearError.value = ''
  try {
    const result = unwrap(
      await api.POST('/api/cash-flow/accounts/{account_id}/clear-months', {
        params: { path: { account_id: id } },
        body: { months: clearMonths.value },
      }),
      'Could not remove selected months',
    )
    clearOpen.value = false
    ui.notify({
      severity: 'success',
      summary: 'Cash Flow months removed',
      detail: `${result.removed} bank transactions removed. Import notes were kept.`,
    })
    if (accountId.value === id) await loadOverview(id, month.value)
  } catch (err) {
    clearError.value = err instanceof Error ? err.message : 'Could not remove selected months.'
  } finally {
    clearing.value = false
  }
}

watch(accountId, (id) => {
  if (id !== null) {
    mode.value = 'monthly'
    void loadOverview(id)
  }
})

onMounted(async () => {
  try {
    accounts.value = unwrap(
      await api.GET('/api/cash-flow/accounts'),
      'Could not load bank accounts',
    )
    accountId.value =
      (
        accounts.value.find(({ id }) => id === Number(route.query.account)) ??
        accounts.value.find(({ investor_id }) => investor_id === ui.selectedInvestorId) ??
        accounts.value[0]
      )?.id ?? null
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not load bank accounts.'
  } finally {
    if (accountId.value === null) loading.value = false
  }
})
</script>

<template>
  <section class="cash-flow">
    <header>
      <h1>Cash Flow</h1>
      <Button
        v-if="!readOnly"
        as="router-link"
        :to="{ name: 'import-bank' }"
        label="Import statement"
        icon="pi pi-upload"
      />
    </header>
    <div v-if="accounts.length" class="filters">
      <Select
        v-model="accountId"
        :options="accountOptions"
        option-label="label"
        option-value="value"
        aria-label="Bank account"
      />
      <Select
        v-if="newest"
        :model-value="mode"
        :options="periodOptions"
        option-label="label"
        option-value="value"
        aria-label="Period type"
        @update:model-value="chooseMode"
      />
      <Button
        v-if="!readOnly && postedMonthOptions.length"
        label="Remove months"
        icon="pi pi-trash"
        severity="secondary"
        text
        @click="openClearMonths"
      />
    </div>
    <div v-if="newest && mode === 'custom'" class="filters range-fields">
      <label>From <input v-model="customStart" type="month" /></label>
      <label>Through <input v-model="customEnd" type="month" /></label>
    </div>
    <nav v-else-if="range" class="period-nav" aria-label="Cash Flow period">
      <Button
        icon="pi pi-chevron-left"
        text
        severity="secondary"
        aria-label="Previous period"
        :disabled="!oldest || range.start <= oldest"
        @click="stepPeriod(-1)"
      />
      <strong aria-live="polite">{{ periodLabel }}</strong>
      <Button
        icon="pi pi-chevron-right"
        text
        severity="secondary"
        aria-label="Next period"
        :disabled="!newest || range.end >= newest"
        @click="stepPeriod(1)"
      />
    </nav>
    <Dialog
      v-model:visible="clearOpen"
      modal
      header="Remove Cash Flow months"
      :closable="!clearing"
      :close-on-escape="!clearing"
      :style="{ width: 'min(30rem, 92vw)' }"
    >
      <div class="clear-dialog">
        <p>{{ selectedAccount?.label }}</p>
        <MultiSelect
          v-model="clearMonths"
          :options="postedMonthOptions"
          option-label="label"
          option-value="value"
          placeholder="Select months"
          aria-label="Months to remove"
          :disabled="clearing"
          :max-selected-labels="3"
          fluid
        />
        <p class="muted">
          This permanently deletes bank transactions posted in those months, even if a salary counts
          toward a different month. Your import notes are kept. You can restore the transactions by
          re-importing a statement.
        </p>
        <Message v-if="clearError" severity="error" :closable="false">{{ clearError }}</Message>
      </div>
      <template #footer>
        <Button
          label="Cancel"
          severity="secondary"
          :disabled="clearing"
          @click="clearOpen = false"
        />
        <Button
          label="Delete selected months"
          severity="danger"
          :disabled="!clearMonths.length || readOnly"
          :loading="clearing"
          @click="removeMonths"
        />
      </template>
    </Dialog>
    <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
    <CashFlowTransactions
      v-if="drilldown"
      v-bind="drilldown"
      :read-only="readOnly"
      @close="drilldown = undefined"
      @changed="refreshTotals"
    />
    <p v-if="loading" class="muted" role="status">Loading cash flow...</p>
    <figure v-else-if="current" class="chart">
      <figcaption>
        <h2>{{ periodLabel }}</h2>
        <p v-if="current.first_posted" class="muted">
          Transactions on file: {{ formatDate(current.first_posted) }} to
          {{ formatDate(current.last_posted) }}
        </p>
      </figcaption>
      <div class="columns">
        <button
          v-for="bar in bars"
          :key="bar.key"
          type="button"
          class="bar-row"
          :class="bar.key"
          :aria-label="`View ${bar.label} transactions: ${bar.valueText}`"
          @click="openTransactions(bar.key)"
        >
          <span class="track" aria-hidden="true">
            <span
              class="fill"
              :class="{ negative: bar.value < 0 }"
              :style="{ bottom: bar.start + '%', height: bar.height + '%' }"
            />
            <span class="zero" :style="{ bottom: bar.zero + '%' }" />
          </span>
          <span class="bar-caption">
            <span>{{ bar.label }}</span>
            <span class="bar-number">
              <strong>{{ bar.valueText }}</strong>
              <span class="muted">{{ bar.percent }}</span>
            </span>
          </span>
        </button>
      </div>
      <section v-if="taggedBars.length" class="tag-breakdown" aria-label="Transaction highlights">
        <h3>Transaction highlights</h3>
        <div class="tag-groups">
          <div v-for="bar in taggedBars" :key="bar.key" class="tag-group" :class="bar.key">
            <h4><span aria-hidden="true" />{{ bar.label }}</h4>
            <ul>
              <li v-for="item in bar.highlights" :key="item.tag">
                <span>{{ item.tag }}</span>
                <strong>{{ formatInr(item.amount) }}</strong>
              </li>
              <li v-for="item in bar.exclusions" :key="`excluded:${item.tag}`" class="excluded">
                <span>{{
                  item.tag === 'Excluded payment' || item.tag === 'Excluded credit'
                    ? item.tag
                    : `Excluded: ${item.tag}`
                }}</span>
                <strong>{{ formatInr(item.amount) }}</strong>
              </li>
            </ul>
          </div>
        </div>
      </section>
      <p class="muted">
        Percentages are shares of income, when there is income. Left over = income − spending −
        invested.
      </p>
      <p v-if="current.salary_adjusted" class="muted">
        Includes salary assigned to its earned month. Left over is not the bank balance.
      </p>
      <Button
        v-if="current.first_posted"
        text
        severity="secondary"
        class="excluded-button"
        label="Excluded transactions"
        @click="openTransactions('excluded')"
      />
    </figure>
    <p v-else-if="!error" class="muted">
      {{
        !newest
          ? 'Import an ICICI statement to see your cash flow.'
          : !range
            ? 'Choose a start and end month in chronological order.'
            : 'No transactions in this period.'
      }}
    </p>
  </section>
</template>

<style scoped>
.cash-flow {
  max-width: 64rem;
  margin: auto;
  padding: var(--fm-space-4);
  display: grid;
  gap: var(--fm-space-4);
}
header,
.filters {
  display: flex;
  align-items: baseline;
  gap: var(--fm-space-3);
}
.period-nav {
  display: flex;
  gap: 0.45rem;
  align-items: center;
  width: fit-content;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-lg);
}
.period-nav button {
  min-width: 44px;
  min-height: 44px;
}
.range-fields label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.range-fields input {
  font: inherit;
  color: inherit;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-sm);
  padding: 0.5rem;
  min-height: 44px;
}
.columns {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: clamp(0.3rem, 2vw, 1.25rem);
}
.bar-row {
  align-self: start;
  width: 100%;
  border: 0;
  border-radius: var(--fm-radius-sm);
  padding: 0.25rem 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.bar-caption,
.bar-number {
  display: grid;
  gap: 0.15rem;
  justify-items: center;
}
.bar-caption {
  margin-top: 0.65rem;
}
.bar-row:hover .bar-caption > span:first-child {
  text-decoration: underline;
}
.tag-breakdown {
  border-top: 1px solid var(--fm-border-subtle);
  padding-top: var(--fm-space-4);
  text-align: left;
}
.tag-breakdown h3 {
  margin: 0 0 0.7rem;
  font-size: 0.85rem;
}
.tag-groups {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
  gap: 0.75rem 1rem;
}
.tag-group {
  min-width: 0;
  padding: 0.65rem 0.8rem;
  background: var(--fm-surface-raised);
  border-radius: var(--fm-radius-sm);
}
.tag-group h4 {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  margin: 0 0 0.35rem;
  font-size: 0.8rem;
}
.tag-group h4 span {
  width: 0.5rem;
  height: 0.5rem;
  border-radius: 50%;
  background: var(--fm-verified);
}
.tag-group.spending h4 span {
  background: var(--fm-asset-gold);
}
.tag-group.invested h4 span {
  background: var(--fm-asset-intl);
}
.tag-group ul {
  list-style: none;
  margin: 0;
  padding: 0;
}
.tag-group li {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 0.5rem;
  padding-block: 0.25rem;
  font-size: 0.8rem;
  overflow-wrap: anywhere;
}
.tag-group li strong {
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.excluded-button {
  justify-self: start;
}
.tag-group li.excluded {
  color: var(--fm-text-muted);
}
header {
  justify-content: space-between;
}
header,
.filters {
  flex-wrap: wrap;
  align-items: center;
}
header :deep(a) {
  text-decoration: none;
}
.filters > * {
  max-width: 100%;
  min-height: 44px;
}
h1,
h2,
p,
figure {
  margin: 0;
}
h1 {
  font-size: 1.5rem;
}
h2 {
  font-size: 1.15rem;
  margin-bottom: var(--fm-space-1);
}
.muted {
  color: var(--fm-text-muted);
  font-size: 0.875rem;
}
.clear-dialog {
  display: grid;
  gap: var(--fm-space-3);
}
.chart {
  display: grid;
  gap: var(--fm-space-5);
  padding: var(--fm-space-5);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-lg);
  background: var(--fm-surface);
  min-width: 0;
}
.bar-number {
  font-variant-numeric: tabular-nums;
  font-size: clamp(0.74rem, 1.8vw, 1rem);
  text-align: center;
  overflow-wrap: anywhere;
}
.track {
  display: block;
  margin-top: var(--fm-space-2);
  height: clamp(8rem, 29vw, 16rem);
  position: relative;
  border-radius: var(--fm-radius-sm);
  background: var(--fm-surface-raised);
}
.zero {
  position: absolute;
  inset-inline: 0;
  height: 1px;
  background: var(--fm-text-muted);
}
.fill {
  position: absolute;
  inset-inline: 16%;
  border-radius: inherit;
  background: var(--fm-verified);
}
.spending .fill {
  background: var(--fm-asset-gold);
}
.invested .fill {
  background: var(--fm-asset-intl);
}
.left .fill {
  background: var(--fm-gain);
}
.left .negative {
  background: var(--fm-loss);
}
@media (max-width: 480px) {
  .chart {
    padding: var(--fm-space-4);
    gap: var(--fm-space-4);
  }
  .bar-caption {
    font-size: 0.8rem;
  }
}
</style>
