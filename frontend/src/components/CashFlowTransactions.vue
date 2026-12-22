<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'
import { formatDate, formatInrPaise, formatMonthYear } from '@/utils/format'

type Bar = 'income' | 'spending' | 'invested' | 'left' | 'excluded'
type Action = Schemas['CashFlowEdit']['action']
const props = defineProps<{
  accountId: number
  month: string
  endMonth: string
  bar: Bar
  readOnly: boolean
}>()
const emit = defineEmits<{ close: []; changed: [] }>()
const rows = ref<Schemas['CashFlowContribution'][]>([])
const selected = ref<number[]>([])
const action = ref<Exclude<Action, 'tag'>>()
const tag = ref('')
const tagScope = ref<'selected' | 'all'>('selected')
const hasManualTag = computed(() => {
  const ids = new Set(selected.value)
  return rows.value.some((row) => ids.has(row.id) && row.manual_tag)
})
const scopeOptions = [
  { label: 'Selected transactions only', value: 'selected' },
  { label: 'All with the selected tag(s)', value: 'all' },
]
const existingTags = computed(() => {
  const ids = new Set(selected.value)
  return [
    ...new Set(
      rows.value
        .filter((row) => ids.has(row.id))
        .map((row) => row.tag)
        .filter(Boolean),
    ),
  ]
})
watch(selected, () => {
  tag.value = existingTags.value.length === 1 ? (existingTags.value[0] ?? '') : ''
  tagScope.value = 'selected'
})
type Sort = 'newest' | 'oldest' | 'highest' | 'lowest'
const sortOptions: { value: Sort; label: string }[] = [
  { value: 'newest', label: 'Date: newest first' },
  { value: 'oldest', label: 'Date: oldest first' },
  { value: 'highest', label: 'Amount: high to low' },
  { value: 'lowest', label: 'Amount: low to high' },
]
const sortStorageKey = 'folioman.cashFlow.transactionSort'

function readSort(): Sort {
  try {
    const saved = globalThis.localStorage?.getItem(sortStorageKey)
    return sortOptions.find(({ value }) => value === saved)?.value ?? 'newest'
  } catch {
    return 'newest'
  }
}

const sort = ref<Sort>(readSort())
watch(sort, (value) => {
  try {
    globalThis.localStorage?.setItem(sortStorageKey, value)
  } catch {
    // The current selection still works when browser storage is unavailable.
  }
})
const sortedRows = computed(() =>
  [...rows.value].sort((a, b) => {
    const dateOrder = b.date.localeCompare(a.date) || b.id - a.id
    const amountOrder = Math.abs(Number(b.amount)) - Math.abs(Number(a.amount))
    if (sort.value === 'highest') return amountOrder || dateOrder
    if (sort.value === 'lowest') return -amountOrder || dateOrder
    return sort.value === 'oldest' ? -dateOrder : dateOrder
  }),
)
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
const actions = computed<{ value: Exclude<Action, 'tag'>; label: string }[]>(() => [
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
  tag.value = ''
  try {
    rows.value = unwrap(
      await api.GET(path, {
        params: {
          path: account(),
          query: { month: props.month, end_month: props.endMonth, bar: props.bar },
        },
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

async function apply(nextAction: Action | undefined) {
  if (!nextAction || !selected.value.length || props.readOnly || saving.value || loading.value)
    return
  if (nextAction === 'tag' && !tag.value.trim() && !existingTags.value.length) return
  saving.value = true
  error.value = ''
  try {
    const response = await api.PATCH(path, {
      params: { path: account() },
      body: {
        ids: selected.value,
        action: nextAction,
        tag_scope:
          nextAction === 'tag' && hasManualTag.value && tag.value.trim()
            ? tagScope.value
            : 'selected',
        ...(nextAction === 'tag' ? { tag: tag.value.trim() } : {}),
      },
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
    :header="`${labels[bar]} transactions · ${formatMonthYear(month)}${month === endMonth ? '' : ' to ' + formatMonthYear(endMonth)}`"
    :style="{ width: 'min(43rem, 94vw)', maxHeight: '90dvh' }"
    :pt="{ content: { class: 'cash-flow-dialog-content' } }"
    :closable="!saving"
    :close-on-escape="!saving"
    @update:visible="(visible) => !visible && emit('close')"
  >
    <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
    <p v-if="loading" role="status">Loading transactions...</p>
    <p v-else-if="!rows.length">
      {{
        bar === 'excluded'
          ? 'No excluded transactions posted in this period.'
          : 'No transactions in this view.'
      }}
    </p>
    <div v-if="rows.length" class="toolbar">
      <p v-if="bar !== 'excluded'">
        {{ rows.length }} transactions · <strong>{{ formatInrPaise(total) }}</strong>
      </p>
      <div class="actions">
        <Select
          v-model="sort"
          :options="sortOptions"
          option-label="label"
          option-value="value"
          aria-label="Sort transactions"
        />
        <template v-if="!readOnly">
          <Select
            v-model="action"
            :options="actions"
            option-label="label"
            option-value="value"
            class="action-picker"
            aria-label="Bulk action"
            placeholder="Choose action"
            :disabled="saving || loading || !selected.length"
          />
          <Button
            :label="`Apply to ${selected.length}`"
            :disabled="!action || !selected.length || loading"
            :loading="saving"
            @click="apply(action)"
          />
        </template>
      </div>
      <form v-if="!readOnly" class="tag-editor" @submit.prevent="apply('tag')">
        <div class="actions tag-controls">
          <InputText
            v-model="tag"
            aria-label="Transaction tag"
            placeholder="e.g. Car buy"
            maxlength="60"
            :disabled="saving || loading || !selected.length"
          />
          <Button
            type="submit"
            label="Add/edit tag"
            :disabled="
              saving || loading || !selected.length || (!tag.trim() && !existingTags.length)
            "
          />
        </div>
        <Select
          v-if="hasManualTag && tag.trim()"
          v-model="tagScope"
          :options="scopeOptions"
          option-label="label"
          option-value="value"
          aria-label="Tag change scope"
          :disabled="saving || loading"
        />
        <small v-if="existingTags.length">
          “All” applies to matching manual tags across this account. To rename automatic tags in
          bulk, edit their rules in Settings. Clearing a tag affects only selected rows.
        </small>
      </form>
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
    </div>
    <div v-if="rows.length" class="transaction-scroll" tabindex="0" aria-label="Transactions">
      <ul class="transactions">
        <li v-for="row in sortedRows" :key="row.id">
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
              <small v-if="row.tag" class="row-tag">{{ row.tag }}</small>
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
    </div>
  </Dialog>
</template>

<style scoped>
:global(.cash-flow-dialog-content) {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}
.toolbar {
  flex: none;
}
.transaction-scroll {
  flex: 1 1 auto;
  overflow-y: auto;
  min-height: 0;
}
.tag-editor {
  display: grid;
  gap: 0.25rem;
  margin-top: 0.5rem;
}
.tag-controls input {
  flex: 1 1 9rem;
  min-width: 0;
}
.row-tag {
  color: var(--p-primary-color);
  font-weight: 600;
}
.action-picker {
  --p-select-background: var(--p-button-primary-background);
  --p-select-disabled-background: var(--p-button-primary-background);
  --p-select-border-color: var(--p-button-primary-border-color);
  --p-select-color: var(--p-button-primary-color);
  --p-select-disabled-color: var(--p-button-primary-color);
  --p-select-placeholder-color: var(--p-button-primary-color);
  --p-select-dropdown-color: var(--p-button-primary-color);
}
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
