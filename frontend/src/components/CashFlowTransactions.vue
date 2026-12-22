<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'
import { formatDate, formatInrPaise, formatMonthYear } from '@/utils/format'

type Bar = 'income' | 'spending' | 'invested' | 'left' | 'excluded'
type Action = Schemas['CashFlowEdit']['action']
const props = defineProps<{
  accountId: number
  month: string
  bar: Bar
  readOnly: boolean
}>()
const emit = defineEmits<{ close: []; changed: [] }>()
const rows = ref<Schemas['CashFlowContribution'][]>([])
const selected = ref<number[]>([])
const action = ref<Action>()
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const labels = {
  income: 'Income',
  spending: 'Spending',
  invested: 'Invested',
  left: 'Left over',
  excluded: 'Excluded',
}
const actions = computed<{ value: Action; label: string }[]>(() => [
  { value: 'income', label: 'Move to Income' },
  { value: 'spending', label: 'Move to Spending' },
  { value: 'invested', label: 'Move to Invested' },
  props.bar === 'excluded'
    ? { value: 'include', label: 'Restore to chart' }
    : { value: 'exclude', label: 'Exclude from chart' },
  { value: 'reset', label: 'Reset to imported category' },
])
const total = computed(
  () =>
    rows.value.reduce((sum, row) => {
      const magnitude = Math.round(Math.abs(Number(row.amount)) * 100)
      return sum + (props.bar === 'left' && row.bucket !== 'income' ? -magnitude : magnitude)
    }, 0) / 100,
)
const path = '/api/cash-flow/accounts/{account_id}/transactions' as const
const account = () => ({ account_id: props.accountId })

async function load() {
  loading.value = true
  error.value = ''
  selected.value = []
  action.value = undefined
  try {
    rows.value = unwrap(
      await api.GET(path, {
        params: { path: account(), query: { month: props.month, bar: props.bar } },
      }),
      'Could not load transactions',
    )
  } catch (err) {
    rows.value = []
    error.value = err instanceof Error ? err.message : 'Could not load transactions.'
  } finally {
    loading.value = false
  }
}
watch(
  () => props.bar,
  () => void load(),
  { immediate: true },
)

async function apply() {
  if (!action.value || !selected.value.length || props.readOnly || saving.value || loading.value)
    return
  saving.value = true
  error.value = ''
  try {
    const response = await api.PATCH(path, {
      params: { path: account() },
      body: { ids: selected.value, action: action.value },
    })
    if (!response.response.ok) unwrap(response, 'Could not update transactions')
    emit('changed')
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not update transactions.'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog
    :visible="true"
    modal
    :header="`${labels[bar]} transactions · ${formatMonthYear(month)}`"
    :style="{ width: 'min(43rem, 94vw)' }"
    :closable="!saving"
    :close-on-escape="!saving"
    @update:visible="(visible) => !visible && emit('close')"
  >
    <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
    <p v-if="loading" role="status">Loading transactions...</p>
    <p v-else-if="!rows.length">
      {{
        bar === 'excluded'
          ? 'No excluded transactions posted this month.'
          : 'No transactions in this view.'
      }}
    </p>
    <template v-else>
      <p v-if="bar !== 'excluded'">
        {{ rows.length }} transactions · <strong>{{ formatInrPaise(total) }}</strong>
      </p>
      <label v-if="!readOnly" class="select-all">
        <input
          type="checkbox"
          :checked="selected.length === rows.length"
          :indeterminate="selected.length > 0 && selected.length < rows.length"
          :disabled="saving"
          @change="
            selected = ($event.target as HTMLInputElement).checked ? rows.map(({ id }) => id) : []
          "
        />
        Select all
      </label>
      <ul class="transactions">
        <li v-for="row in rows" :key="row.id">
          <label class="transaction">
            <input
              v-if="!readOnly"
              v-model="selected"
              type="checkbox"
              :value="row.id"
              :disabled="saving"
            />
            <span class="details">
              <small>{{ formatDate(row.date) }} · {{ labels[row.bucket] }}</small>
              <span>{{ row.description || 'Bank transaction' }}</span>
            </span>
            <strong>{{ formatInrPaise(row.amount) }}</strong>
          </label>
        </li>
      </ul>
      <small>
        Amounts show the original bank debits and credits. For the chart, Income adds the amount;
        Spending and Invested subtract it from Left over. Exclusions can be restored from the
        transaction’s bank posting month.
      </small>
    </template>
    <template v-if="!readOnly && rows.length" #footer>
      <div class="actions">
        <Select
          v-model="action"
          :options="actions"
          option-label="label"
          option-value="value"
          aria-label="Bulk action"
          placeholder="Choose action"
          :disabled="saving || !selected.length"
        />
        <Button
          :label="`Apply to ${selected.length}`"
          :disabled="!action || !selected.length || loading"
          :loading="saving"
          @click="apply"
        />
      </div>
    </template>
  </Dialog>
</template>

<style scoped>
.transactions {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0;
}
.transaction,
.select-all {
  display: flex;
  align-items: center;
  gap: 0.65rem;
  min-height: 44px;
}
.transaction {
  padding-block: 0.5rem;
  border-top: 1px solid var(--fm-border-subtle);
}
.details {
  display: grid;
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
small {
  color: var(--fm-text-muted);
}
.transaction strong {
  white-space: nowrap;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
</style>
