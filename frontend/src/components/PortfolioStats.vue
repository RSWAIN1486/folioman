<script setup lang="ts">
import Select from 'primevue/select'
import DeltaChip from '@/components/DeltaChip.vue'
import type {
  PeriodReturn,
  ReturnWindowKey,
  ReturnWindowOption,
} from '@/composables/usePortfolioReturns'
import { formatInr, formatPercent } from '@/utils/format'

defineProps<{
  xirr: number | null
  holdingsCount: number
  returnWindow: ReturnWindowKey
  returnWindowOptions: ReturnWindowOption[]
  selectedReturn: PeriodReturn | null
  allTimeInvested: number | null
  allTimeReturn: PeriodReturn | null
  investmentDuration?: string | null
  memberDurations?: { id: number; name: string; investmentDuration: string | null }[]
}>()
const emit = defineEmits<{ 'change-period': [ReturnWindowKey] }>()

function formatSignedInr(value: number): string {
  const body = formatInr(Math.abs(value))
  return `${value > 0 ? '+' : value < 0 ? '−' : ''}${body}`
}

function formatReturnRate(ret: PeriodReturn): string | null {
  if (ret.percent === null) return null
  return `${formatPercent(ret.percent)}${ret.annualized ? ' p.a.' : ''}`
}
</script>

<template>
  <!-- Headline metrics strip. -->
  <section class="card stat-strip">
    <div class="stat">
      <span class="eyebrow">XIRR</span>
      <DeltaChip v-if="xirr !== null" :percent="xirr" :value="xirr" size="md" />
      <span v-else class="kpi-na">Needs more history</span>
    </div>
    <div class="stat stat-return">
      <Select
        class="return-window"
        :model-value="returnWindow"
        :options="returnWindowOptions"
        option-label="label"
        option-value="value"
        size="small"
        aria-label="Return period"
        @update:model-value="(v: ReturnWindowKey | null) => v && emit('change-period', v)"
      />
      <div v-if="selectedReturn" class="window-return" :class="selectedReturn.direction">
        <span class="window-return-amount">{{ formatSignedInr(selectedReturn.amount) }}</span>
        <span v-if="formatReturnRate(selectedReturn)" class="window-return-rate">
          {{ formatReturnRate(selectedReturn) }}
        </span>
        <span v-else class="window-return-rate muted">
          {{ selectedReturn.annualized ? 'p.a. unavailable' : 'Rate unavailable' }}
        </span>
      </div>
      <span v-else class="kpi-na">Needs more history</span>
    </div>
    <div class="stat stat-return">
      <span class="eyebrow">All-time invested</span>
      <span v-if="allTimeInvested !== null" class="kpi-val">{{ formatInr(allTimeInvested) }}</span>
      <span v-else class="kpi-na">Needs transaction history</span>
      <span class="kpi-na">Net of withdrawals</span>
    </div>
    <div class="stat stat-return">
      <span class="eyebrow">All-time returns</span>
      <div v-if="allTimeReturn" class="window-return" :class="allTimeReturn.direction">
        <span class="window-return-amount">{{ formatSignedInr(allTimeReturn.amount) }}</span>
        <span v-if="formatReturnRate(allTimeReturn)" class="window-return-rate">
          {{ formatReturnRate(allTimeReturn) }}
        </span>
        <span v-else class="window-return-rate muted">Rate unavailable</span>
      </div>
      <span v-else class="kpi-na">Needs more history</span>
    </div>
    <div class="stat">
      <span class="eyebrow">Investment duration</span>
      <ul v-if="memberDurations?.length" class="member-durations">
        <li v-for="member in memberDurations" :key="member.id">
          <span class="member-name">{{ member.name }}</span>
          <span v-if="member.investmentDuration" class="duration-value">
            {{ member.investmentDuration }}
          </span>
          <span v-else class="kpi-na">Needs transaction history</span>
        </li>
      </ul>
      <span v-else-if="investmentDuration" class="duration-value">{{ investmentDuration }}</span>
      <span v-else class="kpi-na">Needs transaction history</span>
      <span class="kpi-na">Since first recorded investment</span>
    </div>
    <div class="stat">
      <span class="eyebrow">Holdings</span>
      <span class="kpi-val">{{ holdingsCount }}</span>
    </div>
  </section>
</template>

<style scoped>
.card {
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-xl);
  box-shadow: var(--fm-shadow-sm);
}
.eyebrow {
  margin: 0;
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--fm-text-muted);
}
.muted {
  color: var(--fm-text-muted);
}
/* ---- stat strip ---- */
.stat-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr)) minmax(0, 1.2fr) minmax(0, 0.55fr);
  gap: var(--fm-space-4);
  padding: var(--fm-space-4) var(--fm-space-5);
}
.stat {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  align-items: flex-start;
  padding-left: var(--fm-space-4);
  border-left: 1px solid var(--fm-border-subtle);
}
.stat:first-child {
  padding-left: 0;
  border-left: none;
}
.stat-return {
  gap: 0.55rem;
}
.return-window {
  width: min(100%, 11rem);
}
.window-return {
  display: flex;
  align-items: baseline;
  gap: 0.65rem;
  flex-wrap: wrap;
  font-variant-numeric: tabular-nums;
}
.window-return-amount {
  font-size: 1.05rem;
  font-weight: 700;
}
.window-return-rate {
  font-size: 0.95rem;
  font-weight: 600;
}
.window-return.gain {
  color: var(--fm-gain);
}
.window-return.loss {
  color: var(--fm-loss);
}
.window-return.flat {
  color: var(--fm-text-subtle);
}
.kpi-val {
  font-size: 1.25rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.kpi-na {
  font-size: 0.6875rem;
  color: var(--fm-text-subtle);
}
.member-durations {
  display: grid;
  gap: 0.4rem;
  margin: 0;
  padding: 0;
  list-style: none;
}
.member-durations li {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.1rem 0.5rem;
}
.member-name {
  color: var(--fm-text-muted);
  font-size: 0.8125rem;
  overflow-wrap: anywhere;
}
.duration-value {
  font-size: 0.95rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
@media (min-width: 641px) and (max-width: 1100px) {
  .stat-strip {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .stat:nth-child(3n + 1) {
    padding-left: 0;
    border-left: none;
  }
}
@media (max-width: 640px) {
  .stat-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--fm-space-4) var(--fm-space-3);
    padding: var(--fm-space-4);
  }
  .stat:nth-child(odd) {
    padding-left: 0;
    border-left: none;
  }
  .return-window {
    min-height: 44px;
  }
}
</style>
