<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  TrendingUp,
  Camera,
  Layers,
  GitCompare,
  Filter,
  Check,
  Search,
  RotateCcw,
  ChevronDown,
  ChevronUp,
} from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { usePreferencesStore } from '@/stores/preferences'
import { useRealtimeStore } from '@/stores/realtime'
import LineAreaChart from '@/components/charts/LineAreaChart.vue'
import HeatmapChart from '@/components/charts/HeatmapChart.vue'
import type { TimeseriesSeries, VirtualGroup } from '@/types/api'

interface HeatmapCandidate {
  deviceId: string
  deviceName: string
  roomName: string
  homeName: string
  billingEnabled: boolean
  statsEnabled: boolean
  isOnline: boolean
  liveValue: number | null
  unit: string
}

const filters = useFilterStore()
const prefs = usePreferencesStore()
const realtime = useRealtimeStore()

// Top multi-series overlay state (synced to server via preferences store)
const seededMetricIds = ref<number[]>([])
const metricSearch = ref('')
const groups = ref<VirtualGroup[]>([])
const mobilePickerOpen = ref(false)

const selectedMetricIds = computed<number[]>(() =>
  prefs.analytics.selected_metric_ids !== null
    ? prefs.analytics.selected_metric_ids
    : seededMetricIds.value,
)
const selectedGroupIds = computed<string[]>(() => prefs.analytics.selected_group_ids)
const dualAxis = computed<boolean>({
  get: () => prefs.analytics.dual_axis,
  set: (v) => prefs.patch('analytics', { dual_axis: v }),
})
const granularity = computed<string>({
  get: () => prefs.analytics.granularity,
  set: (v) => prefs.patch('analytics', { granularity: v }),
})
const compareEnabled = computed<boolean>({
  get: () => prefs.analytics.compare_enabled,
  set: (v) => prefs.patch('analytics', { compare_enabled: v }),
})
const compareOffsetHours = computed<number>({
  get: () => prefs.analytics.compare_offset_hours,
  set: (v) => prefs.patch('analytics', { compare_offset_hours: v }),
})

const chartLoading = ref(false)
const series = ref<TimeseriesSeries[]>([])
const lineChartRef = ref<any>(null)

// Heatmap state & per-role device filter (synced to server via preferences store)
const heatmapRole = computed<string>({
  get: () => prefs.analytics.heatmap_role,
  set: (v) => prefs.patch('analytics', { heatmap_role: v }),
})
const heatmapDimension = computed<'date_hour' | 'weekday_hour'>({
  get: () => prefs.analytics.heatmap_dimension,
  set: (v) => prefs.patch('analytics', { heatmap_dimension: v }),
})
const heatmapAgg = computed<'auto' | 'sum' | 'avg' | 'max'>({
  get: () => prefs.analytics.heatmap_agg,
  set: (v) => prefs.patch('analytics', { heatmap_agg: v }),
})
const heatmapFilterOpen = computed<boolean>({
  get: () => prefs.analytics.heatmap_filter_open,
  set: (v) => prefs.patch('analytics', { heatmap_filter_open: v }),
})
const heatmapCustomByRole = computed<Record<string, string[]>>(
  () => prefs.analytics.heatmap_devices_by_role,
)

const heatmapDeviceSearch = ref('')
const heatmapLoading = ref(false)
const heatmapData = ref<any>(null)
const heatmapChartRef = ref<any>(null)

const scopedDevices = computed(() =>
  realtime.devices.filter((d) => {
    if (filters.homeId && d.home_id !== filters.homeId) return false
    if (filters.roomId && d.room_id !== filters.roomId) return false
    return true
  }),
)

const numericMetrics = computed(() => {
  const q = metricSearch.value.trim().toLowerCase()
  return scopedDevices.value.flatMap((d) =>
    d.metrics
      .filter((m) => m.poll_enabled && m.value_type === 'numeric')
      .filter((m) => {
        if (!q) return true
        return (
          d.effective_name.toLowerCase().includes(q) ||
          (d.room_name || '').toLowerCase().includes(q) ||
          m.effective_name.toLowerCase().includes(q) ||
          m.semantic_role.toLowerCase().includes(q)
        )
      })
      .map((m) => ({
        id: m.id,
        deviceName: d.effective_name,
        roomName: d.room_name || '',
        metricName: m.effective_name,
        unit: m.unit,
        role: m.semantic_role,
      })),
  )
})

const heatmapRoleOptions = computed(() => {
  const base = [
    { value: 'power', label: '功率分布 (W)' },
    { value: 'temperature', label: '温度分布 (°C)' },
    { value: 'humidity', label: '湿度分布 (%)' },
    { value: 'pm25', label: 'PM2.5 浓度' },
  ]
  const extraRoles = [
    { value: 'co2', label: 'CO2 浓度 (ppm)' },
    { value: 'voltage', label: '电压分布 (V)' },
  ]
  for (const extra of extraRoles) {
    const exists = scopedDevices.value.some((d) =>
      d.metrics.some(
        (m) => m.poll_enabled && m.value_type === 'numeric' && m.semantic_role === extra.value,
      ),
    )
    if (exists) base.push(extra)
  }
  return base
})

const heatmapCandidates = computed<HeatmapCandidate[]>(() => {
  const role = heatmapRole.value
  const list: HeatmapCandidate[] = []
  for (const d of scopedDevices.value) {
    const matched = d.metrics.filter(
      (m) => m.poll_enabled && m.value_type === 'numeric' && m.semantic_role === role,
    )
    if (!matched.length) continue
    const primary = matched[0]
    list.push({
      deviceId: d.id,
      deviceName: d.effective_name,
      roomName: d.room_name || '未分配房间',
      homeName: d.home_name || '未分配家庭',
      billingEnabled: d.billing_enabled,
      statsEnabled: d.stats_enabled && matched.some((m) => m.stats_enabled),
      isOnline: d.is_online,
      liveValue: primary.last_value_num,
      unit: primary.unit || (role === 'power' ? 'W' : ''),
    })
  }
  list.sort((a, b) => {
    if (role === 'power' && a.billingEnabled !== b.billingEnabled) {
      return a.billingEnabled ? -1 : 1
    }
    if (a.statsEnabled !== b.statsEnabled) return a.statsEnabled ? -1 : 1
    return (b.liveValue ?? -Infinity) - (a.liveValue ?? -Infinity) || a.deviceName.localeCompare(b.deviceName)
  })
  return list
})

const filteredHeatmapCandidates = computed(() => {
  const q = heatmapDeviceSearch.value.trim().toLowerCase()
  if (!q) return heatmapCandidates.value
  return heatmapCandidates.value.filter(
    (c) =>
      c.deviceName.toLowerCase().includes(q) ||
      c.roomName.toLowerCase().includes(q) ||
      c.homeName.toLowerCase().includes(q),
  )
})

function defaultHeatmapIdsForRole(role: string, candidates: HeatmapCandidate[]): string[] {
  if (!candidates.length) return []
  if (role === 'power') {
    const billing = candidates.filter((c) => c.billingEnabled && c.statsEnabled)
    if (billing.length) return billing.map((c) => c.deviceId)
  }
  const statsOn = candidates.filter((c) => c.statsEnabled)
  if (statsOn.length) return statsOn.map((c) => c.deviceId)
  return candidates.map((c) => c.deviceId)
}

const isHeatmapCustomized = computed(() =>
  Object.prototype.hasOwnProperty.call(heatmapCustomByRole.value, heatmapRole.value),
)

const effectiveHeatmapDeviceIds = computed<string[]>(() => {
  const cands = heatmapCandidates.value
  if (!cands.length) return []
  const validIds = new Set(cands.map((c) => c.deviceId))
  if (Object.prototype.hasOwnProperty.call(heatmapCustomByRole.value, heatmapRole.value)) {
    return (heatmapCustomByRole.value[heatmapRole.value] || []).filter((id) => validIds.has(id))
  }
  return defaultHeatmapIdsForRole(heatmapRole.value, cands)
})

function setHeatmapCustomIds(ids: string[]) {
  const next = { ...heatmapCustomByRole.value, [heatmapRole.value]: ids }
  prefs.patch('analytics', { heatmap_devices_by_role: next })
}

function toggleHeatmapDevice(deviceId: string) {
  const current = new Set(effectiveHeatmapDeviceIds.value)
  if (current.has(deviceId)) current.delete(deviceId)
  else current.add(deviceId)
  setHeatmapCustomIds(Array.from(current))
}

function selectAllHeatmapDevices() {
  setHeatmapCustomIds(heatmapCandidates.value.map((c) => c.deviceId))
}

function clearHeatmapDevices() {
  setHeatmapCustomIds([])
}

function selectBillingHeatmapDevices() {
  const ids = heatmapCandidates.value.filter((c) => c.billingEnabled).map((c) => c.deviceId)
  setHeatmapCustomIds(ids)
}

function resetHeatmapDevicesDefault() {
  const next = { ...heatmapCustomByRole.value }
  delete next[heatmapRole.value]
  prefs.patch('analytics', { heatmap_devices_by_role: next })
}

function toggleMetric(id: number) {
  const next = [...selectedMetricIds.value]
  const idx = next.indexOf(id)
  if (idx >= 0) next.splice(idx, 1)
  else next.push(id)
  prefs.patch('analytics', { selected_metric_ids: next })
}

function toggleGroup(id: string) {
  const next = [...selectedGroupIds.value]
  const idx = next.indexOf(id)
  if (idx >= 0) next.splice(idx, 1)
  else next.push(id)
  prefs.patch('analytics', {
    selected_metric_ids: [...selectedMetricIds.value],
    selected_group_ids: next,
  })
}

function clearOverlaySelection() {
  seededMetricIds.value = []
  prefs.patch('analytics', { selected_metric_ids: [], selected_group_ids: [] })
}

function seedDefaultOverlayMetrics() {
  if (prefs.analytics.selected_metric_ids !== null) return
  if (selectedGroupIds.value.length > 0 || seededMetricIds.value.length > 0) return
  const all = numericMetrics.value
  if (!all.length) return
  const p = all.find((m) => m.role === 'power')
  const t = all.find((m) => m.role === 'temperature')
  const picked: number[] = []
  if (p) picked.push(p.id)
  if (t && t.id !== p?.id) picked.push(t.id)
  if (!picked.length && all[0]) picked.push(all[0].id)
  seededMetricIds.value = picked
}

let overlaySilentInFlight = false
let heatmapSilentInFlight = false

async function runOverlayQuery(silent = false) {
  if (selectedMetricIds.value.length === 0 && selectedGroupIds.value.length === 0) {
    series.value = []
    return
  }
  if (silent && (chartLoading.value || overlaySilentInFlight)) return
  if (silent) overlaySilentInFlight = true
  else chartLoading.value = true
  try {
    const { start, end } = filters.timeRange
    if (compareEnabled.value) {
      const res = await apiFetch<{
        current_series: TimeseriesSeries[]
        previous_series: TimeseriesSeries[]
      }>('/metrics/compare', {
        method: 'POST',
        body: JSON.stringify({
          metric_ids: selectedMetricIds.value,
          group_ids: selectedGroupIds.value,
          start,
          end,
          compare_offset_hours: compareOffsetHours.value,
          granularity: granularity.value,
        }),
      })
      series.value = [...res.current_series, ...res.previous_series]
    } else {
      const res = await apiFetch<{ series: TimeseriesSeries[] }>('/metrics/timeseries', {
        method: 'POST',
        body: JSON.stringify({
          start,
          end,
          metric_ids: selectedMetricIds.value,
          group_ids: selectedGroupIds.value,
          home_id: filters.homeId,
          room_id: filters.roomId,
          granularity: granularity.value,
        }),
      })
      series.value = res.series
    }
  } finally {
    if (silent) overlaySilentInFlight = false
    else chartLoading.value = false
  }
}

async function runHeatmapQuery(silent = false) {
  const selectedIds = effectiveHeatmapDeviceIds.value
  if (!selectedIds.length) {
    heatmapData.value = {
      dates: [],
      hours: Array.from({ length: 24 }, (_, i) => i),
      cells: [],
      min: 0,
      max: 0,
      unit: heatmapRole.value === 'power' ? 'W' : '',
    }
    return
  }
  if (silent && (heatmapLoading.value || heatmapSilentInFlight)) return
  if (silent) heatmapSilentInFlight = true
  else heatmapLoading.value = true
  try {
    const { start, end } = filters.timeRange
    const hq = buildQuery({
      start,
      end,
      semantic_role: heatmapRole.value,
      device_ids: selectedIds.join(','),
      agg: heatmapAgg.value,
      dimension: heatmapDimension.value,
      home_id: filters.homeId,
      room_id: filters.roomId,
    })
    heatmapData.value = await apiFetch(`/metrics/heatmap${hq}`)
  } finally {
    if (silent) heatmapSilentInFlight = false
    else heatmapLoading.value = false
  }
}

watch(
  () => [
    selectedMetricIds.value.join(','),
    selectedGroupIds.value.join(','),
    granularity.value,
    compareEnabled.value,
    compareOffsetHours.value,
    filters.homeId,
    filters.roomId,
  ],
  () => runOverlayQuery(false),
)

watch(
  () => [
    heatmapRole.value,
    heatmapDimension.value,
    heatmapAgg.value,
    effectiveHeatmapDeviceIds.value.join(','),
    filters.homeId,
    filters.roomId,
  ],
  () => runHeatmapQuery(false),
)

watch(
  () => [filters.timeRange.start, filters.timeRange.end],
  () => {
    const isAuto = filters.lastRefreshSource === 'auto'
    runOverlayQuery(isAuto)
    runHeatmapQuery(isAuto)
  },
)

watch(
  () => realtime.devices.length,
  (len) => {
    if (len > 0) {
      seedDefaultOverlayMetrics()
    }
  },
)

onMounted(async () => {
  prefs.ensureLoaded()
  try {
    const res = await apiFetch<{ groups: VirtualGroup[] }>('/groups')
    groups.value = res.groups
  } catch {
    // ignore
  }
  seedDefaultOverlayMetrics()
  await Promise.all([runOverlayQuery(false), runHeatmapQuery(false)])
})
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <TrendingUp class="h-4 w-4 text-brand" />
          多维叠加对比、同比环比与热力分布
        </h1>
        <p class="text-xs text-slate-400">
          支持任意多台设备与虚拟分组同屏对比、不同单位自动双 Y 轴、原始 5s 钻取及按设备筛选的 24h 热力图
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs min-w-0">
        <select v-model="granularity" class="obs-input !w-auto max-w-full !py-1 !text-xs">
          <option value="auto">采样粒度: 智能自动</option>
          <option value="raw">原始 5s 钻取</option>
          <option value="1m">1 分钟聚合</option>
          <option value="5m">5 分钟聚合</option>
          <option value="15m">15 分钟聚合</option>
          <option value="1h">1 小时聚合</option>
          <option value="1d">1 天聚合</option>
        </select>

        <label class="obs-btn cursor-pointer">
          <input v-model="dualAxis" type="checkbox" class="accent-brand" />
          <Layers class="h-3.5 w-3.5" />
          双 Y 轴
        </label>

        <label class="obs-btn cursor-pointer">
          <input v-model="compareEnabled" type="checkbox" class="accent-brand" />
          <GitCompare class="h-3.5 w-3.5" />
          同比/环比叠加
        </label>

        <select v-if="compareEnabled" v-model.number="compareOffsetHours" class="obs-input !w-auto max-w-full !py-1 !text-xs">
          <option :value="24">对比昨日 (-24h)</option>
          <option :value="168">对比上周 (-7d)</option>
          <option :value="720">对比上月 (-30d)</option>
        </select>
      </div>
    </div>

    <!-- Selector + Main Overlay Chart -->
    <div class="grid grid-cols-1 lg:grid-cols-4 gap-4">
      <!-- Metric & Virtual Group Picker (collapsible on < lg so chart stays above the fold on phones) -->
      <div class="obs-card p-3.5 space-y-2.5 lg:max-h-[460px] flex flex-col min-w-0">
        <div class="flex items-center justify-between gap-2 text-xs font-semibold">
          <button
            type="button"
            class="flex items-center gap-1.5 text-left lg:pointer-events-none min-w-0"
            @click="mobilePickerOpen = !mobilePickerOpen"
          >
            <span class="truncate">选择叠加指标</span>
            <span class="font-mono text-[10px] font-normal text-brand shrink-0">
              ({{ selectedMetricIds.length + selectedGroupIds.length }})
            </span>
            <ChevronUp v-if="mobilePickerOpen" class="h-3.5 w-3.5 text-slate-400 lg:hidden shrink-0" />
            <ChevronDown v-else class="h-3.5 w-3.5 text-slate-400 lg:hidden shrink-0" />
          </button>
          <div class="flex items-center gap-2 shrink-0">
            <button
              type="button"
              class="lg:hidden text-[11px] font-normal text-brand"
              @click="mobilePickerOpen = !mobilePickerOpen"
            >
              {{ mobilePickerOpen ? '收起' : '展开筛选' }}
            </button>
            <button
              v-if="selectedMetricIds.length || selectedGroupIds.length"
              type="button"
              class="text-[11px] font-normal text-slate-400 hover:text-brand"
              @click="clearOverlaySelection"
            >
              清空
            </button>
          </div>
        </div>

        <!-- Compact summary chips on mobile when collapsed -->
        <div
          v-if="!mobilePickerOpen && (selectedMetricIds.length || selectedGroupIds.length)"
          class="flex lg:hidden flex-wrap gap-1.5"
        >
          <span
            v-for="s in series.filter((x) => !x.is_comparison).slice(0, 4)"
            :key="s.id"
            class="rounded-md bg-brand/10 px-2 py-0.5 text-[11px] text-brand truncate max-w-full"
          >
            {{ s.name }}
          </span>
        </div>

        <div
          class="flex-1 min-h-0 flex-col space-y-2.5"
          :class="mobilePickerOpen ? 'flex max-h-[300px] lg:max-h-none' : 'hidden lg:flex'"
        >
          <div class="relative">
            <Search class="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              v-model="metricSearch"
              type="text"
              placeholder="搜索设备、房间或指标..."
              class="obs-input !pl-8 !py-1 !text-xs"
            />
          </div>

          <div v-if="groups.length" class="space-y-1">
            <div class="text-[10px] uppercase tracking-wider text-slate-400">虚拟聚合分组</div>
            <label
              v-for="g in groups"
              :key="g.id"
              class="flex items-center gap-2 rounded-md px-2 py-1 text-xs cursor-pointer hover:bg-[var(--bg-elevated)]"
            >
              <input
                type="checkbox"
                :checked="selectedGroupIds.includes(g.id)"
                class="accent-brand shrink-0"
                @change="toggleGroup(g.id)"
              />
              <span class="truncate font-medium">{{ g.name }}</span>
            </label>
          </div>

          <div class="flex-1 overflow-y-auto space-y-1 border-t border-[var(--border-subtle)] pt-2">
            <div class="text-[10px] uppercase tracking-wider text-slate-400">设备实时属性</div>
            <label
              v-for="m in numericMetrics"
              :key="m.id"
              class="flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-xs cursor-pointer hover:bg-[var(--bg-elevated)]"
            >
              <div class="flex items-center gap-2 min-w-0">
                <input
                  type="checkbox"
                  :checked="selectedMetricIds.includes(m.id)"
                  class="accent-brand shrink-0"
                  @change="toggleMetric(m.id)"
                />
                <span class="truncate">{{ m.deviceName }} · {{ m.metricName }}</span>
              </div>
              <span class="font-mono text-[10px] text-slate-400 shrink-0">{{ m.unit }}</span>
            </label>
            <div v-if="!numericMetrics.length" class="py-4 text-center text-[11px] text-slate-400">
              当前范围暂无匹配指标
            </div>
          </div>
        </div>
      </div>

      <!-- Overlay Chart + Stats Summary -->
      <div class="obs-card p-3.5 sm:p-4 lg:col-span-3 flex flex-col gap-3 min-w-0">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-semibold truncate">
            <span class="hidden sm:inline">多曲线对比分析图（支持鼠标滚轮/拖拽框选缩放）</span>
            <span class="sm:hidden">多曲线对比分析图</span>
          </span>
          <button class="obs-btn !p-1 shrink-0" @click="lineChartRef?.exportPng('analytics-compare.png')">
            <Camera class="h-3.5 w-3.5" />
          </button>
        </div>

        <div class="h-72 sm:h-80 min-w-0">
          <div
            v-if="selectedMetricIds.length === 0 && selectedGroupIds.length === 0"
            class="flex h-full items-center justify-center rounded-lg border border-dashed border-[var(--border-subtle)] px-4 text-center text-xs text-slate-400"
          >
            请在上方/左侧勾选至少 1 个设备指标或虚拟分组进行对比分析
          </div>
          <LineAreaChart
            v-else
            ref="lineChartRef"
            :series="series"
            persist-key="analytics:overlay"
            :dual-axis="dualAxis"
            :area="false"
            :loading="chartLoading"
          />
        </div>

        <!-- Summary Stats Strip per Series -->
        <div v-if="series.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 border-t border-[var(--border-subtle)] pt-3">
          <div
            v-for="s in series"
            :key="s.id"
            class="rounded-lg bg-[var(--bg-elevated)]/60 px-3 py-2 text-xs min-w-0"
          >
            <div class="truncate font-medium">{{ s.name }}</div>
            <div class="mt-1 flex items-center justify-between gap-2 font-mono text-[11px] text-slate-400 tabular-nums">
              <span>Min {{ s.stats.min ?? '—' }}</span>
              <span>Avg {{ s.stats.avg ?? '—' }}</span>
              <span>Max {{ s.stats.max ?? '—' }} {{ s.unit }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 24h x Date/Weekday Heatmap with Explicit Device Filter -->
    <div class="obs-card p-3.5 sm:p-4 space-y-3 min-w-0 overflow-hidden">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2 min-w-0">
          <h2 class="text-xs font-semibold">
            24 小时 × {{ heatmapDimension === 'weekday_hour' ? '星期' : '日期' }}分布热力图
          </h2>
          <span
            class="rounded px-1.5 py-0.5 font-mono text-[11px] tabular-nums whitespace-nowrap"
            :class="
              effectiveHeatmapDeviceIds.length === 0
                ? 'bg-amber-500/15 text-amber-500'
                : 'bg-brand/10 text-brand'
            "
          >
            已纳入 {{ effectiveHeatmapDeviceIds.length }} / {{ heatmapCandidates.length }} 台设备
          </span>
          <span
            v-if="isHeatmapCustomized"
            class="rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-500 whitespace-nowrap"
          >
            已自定义筛选
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 sm:gap-2 text-xs min-w-0">
          <select v-model="heatmapRole" class="obs-input !w-auto max-w-full !py-1 !text-xs">
            <option v-for="opt in heatmapRoleOptions" :key="opt.value" :value="opt.value">
              {{ opt.label }}
            </option>
          </select>

          <select v-model="heatmapDimension" class="obs-input !w-auto max-w-full !py-1 !text-xs">
            <option value="date_hour">日期 × 24h</option>
            <option value="weekday_hour">星期 × 24h</option>
          </select>

          <select v-model="heatmapAgg" class="obs-input !w-auto max-w-full !py-1 !text-xs">
            <option value="auto">聚合: 智能默认</option>
            <option value="sum">求和 (SUM)</option>
            <option value="avg">均值 (AVG)</option>
            <option value="max">峰值 (MAX)</option>
          </select>

          <button
            type="button"
            class="obs-btn !py-1 !text-xs"
            :class="heatmapFilterOpen ? 'border-brand/50 text-brand' : ''"
            @click="heatmapFilterOpen = !heatmapFilterOpen"
          >
            <Filter class="h-3.5 w-3.5" />
            设备筛选
            <span
              class="rounded px-1 py-0.5 font-mono text-[10px] tabular-nums"
              :class="
                effectiveHeatmapDeviceIds.length === 0
                  ? 'bg-amber-500/15 text-amber-500'
                  : isHeatmapCustomized
                    ? 'bg-sky-500/15 text-sky-500'
                    : 'bg-brand/10 text-brand'
              "
            >
              {{ effectiveHeatmapDeviceIds.length }}/{{ heatmapCandidates.length }}
            </span>
          </button>

          <button
            class="obs-btn !p-1"
            title="导出热力图 PNG"
            @click="heatmapChartRef?.exportPng(`heatmap-${heatmapRole}.png`)"
          >
            <Camera class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <!-- Heatmap Device Filter Strip -->
      <div
        v-if="heatmapFilterOpen"
        class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 p-3 space-y-2.5"
      >
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div class="text-[11px] text-slate-400">
            选择参与当前热力图叠加/均值计算的设备（按指标类型分别自动保存，避免串联总插座重复累加或无关传感器拉偏均值）
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-if="heatmapRole === 'power'"
              type="button"
              class="obs-btn !py-0.5 !px-2 !text-[11px]"
              @click="selectBillingHeatmapDevices"
            >
              仅选计费设备
            </button>
            <button
              type="button"
              class="obs-btn !py-0.5 !px-2 !text-[11px]"
              @click="selectAllHeatmapDevices"
            >
              全选
            </button>
            <button
              type="button"
              class="obs-btn !py-0.5 !px-2 !text-[11px]"
              @click="clearHeatmapDevices"
            >
              全不选
            </button>
            <button
              v-if="isHeatmapCustomized"
              type="button"
              class="obs-btn !py-0.5 !px-2 !text-[11px] text-sky-500"
              @click="resetHeatmapDevicesDefault"
            >
              <RotateCcw class="h-3 w-3" />
              恢复默认
            </button>
          </div>
        </div>

        <div v-if="heatmapCandidates.length > 6" class="relative max-w-xs">
          <Search class="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
          <input
            v-model="heatmapDeviceSearch"
            type="text"
            placeholder="搜索设备名或房间..."
            class="obs-input !pl-8 !py-1 !text-xs"
          />
        </div>

        <div v-if="filteredHeatmapCandidates.length" class="flex flex-wrap gap-2">
          <button
            v-for="cand in filteredHeatmapCandidates"
            :key="cand.deviceId"
            type="button"
            class="inline-flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs transition-all"
            :class="
              effectiveHeatmapDeviceIds.includes(cand.deviceId)
                ? 'border-brand/60 bg-brand/10 text-[var(--text-primary)] font-medium'
                : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]/70 text-slate-400 opacity-75 hover:opacity-100'
            "
            @click="toggleHeatmapDevice(cand.deviceId)"
          >
            <span
              class="flex h-3.5 w-3.5 items-center justify-center rounded border text-[10px]"
              :class="
                effectiveHeatmapDeviceIds.includes(cand.deviceId)
                  ? 'border-brand bg-brand text-white'
                  : 'border-slate-400/60 bg-transparent'
              "
            >
              <Check v-if="effectiveHeatmapDeviceIds.includes(cand.deviceId)" class="h-2.5 w-2.5" />
            </span>
            <span>{{ cand.deviceName }}</span>
            <span class="text-[10px] text-slate-400">{{ cand.roomName }}</span>
            <span
              v-if="heatmapRole === 'power' && cand.billingEnabled"
              class="rounded bg-emerald-500/10 px-1 py-0.5 text-[10px] text-emerald-500"
            >
              计费
            </span>
            <span
              v-if="cand.liveValue != null"
              class="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] tabular-nums"
              :class="effectiveHeatmapDeviceIds.includes(cand.deviceId) ? 'text-brand' : 'text-slate-400'"
            >
              {{ cand.liveValue.toFixed(1) }} {{ cand.unit }}
            </span>
          </button>
        </div>

        <div v-else class="py-2 text-center text-[11px] text-slate-400">
          {{
            heatmapCandidates.length
              ? '无匹配搜索条件的设备'
              : '当前家庭 / 房间范围内暂无该指标类型的可用设备'
          }}
        </div>
      </div>

      <div class="h-64 sm:h-72 min-w-0">
        <div
          v-if="heatmapCandidates.length > 0 && effectiveHeatmapDeviceIds.length === 0"
          class="flex h-full items-center justify-center rounded-lg border border-dashed border-[var(--border-subtle)] text-xs text-slate-400"
        >
          未选择任何设备，请在上方设备筛选器中勾选至少 1 台设备参与热力图统计
        </div>
        <HeatmapChart
          v-else
          ref="heatmapChartRef"
          :dates="heatmapData?.dates || []"
          :hours="heatmapData?.hours || []"
          :cells="heatmapData?.cells || []"
          :min="heatmapData?.min || 0"
          :max="heatmapData?.max || 100"
          :unit="heatmapData?.unit || ''"
          :loading="heatmapLoading"
        />
      </div>
    </div>
  </div>
</template>
