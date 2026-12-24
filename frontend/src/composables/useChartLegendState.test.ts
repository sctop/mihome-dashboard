import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ref } from 'vue'
import {
  buildLegendSelectedMap,
  computeNextHiddenKeys,
  useChartLegendState,
  type LegendItemRef,
} from './useChartLegendState'

vi.mock('@/api/client', () => ({
  apiFetch: vi.fn().mockResolvedValue({ ok: true, preferences: {} }),
}))

describe('chart legend state helpers', () => {
  it('preserves hidden keys for temporarily absent series when toggling visible items', () => {
    const previousHidden = ['metric:10', 'metric:20']
    const currentItems: LegendItemRef[] = [
      { key: 'metric:10', name: '客厅空调 · 功率' },
      { key: 'metric:30', name: '主机插座 · 功率' },
    ]
    // User re-enables metric:10 and hides metric:30 while metric:20 is filtered out by room
    const next = computeNextHiddenKeys(previousHidden, currentItems, {
      '客厅空调 · 功率': true,
      '主机插座 · 功率': false,
    })
    expect(next).toEqual(['metric:20', 'metric:30'])
  })

  it('ignores stale hidden keys and tracks renamed series by stable key', () => {
    const hidden = new Set(['metric:10', 'metric:deleted-999'])
    const items: LegendItemRef[] = [
      { key: 'metric:10', name: '重命名后的插座 · 功率' },
      { key: 'metric:11', name: '新设备 · 功率' },
    ]
    const selected = buildLegendSelectedMap(items, hidden)
    expect(selected).toEqual({
      '重命名后的插座 · 功率': false,
      '新设备 · 功率': true,
    })
  })
})

describe('useChartLegendState composable', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('syncs legend selection between inline and fullscreen instances sharing the same persistKey', () => {
    const items = ref<LegendItemRef[]>([
      { key: 'metric:1', name: 'A · 功率' },
      { key: 'metric:2', name: 'B · 功率' },
    ])

    const inlineChart = useChartLegendState(
      () => 'dashboard:v1:chart-live-power',
      () => items.value,
    )
    const fullscreenChart = useChartLegendState(
      () => 'dashboard:v1:chart-live-power',
      () => items.value,
    )

    inlineChart.handleLegendSelectChanged({
      selected: { 'A · 功率': false, 'B · 功率': true },
    })

    expect(inlineChart.legendSelected.value).toEqual({ 'A · 功率': false, 'B · 功率': true })
    expect(fullscreenChart.legendSelected.value).toEqual({ 'A · 功率': false, 'B · 功率': true })

    // Even when series refresh and device A gets renamed, it stays hidden
    items.value = [
      { key: 'metric:1', name: 'A新名称 · 功率' },
      { key: 'metric:2', name: 'B · 功率' },
      { key: 'metric:3', name: 'C新设备 · 功率' },
    ]
    expect(inlineChart.legendSelected.value).toEqual({
      'A新名称 · 功率': false,
      'B · 功率': true,
      'C新设备 · 功率': true,
    })
  })
})
