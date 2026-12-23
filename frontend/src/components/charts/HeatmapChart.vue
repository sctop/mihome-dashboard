<script setup lang="ts">
import { computed, ref } from 'vue'
import EChartBox from './EChartBox.vue'
import { useUiStore } from '@/stores/ui'
import { useViewport } from '@/composables/useViewport'

const props = withDefaults(
  defineProps<{
    dates: string[]
    hours: number[]
    cells: Array<[number, number, number]>
    min?: number
    max?: number
    minLock?: number | null
    maxLock?: number | null
    unit?: string
    loading?: boolean
  }>(),
  {
    min: 0,
    max: 100,
    minLock: null,
    maxLock: null,
    unit: 'W',
    loading: false,
  },
)

const ui = useUiStore()
const { isCompact } = useViewport()
const boxRef = ref<InstanceType<typeof EChartBox> | null>(null)

const option = computed(() => {
  const dark = ui.isDark
  const compact = isCompact.value
  const textColor = dark ? '#94A3B8' : '#64748B'

  const effMin =
    props.minLock !== null && props.minLock !== undefined && !Number.isNaN(Number(props.minLock))
      ? Number(props.minLock)
      : props.min
  const effMaxRaw =
    props.maxLock !== null && props.maxLock !== undefined && !Number.isNaN(Number(props.maxLock))
      ? Number(props.maxLock)
      : props.max
  const effMax = Math.max(effMaxRaw, effMin + 1)

  return {
    tooltip: {
      position: 'top',
      confine: true,
      backgroundColor: dark ? '#1A202E' : '#FFFFFF',
      borderColor: dark ? '#2A3448' : '#E2E8F0',
      textStyle: { color: dark ? '#F1F5F9' : '#0F172A', fontSize: compact ? 11 : 12 },
      formatter: (p: any) => {
        const [hr, dIdx, val] = p.value
        return `${props.dates[dIdx] || ''} ${String(hr).padStart(2, '0')}:00<br/><b>${val} ${props.unit}</b>`
      },
    },
    grid: {
      left: compact ? 4 : 10,
      right: compact ? 8 : 16,
      top: 8,
      bottom: compact ? 40 : 46,
      containLabel: true,
    },
    xAxis: {
      type: 'category',
      data: props.hours.map((h) => `${String(h).padStart(2, '0')}h`),
      axisLabel: {
        color: textColor,
        fontSize: compact ? 9 : 10,
        interval: compact ? 2 : 'auto',
        hideOverlap: true,
      },
      splitArea: { show: true },
    },
    yAxis: {
      type: 'category',
      data: props.dates,
      axisLabel: {
        color: textColor,
        fontSize: compact ? 10 : 11,
        formatter: (val: string) =>
          compact && /^\d{4}-\d{2}-\d{2}$/.test(val) ? val.slice(5) : val,
      },
      splitArea: { show: true },
    },
    visualMap: {
      min: effMin,
      max: effMax,
      calculable: !compact,
      orient: 'horizontal',
      left: 'center',
      bottom: 2,
      itemHeight: compact ? 110 : 140,
      itemWidth: 10,
      text: compact ? [`${effMax}`, `${effMin}`] : undefined,
      textGap: 8,
      textStyle: { color: textColor, fontSize: 10 },
      inRange: {
        color: dark
          ? ['#162032', '#1E3A5F', '#0EA5E9', '#F59E0B', '#FF6900']
          : ['#F1F5F9', '#BAE6FD', '#38BDF8', '#FBBF24', '#FF6900'],
      },
    },
    series: [
      {
        type: 'heatmap',
        data: props.cells,
        itemStyle: { borderRadius: compact ? 2 : 3, borderColor: dark ? '#12161F' : '#FFFFFF', borderWidth: compact ? 1 : 2 },
      },
    ],
  }
})

defineExpose({
  exportPng: (name?: string) => boxRef.value?.exportPng(name),
  getPngDataUrl: () => boxRef.value?.getPngDataUrl() ?? null,
})
</script>

<template>
  <EChartBox ref="boxRef" :option="option" :loading="loading" />
</template>
