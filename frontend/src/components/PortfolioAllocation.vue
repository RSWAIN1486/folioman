<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import type { AllocationSlice } from '@/components/charts/AllocationDonut.vue'
import type { AllocationGroup } from '@/stores/ui'
import { formatInr, formatInrCompact } from '@/utils/format'

const AllocationDonut = defineAsyncComponent(
  () => import('@/components/charts/AllocationDonut.vue'),
)
const SelectButton = defineAsyncComponent(() => import('primevue/selectbutton'))
const props = withDefaults(
  defineProps<{
    funds: AllocationSlice[]
    categories: AllocationSlice[]
    investedByYear: AllocationSlice[]
    returnsByYear: AllocationSlice[]
    allTimeInvested: number | null
    valuationReady: boolean
    fundLabel?: 'Funds' | 'Stocks'
    loadCharts?: boolean
    loading?: boolean
  }>(),
  { fundLabel: 'Funds', loadCharts: true, loading: false },
)
const group = defineModel<AllocationGroup>({ required: true })
const allocationGroups = computed(() => [
  { label: props.fundLabel, value: 'fund' },
  { label: 'Equity/Debt', value: 'category' },
  { label: 'Invested by year', value: 'year-invested' },
  { label: 'Returns by year', value: 'year-returns' },
])
const allocationData = computed(() => {
  switch (group.value) {
    case 'fund':
      return props.funds
    case 'category':
      return props.categories
    case 'year-invested':
      return props.investedByYear
    case 'year-returns':
      return props.returnsByYear
  }
})
const allocationHasData = computed(() => allocationData.value.some((slice) => slice.value !== 0))
const allocationCenter = computed(() =>
  group.value === 'year-invested'
    ? formatInr(props.allTimeInvested)
    : formatInrCompact(allocationData.value.reduce((sum, slice) => sum + slice.value, 0)),
)
const allocationCenterCaption = computed(() => {
  if (group.value === 'fund' && props.fundLabel === 'Funds') return 'Current value'
  if (group.value === 'year-invested') return 'Net invested'
  if (group.value === 'year-returns') return 'Net return'
  return undefined
})
const allocationDescription = computed(() => {
  if (group.value === 'year-invested')
    return 'Buys and transfers in minus withdrawals and cash dividends, by calendar year. Slice sizes show magnitude.'
  if (group.value === 'year-returns')
    return 'Gain or loss after accounting for cash flows, by calendar year. Slice sizes show magnitude; the center shows net return.'
  return ''
})
const allocationEmpty = computed(() => {
  switch (group.value) {
    case 'fund':
      return props.fundLabel === 'Stocks'
        ? 'No stocks with a known invested amount.'
        : 'No mutual funds with a current value on file.'
    case 'category':
      return 'No equity or debt allocation data.'
    case 'year-invested':
      return 'No yearly net investment to show.'
    case 'year-returns':
      return props.valuationReady
        ? 'No yearly gains or losses to show yet.'
        : 'Waiting for portfolio valuations.'
  }
})
</script>

<template>
  <article class="allocation-card">
    <div class="chart-head">
      <h2>Allocation</h2>
      <SelectButton
        v-if="loadCharts"
        class="allocation-tabs"
        aria-label="Allocation view"
        v-model="group"
        :options="allocationGroups"
        option-label="label"
        option-value="value"
        :allow-empty="false"
        size="small"
      />
    </div>
    <p v-if="loadCharts && allocationDescription" class="allocation-description">
      {{ allocationDescription }}
    </p>
    <div v-if="!loadCharts || loading" class="chart-placeholder fm-skeleton" aria-hidden="true" />
    <AllocationDonut
      v-else-if="allocationHasData"
      :data="allocationData"
      :center-label="allocationCenter"
      :center-caption="allocationCenterCaption"
      :negative-slice-label="group === 'year-invested' ? 'net withdrawal' : undefined"
    />
    <p v-else class="allocation-empty">{{ allocationEmpty }}</p>
  </article>
</template>

<style scoped>
.allocation-card {
  min-width: 0;
  padding: var(--fm-space-5);
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-xl);
  box-shadow: var(--fm-shadow-sm);
}
.chart-head {
  display: flex;
  justify-content: space-between;
  gap: var(--fm-space-2);
  flex-wrap: wrap;
  margin-bottom: var(--fm-space-2);
}
.chart-head h2 {
  margin: 0;
  font-size: 1rem;
  font-weight: 600;
}
.allocation-tabs {
  max-width: 100%;
  flex-wrap: wrap;
}
.allocation-description,
.allocation-empty {
  color: var(--fm-text-muted);
  font-size: 0.8125rem;
  margin: 0;
}
.allocation-empty {
  display: grid;
  place-items: center;
  height: 260px;
  text-align: center;
}
.chart-placeholder {
  height: 260px;
}
@media (max-width: 640px) {
  .allocation-card {
    padding: var(--fm-space-4);
  }
  .allocation-tabs {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    width: 100%;
  }
  .allocation-tabs :deep(.p-togglebutton) {
    min-height: 44px;
    border-radius: var(--fm-radius-sm);
  }
  .allocation-tabs :deep(.p-togglebutton-content) {
    padding-inline: 0.25rem;
  }
}
</style>
