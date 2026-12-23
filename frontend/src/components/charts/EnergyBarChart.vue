<script setup lang="ts">
import { computed, ref } from 'vue'
import EChartBox from './EChartBox.vue'
import { useUiStore } from '@/stores/ui'
import { useViewport } from '@/composables/useViewport'

const props = withDefaults(
  defineProps<{
    buckets: string[]
    devices: Array<{ device_name: string; series: number[] }>
    totalKwhSeries?: number[]
    totalCostSeries?: number[]
    currencySymbol?: string
    stacked?: boolean
    stackMode?: 'device_stack' | 'device_group' | 'total_only'
    displayMode?: 'both' | 'kwh_only' | 'cost_only'
    showValues?: boolean
    maxDevices?: number
    loading?: boolean
  }>(),
  {
    currencySymbol: '¥',
    stacked: true,
    stackMode: 'device_stack',
    displayMode: 'both',
    showValues: false,
    maxDevices: 7,
    loading: false,
  },
)

const ui = useUiStore()
const { isCompact } = useViewport()
const boxRef = ref<InstanceType<typeof EChartBox> | null>(null)
const COLORS = ['#FF6900', '#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#EC4899', '#14B8A6', '#64748B']

const option = computed(() => {
  const dark = ui.isDark
  const compact = isCompact.value
  const fontSize = compact ? 10 : 11
  const textColor = dark ? '#94A3B8' : '#64748B'
  const gridColor = dark ? 'rgba(148,163,184,0.10)' : 'rgba(15,23,42,0.07)'

  const effStackMode = props.stackMode || (props.stacked ? 'device_stack' : 'device_group')
  const mode = props.displayMode || 'both'
  const barSeries: any[] = []

  if (mode === 'cost_only') {
    barSeries.push({
      name: `预估电费 (${props.currencySymbol})`,
      type: 'bar',
      barMaxWidth: 28,
      itemStyle: { color: '#F59E0B', borderRadius: [4, 4, 0, 0] },
      label: props.showValues
        ? {
            show: true,
            position: 'top',
            fontSize: 10,
            color: textColor,
            formatter: (p: any) => (p.value > 0 ? `${props.currencySymbol}${Number(p.value).toFixed(2)}` : ''),
          }
        : undefined,
      data: props.totalCostSeries || [],
    })
  } else {
    if (effStackMode === 'total_only') {
      const totals =
        props.totalKwhSeries && props.totalKwhSeries.length
          ? props.totalKwhSeries
          : props.buckets.map((_, i) =>
              Number(props.devices.reduce((acc, d) => acc + (d.series[i] || 0), 0).toFixed(4)),
            )
      barSeries.push({
        name: '总耗电量 (kWh)',
        type: 'bar',
        barMaxWidth: 28,
        itemStyle: { color: '#FF6900', borderRadius: [4, 4, 0, 0] },
        label: props.showValues
          ? {
              show: true,
              position: 'top',
              fontSize: 10,
              color: textColor,
              formatter: (p: any) => (p.value > 0 ? Number(p.value).toFixed(2) : ''),
            }
          : undefined,
        data: totals,
      })
    } else {
      const cap = Math.max(1, props.maxDevices || 7)
      const shown = props.devices.slice(0, cap)
      const overflow = props.devices.slice(cap)
      const list = [...shown]
      if (overflow.length > 0) {
        const otherSeries = props.buckets.map((_, i) =>
          Number(overflow.reduce((acc, d) => acc + (d.series[i] || 0), 0).toFixed(4)),
        )
        list.push({ device_name: `其他 (${overflow.length}台)`, series: otherSeries })
      }
      const isStacked = effStackMode === 'device_stack'
      list.forEach((d, idx) => {
        const isLast = idx === list.length - 1
        barSeries.push({
          name: d.device_name,
          type: 'bar',
          stack: isStacked ? 'kwh' : undefined,
          barMaxWidth: 26,
          itemStyle: {
            color: COLORS[idx % COLORS.length],
            borderRadius: isStacked ? (isLast ? [3, 3, 0, 0] : [0, 0, 0, 0]) : [4, 4, 0, 0],
          },
          label:
            props.showValues && (!isStacked || isLast)
              ? {
                  show: true,
                  position: 'top',
                  fontSize: 10,
                  color: textColor,
                  formatter: (p: any) => {
                    if (isStacked) {
                      const sum = list.reduce((acc, dev) => acc + (dev.series[p.dataIndex] || 0), 0)
                      return sum > 0 ? sum.toFixed(2) : ''
                    }
                    return p.value > 0 ? Number(p.value).toFixed(2) : ''
                  },
                }
              : undefined,
          data: d.series,
        })
      })
    }

    if (mode === 'both' && props.totalCostSeries && props.totalCostSeries.length > 0) {
      barSeries.push({
        name: `预估电费 (${props.currencySymbol})`,
        type: 'line',
        yAxisIndex: 1,
        smooth: 0.3,
        symbolSize: 5,
        lineStyle: { color: '#F59E0B', width: 2 },
        itemStyle: { color: '#F59E0B' },
        data: props.totalCostSeries,
      })
    }
  }

  const yAxis =
    mode === 'cost_only'
      ? [
          {
            type: 'value',
            name: props.currencySymbol,
            nameGap: compact ? 10 : 12,
            nameTextStyle: { color: textColor, fontSize, align: 'left' },
            axisLabel: { color: textColor, fontSize },
            splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
          },
        ]
      : mode === 'kwh_only'
        ? [
            {
              type: 'value',
              name: 'kWh',
              nameGap: compact ? 10 : 12,
              nameTextStyle: { color: textColor, fontSize, align: 'left' },
              axisLabel: { color: textColor, fontSize },
              splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
            },
          ]
        : [
            {
              type: 'value',
              name: 'kWh',
              nameGap: compact ? 10 : 12,
              nameTextStyle: { color: textColor, fontSize, align: 'left' },
              axisLabel: { color: textColor, fontSize },
              splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
            },
            {
              type: 'value',
              name: props.currencySymbol,
              nameGap: compact ? 10 : 12,
              nameTextStyle: { color: textColor, fontSize, align: 'right', padding: [0, 2, 0, 0] },
              axisLabel: { color: textColor, fontSize, margin: compact ? 4 : 8 },
              splitLine: { show: false },
            },
          ]

  return {
    tooltip: {
      trigger: 'axis',
      confine: true,
      axisPointer: { type: 'shadow' },
      backgroundColor: dark ? '#1A202E' : '#FFFFFF',
      borderColor: dark ? '#2A3448' : '#E2E8F0',
      textStyle: { color: dark ? '#F1F5F9' : '#0F172A', fontSize: compact ? 11 : 12 },
    },
    legend: {
      type: 'scroll',
      top: 0,
      left: 0,
      right: 0,
      textStyle: { color: textColor, fontSize },
      pageTextStyle: { color: textColor, fontSize: 10 },
      pageIconSize: 11,
      itemWidth: 10,
      itemHeight: 10,
      itemGap: compact ? 8 : 12,
    },
    grid: {
      left: compact ? 6 : 8,
      right: mode === 'both' ? (compact ? 14 : 14) : compact ? 10 : 12,
      top: compact ? 54 : 50,
      bottom: 8,
      containLabel: true,
    },
    xAxis: {
      type: 'category',
      data: props.buckets,
      axisLabel: { color: textColor, fontSize, hideOverlap: true },
      axisLine: { lineStyle: { color: gridColor } },
    },
    yAxis,
    series: barSeries,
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
