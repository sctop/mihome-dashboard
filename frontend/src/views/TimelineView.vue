<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { GanttChart, Camera } from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import StateTimelineChart, { type TimelineTrack } from '@/components/charts/StateTimelineChart.vue'

const filters = useFilterStore()
const loading = ref(false)
const timelineData = ref<{ start: string; end: string; tracks: TimelineTrack[] } | null>(null)
const chartRef = ref<any>(null)

let silentInFlight = false

async function loadTimeline(silent = false) {
  if (silent && (loading.value || silentInFlight)) return
  if (silent) silentInFlight = true
  else loading.value = true
  try {
    const { start, end } = filters.timeRange
    const q = buildQuery({ start, end, home_id: filters.homeId, room_id: filters.roomId })
    timelineData.value = await apiFetch(`/metrics/timeline${q}`)
  } finally {
    if (silent) silentInFlight = false
    else loading.value = false
  }
}

function fmtDuration(sec: number) {
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  if (h > 0) return `${h}h ${m}m`
  return `${m}m ${Math.round(sec % 60)}s`
}

watch(() => [filters.homeId, filters.roomId], () => loadTimeline(false))
watch(() => [filters.timeRange.start, filters.timeRange.end], () => loadTimeline(filters.lastRefreshSource === 'auto'))
onMounted(() => loadTimeline(false))
</script>

<template>
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <GanttChart class="h-4 w-4 text-brand" />
          全屋设备状态时间轴与事件轨迹
        </h1>
        <p class="text-xs text-slate-400">
          直观追踪开关启停、空调模式切换、门窗开合与人体存在传感器的连续状态区间及活跃占比
        </p>
      </div>
      <button class="obs-btn" @click="chartRef?.exportPng('state-timeline.png')">
        <Camera class="h-3.5 w-3.5" /> 导出 PNG
      </button>
    </div>

    <div class="obs-card p-4">
      <div class="h-96">
        <StateTimelineChart
          ref="chartRef"
          :tracks="timelineData?.tracks || []"
          :start="timelineData?.start || filters.timeRange.start"
          :end="timelineData?.end || filters.timeRange.end"
          :loading="loading"
        />
      </div>
    </div>

    <!-- Track Summary Table -->
    <div class="obs-card overflow-hidden">
      <table class="w-full text-left text-xs">
        <thead class="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 text-slate-500">
          <tr>
            <th class="px-4 py-2.5">设备 / 属性</th>
            <th class="px-4 py-2.5">房间</th>
            <th class="px-4 py-2.5 text-right">活跃运行时长</th>
            <th class="px-4 py-2.5 text-right">状态切换次数</th>
            <th class="px-4 py-2.5 w-48">活跃时间占比</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-[var(--border-subtle)]">
          <tr v-for="t in timelineData?.tracks || []" :key="t.metric_id">
            <td class="px-4 py-2.5 font-medium">{{ t.device_name }} · {{ t.metric_name }}</td>
            <td class="px-4 py-2.5 text-slate-400">{{ (t as any).room_name || '—' }}</td>
            <td class="px-4 py-2.5 text-right font-mono tabular-nums">{{ fmtDuration((t as any).active_sec || 0) }}</td>
            <td class="px-4 py-2.5 text-right font-mono tabular-nums">{{ t.transitions }} 次</td>
            <td class="px-4 py-2.5">
              <div class="flex items-center gap-2">
                <div class="h-1.5 flex-1 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
                  <div class="h-full rounded-full bg-emerald-500" :style="{ width: `${t.active_pct}%` }" />
                </div>
                <span class="font-mono text-[11px] tabular-nums w-10 text-right">{{ t.active_pct }}%</span>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
