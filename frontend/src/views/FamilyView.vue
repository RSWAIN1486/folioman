<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Message from 'primevue/message'
import DeltaChip from '@/components/DeltaChip.vue'
import IntegrityHealthCard from '@/components/IntegrityHealthCard.vue'
import PortfolioAllocation from '@/components/PortfolioAllocation.vue'
import PortfolioStats from '@/components/PortfolioStats.vue'
import { useFamilyDashboard, type RangeKey } from '@/composables/useFamilyDashboard'
import { RANGES, portfolioRanges } from '@/utils/portfolio'
import { useRosterStore } from '@/stores/roster'
import { useMetaStore } from '@/stores/meta'
import { useUiStore, type PortfolioAllocationGroup } from '@/stores/ui'
import { formatInr, formatInrCompact } from '@/utils/format'

const PortfolioValueChart = defineAsyncComponent(
  () => import('@/components/charts/PortfolioValueChart.vue'),
)
const SelectButton = defineAsyncComponent(() => import('primevue/selectbutton'))

const route = useRoute()
const router = useRouter()
const roster = useRosterStore()
const ui = useUiStore()
const meta = useMetaStore()
const loadCharts = ref(false)
const chartRegion = ref<HTMLElement | null>(null)
let stopChartObserver: () => void = () => {}

onMounted(() => {
  const target = chartRegion.value
  if (!target || typeof IntersectionObserver === 'undefined') {
    loadCharts.value = true
    return
  }
  const observer = new IntersectionObserver(
    (entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return
      loadCharts.value = true
      observer.disconnect()
      stopChartObserver = () => {}
    },
    { threshold: 0.2 },
  )
  observer.observe(target)
  stopChartObserver = () => observer.disconnect()
})
onBeforeUnmount(() => {
  stopChartObserver()
})

const familyId = computed(() => {
  const raw = route.params.familyId
  const n = Number(Array.isArray(raw) ? raw[0] : raw)
  return Number.isFinite(n) ? n : (ui.selectedFamilyId ?? 0)
})
const familyName = computed(() => roster.familyName(familyId.value) ?? 'Family')

const {
  summary,
  members,
  loading,
  refreshPrices,
  refreshingPrices,
  range,
  setRange,
  valuationReady,
  valueWindow,
  valueMarkers,
  returnWindow,
  returnWindowOptions,
  setReturnWindow,
  selectedReturn,
  allTimeInvested,
  allTimeReturn,
  investedByYear,
  returnsByYear,
  allocationByFund,
  allocationByStock,
  stockHoldings,
  fundHoldings,
  allocationByCategory,
  rollup,
} = useFamilyDashboard(familyId)

// Axis tick density follows the range's sampling (see RANGES).
const valueGranularity = computed(() => RANGES[range.value].granularity)

const allocationGroup = ref<PortfolioAllocationGroup>('fund')
type HoldingsFilter = 'all' | 'funds' | 'stocks'
const holdingsFilter = ref<HoldingsFilter>('all')
const holdingsOptions = [
  { label: 'All', value: 'all' },
  { label: 'Funds', value: 'funds' },
  { label: 'Stocks', value: 'stocks' },
]
const activeHoldingsFilter = computed(() =>
  stockHoldings.value.length ? holdingsFilter.value : 'all',
)
const shownHoldings = computed(() => {
  switch (activeHoldingsFilter.value) {
    case 'stocks':
      return stockHoldings.value
    case 'funds':
      return fundHoldings.value
    default:
      return summary.value.topHoldings
  }
})

function holdersLabel(ids: number[]): string {
  const names = ids.map((id) => roster.investorName(id)).filter(Boolean)
  const shared =
    ids.length === 2 && summary.value.investorCount === 2
      ? 'Both investors'
      : ids.length > 1 && ids.length === summary.value.investorCount
        ? 'All investors'
        : 'Held by'
  return names.length ? `${shared}: ${names.join(', ')}` : ''
}

function openInvestor(investorId: number): void {
  ui.selectInvestor(investorId)
  void router.push({ name: 'dashboard', params: { investorId } })
}
</script>

<template>
  <section class="family">
    <header class="page-head">
      <div>
        <h1>{{ familyName }}</h1>
        <p class="sub">Combined portfolio · {{ summary.asOf }}</p>
        <RouterLink
          v-if="summary.latestPriceDate"
          class="price-date"
          :to="{ name: 'settings', params: { tab: 'navs' } }"
        >
          Latest price on file: {{ summary.latestPriceDate }}
        </RouterLink>
      </div>
      <Button
        v-if="meta.loaded && !meta.readOnly"
        label="Refresh prices"
        icon="pi pi-refresh"
        size="small"
        severity="secondary"
        outlined
        :loading="refreshingPrices"
        :disabled="loading || refreshingPrices"
        @click="refreshPrices"
      />
    </header>

    <article ref="chartRegion" class="card">
      <div class="chart-head">
        <div class="hero-net">
          <h2>Combined value</h2>
          <p class="hero-value">{{ loading ? '—' : formatInrCompact(summary.total) }}</p>
          <p v-if="!loading" class="hero-exact">{{ formatInr(summary.total) }}</p>
          <p v-if="!loading && summary.valueSeries.length" class="muted hero-invested">
            Invested {{ formatInrCompact(summary.invested) }}
          </p>
        </div>
        <SelectButton
          v-if="loadCharts && summary.valueSeries.length"
          class="hero-range"
          :model-value="range"
          :options="portfolioRanges"
          option-label="label"
          option-value="value"
          :allow-empty="false"
          size="small"
          aria-label="Chart date range"
          @update:model-value="(v: RangeKey | null) => v && setRange(v)"
        />
        <span v-else class="range-placeholder" aria-hidden="true" />
      </div>
      <PortfolioValueChart
        v-if="loadCharts && summary.valueSeries.length"
        :key="familyId"
        :data="summary.valueSeries"
        :markers="valueMarkers"
        :granularity="valueGranularity"
        :window="valueWindow"
      />
      <div
        v-else-if="loading || !loadCharts || !valuationReady"
        class="chart-placeholder value-placeholder"
        aria-hidden="true"
      />
      <p v-else class="chart-progress">
        No day-wise history yet. Snapshot-only holdings count toward combined value but not the
        trend.
      </p>
      <template v-if="!valuationReady">
        <p class="chart-progress">
          Family valuation is catching up. Returns will appear when all members are up to date.
          <RouterLink class="navs-link" :to="{ name: 'settings', params: { tab: 'navs' } }"
            >Check NAV freshness →</RouterLink
          >
        </p>
      </template>
    </article>

    <PortfolioStats
      v-if="!loading"
      :xirr="summary.xirr"
      :holdings-count="summary.holdingsCount"
      :return-window="returnWindow"
      :return-window-options="returnWindowOptions"
      :selected-return="selectedReturn"
      :all-time-invested="allTimeInvested"
      :all-time-return="allTimeReturn"
      :member-durations="members"
      @change-period="setReturnWindow"
    />

    <div class="bento">
      <PortfolioAllocation
        v-model="allocationGroup"
        class="span-8"
        :funds="allocationByFund"
        :stocks="allocationByStock"
        :categories="allocationByCategory"
        :invested-by-year="investedByYear"
        :returns-by-year="returnsByYear"
        :all-time-invested="allTimeInvested"
        :valuation-ready="valuationReady"
        :load-charts="loadCharts"
        :loading="loading"
      />
      <IntegrityHealthCard
        class="span-4"
        :rollup="rollup"
        :review-to="
          members.length
            ? { name: 'family', params: { familyId }, hash: '#family-members' }
            : undefined
        "
        review-label="Members"
      />

      <article class="span-7 card">
        <div class="holdings-head">
          <h2>
            {{
              activeHoldingsFilter === 'all'
                ? 'Top holdings'
                : activeHoldingsFilter === 'stocks'
                  ? 'Stock holdings'
                  : 'Fund holdings'
            }}
          </h2>
          <SelectButton
            v-if="loadCharts && stockHoldings.length"
            v-model="holdingsFilter"
            :options="holdingsOptions"
            option-label="label"
            option-value="value"
            :allow-empty="false"
            size="small"
            aria-label="Filter family holdings"
          />
        </div>
        <DataTable
          v-if="loadCharts"
          :key="activeHoldingsFilter"
          :value="shownHoldings"
          data-key="securityId"
          class="holdings"
          size="small"
          :paginator="shownHoldings.length > 10"
          :rows="10"
          paginator-template="PrevPageLink CurrentPageReport NextPageLink"
          current-page-report-template="{currentPage} of {totalPages}"
        >
          <template #empty><span class="muted">No holdings to show.</span></template>
          <Column field="name" header="Holding">
            <template #body="{ data }">
              <div class="holding-name">
                <span>{{ data.name }}</span>
                <small>{{ data.assetClass }}</small>
                <span v-if="data.investorIds.length" class="holding-owners">{{
                  holdersLabel(data.investorIds)
                }}</span>
              </div>
            </template>
          </Column>
          <Column header="Value" class="num" header-class="num">
            <template #body="{ data }">
              <span v-if="data.value === null" class="muted">Unpriced</span>
              <template v-else>{{ formatInr(data.value) }}</template>
              <div v-if="data.returnPct !== null" class="holding-phone-return">
                <DeltaChip :percent="data.returnPct" :value="data.returnPct" size="sm" />
              </div>
            </template>
          </Column>
          <Column header="Return" class="num holding-return" header-class="num holding-return">
            <template #body="{ data }">
              <DeltaChip
                v-if="data.returnPct !== null"
                :percent="data.returnPct"
                :value="data.returnPct"
                size="sm"
              />
              <span v-else class="muted">—</span>
            </template>
          </Column>
        </DataTable>
        <div v-else class="table-placeholder" aria-hidden="true" />
      </article>

      <article id="family-members" class="span-5 card">
        <h2>Members</h2>
        <p class="muted member-count">
          {{ summary.investorCount }} investors · {{ summary.folioCount }} folios
        </p>
        <ul class="members">
          <li v-for="m in members" :key="m.id">
            <button type="button" class="member" @click="openInvestor(m.id)">
              <span class="member-name">{{ m.name }}</span>
              <span class="member-total">{{ formatInr(m.totalInr) }}</span>
              <i class="pi pi-angle-right" aria-hidden="true" />
            </button>
            <RouterLink
              class="member-review"
              :to="{ name: 'integrity', params: { investorId: m.id } }"
            >
              Review data integrity
            </RouterLink>
          </li>
          <li v-if="!members.length" class="muted empty">No investors in this family yet.</li>
        </ul>
      </article>
    </div>
    <Message severity="info" :closable="false" class="tax-note">
      Capital-gains worksheets are per investor. Open a member's portfolio to download theirs.
    </Message>
  </section>
</template>

<style scoped>
.family {
  padding: var(--fm-space-6);
  max-width: var(--fm-content-max);
  margin: 0 auto;
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: var(--fm-space-5);
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--fm-space-3);
}
.page-head h1 {
  margin: 0;
  font-size: 1.5rem;
  font-weight: 600;
}
.page-head .sub {
  margin: 0.15rem 0 0;
  color: var(--fm-text-muted);
}
.price-date {
  color: var(--fm-text-muted);
  font-size: 0.8125rem;
  text-underline-offset: 0.15em;
}
.muted {
  color: var(--fm-text-muted);
}

.bento {
  display: grid;
  /* minmax(0, …) so a track can shrink past its content's intrinsic width;
     the default `1fr` is `minmax(auto, 1fr)` and would force sideways scroll. */
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: var(--fm-space-5);
}
.span-4 {
  grid-column: span 4;
}
.span-5 {
  grid-column: span 5;
}
.span-7 {
  grid-column: span 7;
}
.span-8 {
  grid-column: span 8;
}

/* Every grid item must also opt out of the auto min-width floor. */
.bento > * {
  min-width: 0;
}

.card {
  padding: var(--fm-space-5);
  background: var(--fm-surface);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-xl);
  box-shadow: var(--fm-shadow-sm);
}
.card h2 {
  margin: 0 0 var(--fm-space-3);
  font-size: 1rem;
  font-weight: 600;
}
.chart-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--fm-space-3);
  margin-bottom: var(--fm-space-2);
}
.chart-head h2 {
  margin: 0;
  font-size: 0.6875rem;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--fm-text-muted);
}
.hero-value {
  margin: 0.25rem 0 0;
  font-size: 2.6rem;
  line-height: 1.04;
  font-weight: 700;
}
.hero-exact,
.hero-invested {
  font-size: 0.8125rem;
  margin: 0.3rem 0 0;
  color: var(--fm-text-muted);
}
.range-placeholder {
  display: block;
  width: 8.5rem;
  height: 2rem;
  border-radius: var(--fm-radius-sm);
  background: var(--fm-surface-raised);
}
.chart-placeholder {
  width: 100%;
  border-radius: var(--fm-radius-sm);
  background:
    linear-gradient(
      90deg,
      transparent 0,
      color-mix(in srgb, var(--fm-border-subtle) 32%, transparent) 50%,
      transparent 100%
    ),
    var(--fm-surface-raised);
}
.value-placeholder {
  height: 280px;
}
.chart-progress {
  margin: var(--fm-space-2) 0 0;
  font-size: 0.8125rem;
  color: var(--fm-text-muted);
}
.chart-progress .navs-link {
  color: var(--p-primary-color);
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
}
.chart-progress .navs-link:hover {
  text-decoration: underline;
}
.table-placeholder {
  height: 12rem;
  border-radius: var(--fm-radius-sm);
  background:
    linear-gradient(
      90deg,
      transparent 0,
      color-mix(in srgb, var(--fm-border-subtle) 32%, transparent) 50%,
      transparent 100%
    ),
    var(--fm-surface-raised);
}

.holding-name {
  display: flex;
  flex-direction: column;
}
.holdings-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--fm-space-2);
  margin-bottom: var(--fm-space-3);
}
.holdings-head h2 {
  margin: 0;
}
.holding-phone-return {
  display: none;
}
.holding-name small {
  color: var(--fm-text-muted);
  font-size: 0.6875rem;
  text-transform: uppercase;
  letter-spacing: 0.03em;
}
.holding-owners,
.member-count,
.member-review {
  color: var(--fm-text-muted);
  font-size: 0.8125rem;
}
.member-review {
  display: inline-block;
  padding: 0.375rem var(--fm-space-3);
  color: var(--p-primary-color);
}
:deep(.holdings .num) {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
/* On a narrow screen the table scrolls within its card rather than widening
   the page. */
:deep(.holdings .p-datatable-table-container) {
  overflow-x: auto;
}

.members {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--fm-space-2);
}
.member {
  width: 100%;
  display: flex;
  align-items: center;
  gap: var(--fm-space-3);
  padding: var(--fm-space-3);
  background: var(--fm-surface-raised);
  border: 1px solid var(--fm-border-subtle);
  border-radius: var(--fm-radius-md);
  font: inherit;
  cursor: pointer;
  text-align: left;
  transition: border-color var(--fm-dur-fast) var(--fm-ease);
}
.member:hover {
  border-color: var(--fm-verified);
}
.member-name {
  flex: 1;
  font-weight: 500;
}
.member-total {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.member .pi {
  color: var(--fm-text-subtle);
}
.empty {
  padding: var(--fm-space-2) 0;
}

@media (max-width: 1024px) {
  .span-4,
  .span-5,
  .span-7,
  .span-8 {
    grid-column: span 12;
  }
}
/* Phone: trim the chrome so content keeps the width. */
@media (max-width: 640px) {
  .family {
    padding: var(--fm-space-4);
    gap: var(--fm-space-4);
  }
  .bento {
    gap: var(--fm-space-4);
  }
  .card {
    padding: var(--fm-space-4);
  }
  .hero-value {
    font-size: 2.2rem;
  }
  .hero-range {
    width: 100%;
  }
  .hero-range :deep(.p-togglebutton) {
    flex: 1 1 0;
    min-width: 0;
    min-height: 44px;
    padding-inline: 0.125rem;
  }
  .hero-range :deep(.p-togglebutton-content) {
    padding-inline: 0.125rem;
  }
  .holdings-head :deep(.p-togglebutton) {
    min-height: 44px;
  }
  .holdings :deep(.holding-return) {
    display: none;
  }
  .holding-name,
  .member-name {
    overflow-wrap: anywhere;
  }
  .holding-phone-return {
    display: block;
    margin-top: 0.25rem;
  }
}
</style>
