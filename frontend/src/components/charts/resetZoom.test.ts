import { flushPromises, shallowMount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import NavHistoryChart from './NavHistoryChart.vue'
import PortfolioValueChart from './PortfolioValueChart.vue'

const { dispatchAction } = vi.hoisted(() => ({ dispatchAction: vi.fn() }))

vi.mock('vue-echarts', () => ({
  default: { name: 'VChart', methods: { dispatchAction }, template: '<div />' },
}))

const dates = ['2024-01-01', '2025-01-01', '2026-01-01']
const valueData = dates.map((date) => ({ date, current: 10, invested: 8 }))
const navData = dates.map((date) => ({ date, nav: 10 }))
const mountOptions = () => ({
  global: { plugins: [createPinia()], stubs: { VChart: false } },
})

describe('Reset zoom', () => {
  beforeEach(() => dispatchAction.mockClear())

  it('restores the active value preset, then the full range when All is selected', async () => {
    const chart = shallowMount(PortfolioValueChart, {
      ...mountOptions(),
      props: { data: valueData, window: { from: dates[1], to: dates[2] } },
    })
    await flushPromises()
    await chart.getComponent({ name: 'Button' }).trigger('click')
    expect(dispatchAction).toHaveBeenLastCalledWith({ type: 'dataZoom', start: 50, end: 100 })

    await chart.setProps({ window: null })
    await chart.getComponent({ name: 'Button' }).trigger('click')
    expect(dispatchAction).toHaveBeenLastCalledWith({ type: 'dataZoom', start: 0, end: 100 })
  })

  it('restores the full NAV history', async () => {
    const chart = shallowMount(NavHistoryChart, { ...mountOptions(), props: { data: navData } })
    await flushPromises()
    await chart.getComponent({ name: 'Button' }).trigger('click')
    expect(dispatchAction).toHaveBeenCalledWith({ type: 'dataZoom', start: 0, end: 100 })
  })

  it('omits the reset control on non-zoomable charts', () => {
    const chart = shallowMount(NavHistoryChart, {
      ...mountOptions(),
      props: { data: navData, zoomable: false },
    })
    expect(chart.findComponent({ name: 'Button' }).exists()).toBe(false)
  })
})
