<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Download,
  FileSpreadsheet,
  FileJson,
  Receipt,
  Calendar,
  Home,
  DoorOpen,
  ChevronDown,
  ChevronRight,
  Search,
  RefreshCw,
  AlertTriangle,
  Zap,
  Globe,
  CheckSquare,
  Square,
  MinusSquare,
} from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'

const filters = useFilterStore()
const realtime = useRealtimeStore()
const toast = useToastStore()

type ExportRangePreset =
  | 'sync_top'
  | 'today'
  | 'yesterday'
  | '24h'
  | '7d'
  | '30d'
  | 'this_month'
  | 'last_month'
  | 'this_year'
  | 'all_time'
  | 'custom'

const RANGE_PRESETS: Array<{ value: ExportRangePreset; label: string }> = [
  { value: 'sync_top', label: '跟随顶部' },
  { value: 'today', label: '今日' },
  { value: 'yesterday', label: '昨日' },
  { value: '24h', label: '近 24h' },
  { value: '7d', label: '近 7 天' },
  { value: '30d', label: '近 30 天' },
  { value: 'this_month', label: '本月' },
  { value: 'last_month', label: '上月' },
  { value: 'this_year', label: '今年' },
  { value: 'all_time', label: '全量历史' },
  { value: 'custom', label: '自定义' },
]

// Independent Export Scope & Time Range
const rangePreset = ref<ExportRangePreset>('sync_top')
const customStart = ref('')
const customEnd = ref('')
const exportHomeId = ref<string | null>(filters.homeId)
const exportRoomId = ref<string | null>(filters.roomId)

// Telemetry Export Parameters
const format = ref<'csv_wide' | 'csv_long' | 'json'>('csv_wide')
const granularity = ref<'raw' | '5s' | '1m' | '5m' | '15m' | '1h' | '1d'>('1m')
const agg = ref<'avg' | 'min' | 'max' | 'last' | 'all'>('avg')
const tsFormat = ref<'excel' | 'iso' | 'unix_s' | 'unix_ms'>('excel')
const jsonLayout = ref<'records' | 'by_metric' | 'ndjson'>('records')
const timezone = ref('Asia/Shanghai')
const defaultTzFromServer = ref('Asia/Shanghai')
const commonTimezones = ref<string[]>([
  'Asia/Shanghai',
  'Asia/Hong_Kong',
  'Asia/Taipei',
  'Asia/Tokyo',
  'Asia/Singapore',
  'UTC',
  'Europe/London',
  'Europe/Berlin',
  'America/New_York',
  'America/Los_Angeles',
  'Australia/Sydney',
])
const earliestDataTs = ref<string | null>(null)
const latestDataTs = ref<string | null>(null)

// Energy Detail Export Granularity
const energyDetailGranularity = ref<'hour' | 'day'>('hour')

// Collapsible Device-Metric Picker State
const metricSearch = ref('')
const selectedMetricIds = ref<number[]>([])
const expandedDeviceIds = ref<Set<string>>(new Set())

// Live Row/Size Estimate & Download Busy State
const estimating = ref(false)
const downloading = ref(false)
const estimate = ref<{
  metric_count: number
  estimated_points: number
  estimated_rows: number
  estimated_bytes: number
  estimated_size_pretty: string
  warning: string | null
  resolved_start?: string
  resolved_end?: string
} | null>(null)
const estimateError = ref('')
let estimateTimer: ReturnType<typeof setTimeout> | null = null

function toLocalDatetimeInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function initCustomInputsFromResolved() {
  const w = resolvedWindow.value
  if (w.start && w.end) {
    customStart.value = toLocalDatetimeInput(new Date(w.start))
    customEnd.value = toLocalDatetimeInput(new Date(w.end))
  } else {
    const now = new Date()
    customEnd.value = toLocalDatetimeInput(now)
    customStart.value = toLocalDatetimeInput(new Date(now.getTime() - 24 * 3600 * 1000))
  }
}

function selectRangePreset(p: ExportRangePreset) {
  if (p === 'custom' && (!customStart.value || !customEnd.value)) {
    initCustomInputsFromResolved()
  }
  rangePreset.value = p
}

function syncScopeFromTopBar() {
  exportHomeId.value = filters.homeId
  exportRoomId.value = filters.roomId
  rangePreset.value = 'sync_top'
  toast.info('已同步顶部家庭、房间与时间范围')
}

const availableRooms = computed(() => {
  if (!exportHomeId.value) {
    return realtime.homes.flatMap((h) => h.rooms)
  }
  const h = realtime.homes.find((x) => x.id === exportHomeId.value)
  return h ? h.rooms : []
})

function onHomeChange(homeIdVal: string) {
  exportHomeId.value = homeIdVal || null
  exportRoomId.value = null
  pruneSelectionToScope()
}

function onRoomChange(roomIdVal: string) {
  exportRoomId.value = roomIdVal || null
  pruneSelectionToScope()
}

const scopedDeviceGroups = computed(() => {
  const q = metricSearch.value.trim().toLowerCase()
  return realtime.devices
    .filter((d) => {
      if (exportHomeId.value && d.home_id !== exportHomeId.value) return false
      if (exportRoomId.value && d.room_id !== exportRoomId.value) return false
      return true
    })
    .map((d) => {
      const activeMetrics = d.metrics.filter((m) => m.poll_enabled)
      const matchedMetrics = q
        ? activeMetrics.filter(
            (m) =>
              d.effective_name.toLowerCase().includes(q) ||
              (d.room_name || '').toLowerCase().includes(q) ||
              (d.home_name || '').toLowerCase().includes(q) ||
              m.effective_name.toLowerCase().includes(q) ||
              m.semantic_role.toLowerCase().includes(q),
          )
        : activeMetrics
      return {
        device: d,
        metrics: matchedMetrics,
      }
    })
    .filter((g) => g.metrics.length > 0)
})

const allScopedMetricIds = computed(() =>
  scopedDeviceGroups.value.flatMap((g) => g.metrics.map((m) => m.id)),
)

function pruneSelectionToScope() {
  const valid = new Set(allScopedMetricIds.value)
  selectedMetricIds.value = selectedMetricIds.value.filter((id) => valid.has(id))
}

const resolvedWindow = computed<{
  start: string | null
  end: string | null
  allTime: boolean
  label: string
}>(() => {
  const now = new Date()
  const p = rangePreset.value
  if (p === 'sync_top') {
    const tr = filters.timeRange
    return {
      start: tr.start,
      end: tr.end,
      allTime: false,
      label: `${new Date(tr.start).toLocaleString()} ~ ${new Date(tr.end).toLocaleString()}`,
    }
  }
  if (p === 'all_time') {
    return {
      start: earliestDataTs.value,
      end: now.toISOString(),
      allTime: true,
      label: earliestDataTs.value
        ? `全量历史 (${new Date(earliestDataTs.value).toLocaleString()} ~ 现在)`
        : '全量历史（从最早采集点至现在）',
    }
  }
  if (p === 'custom') {
    const s = customStart.value ? new Date(customStart.value) : new Date(now.getTime() - 86400_000)
    const e = customEnd.value ? new Date(customEnd.value) : now
    return {
      start: s.toISOString(),
      end: e.toISOString(),
      allTime: false,
      label: `${s.toLocaleString()} ~ ${e.toLocaleString()}`,
    }
  }

  let s = new Date(now)
  let e = new Date(now)
  if (p === 'today') {
    s.setHours(0, 0, 0, 0)
  } else if (p === 'yesterday') {
    e.setHours(0, 0, 0, 0)
    s = new Date(e.getTime() - 86400_000)
  } else if (p === '24h') {
    s = new Date(now.getTime() - 24 * 3600_000)
  } else if (p === '7d') {
    s = new Date(now.getTime() - 7 * 86400_000)
  } else if (p === '30d') {
    s = new Date(now.getTime() - 30 * 86400_000)
  } else if (p === 'this_month') {
    s = new Date(now.getFullYear(), now.getMonth(), 1, 0, 0, 0, 0)
  } else if (p === 'last_month') {
    s = new Date(now.getFullYear(), now.getMonth() - 1, 1, 0, 0, 0, 0)
    e = new Date(now.getFullYear(), now.getMonth(), 1, 0, 0, 0, 0)
  } else if (p === 'this_year') {
    s = new Date(now.getFullYear(), 0, 1, 0, 0, 0, 0)
  }
  return {
    start: s.toISOString(),
    end: e.toISOString(),
    allTime: false,
    label: `${s.toLocaleString()} ~ ${e.toLocaleString()}`,
  }
})

// Device accordion helpers
function isDeviceExpanded(devId: string): boolean {
  return expandedDeviceIds.value.has(devId)
}

function toggleDeviceExpand(devId: string) {
  const next = new Set(expandedDeviceIds.value)
  if (next.has(devId)) next.delete(devId)
  else next.add(devId)
  expandedDeviceIds.value = next
}

function expandAllDevices() {
  expandedDeviceIds.value = new Set(scopedDeviceGroups.value.map((g) => g.device.id))
}

function collapseAllDevices() {
  expandedDeviceIds.value = new Set()
}

function deviceSelectionState(metricIds: number[]): 'all' | 'some' | 'none' {
  if (!metricIds.length) return 'none'
  const hit = metricIds.filter((id) => selectedMetricIds.value.includes(id)).length
  if (hit === 0) return 'none'
  if (hit === metricIds.length) return 'all'
  return 'some'
}

function toggleDeviceMetrics(metricIds: number[]) {
  const state = deviceSelectionState(metricIds)
  const cur = new Set(selectedMetricIds.value)
  if (state === 'all') {
    for (const id of metricIds) cur.delete(id)
  } else {
    for (const id of metricIds) cur.add(id)
  }
  selectedMetricIds.value = Array.from(cur)
}

function toggleMetric(id: number) {
  const idx = selectedMetricIds.value.indexOf(id)
  if (idx >= 0) selectedMetricIds.value.splice(idx, 1)
  else selectedMetricIds.value.push(id)
}

function selectAllScopedMetrics() {
  selectedMetricIds.value = [...allScopedMetricIds.value]
}

function clearSelectedMetrics() {
  selectedMetricIds.value = []
}

function buildTimeParams() {
  const w = resolvedWindow.value
  return {
    start: w.allTime ? null : w.start,
    end: w.allTime ? null : w.end,
    all_time: w.allTime ? true : null,
  }
}

async function fetchEstimate() {
  estimating.value = true
  estimateError.value = ''
  try {
    const q = buildQuery({
      format: format.value,
      granularity: granularity.value,
      agg: granularity.value === 'raw' ? 'avg' : agg.value,
      json_layout: jsonLayout.value,
      ...buildTimeParams(),
      metric_ids: selectedMetricIds.value.join(','),
      home_id: exportHomeId.value,
      room_id: exportRoomId.value,
      tz: timezone.value.trim() || defaultTzFromServer.value,
    })
    estimate.value = await apiFetch(`/exports/estimate${q}`)
  } catch (e: any) {
    estimate.value = null
    estimateError.value = e.detail || e.message || '估算失败'
  } finally {
    estimating.value = false
  }
}

function scheduleEstimate() {
  if (estimateTimer) clearTimeout(estimateTimer)
  estimateTimer = setTimeout(fetchEstimate, 280)
}

function extractFilename(resp: Response, fallback: string): string {
  const cd = resp.headers.get('Content-Disposition') || ''
  const match = cd.match(/filename="?([^";]+)"?/i)
  return match ? match[1] : fallback
}

async function triggerDownload(url: string, fallbackName: string, streamDirect = false) {
  downloading.value = true
  try {
    if (streamDirect) {
      // Very large export (> 20 MB): stream natively via browser download manager
      const a = document.createElement('a')
      a.href = url
      a.download = fallbackName
      document.body.appendChild(a)
      a.click()
      a.remove()
      toast.info('数据体量较大，已启动浏览器原生流式下载')
      return
    }

    const resp = await fetch(url, { credentials: 'include' })
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`
      try {
        const errJson = await resp.json()
        detail = errJson.detail || errJson.message || detail
      } catch {
        // ignore
      }
      throw new Error(detail)
    }
    const blob = await resp.blob()
    const filename = extractFilename(resp, fallbackName)
    const objUrl = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = objUrl
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(objUrl), 5000)
    toast.success(`导出成功：${filename}`)
  } catch (e: any) {
    toast.fromError(e, '导出失败')
  } finally {
    downloading.value = false
  }
}

async function downloadTelemetry() {
  if (estimateError.value) {
    toast.error(estimateError.value)
    return
  }
  const q = buildQuery({
    format: format.value,
    granularity: granularity.value,
    agg: granularity.value === 'raw' ? 'avg' : agg.value,
    ts_format: tsFormat.value,
    json_layout: jsonLayout.value,
    ...buildTimeParams(),
    metric_ids: selectedMetricIds.value.join(','),
    home_id: exportHomeId.value,
    room_id: exportRoomId.value,
    tz: timezone.value.trim() || defaultTzFromServer.value,
  })
  const ext =
    format.value === 'json'
      ? jsonLayout.value === 'ndjson'
        ? 'ndjson'
        : 'json'
      : 'csv'
  const isHuge = (estimate.value?.estimated_bytes ?? 0) > 20 * 1024 * 1024
  await triggerDownload(`/api/v1/exports/data${q}`, `mihome_export.${ext}`, isHuge)
}

async function downloadBill(fmt: 'csv' | 'json') {
  const q = buildQuery({
    format: fmt,
    ...buildTimeParams(),
    home_id: exportHomeId.value,
    room_id: exportRoomId.value,
    tz: timezone.value.trim() || defaultTzFromServer.value,
    ts_format: tsFormat.value,
  })
  await triggerDownload(`/api/v1/exports/tariff-bill${q}`, `mihome_bill.${fmt}`)
}

async function downloadEnergyDetail(fmt: 'csv' | 'json') {
  const q = buildQuery({
    format: fmt,
    granularity: energyDetailGranularity.value,
    ...buildTimeParams(),
    home_id: exportHomeId.value,
    room_id: exportRoomId.value,
    tz: timezone.value.trim() || defaultTzFromServer.value,
    ts_format: tsFormat.value,
  })
  await triggerDownload(
    `/api/v1/exports/energy-detail${q}`,
    `mihome_energy_${energyDetailGranularity.value}.${fmt}`,
  )
}

watch(
  () => [
    rangePreset.value,
    customStart.value,
    customEnd.value,
    exportHomeId.value,
    exportRoomId.value,
    format.value,
    granularity.value,
    agg.value,
    jsonLayout.value,
    timezone.value,
    selectedMetricIds.value.join(','),
    filters.timeRange.start,
    filters.timeRange.end,
  ],
  scheduleEstimate,
)

onMounted(async () => {
  try {
    const meta = await apiFetch<{
      default_tz: string
      common_timezones: string[]
      earliest_ts: string | null
      latest_ts: string | null
    }>('/exports/meta')
    if (meta.default_tz) {
      defaultTzFromServer.value = meta.default_tz
      timezone.value = meta.default_tz
    }
    if (meta.common_timezones?.length) {
      commonTimezones.value = meta.common_timezones
    }
    earliestDataTs.value = meta.earliest_ts
    latestDataTs.value = meta.latest_ts
  } catch {
    // Keep sensible fallback defaults
  }

  // Expand first 2 devices by default so users immediately see the collapsible tree pattern
  if (scopedDeviceGroups.value.length) {
    expandedDeviceIds.value = new Set(
      scopedDeviceGroups.value.slice(0, 2).map((g) => g.device.id),
    )
  }
  await fetchEstimate()
})

onUnmounted(() => {
  if (estimateTimer) clearTimeout(estimateTimer)
})
</script>

<template>
  <div class="space-y-4 max-w-6xl">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <Download class="h-4 w-4 text-brand" />
          完整数据导出中心（服务端流式传输）
        </h1>
        <p class="text-xs text-slate-400">
          独立配置导出时间范围、家庭/房间作用域、设备指标树、聚合方式、时间戳与 JSON 结构，支持海量 5s 原始数据与长周期连续聚合零内存堆积流式导出
        </p>
      </div>
      <button class="obs-btn !text-xs" @click="syncScopeFromTopBar">
        <RefreshCw class="h-3.5 w-3.5" /> 同步顶部筛选
      </button>
    </div>

    <!-- Unified Independent Scope & Time Range Card -->
    <div class="obs-card p-4 space-y-3 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 font-semibold">
          <Calendar class="h-4 w-4 text-brand" />
          导出时间范围与家庭 / 房间作用域
        </div>
        <span class="font-mono text-[11px] text-slate-400">
          {{ resolvedWindow.label }}
        </span>
      </div>

      <!-- Time Range Presets -->
      <div class="flex flex-wrap gap-1.5">
        <button
          v-for="rp in RANGE_PRESETS"
          :key="rp.value"
          type="button"
          class="rounded-md border px-2.5 py-1 text-[11px] transition-colors"
          :class="
            rangePreset === rp.value
              ? 'border-brand bg-brand/10 text-brand font-semibold'
              : 'border-[var(--border-subtle)] text-slate-500 hover:text-[var(--text-primary)]'
          "
          @click="selectRangePreset(rp.value)"
        >
          {{ rp.label }}
        </button>
      </div>

      <!-- Custom Exact Start/End Inputs -->
      <div
        v-if="rangePreset === 'custom'"
        class="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 p-3"
      >
        <div>
          <label class="mb-1 block text-[11px] text-slate-400">开始时间（精确到分钟）</label>
          <input v-model="customStart" type="datetime-local" class="obs-input !text-xs font-mono" />
        </div>
        <div>
          <label class="mb-1 block text-[11px] text-slate-400">结束时间（精确到分钟）</label>
          <input v-model="customEnd" type="datetime-local" class="obs-input !text-xs font-mono" />
        </div>
      </div>

      <!-- Cascading Home -> Room Filter & Timezone / Timestamp Format -->
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-1 border-t border-[var(--border-subtle)]">
        <div>
          <label class="mb-1 flex items-center gap-1 font-medium text-[11px] text-slate-400">
            <Home class="h-3 w-3" /> 筛选家庭
          </label>
          <select
            :value="exportHomeId || ''"
            class="obs-input !text-xs"
            @change="onHomeChange(($event.target as HTMLSelectElement).value)"
          >
            <option value="">全部已启用家庭</option>
            <option v-for="h in realtime.homes" :key="h.id" :value="h.id">
              {{ h.name }} ({{ h.region.toUpperCase() }})
            </option>
          </select>
        </div>

        <div>
          <label class="mb-1 flex items-center gap-1 font-medium text-[11px] text-slate-400">
            <DoorOpen class="h-3 w-3" /> 筛选房间
          </label>
          <select
            :value="exportRoomId || ''"
            class="obs-input !text-xs"
            :disabled="!availableRooms.length"
            @change="onRoomChange(($event.target as HTMLSelectElement).value)"
          >
            <option value="">全部房间</option>
            <option v-for="r in availableRooms" :key="r.id" :value="r.id">
              {{ r.name }}
            </option>
          </select>
        </div>

        <div>
          <label class="mb-1 flex items-center gap-1 font-medium text-[11px] text-slate-400">
            <Globe class="h-3 w-3" /> 导出时区（默认取 Docker TZ，支持自定义）
          </label>
          <input
            v-model="timezone"
            list="export-tz-presets"
            placeholder="例如 Asia/Shanghai 或 UTC+8"
            class="obs-input !text-xs font-mono"
          />
          <datalist id="export-tz-presets">
            <option v-for="tzItem in commonTimezones" :key="tzItem" :value="tzItem" />
            <option value="UTC+8" />
            <option value="UTC+0" />
            <option value="UTC-5" />
          </datalist>
        </div>

        <div>
          <label class="mb-1 block font-medium text-[11px] text-slate-400">时间戳格式</label>
          <select v-model="tsFormat" class="obs-input !text-xs">
            <option value="excel">Excel 友好 (YYYY-MM-DD HH:mm:ss)</option>
            <option value="iso">ISO-8601 (带时区偏移)</option>
            <option value="unix_s">Unix 时间戳 (秒)</option>
            <option value="unix_ms">Unix 时间戳 (毫秒)</option>
          </select>
        </div>
      </div>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <!-- Left 2/3: Telemetry Export Config -->
      <div class="obs-card p-4 sm:p-5 lg:col-span-2 space-y-4 text-xs min-w-0">
        <div class="flex flex-wrap items-center justify-between gap-1">
          <h2 class="text-sm font-semibold">时序遥测数据导出</h2>
          <span class="text-[11px] text-slate-400">长周期 1m~1d 自动直读连续聚合视图</span>
        </div>

        <!-- Format Cards -->
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <button
            type="button"
            class="rounded-lg border p-3 text-left transition-colors"
            :class="format === 'csv_wide' ? 'border-brand bg-brand/5' : 'border-[var(--border-subtle)]'"
            @click="format = 'csv_wide'"
          >
            <FileSpreadsheet class="h-4 w-4 text-brand mb-1.5" />
            <div class="font-semibold">CSV 宽表</div>
            <div class="text-[11px] text-slate-400 mt-0.5">每行一个时间点，每列一个设备指标，适合 Excel 画图</div>
          </button>

          <button
            type="button"
            class="rounded-lg border p-3 text-left transition-colors"
            :class="format === 'csv_long' ? 'border-brand bg-brand/5' : 'border-[var(--border-subtle)]'"
            @click="format = 'csv_long'"
          >
            <FileSpreadsheet class="h-4 w-4 text-sky-500 mb-1.5" />
            <div class="font-semibold">CSV 长表 (Tidy)</div>
            <div class="text-[11px] text-slate-400 mt-0.5">标准关系行格式，适合 Pandas / 数据透视表分析</div>
          </button>

          <button
            type="button"
            class="rounded-lg border p-3 text-left transition-colors"
            :class="format === 'json' ? 'border-brand bg-brand/5' : 'border-[var(--border-subtle)]'"
            @click="format = 'json'"
          >
            <FileJson class="h-4 w-4 text-emerald-500 mb-1.5" />
            <div class="font-semibold">JSON / NDJSON</div>
            <div class="text-[11px] text-slate-400 mt-0.5">支持扁平数组、按指标分组或海量流式 NDJSON</div>
          </button>
        </div>

        <!-- Granularity, Aggregation & JSON Structure -->
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div>
            <label class="mb-1 block font-medium">采样 / 聚合粒度</label>
            <select v-model="granularity" class="obs-input !text-xs">
              <option value="raw">原始全量点（未聚合）</option>
              <option value="5s">5 秒对齐桶</option>
              <option value="1m">1 分钟聚合 (CAGG)</option>
              <option value="5m">5 分钟聚合 (CAGG)</option>
              <option value="15m">15 分钟聚合 (CAGG)</option>
              <option value="1h">1 小时聚合 (CAGG)</option>
              <option value="1d">1 天聚合 (CAGG)</option>
            </select>
          </div>

          <div>
            <label class="mb-1 block font-medium">聚合统计方式</label>
            <select
              v-model="agg"
              class="obs-input !text-xs disabled:opacity-50"
              :disabled="granularity === 'raw'"
            >
              <option value="avg">均值 (AVG)</option>
              <option value="min">最小值 (MIN)</option>
              <option value="max">最大值 (MAX)</option>
              <option value="last">最新值 (LAST)</option>
              <option value="all">全统计列 (AVG + MIN + MAX)</option>
            </select>
          </div>

          <div v-if="format === 'json'">
            <label class="mb-1 block font-medium">JSON 输出结构</label>
            <select v-model="jsonLayout" class="obs-input !text-xs">
              <option value="records">扁平记录数组 (records)</option>
              <option value="by_metric">按指标分组字典 (by_metric)</option>
              <option value="ndjson">NDJSON 流式每行一条 (.ndjson)</option>
            </select>
          </div>
          <div v-else class="flex items-end">
            <div class="w-full rounded-lg bg-[var(--bg-elevated)]/60 px-3 py-2 text-[11px] text-slate-400">
              CSV 自动带 UTF-8 BOM，Excel 打开中文零乱码
            </div>
          </div>
        </div>

        <!-- Collapsible Per-Device Metric Tree -->
        <div class="space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <label class="font-medium">
              按设备选择导出指标
              <span class="ml-1 font-normal text-slate-400">
                ({{ selectedMetricIds.length ? `已选 ${selectedMetricIds.length} 项` : '留空导出当前家庭/房间全部参与统计的指标' }})
              </span>
            </label>
            <div class="flex flex-wrap items-center gap-1.5 text-[11px]">
              <button type="button" class="obs-btn !py-0.5 !px-2" @click="expandAllDevices">全部展开</button>
              <button type="button" class="obs-btn !py-0.5 !px-2" @click="collapseAllDevices">全部折叠</button>
              <button type="button" class="obs-btn !py-0.5 !px-2" @click="selectAllScopedMetrics">全选</button>
              <button
                v-if="selectedMetricIds.length"
                type="button"
                class="obs-btn !py-0.5 !px-2 text-rose-500"
                @click="clearSelectedMetrics"
              >
                清空
              </button>
            </div>
          </div>

          <div class="relative">
            <Search class="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
            <input
              v-model="metricSearch"
              type="text"
              placeholder="搜索设备名、房间或指标名称..."
              class="obs-input !pl-8 !py-1.5 !text-xs"
            />
          </div>

          <div class="max-h-72 overflow-y-auto rounded-lg border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]">
            <div v-for="group in scopedDeviceGroups" :key="group.device.id">
              <!-- Device Accordion Header -->
              <div class="flex items-center justify-between gap-2 bg-[var(--bg-canvas)]/50 px-3 py-2 hover:bg-[var(--bg-elevated)]/50">
                <div class="flex items-center gap-2 min-w-0">
                  <button
                    type="button"
                    class="text-slate-400 hover:text-brand shrink-0"
                    @click="toggleDeviceExpand(group.device.id)"
                  >
                    <ChevronDown v-if="isDeviceExpanded(group.device.id)" class="h-4 w-4" />
                    <ChevronRight v-else class="h-4 w-4" />
                  </button>

                  <button
                    type="button"
                    class="text-brand shrink-0"
                    :title="deviceSelectionState(group.metrics.map((m) => m.id)) === 'all' ? '取消该设备全部指标' : '全选该设备指标'"
                    @click="toggleDeviceMetrics(group.metrics.map((m) => m.id))"
                  >
                    <CheckSquare
                      v-if="deviceSelectionState(group.metrics.map((m) => m.id)) === 'all'"
                      class="h-4 w-4"
                    />
                    <MinusSquare
                      v-else-if="deviceSelectionState(group.metrics.map((m) => m.id)) === 'some'"
                      class="h-4 w-4"
                    />
                    <Square v-else class="h-4 w-4 text-slate-400" />
                  </button>

                  <button
                    type="button"
                    class="flex flex-col sm:flex-row sm:items-center sm:gap-2 min-w-0 text-left"
                    @click="toggleDeviceExpand(group.device.id)"
                  >
                    <span class="font-semibold truncate max-w-full">{{ group.device.effective_name }}</span>
                    <span class="text-[10px] text-slate-400 truncate max-w-full">
                      {{ group.device.home_name || '未分配家庭' }} / {{ group.device.room_name || '未分配房间' }}
                    </span>
                  </button>
                </div>

                <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[10px] text-slate-400 shrink-0">
                  {{ group.metrics.filter((m) => selectedMetricIds.includes(m.id)).length }} / {{ group.metrics.length }}
                </span>
              </div>

              <!-- Expanded Device Metrics -->
              <div
                v-if="isDeviceExpanded(group.device.id)"
                class="grid grid-cols-1 sm:grid-cols-2 gap-1.5 px-3 sm:px-7 py-2.5 bg-[var(--bg-surface)]"
              >
                <label
                  v-for="m in group.metrics"
                  :key="m.id"
                  class="flex items-center justify-between gap-2 rounded-md border border-[var(--border-subtle)]/70 px-2.5 py-1.5 hover:bg-[var(--bg-elevated)]/60 cursor-pointer"
                >
                  <div class="flex items-center gap-2 min-w-0">
                    <input
                      type="checkbox"
                      :checked="selectedMetricIds.includes(m.id)"
                      class="accent-brand shrink-0"
                      @change="toggleMetric(m.id)"
                    />
                    <span class="truncate">{{ m.effective_name }}</span>
                  </div>
                  <span class="font-mono text-[10px] text-slate-400 shrink-0">
                    {{ m.unit || m.semantic_role }}
                  </span>
                </label>
              </div>
            </div>

            <div v-if="!scopedDeviceGroups.length" class="p-6 text-center text-slate-400">
              当前家庭/房间筛选条件下暂无可导出的活跃设备指标
            </div>
          </div>
        </div>

        <!-- Estimation & Download Bar -->
        <div class="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3.5">
          <div class="space-y-1">
            <div v-if="estimateError" class="flex items-center gap-1.5 text-rose-500 font-medium">
              <AlertTriangle class="h-3.5 w-3.5 shrink-0" />
              <span>{{ estimateError }}</span>
            </div>
            <div v-else-if="estimate" class="flex flex-wrap items-center gap-2 text-[11px]">
              <span class="rounded bg-[var(--bg-elevated)] px-2 py-0.5 font-mono tabular-nums text-[var(--text-primary)]">
                预计 {{ estimate.estimated_rows.toLocaleString() }} 行 · 约 {{ estimate.estimated_size_pretty }}
              </span>
              <span class="text-slate-400 font-mono">
                {{ estimate.metric_count }} 项指标
              </span>
              <span v-if="estimating" class="text-slate-400">更新估算中...</span>
            </div>
            <div v-else class="text-[11px] text-slate-400">正在估算导出体量...</div>

            <div
              v-if="estimate?.warning"
              class="flex items-center gap-1 text-[11px] text-amber-500"
            >
              <AlertTriangle class="h-3 w-3 shrink-0" />
              <span>{{ estimate.warning }}</span>
            </div>
          </div>

          <button
            class="obs-btn-primary w-full sm:w-auto !px-5 !py-2"
            :disabled="downloading || Boolean(estimateError)"
            @click="downloadTelemetry"
          >
            <Download class="h-4 w-4" />
            {{ downloading ? '正在导出...' : '开始流式下载' }}
          </button>
        </div>
      </div>

      <!-- Right 1/3: Energy & Tariff Reports -->
      <div class="space-y-4 text-xs min-w-0">
        <!-- Card 1: Hourly / Daily Energy & Cost Detail (NEW) -->
        <div class="obs-card p-4 sm:p-5 space-y-3.5">
          <div class="space-y-1.5">
            <div class="flex items-center gap-2 text-sm font-semibold">
              <Zap class="h-4 w-4 text-brand" />
              分时段电量与电费明细
            </div>
            <p class="text-slate-400 leading-relaxed">
              直接复用小时级电量预聚合表，按上方所选时间范围与家庭/房间导出每小时或每日的总耗电、预估电费及各计费设备分列电量。
            </p>
          </div>

          <div class="flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-1">
            <button
              type="button"
              class="flex-1 rounded-md py-1 text-[11px] font-medium transition-colors"
              :class="energyDetailGranularity === 'hour' ? 'bg-brand text-white' : 'text-slate-500'"
              @click="energyDetailGranularity = 'hour'"
            >
              按小时明细
            </button>
            <button
              type="button"
              class="flex-1 rounded-md py-1 text-[11px] font-medium transition-colors"
              :class="energyDetailGranularity === 'day' ? 'bg-brand text-white' : 'text-slate-500'"
              @click="energyDetailGranularity = 'day'"
            >
              按天明细
            </button>
          </div>

          <div class="space-y-2">
            <button
              class="obs-btn-primary w-full !py-2"
              :disabled="downloading"
              @click="downloadEnergyDetail('csv')"
            >
              <Download class="h-3.5 w-3.5" />
              导出{{ energyDetailGranularity === 'hour' ? '小时' : '每日' }}电量明细 (CSV)
            </button>
            <button
              class="obs-btn w-full !py-2"
              :disabled="downloading"
              @click="downloadEnergyDetail('json')"
            >
              <FileJson class="h-3.5 w-3.5" />
              导出{{ energyDetailGranularity === 'hour' ? '小时' : '每日' }}电量明细 (JSON)
            </button>
          </div>
        </div>

        <!-- Card 2: Tariff Bill Summary -->
        <div class="obs-card p-4 sm:p-5 space-y-3.5">
          <div class="space-y-1.5">
            <div class="flex items-center gap-2 text-sm font-semibold">
              <Receipt class="h-4 w-4 text-amber-500" />
              电费账单汇总报表
            </div>
            <p class="text-slate-400 leading-relaxed">
              按上方所选时间区间、家庭/房间与导出时区，导出完整的峰平谷分时耗电拆解、阶梯电价加价及各设备分摊电费汇总账单。
            </p>
          </div>

          <div class="space-y-2">
            <button
              class="obs-btn-primary w-full !py-2"
              :disabled="downloading"
              @click="downloadBill('csv')"
            >
              <Download class="h-3.5 w-3.5" /> 导出电费账单汇总 (CSV / Excel)
            </button>
            <button
              class="obs-btn w-full !py-2"
              :disabled="downloading"
              @click="downloadBill('json')"
            >
              <FileJson class="h-3.5 w-3.5" /> 导出电费账单汇总 (JSON)
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
