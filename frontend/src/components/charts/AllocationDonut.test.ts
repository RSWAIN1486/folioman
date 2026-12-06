import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import AllocationDonut from './AllocationDonut.vue'

vi.mock('vue-echarts', () => ({
  default: { name: 'VChart', props: ['option'], template: '<div />' },
}))
vi.mock('@/charts/echarts', () => ({}))

it('sizes a loss slice by magnitude but displays its original negative amount', () => {
  const wrapper = mount(AllocationDonut, {
    props: {
      data: [
        { name: '2024', value: 200 },
        { name: '2025', value: -500 },
      ],
      centerCaption: 'Net return',
      centerLabel: '-₹300',
    },
    global: { plugins: [createPinia()] },
  })
  const option = wrapper.getComponent({ name: 'VChart' }).props('option') as {
    series: { data: { name: string; value: number }[] }[]
    tooltip: { valueFormatter: (value: number, dataIndex: number) => string }
  }
  expect(option.series[0].data[1]).toMatchObject({ name: '2025 (loss)', value: 500 })
  expect(option.tooltip.valueFormatter(500, 1)).toBe('-₹500')
  expect(wrapper.get('.center').text()).toBe('Net return-₹300')
  wrapper.unmount()
})

it('labels negative investment as a net withdrawal, not a loss', () => {
  const wrapper = mount(AllocationDonut, {
    props: {
      data: [{ name: '2025', value: -500 }],
      negativeSliceLabel: 'net withdrawal',
    },
    global: { plugins: [createPinia()] },
  })
  const option = wrapper.getComponent({ name: 'VChart' }).props('option') as {
    series: { data: { name: string; value: number }[] }[]
  }
  expect(option.series[0].data[0]).toMatchObject({ name: '2025 (net withdrawal)', value: 500 })
  wrapper.unmount()
})
