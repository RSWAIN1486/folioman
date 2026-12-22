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
import { formatDate, formatInrPaise, formatMonthYear } from '@/utils/format'

const route = useRoute()
const ui = useUiStore()
const { readOnly } = useWriteLock()
const accounts = ref<Schemas['BankAccountOut'][]>([])
const accountId = ref<number | null>(null)
const months = ref<Schemas['MonthlyOverviewRow'][]>([])
const month = ref<string | null>(null)
const loading = ref(true)
const error = ref('')
const clearOpen = ref(false)
const clearMonths = ref<string[]>([])
const clearing = ref(false)
const clearError = ref('')
type Bar = 'income' | 'spending' | 'invested' | 'left' | 'excluded'
const drilldown = ref<{ accountId: number; month: string; bar: Bar }>()
function openTransactions(bar: Bar) {
  if (accountId.value !== null && month.value)
    drilldown.value = { accountId: accountId.value, month: month.value, bar }
}
function refreshTotals() {
  if (drilldown.value) void loadOverview(drilldown.value.accountId, drilldown.value.month)
}
let request = 0

const accountOptions = computed(() =>
  accounts.value.map((account) => ({
    label: `${account.investor_name} · ICICI •••• ${account.last_four}`,
    value: account.id,
  })),
)
const monthOptions = computed(() =>
  months.value.map(({ month }) => ({ label: formatMonthYear(month), value: month })),
)
const postedMonthOptions = computed(() =>
  months.value
    .filter(({ first_posted }) => first_posted !== null)
    .map(({ month }) => ({ label: formatMonthYear(month), value: month })),
)
const selectedAccount = computed(() =>
  accountOptions.value.find(({ value }) => value === accountId.value),
)
const current = computed(() => months.value.find((row) => row.month === month.value))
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
  const percent = new Intl.NumberFormat('en-IN', { style: 'percent', maximumFractionDigits: 1 })
  return items.map((item) => ({
    ...item,
    highlights: item.key === 'left' ? [] : (row.highlights?.[item.key] ?? []),
    exclusions: item.key === 'left' ? [] : (row.excluded_highlights?.[item.key] ?? []),
    valueText: formatInrPaise(item.value),
    percent: Number(row.income) > 0 ? percent.format(item.value / Number(row.income)) : '—',
    zero: (-min / span) * 100,
    start: ((Math.min(0, item.value) - min) / span) * 100,
    width: (Math.abs(item.value) / span) * 100,
  }))
})

async function loadOverview(id: number, preferredMonth: string | null = null) {
  const version = ++request
  months.value = []
  month.value = null
  loading.value = true
  error.value = ''
  try {
    const rows = unwrap(
      await api.GET('/api/cash-flow/accounts/{account_id}/overview', {
        params: { path: { account_id: id } },
      }),
      'Could not load cash flow',
    )
    if (version !== request) return
    months.value = rows
    month.value = rows.find((row) => row.month === preferredMonth)?.month ?? rows[0]?.month ?? null
  } catch (err) {
    if (version === request)
      error.value = err instanceof Error ? err.message : 'Could not load cash flow.'
  } finally {
    if (version === request) loading.value = false
  }
}

function openClearMonths() {
  clearError.value = ''
  clearMonths.value = current.value?.first_posted ? [current.value.month] : []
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
  if (id !== null) void loadOverview(id)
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
        v-if="monthOptions.length"
        v-model="month"
        :options="monthOptions"
        option-label="label"
        option-value="value"
        aria-label="Statement month"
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
    <p v-else-if="loading" class="muted" role="status">Loading cash flow...</p>
    <figure v-else-if="current" class="chart">
      <figcaption>
        <h2>{{ formatMonthYear(current.month) }}</h2>
        <p v-if="current.first_posted" class="muted">
          Transactions on file: {{ formatDate(current.first_posted) }} to
          {{ formatDate(current.last_posted) }}
        </p>
      </figcaption>
      <button
        v-for="bar in bars"
        :key="bar.key"
        type="button"
        class="bar-row"
        :class="bar.key"
        :aria-label="`View ${bar.label} transactions: ${bar.valueText}`"
        @click="openTransactions(bar.key)"
      >
        <span class="bar-caption">
          <span>{{ bar.label }}</span>
          <span class="bar-number"
            ><strong>{{ bar.valueText }}</strong
            ><span class="muted">{{ bar.percent }}</span></span
          >
        </span>
        <span class="track" aria-hidden="true">
          <span class="zero" :style="{ left: bar.zero + '%' }" />
          <span
            class="fill"
            :class="{ negative: bar.value < 0 }"
            :style="{ left: bar.start + '%', width: bar.width + '%' }"
          />
        </span>
        <span v-if="bar.highlights.length || bar.exclusions.length" class="highlights">
          <span v-for="item in bar.highlights" :key="item.tag" class="highlight">
            {{ item.tag }} · {{ formatInrPaise(item.amount) }}
          </span>
          <span
            v-for="item in bar.exclusions"
            :key="`excluded:${item.tag}`"
            class="highlight excluded"
          >
            {{
              item.tag === 'Excluded payment' || item.tag === 'Excluded credit'
                ? item.tag
                : `Excluded: ${item.tag}`
            }}
            · {{ formatInrPaise(item.amount) }}
          </span>
        </span>
      </button>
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
    <p v-else class="muted">Import an ICICI statement to see your monthly cash flow.</p>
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
.filters,
.bar-caption,
.bar-number {
  display: flex;
  align-items: baseline;
  gap: var(--fm-space-3);
}
.bar-row {
  width: 100%;
  border: 0;
  border-radius: var(--fm-radius-sm);
  padding: 0.25rem 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.bar-row:hover .bar-caption > span:first-child {
  text-decoration: underline;
}
.highlights {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-top: 0.55rem;
}
.highlight {
  background: var(--fm-surface-raised);
  border: 1px solid var(--fm-border-subtle);
  padding: 0.2rem 0.55rem;
  border-radius: 1rem;
  font-size: 0.8rem;
  text-align: left;
  overflow-wrap: anywhere;
}
.excluded-button {
  justify-self: start;
}
.highlight.excluded {
  border-style: dashed;
  color: var(--fm-text-muted);
}
header,
.bar-caption {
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
  flex-wrap: wrap;
  justify-content: flex-end;
  text-align: right;
}
.track {
  display: block;
  margin-top: var(--fm-space-2);
  height: 1.1rem;
  position: relative;
  border-radius: var(--fm-radius-sm);
  background: var(--fm-surface-raised);
}
.zero {
  position: absolute;
  inset-block: 0;
  width: 1px;
  background: var(--fm-text-muted);
}
.fill {
  position: absolute;
  inset-block: 0;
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
}
</style>
