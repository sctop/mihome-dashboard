<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  GanttChart,
  Camera,
  Filter,
  Check,
  Search,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { usePreferencesStore } from '@/stores/preferences'
import { useRealtimeStore } from '@/stores/realtime'
import { useUiStore } from '@/stores/ui'
import { useViewport } from '@/composables/useViewport'
import StateTimelineChart, { type TimelineTrack } from '@/components/charts/StateTimelineChart.vue'
import DeviceMetricTreePicker from '@/components/common/DeviceMetricTreePicker.vue'

interface TimelineCandidate {
  deviceId: string
  deviceName: string
  roomName: string
  homeName: string
  isOnline: boolean
  stateMetricCount: number
  hasPowerMetric: boolean
}

const filters = useFilterStore()
const prefs = usePreferencesStore()
const realtime = useRealtimeStore()
const ui = useUiStore()
const { isCompact } = useViewport()

const filterMode = computed<'devices' | 'metrics'>({
  get: () => prefs.timeline.filter_mode,
  set: (v) => prefs.patch('timeline', { filter_mode: v }),
})
const customDeviceIds = computed<string[] | null>({
  get: () => prefs.timeline.device_ids,
  set: (v) => prefs.patch('timeline', { device_ids: v }),
})
const selectedMetricIds = computed<number[]>({
  get: () => prefs.timeline.metric_ids,
  set: (v) => prefs.patch('timeline', { metric_ids: v }),
})
const onlyActiveOrChanged = computed<boolean>({
  get: () => prefs.timeline.only_active_or_changed,
  set: (v) => prefs.patch('timeline', { only_active_or_changed: v }),
})
const powerThresholdInput = computed<string>({
  get: () => prefs.timeline.power_threshold_w,
  set: (v) => prefs.patch('timeline', { power_threshold_w: v }),
})
const filterOpen = computed<boolean>({
  get: () => prefs.timeline.filter_open,
  set: (v) => prefs.patch('timeline', { filter_open: v }),
})

const deviceSearch = ref('')
const loading = ref(false)
const timelineData = ref<{ start: string; end: string; tracks: TimelineTrack[] } | null>(null)
const chartRef = ref<any>(null)

const parsedPowerThreshold = computed<number | null>(() => {
  const raw = powerThresholdInput.value.trim()
  if (!raw) return null
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
})

const scopedDevices = computed(() =>
  realtime.devices.filter((d) => {
    if (filters.homeId && d.home_id !== filters.homeId) return false
    if (filters.roomId && d.room_id !== filters.roomId) return false
    return true
  }),
)

const timelineCandidates = computed<TimelineCandidate[]>(() => {
  const includePower = parsedPowerThreshold.value !== null
  const out: TimelineCandidate[] = []
  for (const d of scopedDevices.value) {
    const stateMetrics = d.metrics.filter(
      (m) => m.poll_enabled && (m.value_type === 'boolean' || m.value_type === 'enum'),
    )
    const hasPower = d.metrics.some(
      (m) => m.poll_enabled && m.value_type === 'numeric' && m.semantic_role === 'power',
    )
    if (!stateMetrics.length && !(includePower && hasPower)) continue
    out.push({
      deviceId: d.id,
      deviceName: d.effective_name,
      roomName: d.room_name || '未分配房间',
      homeName: d.home_name || '未分配家庭',
      isOnline: d.is_online,
      stateMetricCount: stateMetrics.length,
      hasPowerMetric: hasPower,
    })
  }
  out.sort((a, b) => {
    if (a.isOnline !== b.isOnline) return a.isOnline ? -1 : 1
    return b.stateMetricCount - a.stateMetricCount || a.deviceName.localeCompare(b.deviceName)
  })
  return out
})

const filteredCandidates = computed(() => {
  const q = deviceSearch.value.trim().toLowerCase()
  if (!q) return timelineCandidates.value
  return timelineCandidates.value.filter(
    (c) =>
      c.deviceName.toLowerCase().includes(q) ||
      c.roomName.toLowerCase().includes(q) ||
      c.homeName.toLowerCase().includes(q),
  )
})

const validScopedStateMetricIdSet = computed(() => {
  const s = new Set<number>()
  for (const d of scopedDevices.value) {
    for (const m of d.metrics) {
      if (m.poll_enabled && (m.value_type === 'boolean' || m.value_type === 'enum')) {
        s.add(m.id)
      }
    }
  }
  return s
})

const effectiveDeviceIds = computed<string[]>(() => {
  const cands = timelineCandidates.value
  if (!cands.length) return []
  const validIds = new Set(cands.map((c) => c.deviceId))
  if (customDeviceIds.value !== null) {
    return customDeviceIds.value.filter((id) => validIds.has(id))
  }
  return cands.map((c) => c.deviceId)
})

const effectiveMetricIds = computed<number[]>(() =>
  selectedMetricIds.value.filter((id) => validScopedStateMetricIdSet.value.has(id)),
)

const isCustomized = computed(
  () =>
    (filterMode.value === 'devices' && customDeviceIds.value !== null) ||
    filterMode.value === 'metrics',
)

const hasEmptyExplicitSelection = computed(() => {
  if (filterMode.value === 'devices') {
    return timelineCandidates.value.length > 0 && effectiveDeviceIds.value.length === 0
  }
  return effectiveMetricIds.value.length === 0
})

const chartHeightPx = computed(() => {
  const count = timelineData.value?.tracks?.length || 0
  const perRow = isCompact.value ? 46 : 38
  return Math.max(280, Math.min(720, count * perRow + 92))
})

function toggleDevice(deviceId: string) {
  const cur = new Set(effectiveDeviceIds.value)
  if (cur.has(deviceId)) cur.delete(deviceId)
  else cur.add(deviceId)
  customDeviceIds.value = Array.from(cur)
}

function selectAllDevices() {
  customDeviceIds.value = timelineCandidates.value.map((c) => c.deviceId)
}

function selectOnlineDevices() {
  customDeviceIds.value = timelineCandidates.value.filter((c) => c.isOnline).map((c) => c.deviceId)
}

function clearDevices() {
  customDeviceIds.value = []
}

function resetFilterDefault() {
  prefs.patch('timeline', {
    filter_mode: 'devices',
    device_ids: null,
    metric_ids: [],
  })
}

function switchFilterMode(mode: 'devices' | 'metrics') {
  if (mode === 'metrics' && selectedMetricIds.value.length === 0 && effectiveDeviceIds.value.length > 0) {
    // Seed metric selection from currently selected devices so switching modes is seamless
    const devSet = new Set(effectiveDeviceIds.value)
    const seeded: number[] = []
    for (const d of scopedDevices.value) {
      if (!devSet.has(d.id)) continue
      for (const m of d.metrics) {
        if (m.poll_enabled && (m.value_type === 'boolean' || m.value_type === 'enum')) {
          seeded.push(m.id)
        }
      }
    }
    prefs.patch('timeline', { filter_mode: mode, metric_ids: seeded })
    return
  }
  prefs.patch('timeline', { filter_mode: mode })
}

function onUpdateMetricIds(vals: Array<number | string>) {
  selectedMetricIds.value = vals.map(Number).filter(Number.isFinite)
}

function handleSelectTrack(track: TimelineTrack) {
  if (track.device_id) {
    ui.openDeviceDrawer(track.device_id)
  }
}

let silentInFlight = false

async function loadTimeline(silent = false) {
  if (hasEmptyExplicitSelection.value) {
    timelineData.value = {
      start: filters.timeRange.start,
      end: filters.timeRange.end,
      tracks: [],
    }
    return
  }
  if (filterMode.value === 'devices' && !effectiveDeviceIds.value.length && realtime.devices.length > 0) {
    timelineData.value = {
      start: filters.timeRange.start,
      end: filters.timeRange.end,
      tracks: [],
    }
    return
  }
  if (silent && (loading.value || silentInFlight)) return
  if (silent) silentInFlight = true
  else loading.value = true
  try {
    const { start, end } = filters.timeRange
    const params: Record<string, any> = {
      start,
      end,
      home_id: filters.homeId,
      room_id: filters.roomId,
      only_active_or_changed: onlyActiveOrChanged.value ? true : null,
      power_threshold_w: parsedPowerThreshold.value,
    }
    if (filterMode.value === 'metrics') {
      params.metric_ids = effectiveMetricIds.value.join(',')
      if (parsedPowerThreshold.value) {
        // Also constrain virtual power tracks to the devices of the chosen metrics
        const metricSet = new Set(effectiveMetricIds.value)
        const devIds = scopedDevices.value
          .filter((d) => d.metrics.some((m) => metricSet.has(m.id)))
          .map((d) => d.id)
        if (devIds.length) params.device_ids = devIds.join(',')
      }
    } else if (effectiveDeviceIds.value.length > 0) {
      params.device_ids = effectiveDeviceIds.value.join(',')
    }
    const q = buildQuery(params)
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

watch(
  () => [
    filters.homeId,
    filters.roomId,
    filterMode.value,
    effectiveDeviceIds.value.join(','),
    effectiveMetricIds.value.join(','),
    onlyActiveOrChanged.value,
    parsedPowerThreshold.value,
  ],
  () => loadTimeline(false),
)

watch(
  () => [filters.timeRange.start, filters.timeRange.end],
  () => loadTimeline(filters.lastRefreshSource === 'auto'),
)

onMounted(() => {
  prefs.ensureLoaded()
  void loadTimeline(false)
})
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <GanttChart class="h-4 w-4 text-brand" />
          设备状态时间轴与事件轨迹
        </h1>
        <p class="text-xs text-slate-400">
          按需筛选设备或状态属性，追踪开关启停、空调模式切换、门窗开合、人体存在及功率负载活跃区间
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <label class="obs-btn cursor-pointer !py-1">
          <input v-model="onlyActiveOrChanged" type="checkbox" class="accent-brand" />
          仅看有变化/活跃
        </label>

        <div class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1">
          <span class="text-[11px] text-slate-400 whitespace-nowrap">功率负载阈值</span>
          <input
            v-model="powerThresholdInput"
            type="number"
            min="0.1"
            step="1"
            placeholder="可选"
            class="w-14 bg-transparent font-mono text-xs outline-none text-right"
          />
          <span class="text-[11px] text-slate-400">W</span>
        </div>

        <button
          type="button"
          class="obs-btn !py-1"
          :class="filterOpen ? 'border-brand/50 text-brand' : ''"
          @click="filterOpen = !filterOpen"
        >
          <Filter class="h-3.5 w-3.5" />
          设备筛选
          <span
            class="rounded px-1 py-0.5 font-mono text-[10px] tabular-nums"
            :class="
              hasEmptyExplicitSelection
                ? 'bg-amber-500/15 text-amber-500'
                : isCustomized
                  ? 'bg-sky-500/15 text-sky-500'
                  : 'bg-brand/10 text-brand'
            "
          >
            {{
              filterMode === 'devices'
                ? `${effectiveDeviceIds.length}/${timelineCandidates.length}`
                : `${effectiveMetricIds.length}项`
            }}
          </span>
        </button>

        <button class="obs-btn !py-1" @click="chartRef?.exportPng('state-timeline.png')">
          <Camera class="h-3.5 w-3.5" /> 导出 PNG
        </button>
      </div>
    </div>

    <!-- Device & State-Metric Filter Card -->
    <div v-if="filterOpen" class="obs-card p-3.5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex flex-wrap items-center gap-2">
          <span class="font-semibold flex items-center gap-1.5">
            <SlidersHorizontal class="h-3.5 w-3.5 text-brand" />
            时间轴数据源筛选
          </span>

          <div class="flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px]">
            <button
              type="button"
              class="rounded-md px-2 py-0.5 transition-colors"
              :class="filterMode === 'devices' ? 'bg-brand text-white font-medium' : 'text-slate-500'"
              @click="switchFilterMode('devices')"
            >
              按设备筛选
            </button>
            <button
              type="button"
              class="rounded-md px-2 py-0.5 transition-colors"
              :class="filterMode === 'metrics' ? 'bg-brand text-white font-medium' : 'text-slate-500'"
              @click="switchFilterMode('metrics')"
            >
              按具体状态属性
            </button>
          </div>

          <span
            class="rounded px-1.5 py-0.5 font-mono text-[11px] tabular-nums"
            :class="
              hasEmptyExplicitSelection
                ? 'bg-amber-500/15 text-amber-500'
                : 'bg-brand/10 text-brand'
            "
          >
            <template v-if="filterMode === 'devices'">
              已选 {{ effectiveDeviceIds.length }} / {{ timelineCandidates.length }} 台设备
            </template>
            <template v-else>
              已选 {{ effectiveMetricIds.length }} 项状态属性
            </template>
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5">
          <template v-if="filterMode === 'devices'">
            <button type="button" class="obs-btn !py-0.5 !px-2 !text-[11px]" @click="selectAllDevices">
              全选
            </button>
            <button type="button" class="obs-btn !py-0.5 !px-2 !text-[11px]" @click="selectOnlineDevices">
              仅选在线
            </button>
            <button type="button" class="obs-btn !py-0.5 !px-2 !text-[11px]" @click="clearDevices">
              全不选
            </button>
          </template>
          <button
            v-if="isCustomized"
            type="button"
            class="obs-btn !py-0.5 !px-2 !text-[11px] text-sky-500"
            @click="resetFilterDefault"
          >
            <RotateCcw class="h-3 w-3" />
            恢复默认
          </button>
        </div>
      </div>

      <!-- Mode A: Device Toggle Pills -->
      <template v-if="filterMode === 'devices'">
        <div v-if="timelineCandidates.length > 6" class="relative max-w-xs">
          <Search class="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
          <input
            v-model="deviceSearch"
            type="text"
            placeholder="搜索设备名或房间..."
            class="obs-input !pl-8 !py-1 !text-xs"
          />
        </div>

        <div v-if="filteredCandidates.length" class="flex flex-wrap gap-2">
          <button
            v-for="cand in filteredCandidates"
            :key="cand.deviceId"
            type="button"
            class="inline-flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs transition-all"
            :class="
              effectiveDeviceIds.includes(cand.deviceId)
                ? 'border-brand/60 bg-brand/10 text-[var(--text-primary)] font-medium'
                : 'border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 text-slate-400 opacity-75 hover:opacity-100'
            "
            @click="toggleDevice(cand.deviceId)"
          >
            <span
              class="flex h-3.5 w-3.5 items-center justify-center rounded border text-[10px]"
              :class="
                effectiveDeviceIds.includes(cand.deviceId)
                  ? 'border-brand bg-brand text-white'
                  : 'border-slate-400/60 bg-transparent'
              "
            >
              <Check v-if="effectiveDeviceIds.includes(cand.deviceId)" class="h-2.5 w-2.5" />
            </span>
            <span
              class="h-1.5 w-1.5 rounded-full shrink-0"
              :class="cand.isOnline ? 'bg-emerald-500' : 'bg-rose-500'"
            />
            <span>{{ cand.deviceName }}</span>
            <span class="text-[10px] text-slate-400">{{ cand.roomName }}</span>
            <span class="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
              {{ cand.stateMetricCount }} 项
            </span>
          </button>
        </div>

        <div v-else class="py-2 text-center text-[11px] text-slate-400">
          {{
            timelineCandidates.length
              ? '无匹配搜索条件的设备'
              : '当前家庭 / 房间范围内暂无支持状态时间轴的设备（可尝试填写上方功率负载阈值追踪常通电插座）'
          }}
        </div>
      </template>

      <!-- Mode B: Fine-Grained State Metric Tree Picker -->
      <template v-else>
        <DeviceMetricTreePicker
          :model-value="effectiveMetricIds"
          mode="metrics"
          :value-types="['boolean', 'enum']"
          :home-id="filters.homeId"
          :room-id="filters.roomId"
          placeholder="搜索设备、房间或开关/模式属性..."
          empty-hint="请展开设备勾选至少 1 项需要追踪的状态属性"
          @update:model-value="onUpdateMetricIds"
        />
      </template>
    </div>

    <!-- State Timeline Chart -->
    <div class="obs-card p-3 sm:p-4 overflow-hidden">
      <div
        v-if="hasEmptyExplicitSelection"
        class="flex h-64 sm:h-72 items-center justify-center rounded-lg border border-dashed border-[var(--border-subtle)] px-4 text-center text-xs text-slate-400"
      >
        未选择任何设备或状态属性，请在上方筛选器中勾选需要追踪的数据源
      </div>
      <div v-else :style="{ height: `${chartHeightPx}px` }">
        <StateTimelineChart
          ref="chartRef"
          :tracks="timelineData?.tracks || []"
          :start="timelineData?.start || filters.timeRange.start"
          :end="timelineData?.end || filters.timeRange.end"
          :loading="loading"
          @select-track="handleSelectTrack"
        />
      </div>
    </div>

    <!-- Track Summary Cards (Mobile) & Table (Desktop) -->
    <div class="obs-card overflow-hidden">
      <!-- Mobile Cards (< sm) -->
      <div class="sm:hidden divide-y divide-[var(--border-subtle)]">
        <button
          v-for="t in timelineData?.tracks || []"
          :key="`${t.metric_id}-${t.semantic_role || ''}`"
          type="button"
          class="w-full p-3.5 text-left text-xs space-y-2 hover:bg-[var(--bg-elevated)]/40 transition-colors"
          @click="handleSelectTrack(t)"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="font-semibold text-[var(--text-primary)] truncate">
                {{ t.device_name }} · {{ t.metric_name }}
              </div>
              <div class="mt-0.5 text-[11px] text-slate-400">
                {{ t.room_name || '未分配房间' }}
              </div>
            </div>
            <div class="text-right font-mono tabular-nums shrink-0">
              <div class="font-semibold text-emerald-500">{{ fmtDuration(t.active_sec || 0) }}</div>
              <div class="text-[10px] text-slate-400">切换 {{ t.transitions }} 次</div>
            </div>
          </div>

          <div class="flex items-center gap-2">
            <div class="h-1.5 flex-1 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
              <div class="h-full rounded-full bg-emerald-500" :style="{ width: `${t.active_pct}%` }" />
            </div>
            <span class="font-mono text-[11px] tabular-nums w-11 text-right text-slate-500">
              {{ t.active_pct }}%
            </span>
          </div>
        </button>

        <div v-if="!(timelineData?.tracks || []).length" class="px-4 py-8 text-center text-xs text-slate-400">
          {{ hasEmptyExplicitSelection ? '未勾选任何数据源' : '当前筛选范围内暂无状态轨迹数据' }}
        </div>
      </div>

      <!-- Desktop Table (>= sm) -->
      <div class="hidden sm:block overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 text-slate-500">
            <tr>
              <th class="px-4 py-2.5 whitespace-nowrap">设备 / 属性</th>
              <th class="px-4 py-2.5 whitespace-nowrap">房间</th>
              <th class="px-4 py-2.5 text-right whitespace-nowrap">活跃运行时长</th>
              <th class="px-4 py-2.5 text-right whitespace-nowrap">状态切换次数</th>
              <th class="px-4 py-2.5 w-48 whitespace-nowrap">活跃时间占比</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-[var(--border-subtle)]">
            <tr
              v-for="t in timelineData?.tracks || []"
              :key="`${t.metric_id}-${t.semantic_role || ''}`"
              class="hover:bg-[var(--bg-elevated)]/40 cursor-pointer"
              @click="handleSelectTrack(t)"
            >
              <td class="px-4 py-2.5 font-medium whitespace-nowrap">{{ t.device_name }} · {{ t.metric_name }}</td>
              <td class="px-4 py-2.5 text-slate-400 whitespace-nowrap">{{ t.room_name || '—' }}</td>
              <td class="px-4 py-2.5 text-right font-mono tabular-nums whitespace-nowrap">{{ fmtDuration(t.active_sec || 0) }}</td>
              <td class="px-4 py-2.5 text-right font-mono tabular-nums whitespace-nowrap">{{ t.transitions }} 次</td>
              <td class="px-4 py-2.5">
                <div class="flex items-center gap-2">
                  <div class="h-1.5 flex-1 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
                    <div class="h-full rounded-full bg-emerald-500" :style="{ width: `${t.active_pct}%` }" />
                  </div>
                  <span class="font-mono text-[11px] tabular-nums w-10 text-right">{{ t.active_pct }}%</span>
                </div>
              </td>
            </tr>
            <tr v-if="!(timelineData?.tracks || []).length">
              <td colspan="5" class="px-4 py-8 text-center text-slate-400">
                {{ hasEmptyExplicitSelection ? '未勾选任何数据源' : '当前筛选范围内暂无状态轨迹数据' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
