<script setup lang="ts">
import { computed, ref } from 'vue'
import * as echarts from 'echarts/core'
import EChartBox from './EChartBox.vue'
import { useUiStore } from '@/stores/ui'
import { useViewport } from '@/composables/useViewport'

export interface TimelineTrack {
  metric_id: number
  device_id?: string
  device_name: string
  room_name?: string | null
  metric_name: string
  semantic_role?: string
  active_sec?: number
  active_pct: number
  transitions: number
  segments: Array<{
    start: string
    end: string
    state: string
    label: string
    active: boolean
    duration_sec: number
  }>
}

const props = withDefaults(
  defineProps<{
    tracks: TimelineTrack[]
    start: string
    end: string
    showZoom?: boolean
    loading?: boolean
  }>(),
  { showZoom: true, loading: false },
)

const emit = defineEmits<{
  selectTrack: [track: TimelineTrack]
}>()

const ui = useUiStore()
const { isCompact, isNarrow } = useViewport()
const boxRef = ref<InstanceType<typeof EChartBox> | null>(null)

const option = computed(() => {
  const dark = ui.isDark
  const compact = isCompact.value
  const narrow = isNarrow.value
  const textColor = dark ? '#94A3B8' : '#64748B'
  const gridColor = dark ? 'rgba(148,163,184,0.10)' : 'rgba(15,23,42,0.07)'

  const categories = props.tracks.map((t) =>
    compact
      ? `${t.device_name}\n${t.active_pct}% · ${t.metric_name}`
      : `${t.device_name} · ${t.metric_name} (${t.active_pct}%)`,
  )
  const data: any[] = []

  props.tracks.forEach((track, idx) => {
    for (const seg of track.segments) {
      const sMs = new Date(seg.start).getTime()
      const eMs = new Date(seg.end).getTime()
      const fillColor = seg.active
        ? seg.state === 'open'
          ? '#F59E0B'
          : seg.state === 'running'
            ? '#FF6900'
            : '#10B981'
        : dark
          ? '#1E293B'
          : '#E2E8F0'
      data.push({
        name: seg.label,
        value: [idx, sMs, eMs, seg.duration_sec, seg.label],
        itemStyle: { color: fillColor },
      })
    }
  })

  return {
    tooltip: {
      confine: true,
      backgroundColor: dark ? '#1A202E' : '#FFFFFF',
      borderColor: dark ? '#2A3448' : '#E2E8F0',
      textStyle: { color: dark ? '#F1F5F9' : '#0F172A', fontSize: compact ? 11 : 12 },
      formatter: (params: any) => {
        const v = params.value
        const track = props.tracks[v[0]]
        const startStr = new Date(v[1]).toLocaleTimeString()
        const endStr = new Date(v[2]).toLocaleTimeString()
        const mins = (v[3] / 60).toFixed(1)
        return `<div class="font-medium">${track?.device_name} · ${track?.metric_name}</div>
          <div>状态: <b>${v[4]}</b></div>
          <div>区间: ${startStr} ~ ${endStr} (${mins} 分钟)</div>
          <div style="font-size:11px;opacity:.75">活跃占比 ${track?.active_pct ?? 0}% · 切换 ${track?.transitions ?? 0} 次（点击查看设备）</div>`
      },
    },
    grid: {
      left: compact ? 4 : 10,
      right: compact ? 10 : 16,
      top: 10,
      bottom: props.showZoom ? (compact ? 38 : 34) : 22,
      containLabel: true,
    },
    xAxis: {
      type: 'time',
      min: props.start ? new Date(props.start).getTime() : undefined,
      max: props.end ? new Date(props.end).getTime() : undefined,
      splitNumber: narrow ? 3 : compact ? 4 : 6,
      axisLabel: {
        color: textColor,
        fontSize: compact ? 10 : 11,
        hideOverlap: true,
        alignMinLabel: 'left',
        alignMaxLabel: 'right',
      },
      splitLine: { lineStyle: { color: gridColor, type: 'dashed' } },
    },
    yAxis: {
      type: 'category',
      data: categories,
      axisLabel: {
        color: textColor,
        fontSize: compact ? 10 : 11,
        lineHeight: compact ? 13 : 16,
        width: narrow ? 96 : compact ? 112 : 165,
        overflow: 'truncate',
      },
      axisLine: { lineStyle: { color: gridColor } },
    },
    dataZoom: props.showZoom
      ? [
          { type: 'inside', xAxisIndex: 0 },
          {
            type: 'slider',
            height: compact ? 16 : 14,
            bottom: 4,
            showDetail: !narrow,
            borderColor: 'transparent',
            backgroundColor: dark ? '#1A202E' : '#F1F5F9',
            fillerColor: 'rgba(16,185,129,0.20)',
            handleStyle: { color: '#10B981', borderColor: '#10B981' },
            textStyle: { color: textColor, fontSize: 10 },
          },
        ]
      : [{ type: 'inside', xAxisIndex: 0 }],
    series: [
      {
        type: 'custom',
        renderItem: (params: any, api: any) => {
          const catIdx = api.value(0)
          const startCoord = api.coord([api.value(1), catIdx])
          const endCoord = api.coord([api.value(2), catIdx])
          const barH = Math.min(20, api.size([0, 1])[1] * 0.56)
          const rectShape = echarts.graphic.clipRectByRect(
            {
              x: startCoord[0],
              y: startCoord[1] - barH / 2,
              width: Math.max(2, endCoord[0] - startCoord[0]),
              height: barH,
            },
            {
              x: params.coordSys.x,
              y: params.coordSys.y,
              width: params.coordSys.width,
              height: params.coordSys.height,
            },
          )
          return (
            rectShape && {
              type: 'rect',
              shape: { ...rectShape, r: 3 },
              style: api.style(),
            }
          )
        },
        encode: { x: [1, 2], y: 0 },
        data,
      },
    ],
  }
})

function handleChartClick(params: any) {
  const idx = Array.isArray(params?.value) ? params.value[0] : null
  if (typeof idx === 'number' && props.tracks[idx]) {
    emit('selectTrack', props.tracks[idx])
  }
}

defineExpose({
  exportPng: (name?: string) => boxRef.value?.exportPng(name),
  getPngDataUrl: () => boxRef.value?.getPngDataUrl() ?? null,
})
</script>

<template>
  <EChartBox
    :key="showZoom ? 'z1' : 'z0'"
    ref="boxRef"
    :option="option"
    :loading="loading"
    @chart-click="handleChartClick"
  />
</template>
