<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import Column from 'primevue/column'
import DataTable from 'primevue/datatable'
import Select from 'primevue/select'
import { api, unwrap, type Schemas } from '@/api/client'
import type { AllocationSlice } from '@/components/charts/AllocationDonut.vue'
import DeltaChip from '@/components/DeltaChip.vue'
import IntegrityBadge from '@/components/IntegrityBadge.vue'
import { useDashboard } from '@/composables/useDashboard'
import { useAssetClassSeries } from '@/composables/useAssetClassSeries'
import { useRosterStore } from '@/stores/roster'
import { useUiStore } from '@/stores/ui'
import { assetLabel, rampColor } from '@/utils/portfolio'
import {
  formatDate,
  formatInr,
  formatInrCompact,
  formatNav,
  formatPercent,
  formatUnits,
} from '@/utils/format'

const AllocationDonut = defineAsyncComponent(
  () => import('@/components/charts/AllocationDonut.vue'),
)
const PortfolioValueChart = defineAsyncComponent(
  () => import('@/components/charts/PortfolioValueChart.vue'),
)

const route = useRoute()
const router = useRouter()
const roster = useRosterStore()
const ui = useUiStore()

const investorId = computed(() => {
  const raw = route.params.investorId
  const n = Number(Array.isArray(raw) ? raw[0] : raw)
  return Number.isFinite(n) ? n : (ui.selectedInvestorId ?? 0)
})
const assetType = computed(() => String(route.params.assetType ?? ''))
const classLabel = computed(() => assetLabel(assetType.value))
const investorName = computed(() => roster.investorName(investorId.value) ?? 'Investor')

const { summary, loading, valueMarkers } = useDashboard(investorId)
const isMutualFunds = computed(() => assetType.value === 'mf')
const navPeaks = ref(new Map<number, Schemas['FundNavPeakOut']>())
const peakState = ref<'loading' | 'ready' | 'error'>('loading')
const showNavDetails = ref(false)
const sortField = ref('value')
const sortOrder = ref<number | undefined>(-1)
const sortOptions = computed(() => [
  { label: 'Holding', value: 'name' },
  { label: 'Quantity', value: 'units' },
  { label: 'Value', value: 'value' },
  ...(isMutualFunds.value ? [{ label: 'NAV vs peak', value: 'belowPeak' }] : []),
  { label: 'Return', value: 'returnPct' },
])

watch(assetType, () => {
  if (sortField.value === 'belowPeak') {
    sortField.value = 'value'
    sortOrder.value = -1
  }
})

watch(
  [investorId, isMutualFunds],
  async ([id, isMf], _, onCleanup) => {
    navPeaks.value = new Map()
    peakState.value = 'loading'
    if (!isMf || !id) return
    const controller = new AbortController()
    onCleanup(() => controller.abort())
    try {
      const peaks = unwrap(
        await api.GET('/api/investors/{investor_id}/fund-nav-peaks', {
          params: { path: { investor_id: id } },
          signal: controller.signal,
        }),
        'Could not load NAV comparisons',
      )
      if (controller.signal.aborted) return
      navPeaks.value = new Map(peaks.map((peak) => [peak.security_id, peak]))
      peakState.value = 'ready'
    } catch {
      if (!controller.signal.aborted) peakState.value = 'error'
    }
  },
  { immediate: true },
)

// Holdings of this asset class only.
const holdings = computed(() =>
  summary.value.holdings
    .filter((h) => h.securityType === assetType.value)
    .sort((a, b) => b.value - a.value),
)
const securityIds = computed(() => holdings.value.map((h) => h.securityId))
const classMarkers = computed(() => {
  const ids = new Set(securityIds.value)
  return valueMarkers.value.filter((marker) => ids.has(marker.securityId))
})

// Class totals from the holdings (cost basis present only where known).
const totals = computed(() => {
  const value = holdings.value.reduce((s, h) => s + h.value, 0)
  const withCost = holdings.value.filter((h) => h.invested != null)
  const invested = withCost.reduce((s, h) => s + (h.invested ?? 0), 0)
  const gain = withCost.length ? withCost.reduce((s, h) => s + (h.gain ?? 0), 0) : null
  return {
    value,
    invested,
    gain,
    returnPct: gain != null && invested > 0 ? (gain / invested) * 100 : null,
  }
})

const securities = computed(() =>
  holdings.value.map((holding, i) => {
    const peak = navPeaks.value.get(holding.securityId)
    return {
      ...holding,
      sliceColor: rampColor(i),
      weight: totals.value.value ? (holding.value / totals.value.value) * 100 : 0,
      peak,
      belowPeak: peak ? Number(peak.below_peak_pct) : null,
    }
  }),
)

const slices = computed<AllocationSlice[]>(() =>
  securities.value.map(({ name, value, sliceColor }) => ({ name, value, color: sliceColor })),
)
function peakLabel(belowPeak: number): string {
  if (belowPeak === 0) return 'At peak'
  if (belowPeak < 0.01) return '<0.01%'
  return formatPercent(belowPeak, false)
}

const { series } = useAssetClassSeries(investorId, securityIds)

function openScheme(securityId: number): void {
  void router.push({ name: 'scheme-detail', params: { investorId: investorId.value, securityId } })
}
// Quantity: a plain count — integers as-is, decimals only when fractional (so a
// 112-share lot reads "112", a 4,679.046-unit fund keeps its precision).
function qty(units: number): string {
  if (!units) return '—'
  return Number.isInteger(units) ? new Intl.NumberFormat('en-IN').format(units) : formatUnits(units)
}
</script>

<template>
  <section class="asset-page" :class="{ 'is-loading': loading }">
    <header class="page-head">
      <RouterLink class="back" :to="{ name: 'dashboard', params: { investorId } }">
        <i class="pi pi-arrow-left" aria-hidden="true" /> Dashboard
      </RouterLink>
      <h1>{{ classLabel }}</h1>
      <p class="sub">{{ investorName }} · {{ holdings.length }} holdings</p>
    </header>

    <!-- Hero: class value + the class's value-over-time as the main card. -->
    <article class="card hero">
      <div class="hero-head">
        <div class="hero-net">
          <p class="eyebrow">{{ classLabel }} value</p>
          <p class="hero-value">{{ formatInrCompact(totals.value) }}</p>
          <p class="hero-exact">{{ formatInr(totals.value) }}</p>
          <p class="hero-invested">
            Invested {{ formatInrCompact(totals.invested) }}
            <DeltaChip
              v-if="totals.returnPct !== null"
              class="hero-delta"
              :amount="totals.gain ?? undefined"
              :percent="totals.returnPct"
              :value="totals.gain ?? undefined"
              size="sm"
              compact
            />
          </p>
        </div>
      </div>

      <PortfolioValueChart
        v-if="series.length"
        :data="series"
        :markers="classMarkers"
        granularity="monthly"
        :window="null"
      />
      <p v-else class="chart-progress">
        No day-wise history for this class yet — snapshot holdings count toward value but not the
        trend.
      </p>
    </article>

    <div class="composition-layout">
      <article class="card">
        <h2>Composition</h2>
        <AllocationDonut
          v-if="slices.length"
          hide-legend
          :data="slices"
          :center-label="formatInrCompact(totals.value)"
        />
        <p v-else class="muted">No holdings.</p>
      </article>

      <article class="card">
        <div class="securities-head">
          <h2>Securities</h2>
          <div v-if="holdings.length" class="securities-controls">
            <Button
              v-if="isMutualFunds"
              type="button"
              :label="showNavDetails ? 'Hide NAV details' : 'Show NAV details'"
              :icon="showNavDetails ? 'pi pi-chevron-up' : 'pi pi-chevron-down'"
              :aria-expanded="showNavDetails"
              severity="secondary"
              text
              size="small"
              @click="showNavDetails = !showNavDetails"
            />
            <div class="phone-sort">
              <Select
                v-model="sortField"
                :options="sortOptions"
                option-label="label"
                option-value="value"
                aria-label="Sort securities by"
                size="small"
              />
              <Button
                type="button"
                :icon="sortOrder === 1 ? 'pi pi-sort-amount-up-alt' : 'pi pi-sort-amount-down'"
                :aria-label="sortOrder === 1 ? 'Sort descending' : 'Sort ascending'"
                severity="secondary"
                outlined
                size="small"
                @click="sortOrder = sortOrder === 1 ? -1 : 1"
              />
            </div>
          </div>
        </div>
        <p v-if="isMutualFunds && holdings.length" class="table-note">
          Compare your current fund weights and NAVs. Distance from the highest NAV on file
          describes past prices, not expected returns.
          <span v-if="peakState === 'loading'" role="status">Loading NAV history…</span>
          <span v-else-if="peakState === 'error'" role="status">NAV comparison unavailable.</span>
        </p>
        <DataTable
          v-model:sort-field="sortField"
          v-model:sort-order="sortOrder"
          :value="securities"
          :default-sort-order="-1"
          :null-sort-order="1"
          data-key="securityId"
          size="small"
          class="securities clickable-rows"
          @row-click="(e) => openScheme(e.data.securityId)"
        >
          <Column field="name" header="Holding" sortable>
            <template #body="{ data }">
              <div class="holding-label">
                <span class="swatch" :style="{ background: data.sliceColor }" aria-hidden="true" />
                <RouterLink
                  class="h-name"
                  :to="{
                    name: 'scheme-detail',
                    params: { investorId, securityId: data.securityId },
                  }"
                  @click.stop
                  >{{ data.name }}</RouterLink
                >
              </div>
              <span class="holding-phone-detail">
                <span class="muted">{{ qty(data.units) }} units</span>
                <IntegrityBadge :status="data.integrity" size="sm" />
                <span v-if="isMutualFunds && data.belowPeak !== null" class="phone-peak">
                  <strong
                    class="peak-status"
                    :class="data.belowPeak === 0 ? 'at-peak' : 'below-peak'"
                    :aria-label="
                      data.belowPeak === 0 ? 'At peak' : peakLabel(data.belowPeak) + ' below peak'
                    "
                  >
                    <i
                      :class="data.belowPeak === 0 ? 'pi pi-arrow-up' : 'pi pi-arrow-down'"
                      aria-hidden="true"
                    />
                    {{ peakLabel(data.belowPeak) }}
                  </strong>
                  <template v-if="showNavDetails">
                    <small class="nav-detail"
                      >Latest: ₹{{ formatNav(data.peak.latest_nav) }} ·
                      {{ formatDate(data.peak.latest_date) }}</small
                    >
                    <small class="nav-detail"
                      >Peak: ₹{{ formatNav(data.peak.peak_nav) }} ·
                      {{ formatDate(data.peak.peak_date) }}</small
                    >
                    <small class="nav-detail"
                      >History from {{ formatDate(data.peak.first_date) }}</small
                    >
                  </template>
                </span>
              </span>
            </template>
          </Column>
          <Column
            field="units"
            header="Quantity"
            sortable
            class="num secondary-col"
            header-class="num secondary-col"
          >
            <template #body="{ data }">{{ qty(data.units) }}</template>
          </Column>
          <Column field="value" header="Value (% of class)" sortable class="num" header-class="num">
            <template #body="{ data }">
              <span class="value-with-weight">
                <span>{{ formatInr(data.value) }}</span>
                <small class="weight">({{ data.weight.toFixed(1) }}%)</small>
              </span>
              <span v-if="data.returnPct !== null" class="holding-phone-detail phone-return">
                <DeltaChip :percent="data.returnPct" :value="data.returnPct" size="sm" />
              </span>
            </template>
          </Column>
          <Column
            v-if="isMutualFunds"
            field="belowPeak"
            header="NAV vs peak"
            sortable
            class="num secondary-col"
            header-class="num secondary-col"
          >
            <template #body="{ data }">
              <template v-if="data.belowPeak !== null">
                <strong
                  class="peak-status"
                  :class="data.belowPeak === 0 ? 'at-peak' : 'below-peak'"
                  :aria-label="
                    data.belowPeak === 0 ? 'At peak' : peakLabel(data.belowPeak) + ' below peak'
                  "
                >
                  <i
                    :class="data.belowPeak === 0 ? 'pi pi-arrow-up' : 'pi pi-arrow-down'"
                    aria-hidden="true"
                  />
                  {{ peakLabel(data.belowPeak) }}
                </strong>
                <template v-if="showNavDetails">
                  <small class="nav-detail"
                    >Latest: ₹{{ formatNav(data.peak.latest_nav) }} ·
                    {{ formatDate(data.peak.latest_date) }}</small
                  >
                  <small class="nav-detail"
                    >Peak: ₹{{ formatNav(data.peak.peak_nav) }} ·
                    {{ formatDate(data.peak.peak_date) }}</small
                  >
                  <small class="nav-detail"
                    >History from {{ formatDate(data.peak.first_date) }}</small
                  >
                </template>
              </template>
              <span v-else class="muted">{{ peakState === 'ready' ? 'No comparison' : '—' }}</span>
            </template>
          </Column>
          <Column
            field="returnPct"
            header="Return"
            sortable
            class="num secondary-col"
            header-class="num secondary-col"
          >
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
          <Column header="Integrity" class="secondary-col" header-class="secondary-col">
            <template #body="{ data }"
              ><IntegrityBadge :status="data.integrity" size="sm"
            /></template>
          </Column>
        </DataTable>
      </article>
    </div>
  </section>
</template>

<style scoped>
.asset-page {
  padding: var(--fm-space-6);
  max-width: var(--fm-content-max);
  margin: 0 auto;
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: var(--fm-space-5);
}
.page-head h1 {
  margin: 0.4rem 0 0;
  font-size: 1.5rem;
  font-weight: 600;
}
.page-head .sub {
  margin: 0.15rem 0 0;
  color: var(--fm-text-muted);
}
.back {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  color: var(--fm-text-muted);
  text-decoration: none;
  font-size: 0.8125rem;
}
.back:hover {
  color: var(--fm-text);
}
.back .pi {
  font-size: 0.75rem;
}

.composition-layout {
  display: grid;
  grid-template-columns: minmax(13rem, 1fr) minmax(0, 4fr);
  gap: var(--fm-space-5);
  align-items: start;
}
.composition-layout > * {
  min-width: 0;
}
.holding-label {
  display: flex;
  align-items: baseline;
  gap: 0.45rem;
}
.swatch {
  width: 0.55rem;
  height: 0.55rem;
  border-radius: 3px;
  flex: none;
}
.weight,
.nav-detail {
  color: var(--fm-text-muted);
  font-size: 0.75rem;
}
.nav-detail {
  display: block;
}
.peak-status {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  white-space: nowrap;
}
.peak-status i {
  font-size: 0.75em;
}
.peak-status.at-peak {
  color: var(--fm-gain);
}
.peak-status.below-peak {
  color: var(--fm-loss);
}
.value-with-weight {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: flex-end;
  gap: 0 0.35rem;
  white-space: nowrap;
}
.table-note {
  margin: 0 0 var(--fm-space-3);
  color: var(--fm-text-muted);
  font-size: 0.8125rem;
  line-height: 1.45;
}
.securities-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.25rem 0.75rem;
  margin-bottom: var(--fm-space-3);
}
.securities-head h2 {
  margin: 0;
}
.securities-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
}
.phone-sort {
  display: none;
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

.eyebrow {
  margin: 0;
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--fm-text-muted);
}
.hero-head {
  margin-bottom: var(--fm-space-3);
}
.hero-value {
  margin: 0.25rem 0 0;
  font-size: 2.6rem;
  line-height: 1.04;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.01em;
}
.hero-exact {
  margin: 0.25rem 0 0;
  font-size: 0.8125rem;
  color: var(--fm-text-subtle);
  font-variant-numeric: tabular-nums;
}
.hero-invested {
  margin: 0.35rem 0 0;
  font-size: 0.8125rem;
  color: var(--fm-text-muted);
  display: flex;
  align-items: center;
  gap: 0.6rem;
}

.chart-progress {
  margin: var(--fm-space-2) 0 0;
  font-size: 0.8125rem;
  color: var(--fm-text-muted);
}
.h-name {
  font-weight: 500;
}
.muted {
  color: var(--fm-text-muted);
}

/* Blur figures while the class data loads, so momentary zeros read as loading. */
.asset-page.is-loading .hero-net,
.asset-page.is-loading .securities {
  filter: blur(7px);
  pointer-events: none;
  user-select: none;
  animation: data-pulse 1.1s ease-in-out infinite;
}
@keyframes data-pulse {
  0%,
  100% {
    opacity: 0.5;
  }
  50% {
    opacity: 0.72;
  }
}
@media (prefers-reduced-motion: reduce) {
  .asset-page.is-loading .hero-net,
  .asset-page.is-loading .securities {
    animation: none;
    opacity: 0.55;
  }
}
:deep(.securities .num) {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
/* PrimeVue wraps the header label in a flex container, so text-align alone won't
   right-align it — push the header content to match the right-aligned cells. */
:deep(.securities th.num .p-datatable-column-header-content),
:deep(.securities th.num .p-column-header-content) {
  justify-content: flex-end;
}
:deep(.securities .p-datatable-table-container) {
  overflow-x: auto;
}
:deep(.clickable-rows .p-datatable-tbody > tr) {
  cursor: pointer;
}
.h-name {
  color: inherit;
  text-decoration: none;
}
.h-name:hover,
.h-name:focus-visible {
  color: var(--p-primary-color);
  text-decoration: underline;
}
.holding-phone-detail {
  display: none;
}

@media (max-width: 1024px) {
  .composition-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 640px) {
  .phone-sort {
    display: inline-flex;
    gap: 0.3rem;
  }
  .asset-page {
    padding: var(--fm-space-4);
    gap: var(--fm-space-4);
  }
  .card {
    padding: var(--fm-space-4);
  }
  .securities :deep(.secondary-col) {
    display: none;
  }
  .h-name {
    overflow-wrap: anywhere;
  }
  .holding-phone-detail {
    display: flex;
    align-items: flex-start;
    flex-direction: column;
    margin-top: 0.25rem;
    gap: 0.25rem;
    font-size: 0.75rem;
  }
  .phone-return {
    align-items: flex-end;
  }
  .securities :deep(.num) {
    white-space: nowrap;
  }
}
</style>
