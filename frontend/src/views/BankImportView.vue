<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import Button from 'primevue/button'
import Message from 'primevue/message'
import Select from 'primevue/select'
import { api, unwrap } from '@/api/client'
import { useWriteLock } from '@/composables/useWriteLock'
import { useRosterStore } from '@/stores/roster'
import { useUiStore } from '@/stores/ui'
import { formatDate, formatInrPaise } from '@/utils/format'
import { parseIciciStatement } from '@/utils/iciciStatement'

const router = useRouter()
const roster = useRosterStore()
const ui = useUiStore()
const { readOnly } = useWriteLock()
const investorId = ref(ui.selectedInvestorId)
const statement = ref<Awaited<ReturnType<typeof parseIciciStatement>> | null>(null)
const working = ref(false)
const error = ref('')
const investors = computed(() => (roster.usingSeed ? [] : roster.investors))

async function pickFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  statement.value = null
  working.value = true
  error.value = ''
  try {
    statement.value = await parseIciciStatement(file)
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not read this workbook.'
  } finally {
    working.value = false
  }
}

async function commit() {
  if (working.value || readOnly.value || !statement.value || investorId.value == null) return
  working.value = true
  error.value = ''
  try {
    const result = unwrap(
      await api.POST('/api/cash-flow/import', {
        body: {
          investor_id: investorId.value,
          account_number: statement.value.accountNumber,
          entries: statement.value.entries,
        },
      }),
      'Could not import the statement',
    )
    ui.notify({
      severity: 'success',
      summary: 'Bank statement imported',
      detail: `${result.imported} new transactions. ${result.skipped} already on file.`,
    })
    await router.push({ name: 'cash-flow', query: { account: result.account_id } })
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not import the statement.'
  } finally {
    working.value = false
  }
}
</script>

<template>
  <section class="bank-import">
    <RouterLink :to="{ name: 'import' }" class="muted">Back to Import</RouterLink>
    <h1>Import an ICICI statement</h1>
    <p class="muted">
      Choose the Excel transaction-history export. The workbook stays in your browser. On
      confirmation, Folioman receives the account number to identify the account and saves only a
      protected identifier, its last four digits, and the transaction rows.
    </p>
    <Message v-if="readOnly" severity="info" :closable="false"
      >Import is disabled in read-only mode.</Message
    >
    <div class="import-card">
      <label for="bank-investor">Account owner</label>
      <Select
        v-model="investorId"
        input-id="bank-investor"
        aria-label="Account owner"
        :options="investors"
        option-value="id"
        option-label="name"
        placeholder="Choose an investor"
        :disabled="working || readOnly"
      />
      <label for="icici-workbook">ICICI workbook (.xlsx)</label>
      <input
        id="icici-workbook"
        type="file"
        accept=".xlsx"
        :disabled="working || readOnly"
        @change="pickFile"
      />
      <Message v-if="error" severity="error" :closable="false">{{ error }}</Message>

      <template v-if="statement">
        <Message severity="success" :closable="false">
          {{ statement.entries.length }} transactions reconcile for account ending
          {{ statement.accountNumber.slice(-4) }}.
        </Message>
        <dl>
          <dt>Transaction dates</dt>
          <dd>
            {{ formatDate(statement.entries[0]?.date) }} to
            {{ formatDate(statement.entries.at(-1)?.date) }}
          </dd>
          <dt>Opening balance (derived)</dt>
          <dd>{{ formatInrPaise(statement.opening) }}</dd>
          <dt>Closing balance</dt>
          <dd>{{ formatInrPaise(statement.closing) }}</dd>
        </dl>
        <p class="muted">Re-importing the same rows will skip duplicates.</p>
        <div class="preview" role="region" aria-label="Sample transactions" tabindex="0">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Description</th>
                <th>Amount</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(entry, i) in statement.entries.slice(0, 5)" :key="i">
                <td>{{ formatDate(entry.date) }}</td>
                <td>{{ entry.description }}</td>
                <td>{{ formatInrPaise(entry.amount) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <Button
          label="Confirm import"
          icon="pi pi-upload"
          :disabled="investorId == null || readOnly"
          :loading="working"
          @click="commit"
        />
      </template>
    </div>
  </section>
</template>

<style scoped>
.bank-import {
  max-width: 48rem;
  margin: auto;
  padding: var(--fm-space-4);
}
h1 {
  margin: var(--fm-space-3) 0;
  font-size: 1.5rem;
}
.muted,
dt {
  color: var(--fm-text-muted);
}
.import-card {
  display: grid;
  gap: var(--fm-space-3);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-lg);
  background: var(--fm-surface);
  padding: var(--fm-space-4);
}
input,
.p-select {
  min-height: 44px;
  max-width: 100%;
}
dl {
  margin: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--fm-space-2);
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.preview {
  min-width: 0;
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  padding: var(--fm-space-2);
  border-bottom: 1px solid var(--fm-border-subtle);
  text-align: left;
}
td:nth-child(2) {
  overflow-wrap: anywhere;
  min-width: 9rem;
}
td:last-child {
  white-space: nowrap;
}
</style>
