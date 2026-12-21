<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import Button from 'primevue/button'
import Message from 'primevue/message'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'
import { useWriteLock } from '@/composables/useWriteLock'
import { useUiStore } from '@/stores/ui'
import { formatDate, formatInrPaise, formatMonthYear } from '@/utils/format'

type Entry = Schemas['BankEntryOut']
type Category = Entry['category']

const labels: Record<Category, string> = {
  uncategorized: 'Uncategorized',
  salary: 'Salary',
  other_income: 'Other income',
  investment: 'Investment',
  investment_proceeds: 'Investment proceeds',
  transfer: 'Transfer between own accounts',
  card_payment: 'Credit-card payment',
  cash_withdrawal: 'Cash withdrawal',
  refund: 'Refund / reversal',
  groceries: 'Groceries',
  dining: 'Dining',
  housing: 'Housing',
  utilities: 'Utilities',
  transport: 'Transport',
  shopping: 'Shopping',
  health: 'Health',
  entertainment: 'Entertainment',
  bank_fees: 'Bank fees',
  other_expense: 'Other expense',
}
const creditOnly: Category[] = ['salary', 'other_income', 'refund', 'investment_proceeds']
const both: Category[] = ['uncategorized', 'transfer']
const options = Object.entries(labels).map(([value, label]) => ({
  value: value as Category,
  label,
}))
const creditOptions = options.filter(
  ({ value }) => both.includes(value) || creditOnly.includes(value),
)
const debitOptions = options.filter(({ value }) => !creditOnly.includes(value))

const route = useRoute()
const ui = useUiStore()
const { readOnly } = useWriteLock()
const accounts = ref<Schemas['BankAccountOut'][]>([])
const accountId = ref<number | null>(null)
const month = ref<string | null>(null)
const data = ref<Schemas['MonthlyCashFlow'] | null>(null)
const accountLoading = ref(true)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const onlyUncategorized = ref(false)
let requestVersion = 0

const accountOptions = computed(() =>
  accounts.value.map((account) => ({
    label: `${account.investor_name} · ICICI •••• ${account.last_four}`,
    value: account.id,
  })),
)
const monthOptions = computed(
  () =>
    data.value?.months.map((value) => ({
      label: formatMonthYear(value),
      value,
    })) ?? [],
)
const entries = computed(() =>
  (data.value?.entries ?? []).filter(
    (entry) => !onlyUncategorized.value || entry.category === 'uncategorized',
  ),
)
const breakdown = computed(() =>
  Object.entries(data.value?.spending_by_category ?? {}).sort(
    ([, a], [, b]) => Number(b) - Number(a),
  ),
)

async function fetchMonth(reset = false) {
  const id = accountId.value
  if (id === null) return
  const version = ++requestVersion
  if (reset) {
    month.value = null
    data.value = null
  }
  loading.value = true
  error.value = ''
  try {
    const result = unwrap(
      await api.GET('/api/cash-flow/accounts/{account_id}/monthly', {
        params: { path: { account_id: id }, query: { month: month.value ?? undefined } },
      }),
      'Could not load cash flow',
    )
    if (version !== requestVersion) return
    data.value = result
    month.value = result.month
  } catch (err) {
    if (version !== requestVersion) return
    error.value = err instanceof Error ? err.message : 'Could not load cash flow.'
  } finally {
    if (version === requestVersion) loading.value = false
  }
}

onMounted(async () => {
  try {
    accounts.value = unwrap(
      await api.GET('/api/cash-flow/accounts'),
      'Could not load bank accounts',
    )
    const requested = Number(route.query.account)
    accountId.value =
      (
        accounts.value.find(({ id }) => id === requested) ??
        accounts.value.find(({ investor_id }) => investor_id === ui.selectedInvestorId) ??
        accounts.value[0]
      )?.id ?? null
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not load bank accounts.'
  } finally {
    accountLoading.value = false
  }
})
watch(accountId, () => void fetchMonth(true))

async function categorize(entry: Entry, category: Category) {
  if (saving.value || readOnly.value || !category || entry.category === category) return
  saving.value = true
  error.value = ''
  try {
    const result = await api.PATCH('/api/cash-flow/entries/{entry_id}', {
      params: { path: { entry_id: entry.id } },
      body: { category },
    })
    if (!result.response.ok) throw new Error('Could not save that category.')
    await fetchMonth()
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not save that category.'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="cash-flow">
    <header>
      <div>
        <h1>Cash Flow</h1>
        <p class="muted">Monthly income and spending from imported bank statements.</p>
      </div>
      <Button
        v-if="!readOnly"
        as="router-link"
        :to="{ name: 'import-bank' }"
        label="Import statement"
        icon="pi pi-upload"
      />
    </header>
    <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
    <p v-if="accountLoading" role="status">Loading bank accounts...</p>
    <p v-else-if="!accounts.length && !error" class="panel muted">
      Import an ICICI statement to get started.
    </p>
    <template v-if="accounts.length">
      <div class="filters">
        <Select
          v-model="accountId"
          :options="accountOptions"
          option-label="label"
          option-value="value"
          aria-label="Bank account"
          :disabled="saving"
        />
        <Select
          v-model="month"
          :options="monthOptions"
          option-label="label"
          option-value="value"
          aria-label="Statement month"
          :disabled="loading || saving"
          @update:model-value="fetchMonth()"
        />
      </div>
      <p v-if="loading" class="muted" role="status">Loading transactions...</p>
      <template v-else-if="data && !error">
        <p v-if="data.entries.length" class="muted">
          Transaction dates on file: {{ formatDate(data.entries.at(-1)?.date) }} to
          {{ formatDate(data.entries[0]?.date) }}. An import may not cover a full month.
        </p>
        <dl class="metrics">
          <div>
            <dt>Income</dt>
            <dd>{{ formatInrPaise(data.income) }}</dd>
          </div>
          <div>
            <dt>Categorized spending</dt>
            <dd>{{ formatInrPaise(data.spending) }}</dd>
          </div>
          <div>
            <dt>Invested</dt>
            <dd>{{ formatInrPaise(data.invested) }}</dd>
          </div>
          <div>
            <dt>Net bank movement</dt>
            <dd>{{ formatInrPaise(data.cash_change) }}</dd>
          </div>
        </dl>
        <p class="muted">
          Spending excludes transfers, card bill payments, cash withdrawals and investments. Refunds
          appear separately in transactions. What you spent on a card or in cash is not visible
          here.
        </p>
        <div v-if="breakdown.length" class="panel">
          <h2>Spending by category</h2>
          <dl class="breakdown">
            <div v-for="[category, amount] in breakdown" :key="category">
              <dt>{{ labels[category as Category] }}</dt>
              <dd>{{ formatInrPaise(amount) }}</dd>
            </div>
          </dl>
        </div>
        <div class="panel">
          <h2>Transactions</h2>
          <p class="muted">
            {{ data.uncategorized_count }} uncategorized:
            {{ formatInrPaise(data.uncategorized_in) }} in,
            {{ formatInrPaise(data.uncategorized_out) }} out.
          </p>
          <label class="review-filter"
            ><input v-model="onlyUncategorized" type="checkbox" /> Show uncategorized only</label
          >
          <p v-if="!entries.length" class="muted">No matching transactions this month.</p>
          <ul v-else class="entries">
            <li v-for="entry in entries" :key="entry.id">
              <div class="entry-details">
                <time :datetime="entry.date">{{ formatDate(entry.date) }}</time
                ><span>{{ entry.description || 'No bank description' }}</span>
              </div>
              <strong :class="{ credit: Number(entry.amount) > 0 }">{{
                formatInrPaise(entry.amount)
              }}</strong>
              <Select
                v-if="!readOnly"
                :model-value="entry.category"
                :options="Number(entry.amount) > 0 ? creditOptions : debitOptions"
                option-label="label"
                option-value="value"
                :aria-label="`Category for transaction on ${formatDate(entry.date)}`"
                :disabled="saving"
                @update:model-value="categorize(entry, $event)"
              />
              <span v-else>{{ labels[entry.category] }}</span>
            </li>
          </ul>
        </div>
      </template>
    </template>
  </section>
</template>

<style scoped>
.cash-flow {
  max-width: 72rem;
  margin: auto;
  padding: var(--fm-space-4);
  display: grid;
  gap: var(--fm-space-4);
}
header,
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--fm-space-3);
}
.filters {
  justify-content: flex-start;
}
.filters > * {
  max-width: 100%;
}
h1,
h2,
p,
dl {
  margin: 0;
}
h1 {
  font-size: 1.5rem;
  margin-bottom: var(--fm-space-1);
}
h2 {
  font-size: 1rem;
  margin-bottom: var(--fm-space-2);
}
.muted,
dt,
time {
  color: var(--fm-text-muted);
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--fm-space-3);
}
.metrics div,
.panel {
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-lg);
  padding: var(--fm-space-4);
  min-width: 0;
}
.metrics dt {
  font-size: 0.85rem;
}
dd {
  margin: 0;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.metrics dd {
  margin-top: var(--fm-space-1);
  font-size: 1.15rem;
}
.breakdown div {
  display: flex;
  justify-content: space-between;
  gap: var(--fm-space-3);
  padding-block: var(--fm-space-2);
  border-bottom: 1px solid var(--fm-border-subtle);
}
.review-filter {
  display: flex;
  align-items: center;
  gap: var(--fm-space-2);
  min-height: 44px;
}
.entries {
  padding: 0;
  margin: 0;
  list-style: none;
}
.entries li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(9rem, 13rem);
  align-items: center;
  gap: var(--fm-space-3);
  padding: var(--fm-space-3) 0;
  border-top: 1px solid var(--fm-border-subtle);
}
.entry-details {
  display: grid;
  gap: var(--fm-space-1);
  overflow-wrap: anywhere;
}
time {
  font-size: 0.8rem;
}
.credit {
  color: var(--fm-gain);
}
.p-select {
  min-height: 44px;
}
@media (max-width: 640px) {
  .metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .entries li {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .entries li > :last-child {
    grid-column: 1 / -1;
    justify-self: start;
    max-width: 100%;
  }
  .filters > * {
    width: 100%;
  }
}
</style>
