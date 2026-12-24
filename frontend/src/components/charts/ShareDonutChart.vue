<script setup lang="ts">
import { computed, ref } from 'vue'
import EChartBox from './EChartBox.vue'
import { useUiStore } from '@/stores/ui'
import { useViewport } from '@/composables/useViewport'
import { useChartLegendState, type LegendItemRef } from '@/composables/useChartLegendState'

export interface ShareChartItem {
  name: string
  value: number
  pct?: number
  unit?: string
  device_id?: string | null
  room_id?: string | null
  home_id?: string | null
  is_other?: boolean
}

const props = withDefaults(
  defineProps<{
    items: ShareChartItem[]
    persistKey?: string
    unit?: string
    totalLabel?: string
    chartStyle?: 'donut' | 'pie' | 'bar_rank'
    loading?: boolean
  }>(),
  {
    persistKey: undefined,
    unit: 'kWh',
    totalLabel: '总计',
    chartStyle: 'donut',
    loading: false,
  },
)

const emit = defineEmits<{
  select: [item: ShareChartItem]
}>()

const ui = useUiStore()
const { isCompact, isNarrow } = useViewport()
const boxRef = ref<InstanceType<typeof EChartBox> | null>(null)
const COLORS = ['#FF6900', '#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#EC4899', '#14B8A6', '#64748B']

function shareItemKey(item: ShareChartItem): string {
  if (item.is_other) return 'special:other'
  if (item.device_id) return `device:${item.device_id}`
  if (item.room_id) return `room:${item.room_id}`
  if (item.home_id) return `home:${item.home_id}`
  return `name:${item.name}`
}

const legendItems = computed<LegendItemRef[]>(() =>
  props.items.map((item) => ({
    key: shareItemKey(item),
    name: item.name,
  })),
)

const { hiddenKeySet, legendSelected, handleLegendSelectChanged } = useChartLegendState(
  () => props.persistKey,
  () => legendItems.value,
)

function fmtCompactVal(v: number): string {
  const n = Number(v || 0)
  if (Math.abs(n) >= 100) return n.toFixed(1)
  if (Math.abs(n) >= 10) return n.toFixed(2)
  return Number(n.toFixed(2)).toString()
}

const option = computed(() => {
  const dark = ui.isDark
  const compact = isCompact.value
  const narrow = isNarrow.value
  const textColor = dark ? '#94A3B8' : '#64748B'
  const gridColor = dark ? 'rgba(148,163,184,0.10)' : 'rgba(15,23,42,0.07)'
  const total = props.items.reduce(
    (acc, i) => (hiddenKeySet.value.has(shareItemKey(i)) ? acc : acc + (i.value || 0)),
    0,
  )

  if (props.chartStyle === 'bar_rank') {
    const rev = [...props.items].reverse()
    return {
      tooltip: {
        trigger: 'axis',
        confine: true,
        axisPointer: { type: 'shadow' },
        backgroundColor: dark ? '#1A202E' : '#FFFFFF',
        borderColor: dark ? '#2A3448' : '#E2E8F0',
        textStyle: { color: dark ? '#F1F5F9' : '#0F172A', fontSize: compact ? 11 : 12 },
        formatter: (params: any) => {
          const p = Array.isArray(params) ? params[0] : params
          const item = rev[p.dataIndex]
          if (!item) return ''
          return `${item.name}: <b>${item.value} ${props.unit}</b> (${item.pct ?? 0}%)`
        },
      },
      grid: {
        left: compact ? 4 : 8,
        right: narrow ? 78 : compact ? 84 : 88,
        top: 10,
        bottom: 10,
        containLabel: true,
      },
      xAxis: {
        type: 'value',
        splitNumber: narrow ? 3 : 4,
        axisLabel: { color: textColor, fontSize: 10, hideOverlap: true },
        splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
      },
      yAxis: {
        type: 'category',
        data: rev.map((i) => i.name),
        axisLabel: {
          color: textColor,
          fontSize: compact ? 10 : 11,
          width: narrow ? 68 : compact ? 82 : 95,
          overflow: 'truncate',
        },
        axisLine: { lineStyle: { color: gridColor } },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 18,
          data: rev.map((i, idx) => ({
            value: i.value,
            rawItem: i,
            itemStyle: {
              color: COLORS[(rev.length - 1 - idx) % COLORS.length],
              borderRadius: [0, 4, 4, 0],
            },
          })),
          label: {
            show: true,
            position: 'right',
            distance: 4,
            color: textColor,
            fontSize: 10,
            formatter: (p: any) => {
              const item = rev[p.dataIndex]
              return item ? `${fmtCompactVal(item.value)} (${item.pct ?? 0}%)` : ''
            },
          },
        },
      ],
    }
  }

  const isPie = props.chartStyle === 'pie'
  return {
    animationDuration: 260,
    animationDurationUpdate: 180,
    color: COLORS,
    tooltip: {
      trigger: 'item',
      confine: true,
      backgroundColor: dark ? '#1A202E' : '#FFFFFF',
      borderColor: dark ? '#2A3448' : '#E2E8F0',
      textStyle: { color: dark ? '#F1F5F9' : '#0F172A', fontSize: compact ? 11 : 12 },
      formatter: `{b}: <b>{c} ${props.unit}</b> ({d}%)`,
    },
    legend: {
      type: 'scroll',
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      selected: legendSelected.value,
      inactiveColor: dark ? '#475569' : '#CBD5E1',
      inactiveBorderColor: dark ? '#334155' : '#CBD5E1',
      textStyle: { color: textColor, fontSize: compact ? 10 : 11 },
      pageTextStyle: { color: textColor, fontSize: 10 },
      pageIconSize: 11,
      itemWidth: 10,
      itemHeight: 10,
    },
    title: isPie
      ? undefined
      : {
          text: `${total.toFixed(2)}`,
          subtext: `${props.unit} · ${props.totalLabel}`,
          left: 'center',
          top: '38%',
          textStyle: {
            color: dark ? '#F1F5F9' : '#0F172A',
            fontSize: compact ? 16 : 18,
            fontWeight: 600,
            fontFamily: 'JetBrains Mono, monospace',
          },
          subtextStyle: { color: textColor, fontSize: compact ? 10 : 11 },
        },
    series: [
      {
        id: 'share-pie',
        type: 'pie',
        radius: isPie ? '66%' : ['52%', '72%'],
        center: ['50%', '45%'],
        avoidLabelOverlap: true,
        itemStyle: {
          borderRadius: 4,
          borderColor: dark ? '#12161F' : '#FFFFFF',
          borderWidth: 2,
        },
        label: { show: false },
        data: props.items.map((i) => ({ name: i.name, value: i.value, rawItem: i })),
      },
    ],
  }
})

function handleChartClick(params: any) {
  const item: ShareChartItem | undefined = params?.data?.rawItem
  if (item && !item.is_other) {
    emit('select', item)
  }
}

defineExpose({
  exportPng: (name?: string) => boxRef.value?.exportPng(name),
  getPngDataUrl: () => boxRef.value?.getPngDataUrl() ?? null,
})
</script>

<template>
  <EChartBox
    :key="chartStyle"
    ref="boxRef"
    :option="option"
    :loading="loading"
    @chart-click="handleChartClick"
    @legend-select-changed="handleLegendSelectChanged"
  />
</template>
