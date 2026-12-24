import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { usePreferencesStore } from './preferences'

const apiFetchMock = vi.fn()

vi.mock('@/api/client', () => ({
  apiFetch: (...args: any[]) => apiFetchMock(...args),
}))

describe('usePreferencesStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    apiFetchMock.mockReset()
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('hydrates preferences from server without clobbering pending local edits', async () => {
    const store = usePreferencesStore()

    // User clicks share_group_by before server GET returns
    store.patch('energy', { share_group_by: 'device' })

    apiFetchMock.mockResolvedValueOnce({
      preferences: {
        energy: { share_group_by: 'room', filter_open: false, granularity: 'day' },
        analytics: { heatmap_filter_open: false, heatmap_role: 'temperature' },
        timeline: { filter_open: false, only_active_or_changed: true },
      },
    })

    await store.fetchFromServer(true)

    // Local dirty edit wins for share_group_by, while clean fields hydrate from server
    expect(store.energy.share_group_by).toBe('device')
    expect(store.energy.filter_open).toBe(false)
    expect(store.energy.granularity).toBe('day')
    expect(store.analytics.heatmap_filter_open).toBe(false)
    expect(store.analytics.heatmap_role).toBe('temperature')
    expect(store.timeline.filter_open).toBe(false)
    expect(store.timeline.only_active_or_changed).toBe(true)
  })

  it('coalesces rapid edits into a single debounced PATCH request', async () => {
    apiFetchMock.mockResolvedValue({ ok: true, preferences: {} })
    const store = usePreferencesStore()

    store.patch('energy', { filter_open: false })
    store.patch('energy', { share_group_by: 'device' })
    store.patch('analytics', { heatmap_filter_open: false })

    expect(apiFetchMock).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(300)

    expect(apiFetchMock).toHaveBeenCalledTimes(1)
    const [path, init] = apiFetchMock.mock.calls[0]
    expect(path).toBe('/system/preferences')
    expect(init.method).toBe('PATCH')
    expect(JSON.parse(init.body)).toEqual({
      preferences: {
        energy: { filter_open: false, share_group_by: 'device' },
        analytics: { heatmap_filter_open: false },
      },
    })
  })

  it('persists, clears, and hydrates chart_legends per chart without clobbering dirty edits', async () => {
    apiFetchMock.mockResolvedValue({ ok: true, preferences: {} })
    const store = usePreferencesStore()

    // User hides a series on chart A before server GET completes
    store.setChartHiddenKeys('dashboard:v1:chart-live-power', ['metric:10', 'metric:10'])
    expect(store.getChartHiddenKeys('dashboard:v1:chart-live-power')).toEqual(['metric:10'])

    apiFetchMock.mockResolvedValueOnce({
      preferences: {
        chart_legends: {
          'dashboard:v1:chart-live-power': ['metric:99'],
          'energy:bar': ['special:total_cost'],
        },
      },
    })

    await store.fetchFromServer(true)

    // Dirty local chart A wins, while clean chart B hydrates from server
    expect(store.getChartHiddenKeys('dashboard:v1:chart-live-power')).toEqual(['metric:10'])
    expect(store.getChartHiddenKeys('energy:bar')).toEqual(['special:total_cost'])

    // Clearing chart B sends null so backend removes the entry
    store.clearChartLegend('energy:bar')
    expect(store.getChartHiddenKeys('energy:bar')).toEqual([])

    await vi.advanceTimersByTimeAsync(300)
    const patchCall = apiFetchMock.mock.calls.find((c) => c[1]?.method === 'PATCH')
    expect(patchCall).toBeTruthy()
    expect(JSON.parse(patchCall![1].body)).toEqual({
      preferences: {
        chart_legends: {
          'dashboard:v1:chart-live-power': ['metric:10'],
          'energy:bar': null,
        },
      },
    })

    // Clearing by prefix removes matching dashboard widgets
    store.setChartHiddenKeys('dashboard:v2:w1', ['metric:1'])
    store.setChartHiddenKeys('dashboard:v2:w2', ['metric:2'])
    store.clearChartLegendsByPrefix('dashboard:v2:')
    expect(store.getChartHiddenKeys('dashboard:v2:w1')).toEqual([])
    expect(store.getChartHiddenKeys('dashboard:v2:w2')).toEqual([])
  })
})
