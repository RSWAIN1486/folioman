<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'

type Rule = Schemas['CashFlowTagRule']
const rows = ref<(Rule & { id: number })[]>([])
let nextId = 0
const ready = ref(false)
const saving = ref(false)
const error = ref('')
const status = ref('')
const buckets = [
  { value: 'income', label: 'Income' },
  { value: 'spending', label: 'Spending' },
  { value: 'invested', label: 'Invested' },
]
const rules = computed(() =>
  rows.value.map(({ bucket, keyword, tag }) => ({
    bucket,
    keyword: keyword.trim(),
    tag: tag.trim(),
  })),
)
const saved = ref('')
const dirty = computed(() => JSON.stringify(rules.value) !== saved.value)
const valid = computed(() => rules.value.every(({ keyword, tag }) => keyword && tag))

function setRules(value: Rule[]) {
  rows.value = value.map((rule) => ({ ...rule, id: nextId++ }))
  saved.value = JSON.stringify(rules.value)
}

async function load() {
  error.value = ''
  try {
    const result = unwrap(await api.GET('/api/cash-flow/tag-rules'), 'Could not load tag rules')
    setRules(result.rules)
    ready.value = true
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not load tag rules.'
  }
}
onMounted(load)

async function save() {
  if (!dirty.value || !valid.value || saving.value) return
  error.value = ''
  status.value = ''
  saving.value = true
  try {
    const result = unwrap(
      await api.PUT('/api/cash-flow/tag-rules', {
        body: { rules: rules.value },
      }),
      'Could not save tag rules',
    )
    setRules(result.rules)
    status.value = 'Saved. Rules apply to existing and future transactions.'
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not save tag rules.'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <p>
    Matches within the selected category, ignoring case and punctuation. A full phrase match takes
    priority; otherwise a multi-word rule can match on its first distinctive word. Put the payee
    first, for example Shivangi J Rent. Manual tags take priority.
  </p>
  <form v-if="ready" class="rules" @submit.prevent="save">
    <div v-for="(row, index) in rows" :key="row.id" class="rule">
      <Select
        v-model="row.bucket"
        :options="buckets"
        option-label="label"
        option-value="value"
        :aria-label="`Category for rule ${index + 1}`"
        :disabled="saving"
      />
      <InputText
        v-model="row.keyword"
        placeholder="Keyword, e.g. SIRPI"
        maxlength="80"
        :aria-label="`Keyword for rule ${index + 1}`"
        :disabled="saving"
        required
      />
      <InputText
        v-model="row.tag"
        placeholder="Tag, e.g. Salary/Reimbursement"
        maxlength="60"
        :aria-label="`Tag for rule ${index + 1}`"
        :disabled="saving"
        required
      />
      <Button
        type="button"
        icon="pi pi-trash"
        text
        severity="secondary"
        :aria-label="`Remove rule ${index + 1}`"
        :disabled="saving"
        @click="rows.splice(index, 1)"
      />
    </div>
    <div class="buttons">
      <Button
        type="button"
        label="Add rule"
        icon="pi pi-plus"
        severity="secondary"
        outlined
        :disabled="saving || rows.length >= 100"
        @click="rows.push({ id: nextId++, bucket: 'income', keyword: '', tag: '' })"
      />
      <Button type="submit" label="Save rules" :disabled="!valid || !dirty" :loading="saving" />
    </div>
  </form>
  <Button v-else-if="error" type="button" label="Retry" text @click="load" />
  <p v-if="error" role="alert">{{ error }}</p>
  <p v-else-if="status && !dirty" role="status">{{ status }}</p>
</template>

<style scoped>
p {
  color: var(--fm-text-muted);
  font-size: 0.875rem;
}
.rules {
  display: grid;
  gap: 0.65rem;
}
.rule {
  display: grid;
  grid-template-columns: minmax(7rem, auto) 1fr 1fr auto;
  gap: 0.5rem;
}
.rule > * {
  min-width: 0;
}
.buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
@media (max-width: 620px) {
  .rule {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .rule input {
    grid-column: 1;
  }
  .rule button {
    grid-area: 1 / 2;
  }
}
</style>
