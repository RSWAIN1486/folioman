import { getCurrentScope, onScopeDispose, readonly, ref } from 'vue'
import { api } from '@/api/client'
import { useUiStore } from '@/stores/ui'

export function usePriceRefresh(reload: () => Promise<void>) {
  const ui = useUiStore()
  const refreshingPrices = ref(false)
  let active = true
  if (getCurrentScope())
    onScopeDispose(() => {
      active = false
    })

  async function refreshPrices(): Promise<boolean> {
    if (!active || refreshingPrices.value) return false
    refreshingPrices.value = true
    try {
      // Server refresh is account-wide, independent of the active dashboard or filter.
      const { data, error } = await api.POST('/api/navs/refresh', {})
      if (error || !data) throw new Error('refresh failed')
      if (!active) return true
      await reload()
      if (!active) return true
      if (data.errors > 0) {
        ui.notify({
          severity: 'warn',
          summary: 'Price refresh finished',
          detail: `${data.updated} updated, ${data.errors} feed errors.`,
        })
      } else if (data.updated > 0) {
        const skipped = data.skipped > 0 ? ` ${data.skipped} unchanged or without a feed.` : ''
        ui.notify({
          severity: 'success',
          summary: 'Prices refreshed',
          detail: `${data.updated} securities updated.${skipped}`,
        })
      } else {
        ui.notify({
          severity: 'info',
          summary: 'No new prices found',
          detail: 'No price updates were reported. Some securities may not have a live feed.',
        })
      }
      return true
    } catch {
      if (active)
        ui.notify({
          severity: 'error',
          summary: 'Refresh failed',
          detail: 'Could not fetch the latest prices right now.',
        })
      return false
    } finally {
      refreshingPrices.value = false
    }
  }

  return { refreshingPrices: readonly(refreshingPrices), refreshPrices }
}
