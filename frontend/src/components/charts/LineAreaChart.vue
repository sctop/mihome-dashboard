<script setup lang="ts">
import { computed, ref } from 'vue'
import EChartBox from './EChartBox.vue'
import { useUiStore } from '@/stores/ui'
import type { TimeseriesSeries } from '@/types/api'

const props = withDefaults(
  defineProps<{
    series: TimeseriesSeries[]
    area?: boolean
    dualAxis?: boolean
    showZoom?: boolean
    lineStyleType?: 'smooth' | 'straight' | 'step'
    stacked?: boolean
    showMarkPoints?: boolean
    showAvgLine?: boolean
    thresholdValue?: number | null
    thresholdLabel?: string
    yMin?: number | null
    yMax?: number | null
    loading?: boolean
  }>(),
  {
    area: true,
    dualAxis: false,
    showZoom: true,
    lineStyleType: 'smooth',
    stacked: false,
    showMarkPoints: false,
    showAvgLine: false,
    thresholdValue: null,
    thresholdLabel: '警戒线',
    yMin: null,
    yMax: null,
    loading: false,
  },
)

const ui = useUiStore()
const boxRef = ref<InstanceType<typeof EChartBox> | null>(null)

const PALETTE = [
  '#FF6900',
  '#0EA5E9',
  '#10B981',
  '#8B5CF6',
  '#F59E0B',
  '#EC4899',
  '#06B6D4',
  '#EF4444',
]

const option = computed(() => {
  const dark = ui.isDark
  const textColor = dark ? '#94A3B8' : '#64748B'
  const gridColor = dark ? 'rgba(148,163,184,0.10)' : 'rgba(15,23,42,0.07)'

  // Detect distinct units when dualAxis is enabled
  const uniqueUnits = Array.from(new Set(props.series.map((s) => s.unit || ''))).slice(0, 2)
  const useDual = props.dualAxis && !props.stacked && uniqueUnits.length === 2

  const minOpt = props.yMin !== null && props.yMin !== undefined && !Number.isNaN(Number(props.yMin))
    ? Number(props.yMin)
    : undefined
  const maxOpt = props.yMax !== null && props.yMax !== undefined && !Number.isNaN(Number(props.yMax))
    ? Number(props.yMax)
    : undefined

  const yAxis = useDual
    ? uniqueUnits.map((u, idx) => ({
        type: 'value',
        name: u,
        min: idx === 0 ? minOpt : undefined,
        max: idx === 0 ? maxOpt : undefined,
        nameTextStyle: { color: textColor, fontSize: 11 },
        position: idx === 0 ? 'left' : 'right',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { show: idx === 0, lineStyle: { color: gridColor, type: 'dashed' } },
      }))
    : [
        {
          type: 'value',
          name: uniqueUnits[0] || '',
          min: minOpt,
          max: maxOpt,
          nameTextStyle: { color: textColor, fontSize: 11 },
          axisLabel: { color: textColor, fontSize: 11 },
          splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
        },
      ]

  const hasThreshold =
    props.thresholdValue !== null &&
    props.thresholdValue !== undefined &&
    !Number.isNaN(Number(props.thresholdValue))

  const echartsSeries = props.series.map((s, idx) => {
    const color = PALETTE[idx % PALETTE.length]
    const yIdx = useDual ? Math.max(0, uniqueUnits.indexOf(s.unit || '')) : 0
    const isStep = s.value_type === 'boolean' || s.value_type === 'enum' || props.lineStyleType === 'step'
    const smoothVal = isStep ? false : props.lineStyleType === 'straight' ? false : 0.25
    const wantArea = (props.area || props.stacked) && !s.is_comparison && !isStep && (props.stacked || props.series.length <= 6)

    const markLineData: any[] = []
    if (props.showAvgLine && !s.is_comparison && !props.stacked && idx < 2) {
      markLineData.push({
        type: 'average',
        name: '均值',
        lineStyle: { color, type: 'dotted', width: 1.2 },
        label: { formatter: '{c}', fontSize: 10, color },
      })
    }
    if (hasThreshold && idx === 0) {
      markLineData.push({
        yAxis: Number(props.thresholdValue),
        name: props.thresholdLabel || '警戒线',
        lineStyle: { color: '#EF4444', type: 'dashed', width: 1.5 },
        label: {
          formatter: `${props.thresholdLabel || '警戒线'} {c}`,
          position: 'insideEndTop',
          color: '#EF4444',
          fontSize: 10,
        },
      })
    }

    const markPoint =
      props.showMarkPoints && !s.is_comparison && !props.stacked && idx < 2
        ? {
            symbolSize: 34,
            label: { fontSize: 9, color: '#fff' },
            data: [
              { type: 'max', name: '峰值', itemStyle: { color } },
              { type: 'min', name: '谷值', itemStyle: { color: '#64748B' } },
            ],
          }
        : undefined

    return {
      name: s.name,
      type: 'line',
      yAxisIndex: yIdx,
      stack: props.stacked && !s.is_comparison ? 'total' : undefined,
      step: isStep ? 'end' : undefined,
      smooth: smoothVal,
      showSymbol: s.points.length <= 25,
      symbolSize: 4,
      lineStyle: {
        width: s.is_comparison ? 1.5 : 2,
        type: s.is_comparison ? 'dashed' : 'solid',
        color,
      },
      itemStyle: { color },
      areaStyle: wantArea
        ? {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: `${color}${props.stacked ? '45' : '30'}` },
                { offset: 1, color: `${color}05` },
              ],
            },
          }
        : undefined,
      markPoint,
      markLine: markLineData.length ? { silent: true, symbol: ['none', 'none'], data: markLineData } : undefined,
      data: s.points.map((p) => [p.ts, p.v]),
    }
  })

  return {
    animationDuration: 260,
    tooltip: {
      trigger: 'axis',
      backgroundColor: dark ? '#1A202E' : '#FFFFFF',
      borderColor: dark ? '#2A3448' : '#E2E8F0',
      textStyle: { color: dark ? '#F1F5F9' : '#0F172A', fontSize: 12 },
      axisPointer: { type: 'cross', lineStyle: { color: '#FF6900', width: 1, type: 'dashed' } },
    },
    legend: {
      type: 'scroll',
      top: 0,
      left: 0,
      textStyle: { color: textColor, fontSize: 11 },
      icon: 'roundRect',
      itemWidth: 10,
      itemHeight: 3,
    },
    grid: {
      left: 10,
      right: useDual ? 16 : 12,
      top: 34,
      bottom: props.showZoom ? 34 : 12,
      containLabel: true,
    },
    xAxis: {
      type: 'time',
      axisLine: { lineStyle: { color: gridColor } },
      axisLabel: { color: textColor, fontSize: 11 },
      splitLine: { show: false },
    },
    yAxis,
    dataZoom: props.showZoom
      ? [
          { type: 'inside', xAxisIndex: 0 },
          {
            type: 'slider',
            height: 16,
            bottom: 4,
            borderColor: 'transparent',
            backgroundColor: dark ? '#1A202E' : '#F1F5F9',
            fillerColor: 'rgba(255,105,0,0.18)',
            handleStyle: { color: '#FF6900', borderColor: '#FF6900' },
            textStyle: { color: textColor, fontSize: 10 },
          },
        ]
      : [{ type: 'inside', xAxisIndex: 0 }],
    series: echartsSeries,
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
