import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import PrimeVue from 'primevue/config'
import ConfirmationService from 'primevue/confirmationservice'
import MultiSelect from 'primevue/multiselect'
import { api } from '@/api/client'
import InvestorsView from './InvestorsView.vue'

vi.mock('@/api/client', async (importActual) => {
  const actual = await importActual<typeof import('@/api/client')>()
  return { ...actual, api: { GET: vi.fn(), POST: vi.fn() } }
})

describe('creating a family from Investors', () => {
  let wrapper: VueWrapper

  beforeEach(async () => {
    vi.clearAllMocks()
    vi.mocked(api.GET).mockImplementation((path) => {
      const data =
        path === '/api/families/'
          ? [{ id: 1, name: 'Current family' }]
          : path === '/api/investors/'
            ? [
                { id: 10, name: 'Priya', family_id: 1 },
                { id: 20, name: 'Anil', family_id: null },
              ]
            : undefined
      return Promise.resolve({ data }) as never
    })
    vi.mocked(api.POST).mockResolvedValue({ data: { id: 2, name: 'New household' } } as never)

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/', component: InvestorsView }],
    })
    await router.push('/')
    vi.spyOn(router, 'push')
    wrapper = mount(InvestorsView, {
      global: {
        plugins: [createPinia(), router, PrimeVue, ConfirmationService],
        stubs: { teleport: true },
      },
    })
    await flushPromises()
  })

  afterEach(() => wrapper.unmount())

  function button(label: string) {
    const match = wrapper.findAll('button').find((control) => control.text() === label)
    if (!match) throw new Error(`Could not find the ${label} button`)
    return match
  }

  it('prefills the dialog from row checkboxes and warns about moving a member', async () => {
    await wrapper.get('input[aria-label="Select Priya"]').setValue(true)
    await wrapper.get('input[aria-label="Select Anil"]').setValue(true)
    expect(wrapper.vm.$router.push).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('2 selected')

    await button('Create family').trigger('click')
    expect(wrapper.getComponent(MultiSelect).props('modelValue')).toEqual([10, 20])
    expect(wrapper.text()).toContain('Priya will move from Current family.')

    await wrapper.get('#family-name').setValue('New household')
    await button('Create and move').trigger('click')
    await flushPromises()

    expect(api.POST).toHaveBeenCalledWith('/api/families/', {
      body: { name: 'New household', investor_ids: [10, 20] },
    })
    expect(wrapper.text()).not.toContain('2 selected')
  })

  it('offers existing investors when opened from New family directly', async () => {
    await button('New family').trigger('click')
    const picker = wrapper.getComponent(MultiSelect)
    expect(picker.props('modelValue')).toEqual([])
    expect(picker.props('options')).toEqual([
      { id: 10, name: 'Priya', familyId: 1, family: 'Current family' },
      { id: 20, name: 'Anil', familyId: null, family: null },
    ])

    await picker.trigger('click')
    const option = wrapper.findAll('[role="option"]').find((item) => item.text().includes('Anil'))
    if (!option) throw new Error('Could not find Anil in the investor picker')
    await option.trigger('click')
    await wrapper.get('#family-name').setValue('New household')
    await button('Create family').trigger('click')
    await flushPromises()

    expect(api.POST).toHaveBeenCalledWith('/api/families/', {
      body: { name: 'New household', investor_ids: [20] },
    })
  })
})
