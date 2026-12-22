<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Message from 'primevue/message'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'
import { formatInrPaise, formatMonthYear } from '@/utils/format'

type Category = Schemas['BankEntryOut']['category']
type Rule = Schemas['Rule']
const props = defineProps<{
  accountId: number
  month: string
  entries: Schemas['BankEntryOut'][]
  options: { label: string; value: Category }[]
}>()
const emit = defineEmits<{ applied: []; busy: [boolean] }>()

const settings = ref<Schemas['ReviewSettings'] | null>(null)
const rules = ref<Rule[]>([])
const result = ref<Schemas['SuggestedReview'] | null>(null)
const selected = ref<number[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const providerName = computed(() =>
  settings.value?.provider === 'gemini'
    ? 'Google Gemini'
    : settings.value?.provider === 'openrouter'
      ? 'OpenRouter'
      : 'AI provider',
)
const entryMap = computed(() => new Map(props.entries.map((entry) => [entry.id, entry])))
const categoryNames = computed(
  () => new Map(props.options.map(({ value, label }) => [value, label])),
)
const ruleOptions = computed(() => props.options.filter(({ value }) => value !== 'uncategorized'))
const selectedSuggestions = computed(() =>
  (result.value?.suggestions ?? []).filter(({ id }) => selected.value.includes(id)),
)
const path = () => ({ path: { account_id: props.accountId } })

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  notice.value = ''
  try {
    await action()
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Cash Flow review failed.'
  } finally {
    busy.value = false
    emit('busy', false)
  }
}

async function loadSettings() {
  await run(async () => {
    settings.value = unwrap(
      await api.GET('/api/cash-flow/accounts/{account_id}/review-settings', {
        params: path(),
      }),
      'Could not load review settings',
    )
    rules.value = (settings.value.rules ?? []).map((rule) => ({ ...rule }))
  })
}

watch(
  () => props.accountId,
  () => void loadSettings(),
  { immediate: true },
)
watch(
  () => props.month,
  () => {
    notice.value = ''
    result.value = null
    selected.value = []
  },
)

async function saveRules() {
  await run(async () => {
    const response = await api.PUT('/api/cash-flow/accounts/{account_id}/review-settings', {
      params: path(),
      body: { rules: rules.value.map((rule) => ({ ...rule, keyword: rule.keyword.trim() })) },
    })
    if (!response.response.ok)
      throw new Error('Could not save keyword rules. Use at least two characters per keyword.')
    if (settings.value) settings.value.rules = rules.value.map((rule) => ({ ...rule }))
    notice.value = 'Keyword rules saved. Run review to see matches.'
    result.value = null
  })
}

async function suggest(after = 0) {
  await run(async () => {
    result.value = unwrap(
      await api.POST('/api/cash-flow/accounts/{account_id}/suggest', {
        params: path(),
        body: { month: props.month, after },
      }),
      'Could not review this month',
    )
    selected.value = result.value.suggestions.map(({ id }) => id)
  })
}

async function apply() {
  await run(async () => {
    const count = selectedSuggestions.value.length
    const response = await api.POST('/api/cash-flow/accounts/{account_id}/apply-review', {
      params: path(),
      body: {
        entries: selectedSuggestions.value.map(({ id, category, salary_month }) => ({
          id,
          category,
          salary_month,
        })),
      },
    })
    if (!response.response.ok) {
      const detail = response.error as { detail?: string } | undefined
      throw new Error(detail?.detail || 'Could not apply the selected labels.')
    }
    notice.value = `Applied ${count} reviewed ${count === 1 ? 'label' : 'labels'}.`
    if (result.value) {
      const applied = new Set(selected.value)
      result.value.suggestions = result.value.suggestions.filter(({ id }) => !applied.has(id))
    }
    selected.value = []
    emit('applied')
  })
}
</script>

<template>
  <section class="review">
    <h2>AI review</h2>
    <p class="muted">
      Suggest labels for this month, then choose which to apply. Only limited signals and amount
      ranges go to the AI provider, not raw bank descriptions or your keywords.
    </p>
    <p v-if="settings" class="muted">
      {{ providerName }} · {{ settings.model
      }}<template v-if="!settings.ai_enabled">
        · Provider or server API key not configured</template
      >
    </p>
    <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>
    <Message v-if="notice" severity="success" :closable="false">{{ notice }}</Message>
    <details v-if="settings">
      <summary>Optional keyword rules</summary>
      <p class="muted">
        Match a phrase in your statement, such as an employer name, rent reference, or broker. The
        first matching rule wins and runs locally before AI.
      </p>
      <div v-for="(rule, i) in rules" :key="i" class="rule">
        <input
          v-model="rule.keyword"
          type="text"
          maxlength="80"
          :aria-label="`Keyword ${i + 1}`"
          placeholder="e.g. monthly rent"
          :disabled="busy"
        />
        <Select
          v-model="rule.category"
          :options="ruleOptions"
          option-value="value"
          option-label="label"
          :aria-label="`Keyword category ${i + 1}`"
          :disabled="busy"
        />
        <Button
          label="Remove"
          severity="secondary"
          text
          :disabled="busy"
          @click="rules.splice(i, 1)"
        />
      </div>
      <div class="review-actions">
        <Button
          label="Add keyword"
          severity="secondary"
          outlined
          :disabled="busy || rules.length >= 30"
          @click="rules.push({ keyword: '', category: 'salary' })"
        />
        <Button
          label="Save rules"
          severity="secondary"
          :disabled="busy || rules.some((rule) => rule.keyword.trim().length < 2)"
          @click="saveRules"
        />
      </div>
    </details>
    <div class="review-actions">
      <Button
        label="Suggest categories"
        icon="pi pi-sparkles"
        :disabled="busy || !settings || (!settings.ai_enabled && !settings.rules?.length)"
        @click="suggest()"
      />
      <Button
        v-if="!settings && error"
        label="Retry settings"
        severity="secondary"
        :disabled="busy"
        @click="loadSettings"
      />
      <span v-if="busy" class="muted" role="status">Working…</span>
    </div>
    <template v-if="result">
      <Message v-if="result.warning" severity="warn" :closable="false">{{
        result.warning
      }}</Message>
      <p class="muted">
        {{ result.suggestions.length }} suggestions to review out of
        {{ result.examined }} transactions checked in this batch. Uncertain or already reviewed
        transactions are left unchanged.
      </p>
      <ul v-if="result.suggestions.length">
        <li v-for="suggestion in result.suggestions" :key="suggestion.id">
          <label>
            <input v-model="selected" type="checkbox" :value="suggestion.id" :disabled="busy" />
            <span>
              <strong>{{ categoryNames.get(suggestion.category) }}</strong>
              {{ formatInrPaise(entryMap.get(suggestion.id)?.amount) }}
              <span v-if="suggestion.salary_month">
                · Earned {{ formatMonthYear(suggestion.salary_month) }}</span
              >
              <span class="muted"> · {{ suggestion.source === 'keyword' ? 'Keyword' : 'AI' }}</span>
              <small>{{ entryMap.get(suggestion.id)?.description }}</small>
            </span>
          </label>
        </li>
      </ul>
      <div class="review-actions">
        <Button
          v-if="result.suggestions.length"
          label="Apply selected"
          :disabled="busy || !selected.length"
          @click="apply"
        />
        <Button
          v-if="result.next_after"
          label="Review next batch"
          severity="secondary"
          :disabled="busy"
          @click="suggest(result.next_after)"
        />
      </div>
    </template>
  </section>
</template>

<style scoped>
.review {
  display: grid;
  gap: var(--fm-space-3);
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-lg);
  padding: var(--fm-space-4);
  min-width: 0;
}
h2,
p,
ul {
  margin: 0;
}
h2 {
  font-size: 1rem;
}
.muted {
  color: var(--fm-text-muted);
}
summary {
  cursor: pointer;
}
details p,
.rule,
details .review-actions {
  margin-top: var(--fm-space-3);
}
.rule,
.review-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--fm-space-2);
}
.rule input {
  max-width: 100%;
  min-height: 44px;
  padding: 0.5rem;
  font: inherit;
  color: var(--fm-text);
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-sm);
}
.rule .p-select {
  max-width: 100%;
}
ul {
  padding: 0;
  list-style: none;
}
li {
  padding: 0.55rem 0;
  border-top: 1px solid var(--fm-border-subtle);
}
li label {
  display: flex;
  align-items: flex-start;
  gap: var(--fm-space-2);
}
small {
  display: block;
  color: var(--fm-text-muted);
  overflow-wrap: anywhere;
}
</style>
