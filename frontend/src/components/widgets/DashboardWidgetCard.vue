<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  GripHorizontal,
  Settings2,
  Trash2,
  Zap,
  Wifi,
  Activity,
  Thermometer,
  RefreshCw,
  Maximize2,
  X,
  Copy,
  ImageDown,
  CopyPlus,
  Database,
  AlertTriangle,
  ArrowUp,
  ArrowDown,
} from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import { useUiStore } from '@/stores/ui'
import LineAreaChart from '@/components/charts/LineAreaChart.vue'
import EnergyBarChart from '@/components/charts/EnergyBarChart.vue'
import ShareDonutChart, { type ShareChartItem } from '@/components/charts/ShareDonutChart.vue'
import StateTimelineChart, { type TimelineTrack } from '@/components/charts/StateTimelineChart.vue'
import HeatmapChart from '@/components/charts/HeatmapChart.vue'
import SparklineMini from '@/components/charts/SparklineMini.vue'
import {
  captureElementToPngBlob,
  copyPngBlobToClipboard,
  downloadPngBlob,
} from '@/utils/widgetImage'
import { resolveWidgetTimeRange, widgetTimePresetLabel } from '@/utils/widgetScope'
import {
  appendAndPruneSeriesPoints,
  isFixedStartRollingPreset,
  isRollingTimeWindow,
  recomputeSeriesStats,
  shouldResyncRealtimeLine,
} from '@/utils/realtimeSeriesWindow'
import type { DashboardWidget, MiDevice, TimeseriesSeries, VirtualGroup } from '@/types/api'

const props = defineProps<{
  widget: DashboardWidget
  viewId?: string
  editMode: boolean
  overviewSummary: any
  mobileStack?: boolean
  canMoveUp?: boolean
  canMoveDown?: boolean
}>()

const emit = defineEmits<{
  configure: [widget: DashboardWidget]
  duplicate: [widget: DashboardWidget]
  remove: [id: string]
  moveUp: []
  moveDown: []
}>()

const filters = useFilterStore()
const realtime = useRealtimeStore()
const toast = useToastStore()
const ui = useUiStore()

const loading = ref(false)
let silentFetchInFlight = false
let lastLineFullFetchAt = 0
const capturing = ref(false)
const fullscreenOpen = ref(false)
const cardRootRef = ref<HTMLElement | null>(null)
const fullscreenCardRef = ref<HTMLElement | null>(null)
const chartCompRef = ref<any>(null)
const fullscreenChartRef = ref<any>(null)
const nowTick = ref(Date.now())
let tickTimer: ReturnType<typeof setInterval> | null = null

// Widget-specific data buckets
const lineSeries = ref<TimeseriesSeries[]>([])
const energyData = ref<any>(null)
const shareData = ref<any>(null)
const timelineData = ref<{ start: string; end: string; tracks: TimelineTrack[] } | null>(null)
const heatmapData = ref<any>(null)
const sparklines = ref<Record<string, number[]>>({})
const sparklineStats = ref<Record<string, { min: number; max: number; avg: number; latest: number }>>({})
const virtualGroups = ref<VirtualGroup[]>([])
const scopedOverview = ref<any>(null)

// Interactive in-card quick state overrides
const localEnergyGran = ref<'auto' | 'hour' | 'day' | 'month' | null>(null)
const localHeatmapDim = ref<'date_hour' | 'weekday_hour' | null>(null)
const localGridCategory = ref<string | null>(null)

const cfg = computed(() => props.widget.config || {})
const chartPersistKey = computed(() =>
  props.viewId ? `dashboard:${props.viewId}:${props.widget.i}` : undefined,
)

// Resolve per-widget independent scope (falls back to global TopBar filters)
const effHomeId = computed(() => cfg.value.home_id || filters.homeId)
const effRoomId = computed(() => cfg.value.room_id || (cfg.value.home_id ? null : filters.roomId))
const effTimeRange = computed(() => resolveWidgetTimeRange(cfg.value.time_preset, filters.timeRange))

const scopeOverrideLabel = computed(() => {
  const parts: string[] = []
  if (cfg.value.home_id) {
    const h = realtime.homes.find((x) => x.id === cfg.value.home_id)
    if (h) parts.push(h.name)
  }
  if (cfg.value.room_id) {
    for (const h of realtime.homes) {
      const r = h.rooms.find((x) => x.id === cfg.value.room_id)
      if (r) {
        parts.push(r.name)
        break
      }
    }
  }
  const tp = widgetTimePresetLabel(cfg.value.time_preset)
  if (tp) parts.push(tp)
  return parts.join(' · ')
})

// ---------------- 1. KPI Metric ----------------
const kpiTargetMetricIds = computed<number[]>(() => {
  const mode = cfg.value.mode || 'role_sum'
  if (mode === 'metrics_sum' || mode === 'metrics_avg') {
    return (cfg.value.metric_ids || []).map(Number)
  }
  if (mode === 'role_sum' || mode === 'role_avg' || mode === 'billing_sum') {
    const role = cfg.value.semantic_role || 'power'
    const ids: number[] = []
    for (const d of realtime.devices) {
      if (effHomeId.value && d.home_id !== effHomeId.value) continue
      if (effRoomId.value && d.room_id !== effRoomId.value) continue
      if (!d.stats_enabled) continue
      if (mode === 'billing_sum' && !d.billing_enabled) continue
      for (const m of d.metrics) {
        if (m.semantic_role === role && m.poll_enabled && m.stats_enabled) {
          ids.push(m.id)
        }
      }
    }
    return ids
  }
  return []
})

const kpiSparklineValues = computed<number[]>(() => {
  const mode = cfg.value.mode || 'role_sum'
  if (mode === 'virtual_group' && cfg.value.kpi_group_id) {
    return sparklines.value[`group:${cfg.value.kpi_group_id}`] || []
  }
  const mids = kpiTargetMetricIds.value
  if (!mids.length) return []
  if (mids.length === 1) return sparklines.value[String(mids[0])] || []
  // Aggregate sparkline arrays across multiple metrics by index
  const arrays = mids.map((id) => sparklines.value[String(id)] || []).filter((a) => a.length > 0)
  if (!arrays.length) return []
  const minLen = Math.min(...arrays.map((a) => a.length))
  const isAvg = mode === 'role_avg' || mode === 'metrics_avg'
  const out: number[] = []
  for (let i = 0; i < minLen; i++) {
    const s = arrays.reduce((acc, a) => acc + a[a.length - minLen + i], 0)
    out.push(Number((isAvg ? s / arrays.length : s).toFixed(2)))
  }
  return out
})

const liveKpiValue = computed(() => {
  const mode = cfg.value.mode || 'role_sum'
  const decimals = Number(cfg.value.decimals ?? 1)
  const baseColor = cfg.value.color || '#FF6900'

  const resolveThresholdColor = (val: number | null) => {
    if (val === null) return baseColor
    const danger = cfg.value.danger_threshold
    const warn = cfg.value.warn_threshold
    if (danger !== null && danger !== undefined && danger !== '' && val >= Number(danger)) {
      return '#EF4444'
    }
    if (warn !== null && warn !== undefined && warn !== '' && val >= Number(warn)) {
      return '#F59E0B'
    }
    return baseColor
  }

  if (mode === 'online_devices') {
    const devs = realtime.devices.filter(
      (d) =>
        (!effHomeId.value || d.home_id === effHomeId.value) &&
        (!effRoomId.value || d.room_id === effRoomId.value),
    )
    const on = devs.filter((d) => d.is_online).length
    const off = devs.length - on
    return {
      primary: `${on} / ${devs.length}`,
      sub: off > 0 ? `${off} 台离线` : '全部在线',
      unit: '',
      color: off > 0 ? '#F59E0B' : baseColor,
      peak: null as number | null,
      avg: null as number | null,
    }
  }

  if (mode === 'virtual_group') {
    const vg = virtualGroups.value.find((g) => g.id === cfg.value.kpi_group_id)
    if (!vg) {
      return { primary: '—', sub: '未选择虚拟分组', unit: cfg.value.unit || '', color: baseColor, peak: null, avg: null }
    }
    const vals: number[] = []
    for (const it of vg.items) {
      const live = realtime.latestMetrics[it.metric_id]
      if (live && live.v != null) vals.push(live.v * (it.weight || 1))
    }
    let num: number | null = vg.live_value
    if (vals.length) {
      if (vg.aggregation === 'avg') num = vals.reduce((a, b) => a + b, 0) / vals.length
      else if (vg.aggregation === 'max') num = Math.max(...vals)
      else if (vg.aggregation === 'min') num = Math.min(...vals)
      else num = vals.reduce((a, b) => a + b, 0)
    }
    const st = sparklineStats.value[`group:${cfg.value.kpi_group_id}`]
    const sp = kpiSparklineValues.value
    return {
      primary: num != null ? num.toFixed(decimals) : '—',
      sub: vg.name,
      unit: cfg.value.unit || vg.unit || '',
      color: resolveThresholdColor(num),
      peak: st?.max ?? (sp.length ? Math.max(...sp) : null),
      avg: st?.avg ?? (sp.length ? sp.reduce((a, b) => a + b, 0) / sp.length : null),
    }
  }

  const vals: number[] = []
  let detectedUnit = ''
  const targetSet = new Set(kpiTargetMetricIds.value)
  for (const d of realtime.devices) {
    for (const m of d.metrics) {
      if (targetSet.has(m.id) && m.last_value_num != null) {
        vals.push(m.last_value_num)
        if (!detectedUnit && m.unit) detectedUnit = m.unit
      }
    }
  }
  const role = cfg.value.semantic_role || 'power'
  const unit = cfg.value.unit || detectedUnit || (role === 'power' ? 'W' : '')
  if (!vals.length) {
    return { primary: '0', sub: '等待采集数据', unit, color: baseColor, peak: null, avg: null }
  }
  const isAvg = mode === 'role_avg' || mode === 'metrics_avg'
  const num = isAvg ? vals.reduce((a, b) => a + b, 0) / vals.length : vals.reduce((a, b) => a + b, 0)
  const sp = kpiSparklineValues.value
  const singleStat =
    kpiTargetMetricIds.value.length === 1 ? sparklineStats.value[String(kpiTargetMetricIds.value[0])] : null
  return {
    primary: num.toFixed(decimals),
    sub:
      mode === 'billing_sum'
        ? `${vals.length} 台计费设备实时汇总`
        : `${vals.length} 个指标${isAvg ? '均值' : '汇总'}`,
    unit,
    color: resolveThresholdColor(num),
    peak: singleStat?.max ?? (sp.length ? Math.max(...sp) : null),
    avg: singleStat?.avg ?? (sp.length ? sp.reduce((a, b) => a + b, 0) / sp.length : null),
  }
})

// ---------------- 2. Tariff Cost ----------------
const effOverview = computed(() => {
  if (cfg.value.home_id || cfg.value.room_id) return scopedOverview.value || props.overviewSummary
  return props.overviewSummary
})

const tariffViewData = computed(() => {
  const ov = effOverview.value || {}
  const cur = ov.currency_symbol || '¥'
  const period = cfg.value.period || 'today'
  if (period === 'global_range' && energyData.value?.tariff) {
    const t = energyData.value.tariff
    return {
      primaryCost: Number(t.total_cost || 0),
      primaryKwh: Number(t.total_kwh || 0),
      primaryLabel: widgetTimePresetLabel(cfg.value.time_preset) || '当前区间',
      secondaryLabel: '本月累计',
      secondaryKwh: Number(ov.month_kwh || 0),
      secondaryCost: Number(ov.month_cost || 0),
      cur,
    }
  }
  if (period === 'month') {
    return {
      primaryCost: Number(ov.month_cost || 0),
      primaryKwh: Number(ov.month_kwh || 0),
      primaryLabel: '本月累计',
      secondaryLabel: '今日已用',
      secondaryKwh: Number(ov.today_kwh || 0),
      secondaryCost: Number(ov.today_cost || 0),
      cur,
    }
  }
  return {
    primaryCost: Number(ov.today_cost || 0),
    primaryKwh: Number(ov.today_kwh || 0),
    primaryLabel: '今日',
    secondaryLabel: '本月累计',
    secondaryKwh: Number(ov.month_kwh || 0),
    secondaryCost: Number(ov.month_cost || 0),
    cur,
  }
})

const budgetProgress = computed(() => {
  const b = Number(cfg.value.monthly_budget)
  if (!Number.isFinite(b) || b <= 0) return null
  const ov = effOverview.value || {}
  const spent = Number(ov.month_cost || 0)
  const pct = Math.min(100, Math.round((spent / b) * 100))
  const over = spent > b
  return {
    budget: b,
    spent,
    pct,
    over,
    barColor: over ? 'bg-rose-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500',
  }
})

// ---------------- 3. Collector Health Sub-types ----------------
const heartbeatAgeSec = computed(() => {
  const ts = realtime.collectorStatus.last_heartbeat_at
  if (!ts) return null
  return Math.max(0, Math.round((nowTick.value - new Date(ts).getTime()) / 1000))
})

const collectorAliveState = computed(() => {
  const age = heartbeatAgeSec.value
  const rl = realtime.collectorStatus.rate_limited_buckets || []
  if (age !== null && age > 25) return { kind: 'stale', label: '心跳失联', dot: 'bg-rose-500' }
  if (rl.length > 0 || realtime.collectorStatus.status === 'degraded') {
    return { kind: 'degraded', label: '限流退避中', dot: 'bg-amber-500 animate-pulse' }
  }
  if (realtime.collectorStatus.status === 'ok') {
    return { kind: 'ok', label: '运行正常', dot: 'bg-emerald-500' }
  }
  return { kind: 'idle', label: realtime.collectorStatus.status || '启动中', dot: 'bg-sky-500 animate-pulse' }
})

const visibleHealthFields = computed<Set<string>>(() => {
  const st = cfg.value.sub_type || 'runtime'
  if (st === 'custom') return new Set<string>(cfg.value.health_fields || ['status', 'latency', 'cadence'])
  if (st === 'throughput') return new Set(['status', 'cadence', 'mqtt_ws', 'throughput'])
  if (st === 'storage') return new Set(['status', 'storage'])
  if (st === 'full') return new Set(['status', 'latency', 'cadence', 'mqtt_ws', 'throughput', 'rate_limit', 'storage'])
  // default: runtime
  return new Set(['status', 'latency', 'cadence', 'rate_limit'])
})

// ---------------- 9. Device Quick Grid ----------------
const activeGridCategory = computed(() => localGridCategory.value ?? cfg.value.category ?? 'all')

function primaryMetricForDevice(d: MiDevice) {
  return (
    d.metrics.find((m) => m.semantic_role === 'power' && m.poll_enabled) ||
    d.metrics.find((m) => m.semantic_role === 'temperature' && m.poll_enabled) ||
    d.metrics.find((m) => m.poll_enabled)
  )
}

function secondaryMetricForDevice(d: MiDevice) {
  const primary = primaryMetricForDevice(d)
  return (
    d.metrics.find((m) => m.id !== primary?.id && m.semantic_role === 'switch_state' && m.poll_enabled) ||
    d.metrics.find((m) => m.id !== primary?.id && m.semantic_role === 'humidity' && m.poll_enabled) ||
    d.metrics.find((m) => m.id !== primary?.id && m.semantic_role === 'voltage' && m.poll_enabled) ||
    null
  )
}

function livePowerOf(d: MiDevice): number {
  const pm = d.metrics.find((m) => m.semantic_role === 'power' && m.poll_enabled)
  return pm?.last_value_num != null ? Number(pm.last_value_num) : -1
}

function formatOfflineAge(lastSeen: string | null): string {
  if (!lastSeen) return '离线'
  const sec = Math.max(0, Math.round((nowTick.value - new Date(lastSeen).getTime()) / 1000))
  if (sec < 60) return `离线 ${sec}s`
  if (sec < 3600) return `离线 ${Math.floor(sec / 60)}m`
  if (sec < 86400) return `离线 ${Math.floor(sec / 3600)}h`
  return `离线 ${Math.floor(sec / 86400)}d`
}

const filteredGridDevices = computed(() => {
  const explicitIds: string[] = cfg.value.device_ids || []
  const cat = activeGridCategory.value
  const onlineOnly = Boolean(cfg.value.online_only)
  const sortBy = cfg.value.sort_by || 'power_desc'
  const maxItems = Number(cfg.value.max_items || 12)

  const list = realtime.devices.filter((d) => {
    if (effHomeId.value && d.home_id !== effHomeId.value) return false
    if (effRoomId.value && d.room_id !== effRoomId.value) return false
    if (onlineOnly && !d.is_online) return false
    if (explicitIds.length > 0 && localGridCategory.value === null) {
      return explicitIds.includes(d.id)
    }
    if (cat !== 'all' && d.category !== cat) return false
    return true
  })

  list.sort((a, b) => {
    if (sortBy === 'online_first') {
      if (a.is_online !== b.is_online) return a.is_online ? -1 : 1
      return livePowerOf(b) - livePowerOf(a)
    }
    if (sortBy === 'room') {
      return (a.room_name || '').localeCompare(b.room_name || '') || a.effective_name.localeCompare(b.effective_name)
    }
    if (sortBy === 'name') {
      return a.effective_name.localeCompare(b.effective_name)
    }
    // default power_desc
    const diff = livePowerOf(b) - livePowerOf(a)
    if (diff !== 0) return diff
    return a.effective_name.localeCompare(b.effective_name)
  })

  return list.slice(0, maxItems)
})

const mobileTimelineHeightPx = computed(() => {
  const count = timelineData.value?.tracks?.length || 0
  return Math.max(200, Math.min(480, count * 44 + 86))
})

const gridColumnsClass = computed(() => {
  const cols = cfg.value.grid_columns || 'auto'
  if (cols === '2') return 'grid-cols-1 sm:grid-cols-2'
  if (cols === '3') return 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3'
  if (cols === '4') return 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-4'
  if (cols === 'compact') return 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5'
  return 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4'
})

// ---------------- Data Fetching ----------------
async function fetchData(silent = false) {
  const t = props.widget.type
  const c = cfg.value
  const { start, end } = effTimeRange.value

  if (t === 'collector_health') {
    if (!silent) await realtime.fetchSystemStatus()
    return
  }

  if (silent && (loading.value || silentFetchInFlight)) return
  if (silent) silentFetchInFlight = true
  else loading.value = true

  try {
    if (t === 'kpi_metric') {
      if (c.mode === 'virtual_group') {
        const res = await apiFetch<{ groups: VirtualGroup[] }>('/groups')
        virtualGroups.value = res.groups
      }
      if (c.show_sparkline !== false && c.mode !== 'online_devices') {
        const mids = kpiTargetMetricIds.value
        const gids = c.mode === 'virtual_group' && c.kpi_group_id ? [c.kpi_group_id] : []
        if (mids.length || gids.length) {
          const res = await apiFetch<{ sparklines: Record<string, number[]>; stats: any }>('/metrics/sparklines', {
            method: 'POST',
            body: JSON.stringify({ metric_ids: mids, group_ids: gids, hours: 2 }),
          })
          sparklines.value = res.sparklines || {}
          sparklineStats.value = res.stats || {}
        }
      }
    } else if (t === 'tariff_cost') {
      if (c.home_id || c.room_id) {
        scopedOverview.value = await apiFetch(
          `/metrics/overview-summary${buildQuery({ home_id: effHomeId.value, room_id: effRoomId.value })}`,
        )
      }
      if (c.period === 'global_range') {
        energyData.value = await apiFetch(
          `/metrics/energy${buildQuery({ start, end, granularity: 'day', home_id: effHomeId.value, room_id: effRoomId.value })}`,
        )
      }
    } else if (t === 'realtime_line') {
      if (c.group_ids?.length) {
        const gRes = await apiFetch<{ groups: VirtualGroup[] }>('/groups')
        virtualGroups.value = gRes.groups
      }
      const compareHrs = Number(c.compare_offset_hours || 0)
      const payload = {
        start,
        end,
        metric_ids: c.metric_ids || [],
        group_ids: c.group_ids || [],
        semantic_role: c.metric_ids?.length || c.group_ids?.length ? null : c.semantic_role || 'power',
        home_id: effHomeId.value,
        room_id: effRoomId.value,
        granularity: c.granularity || 'auto',
      }
      if (compareHrs > 0) {
        const res = await apiFetch<{ current_series: TimeseriesSeries[]; previous_series: TimeseriesSeries[] }>(
          '/metrics/compare',
          {
            method: 'POST',
            body: JSON.stringify({ ...payload, compare_offset_hours: compareHrs }),
          },
        )
        lineSeries.value = [...res.current_series, ...res.previous_series]
      } else {
        const res = await apiFetch<{ series: TimeseriesSeries[] }>('/metrics/timeseries', {
          method: 'POST',
          body: JSON.stringify(payload),
        })
        lineSeries.value = res.series
      }
      lastLineFullFetchAt = Date.now()
    } else if (t === 'energy_bar') {
      const gran = localEnergyGran.value ?? c.granularity ?? 'auto'
      const q = buildQuery({
        start,
        end,
        granularity: gran,
        home_id: effHomeId.value,
        room_id: effRoomId.value,
        device_ids: (c.device_ids || []).join(','),
      })
      energyData.value = await apiFetch(`/metrics/energy${q}`)
    } else if (t === 'share_donut') {
      const q = buildQuery({
        start,
        end,
        group_by: c.group_by || 'room',
        semantic_role: c.semantic_role || 'power',
        metric_mode: c.metric_mode || 'kwh',
        home_id: effHomeId.value,
        room_id: effRoomId.value,
        device_ids: (c.device_ids || []).join(','),
        top_n: Number(c.top_n || 0),
      })
      shareData.value = await apiFetch(`/metrics/share${q}`)
    } else if (t === 'state_timeline') {
      const q = buildQuery({
        start,
        end,
        metric_ids: (c.metric_ids || []).join(','),
        device_ids: (c.device_ids || []).join(','),
        home_id: effHomeId.value,
        room_id: effRoomId.value,
        only_active_or_changed: c.only_active_or_changed ? true : null,
        power_threshold_w: c.power_threshold_w || null,
      })
      timelineData.value = await apiFetch(`/metrics/timeline${q}`)
    } else if (t === 'heatmap_matrix') {
      const dim = localHeatmapDim.value ?? c.dimension ?? 'date_hour'
      const q = buildQuery({
        start,
        end,
        semantic_role: c.semantic_role || 'power',
        metric_id: c.metric_id || null,
        device_ids: (c.device_ids || []).join(','),
        agg: c.agg || 'auto',
        dimension: dim,
        home_id: effHomeId.value,
        room_id: effRoomId.value,
      })
      heatmapData.value = await apiFetch(`/metrics/heatmap${q}`)
    } else if (t === 'device_quick_grid') {
      const hours = c.sparkline_hours !== undefined ? Number(c.sparkline_hours) : 2
      if (hours > 0) {
        const primaryMids = filteredGridDevices.value
          .map((d) => primaryMetricForDevice(d)?.id)
          .filter((x): x is number => typeof x === 'number')
        if (primaryMids.length) {
          const res = await apiFetch<{ sparklines: Record<string, number[]> }>('/metrics/sparklines', {
            method: 'POST',
            body: JSON.stringify({ metric_ids: primaryMids, hours }),
          })
          sparklines.value = res.sparklines || {}
        }
      } else {
        sparklines.value = {}
      }
    }
  } finally {
    if (silent) silentFetchInFlight = false
    else loading.value = false
  }
}

// Smoothly append flushed WebSocket live batches into active line charts (metrics + virtual groups)
// Preserves every backend 5s sample even when frontend refreshes on a slower cadence (e.g. 10s/30s),
// while pruning strictly by the active time window so long-running tabs never collapse their time span!
watch(
  () => realtime.batchSeq,
  () => {
    if (!filters.liveEnabled || props.widget.type !== 'realtime_line' || !lineSeries.value.length) return
    if (!isRollingTimeWindow(cfg.value.time_preset, filters.preset)) return
    const batches = realtime.latestBatches.length
      ? realtime.latestBatches
      : realtime.latestBatch.length
        ? [realtime.latestBatch]
        : []
    if (!batches.length) return

    const windowStartMs = Date.parse(effTimeRange.value.start)
    const windowEndMs = Date.parse(effTimeRange.value.end)
    const fixedStart = isFixedStartRollingPreset(cfg.value.time_preset)

    let mutated = false
    let updated = lineSeries.value

    for (const pts of batches) {
      if (!pts.length) continue
      const byMid = new Map(pts.map((p) => [p.m, p]))
      const latestTs = pts[pts.length - 1]?.ts || new Date().toISOString()

      updated = updated.map((s) => {
        if (s.is_comparison) return s
        if (s.kind === 'metric' && s.metric_id) {
          const hit = byMid.get(s.metric_id)
          if (!hit || hit.v == null) return s
          const lastTs = s.points[s.points.length - 1]?.ts
          if (lastTs && hit.ts <= lastTs) return s
          mutated = true
          const nextPts = appendAndPruneSeriesPoints(
            s.points,
            { ts: hit.ts, v: hit.v, t: hit.t },
            { windowStartMs, windowEndMs, fixedStart },
          )
          return {
            ...s,
            points: nextPts,
            stats: recomputeSeriesStats(nextPts, hit.v),
          }
        }
        if (s.kind === 'virtual_group' && s.group_id) {
          const vg = virtualGroups.value.find((g) => g.id === s.group_id)
          if (!vg) return s
          const touched = vg.items.some((it) => byMid.has(it.metric_id))
          if (!touched) return s
          const lastTs = s.points[s.points.length - 1]?.ts
          if (lastTs && latestTs <= lastTs) return s
          const vals: number[] = []
          for (const it of vg.items) {
            const batchPt = byMid.get(it.metric_id)
            const live = batchPt ?? realtime.latestMetrics[it.metric_id]
            if (live && live.v != null) vals.push(live.v * (it.weight || 1))
          }
          if (!vals.length) return s
          const v =
            vg.aggregation === 'avg'
              ? vals.reduce((a, b) => a + b, 0) / vals.length
              : vg.aggregation === 'max'
                ? Math.max(...vals)
                : vg.aggregation === 'min'
                  ? Math.min(...vals)
                  : vals.reduce((a, b) => a + b, 0)
          const rounded = Number(v.toFixed(3))
          mutated = true
          const nextPts = appendAndPruneSeriesPoints(
            s.points,
            { ts: latestTs, v: rounded },
            { windowStartMs, windowEndMs, fixedStart },
          )
          return {
            ...s,
            points: nextPts,
            stats: recomputeSeriesStats(nextPts, rounded),
          }
        }
        return s
      })
    }
    if (mutated) lineSeries.value = updated
  },
)

// Backfill any gaps silently if WebSocket drops and later reconnects on an active realtime_line
watch(
  () => realtime.wsConnected,
  (connected, prevConnected) => {
    if (
      connected &&
      prevConnected === false &&
      props.widget.type === 'realtime_line' &&
      lineSeries.value.length > 0 &&
      filters.liveEnabled
    ) {
      fetchData(true)
    }
  },
)

watch(
  () => [
    effHomeId.value,
    effRoomId.value,
    props.widget.config,
    localEnergyGran.value,
    localHeatmapDim.value,
    localGridCategory.value,
  ],
  () => fetchData(false),
  { deep: true },
)

watch(
  () => [effTimeRange.value.start, effTimeRange.value.end],
  () => {
    const isAuto = filters.lastRefreshSource === 'auto'
    if (isAuto && props.widget.type === 'realtime_line') {
      const spanMs = Math.max(
        60_000,
        Date.parse(effTimeRange.value.end) - Date.parse(effTimeRange.value.start),
      )
      if (
        !shouldResyncRealtimeLine({
          lastFullFetchAt: lastLineFullFetchAt,
          nowMs: Date.now(),
          spanMs,
          granularity: cfg.value.granularity,
          wsConnected: realtime.wsConnected,
          refreshIntervalSec: filters.refreshIntervalSec,
          hasSeries: lineSeries.value.length > 0,
          hasComparison: Boolean(cfg.value.compare_offset_hours),
        })
      ) {
        return
      }
    }
    fetchData(isAuto)
  },
)

// Refetch sparklines once realtime.devices finishes hydrating after initial mount
watch(
  () =>
    props.widget.type === 'kpi_metric'
      ? kpiTargetMetricIds.value.join(',')
      : props.widget.type === 'device_quick_grid'
        ? filteredGridDevices.value.map((d) => d.id).join(',')
        : '',
  (next, prev) => {
    if (next && next !== prev) {
      fetchData(false)
    }
  },
)

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && fullscreenOpen.value) {
    fullscreenOpen.value = false
  }
}

onMounted(() => {
  fetchData()
  tickTimer = setInterval(() => {
    nowTick.value = Date.now()
  }, 5000)
  window.addEventListener('keydown', onKeydown)
})

onUnmounted(() => {
  if (tickTimer) clearInterval(tickTimer)
  window.removeEventListener('keydown', onKeydown)
})

// ---------------- Interactive Drill-Downs ----------------
function handleShareSelect(item: ShareChartItem) {
  if (item.device_id) {
    ui.openDeviceDrawer(item.device_id)
  } else if (item.room_id) {
    filters.setRoom(item.room_id)
    toast.info(`已筛选至房间「${item.name}」`)
  }
}

function handleTimelineTrackSelect(track: TimelineTrack) {
  if (track.device_id) {
    ui.openDeviceDrawer(track.device_id)
  }
}

function fmtDuration(sec: number): string {
  const h = Math.floor(sec / 3600)
  const m = Math.floor((sec % 3600) / 60)
  if (h > 0) return `${h}h${m}m`
  return `${m}m${Math.round(sec % 60)}s`
}

// ---------------- Universal Save PNG & Copy Image to Clipboard ----------------
async function captureCurrentWidgetBlob(fromFullscreen = false): Promise<Blob> {
  const el = fromFullscreen && fullscreenCardRef.value ? fullscreenCardRef.value : cardRootRef.value
  if (!el) throw new Error('无法定位组件视图')
  const bg = ui.isDark ? '#12161F' : '#FFFFFF'
  const chartInst = fromFullscreen ? fullscreenChartRef.value : chartCompRef.value
  const fallback = chartInst?.getPngDataUrl?.() ?? null
  return captureElementToPngBlob(el, bg, fallback)
}

async function handleSavePng(fromFullscreen = false) {
  if (capturing.value) return
  capturing.value = true
  try {
    const blob = await captureCurrentWidgetBlob(fromFullscreen)
    const fname = `${(props.widget.title || 'mihome-widget').replace(/[\\/:*?"<>|]/g, '_')}.png`
    downloadPngBlob(blob, fname)
    toast.success(`图片已保存：${fname}`)
  } catch (e: any) {
    toast.fromError(e, '保存组件图片失败')
  } finally {
    capturing.value = false
  }
}

async function handleCopyImage(fromFullscreen = false) {
  if (capturing.value) return
  capturing.value = true
  try {
    await copyPngBlobToClipboard(captureCurrentWidgetBlob(fromFullscreen))
    toast.success('组件图片已复制到剪贴板')
  } catch (e: any) {
    toast.fromError(e, '复制到剪贴板失败')
  } finally {
    capturing.value = false
  }
}
</script>

<template>
  <div
    ref="cardRootRef"
    class="obs-card flex w-full flex-col overflow-hidden"
    :class="mobileStack ? 'h-auto' : 'h-full'"
  >
    <!-- Widget Header -->
    <div
      class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)]/70 px-3 sm:px-3.5 py-2 shrink-0"
      :class="editMode ? (mobileStack ? 'bg-brand/5' : 'widget-drag-handle cursor-move bg-brand/5') : ''"
    >
      <div class="flex items-center gap-1.5 min-w-0">
        <GripHorizontal v-if="editMode && !mobileStack" class="h-3.5 w-3.5 text-brand shrink-0" />
        <span class="truncate text-xs font-semibold text-slate-700 dark:text-slate-200">
          {{ widget.title }}
        </span>
        <span
          v-if="scopeOverrideLabel"
          class="hidden sm:inline-block rounded bg-brand/10 px-1.5 py-0.5 text-[10px] font-medium text-brand truncate max-w-[140px]"
          :title="`独立作用域：${scopeOverrideLabel}`"
        >
          {{ scopeOverrideLabel }}
        </span>
      </div>

      <div class="flex items-center gap-0.5 shrink-0" data-no-capture="true">
        <template v-if="!editMode">
          <button
            class="rounded p-1.5 sm:p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand"
            title="刷新此组件"
            @click="fetchData(false)"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin text-brand' : ''" />
          </button>
          <button
            class="hidden sm:inline-flex rounded p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand"
            title="复制组件图片到剪贴板"
            :disabled="capturing"
            @click="handleCopyImage(false)"
          >
            <Copy class="h-3.5 w-3.5" />
          </button>
          <button
            class="rounded p-1.5 sm:p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand"
            title="保存组件图片 (PNG)"
            :disabled="capturing"
            @click="handleSavePng(false)"
          >
            <ImageDown class="h-3.5 w-3.5" />
          </button>
          <button
            class="rounded p-1.5 sm:p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand"
            title="全屏放大查看"
            @click="fullscreenOpen = true"
          >
            <Maximize2 class="h-3.5 w-3.5" />
          </button>
        </template>

        <template v-else>
          <template v-if="mobileStack">
            <button
              class="rounded p-1.5 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand disabled:opacity-30"
              title="上移组件"
              :disabled="!canMoveUp"
              @click="emit('moveUp')"
            >
              <ArrowUp class="h-3.5 w-3.5" />
            </button>
            <button
              class="rounded p-1.5 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand disabled:opacity-30"
              title="下移组件"
              :disabled="!canMoveDown"
              @click="emit('moveDown')"
            >
              <ArrowDown class="h-3.5 w-3.5" />
            </button>
          </template>
          <button
            class="rounded p-1.5 sm:p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand"
            title="复制此组件"
            @click="emit('duplicate', widget)"
          >
            <CopyPlus class="h-3.5 w-3.5" />
          </button>
          <button
            class="rounded p-1.5 sm:p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-brand"
            title="配置组件"
            @click="emit('configure', widget)"
          >
            <Settings2 class="h-3.5 w-3.5" />
          </button>
          <button
            class="rounded p-1.5 sm:p-1 text-slate-400 hover:bg-rose-500/10 hover:text-rose-500"
            title="移除组件"
            @click="emit('remove', widget.i)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </template>
      </div>
    </div>

    <!-- Widget Body -->
    <div class="flex-1 min-h-0 p-3 overflow-hidden flex flex-col">
      <!-- 1. KPI Metric -->
      <div v-if="widget.type === 'kpi_metric'" class="flex h-full flex-col justify-between gap-2">
        <div class="flex items-start justify-between gap-2">
          <div class="flex items-baseline gap-1.5 min-w-0">
            <span
              class="font-mono text-2xl md:text-3xl font-bold tabular-nums tracking-tight truncate"
              :style="{ color: liveKpiValue.color }"
            >
              {{ liveKpiValue.primary }}
            </span>
            <span class="text-xs font-medium text-slate-400 shrink-0">{{ liveKpiValue.unit }}</span>
          </div>
          <div v-if="cfg.show_sparkline !== false && kpiSparklineValues.length > 1" class="w-20 shrink-0">
            <SparklineMini :values="kpiSparklineValues" :color="liveKpiValue.color" :height="26" />
          </div>
        </div>

        <div class="flex items-center justify-between gap-2 text-[11px] text-slate-400">
          <span class="truncate">
            {{ liveKpiValue.sub }}
            <template v-if="liveKpiValue.peak !== null">
              · 峰 {{ liveKpiValue.peak.toFixed(1) }} / 均 {{ liveKpiValue.avg?.toFixed(1) }}
            </template>
          </span>
          <Zap v-if="cfg.semantic_role === 'power'" class="h-3.5 w-3.5 text-brand/70 shrink-0" />
          <Wifi v-else-if="cfg.mode === 'online_devices'" class="h-3.5 w-3.5 text-emerald-500/70 shrink-0" />
          <Thermometer v-else class="h-3.5 w-3.5 text-sky-500/70 shrink-0" />
        </div>
      </div>

      <!-- 2. Tariff Cost Summary -->
      <div v-else-if="widget.type === 'tariff_cost'" class="flex h-full flex-col justify-between gap-2">
        <div class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <div class="flex items-baseline gap-1.5 flex-wrap">
              <span class="font-mono text-2xl font-bold tabular-nums text-amber-500">
                {{ tariffViewData.cur }}{{ tariffViewData.primaryCost.toFixed(2) }}
              </span>
              <span class="font-mono text-xs text-slate-400 tabular-nums">
                {{ tariffViewData.primaryKwh.toFixed(2) }} kWh
              </span>
            </div>
          </div>
          <div class="flex flex-col items-end gap-0.5 shrink-0">
            <span
              v-if="effOverview?.current_tou_label"
              class="rounded bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-400"
            >
              {{ effOverview.current_tou_label }} {{ tariffViewData.cur }}{{ effOverview.current_tou_rate }}
            </span>
            <span
              v-if="effOverview?.calibration?.applied"
              class="rounded bg-sky-500/10 px-1.5 py-0.5 text-[9px] text-sky-500"
            >
              {{ effOverview.calibration.source === 'micloud_stats' ? '云端校准' : '底数校准' }}
            </span>
          </div>
        </div>

        <!-- Optional Monthly Budget Progress Bar -->
        <div v-if="budgetProgress" class="space-y-0.5">
          <div class="flex justify-between text-[10px] text-slate-400 font-mono tabular-nums">
            <span>月预算 {{ tariffViewData.cur }}{{ budgetProgress.budget }}</span>
            <span :class="budgetProgress.over ? 'text-rose-500 font-semibold' : ''">
              {{ budgetProgress.pct }}%
            </span>
          </div>
          <div class="h-1.5 w-full rounded-full bg-[var(--bg-elevated)] overflow-hidden">
            <div
              class="h-full rounded-full transition-all"
              :class="budgetProgress.barColor"
              :style="{ width: `${budgetProgress.pct}%` }"
            />
          </div>
        </div>

        <div class="flex flex-wrap items-center justify-between gap-x-2.5 gap-y-1 text-[10px] sm:text-[11px] text-slate-400 font-mono tabular-nums pt-0.5">
          <span class="whitespace-nowrap">
            {{ tariffViewData.secondaryLabel }} {{ tariffViewData.secondaryKwh.toFixed(1) }}kWh ({{ tariffViewData.cur }}{{ tariffViewData.secondaryCost.toFixed(1) }})
          </span>
          <div class="flex flex-wrap items-center gap-1.5">
            <span v-if="cfg.show_projection !== false && effOverview?.month_projected_cost" class="text-amber-500/90 whitespace-nowrap">
              预计月末 {{ tariffViewData.cur }}{{ Number(effOverview.month_projected_cost).toFixed(0) }}
            </span>
            <span v-if="cfg.show_tier !== false && effOverview?.tier_label" class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 whitespace-nowrap">
              {{ effOverview.tier_label }}<template v-if="effOverview.tier_next_remaining_kwh != null"> 剩{{ effOverview.tier_next_remaining_kwh }}度</template>
            </span>
          </div>
        </div>
      </div>

      <!-- 3. Collector Health (4 Sub-types + Custom Fields) -->
      <div v-else-if="widget.type === 'collector_health'" class="flex h-full flex-col justify-between gap-1.5 text-[11px]">
        <!-- Status + Primary Row -->
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <template v-if="visibleHealthFields.has('latency') && cfg.sub_type !== 'storage'">
              <Activity class="h-4 w-4 text-emerald-500 shrink-0" />
              <span class="font-mono text-xl font-bold tabular-nums">
                {{ realtime.collectorStatus.last_cycle_ms ?? 0 }}
                <span class="text-xs font-normal text-slate-400">ms</span>
              </span>
            </template>
            <template v-else-if="cfg.sub_type === 'storage'">
              <Database class="h-4 w-4 text-sky-500 shrink-0" />
              <span class="font-mono text-xl font-bold tabular-nums">
                {{ realtime.storageStats?.hypertable_size_pretty || '—' }}
              </span>
            </template>
            <template v-else>
              <Activity class="h-4 w-4 text-brand shrink-0" />
              <span class="font-mono text-lg font-bold tabular-nums">
                {{ realtime.collectorStatus.active_metrics ?? 0 }} 指标
              </span>
            </template>
          </div>

          <div
            v-if="visibleHealthFields.has('status')"
            class="inline-flex items-center gap-1.5 rounded-full bg-[var(--bg-elevated)] px-2 py-0.5 text-[10px] shrink-0"
          >
            <span class="h-2 w-2 rounded-full" :class="collectorAliveState.dot" />
            <span>{{ collectorAliveState.label }}</span>
            <span v-if="heartbeatAgeSec !== null" class="font-mono text-slate-400">{{ heartbeatAgeSec }}s</span>
          </div>
        </div>

        <!-- Rate Limit Alert Banner -->
        <div
          v-if="visibleHealthFields.has('rate_limit') && (realtime.collectorStatus.rate_limited_buckets?.length || 0) > 0"
          class="flex items-center gap-1 rounded bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-500 truncate"
        >
          <AlertTriangle class="h-3 w-3 shrink-0" />
          <span class="truncate">
            限流退避：{{ realtime.collectorStatus.rate_limited_buckets![0].region.toUpperCase() }}
            ({{ realtime.collectorStatus.rate_limited_buckets![0].retry_in_sec }}s)
          </span>
        </div>

        <!-- Modular Detail Chips -->
        <div class="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[10px] text-slate-400 font-mono tabular-nums">
          <span v-if="visibleHealthFields.has('cadence')">
            {{ realtime.collectorStatus.active_metrics ?? 0 }} 指标 / {{ realtime.collectorStatus.global_poll_interval_sec ?? 5 }}s
          </span>
          <span v-if="visibleHealthFields.has('mqtt_ws')">
            MQTT {{ realtime.collectorStatus.mqtt_connected ?? 0 }}/{{ realtime.collectorStatus.mqtt_total ?? 0 }} · WS {{ realtime.wsConnected ? 'ON' : 'OFF' }}
          </span>
          <span v-if="visibleHealthFields.has('throughput')">
            样本 {{ Number(realtime.collectorStatus.total_samples ?? 0).toLocaleString() }} · 错 {{ realtime.collectorStatus.total_errors ?? 0 }}
          </span>
          <span v-if="visibleHealthFields.has('storage') && realtime.storageStats">
            <template v-if="cfg.sub_type !== 'storage'">{{ realtime.storageStats.hypertable_size_pretty }} · </template>
            {{ Number(realtime.storageStats.approx_sample_rows ?? 0).toLocaleString() }}行 · 压缩 {{ realtime.storageStats.compressed_chunks }}/{{ realtime.storageStats.chunk_count }}
          </span>
        </div>
      </div>

      <!-- 4. Realtime Line/Area Chart -->
      <div v-else-if="widget.type === 'realtime_line'" class="flex flex-1 min-h-0 flex-col gap-1.5">
        <div :class="mobileStack ? 'h-[260px]' : 'flex-1 min-h-0'">
          <LineAreaChart
            ref="chartCompRef"
            :series="lineSeries"
            :persist-key="chartPersistKey"
            :area="cfg.area !== false"
            :dual-axis="Boolean(cfg.dual_axis)"
            :line-style-type="cfg.line_style || 'smooth'"
            :stacked="Boolean(cfg.stacked)"
            :show-zoom="cfg.show_zoom !== false"
            :show-mark-points="Boolean(cfg.show_mark_points)"
            :show-avg-line="Boolean(cfg.show_avg_line)"
            :threshold-value="cfg.threshold_value"
            :threshold-label="cfg.threshold_label"
            :y-min="cfg.y_min"
            :y-max="cfg.y_max"
            :loading="loading"
          />
        </div>
        <div
          v-if="cfg.show_stats_strip && lineSeries.length"
          class="flex flex-wrap gap-1.5 border-t border-[var(--border-subtle)]/70 pt-1.5 text-[10px] font-mono tabular-nums shrink-0"
        >
          <div
            v-for="s in lineSeries.filter((x) => !x.is_comparison).slice(0, 4)"
            :key="s.id"
            class="rounded bg-[var(--bg-elevated)]/70 px-2 py-0.5 text-slate-400"
          >
            <span class="font-sans text-[var(--text-primary)] font-medium mr-1">{{ s.name }}</span>
            低{{ s.stats.min ?? '—' }} 均{{ s.stats.avg ?? '—' }} 峰{{ s.stats.max ?? '—' }}{{ s.unit }}
          </div>
        </div>
      </div>

      <!-- 5. Energy Stacked Bar -->
      <div v-else-if="widget.type === 'energy_bar'" class="flex flex-1 min-h-0 flex-col gap-1.5">
        <div class="flex flex-wrap items-center justify-between gap-2 text-[10px] shrink-0" data-no-capture="true">
          <div class="flex rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5">
            <button
              v-for="g in (['auto', 'hour', 'day', 'month'] as const)"
              :key="g"
              class="rounded px-1.5 py-0.5 transition-colors"
              :class="(localEnergyGran ?? cfg.granularity ?? 'auto') === g ? 'bg-brand text-white' : 'text-slate-400'"
              @click="localEnergyGran = g"
            >
              {{ g === 'auto' ? '自动' : g === 'hour' ? '时' : g === 'day' ? '天' : '月' }}
            </button>
          </div>
          <div v-if="energyData?.tariff" class="font-mono text-slate-400 tabular-nums">
            合计 <b class="text-brand">{{ Number(energyData.tariff.total_kwh || 0).toFixed(2) }} kWh</b> ·
            <b class="text-amber-500">{{ energyData.tariff.currency_symbol }}{{ Number(energyData.tariff.total_cost || 0).toFixed(2) }}</b>
          </div>
        </div>
        <div :class="mobileStack ? 'h-[260px]' : 'flex-1 min-h-0'">
          <EnergyBarChart
            ref="chartCompRef"
            :buckets="energyData?.buckets || []"
            :devices="energyData?.devices || []"
            :persist-key="chartPersistKey"
            :total-kwh-series="energyData?.total_kwh_series || []"
            :total-cost-series="energyData?.total_cost_series || []"
            :currency-symbol="energyData?.tariff?.currency_symbol || '¥'"
            :stacked="cfg.stacked !== false"
            :stack-mode="cfg.stack_mode || (cfg.stacked === false ? 'device_group' : 'device_stack')"
            :display-mode="cfg.display_mode || 'both'"
            :show-values="Boolean(cfg.show_values)"
            :max-devices="Number(cfg.max_devices || 7)"
            :loading="loading"
          />
        </div>
      </div>

      <!-- 6. Share Donut / Pie / Bar Rank -->
      <div v-else-if="widget.type === 'share_donut'" :class="mobileStack ? 'h-[250px]' : 'flex-1 min-h-0'">
        <ShareDonutChart
          ref="chartCompRef"
          :items="shareData?.items || []"
          :persist-key="chartPersistKey"
          :unit="shareData?.unit || 'kWh'"
          :chart-style="cfg.chart_style || 'donut'"
          :total-label="cfg.metric_mode === 'cost' ? '总电费' : cfg.metric_mode === 'live_power' ? '总功率' : '总电量'"
          :loading="loading"
          @select="handleShareSelect"
        />
      </div>

      <!-- 7. State Timeline -->
      <div v-else-if="widget.type === 'state_timeline'" class="flex flex-1 min-h-0 flex-col gap-1.5">
        <div
          :class="mobileStack ? '' : 'flex-1 min-h-0'"
          :style="mobileStack ? { height: `${mobileTimelineHeightPx}px` } : undefined"
        >
          <StateTimelineChart
            ref="chartCompRef"
            :tracks="timelineData?.tracks || []"
            :start="timelineData?.start || effTimeRange.start"
            :end="timelineData?.end || effTimeRange.end"
            :show-zoom="cfg.timeline_zoom !== false"
            :loading="loading"
            @select-track="handleTimelineTrackSelect"
          />
        </div>
        <div
          v-if="cfg.show_summary_strip !== false && timelineData?.tracks?.length"
          class="flex flex-wrap gap-1.5 border-t border-[var(--border-subtle)]/70 pt-1.5 text-[10px] font-mono tabular-nums shrink-0"
          :class="mobileStack ? '' : 'max-h-14 overflow-y-auto'"
        >
          <button
            v-for="tr in timelineData.tracks.slice(0, 6)"
            :key="`${tr.metric_id}-${tr.semantic_role}`"
            class="rounded bg-[var(--bg-elevated)]/70 px-2 py-0.5 text-slate-400 hover:text-brand"
            @click="handleTimelineTrackSelect(tr)"
          >
            <span class="font-sans text-[var(--text-primary)] mr-1">{{ tr.device_name }}</span>
            活跃 {{ fmtDuration(tr.active_sec || 0) }} ({{ tr.active_pct }}%) · {{ tr.transitions }}次
          </button>
        </div>
      </div>

      <!-- 8. Heatmap Matrix -->
      <div v-else-if="widget.type === 'heatmap_matrix'" class="flex flex-1 min-h-0 flex-col gap-1">
        <div class="flex items-center justify-end gap-1 text-[10px] shrink-0" data-no-capture="true">
          <button
            class="rounded border px-2 py-0.5 transition-colors"
            :class="(localHeatmapDim ?? cfg.dimension ?? 'date_hour') === 'date_hour' ? 'border-brand bg-brand/10 text-brand' : 'border-[var(--border-subtle)] text-slate-400'"
            @click="localHeatmapDim = 'date_hour'"
          >
            日期 × 24h
          </button>
          <button
            class="rounded border px-2 py-0.5 transition-colors"
            :class="(localHeatmapDim ?? cfg.dimension ?? 'date_hour') === 'weekday_hour' ? 'border-brand bg-brand/10 text-brand' : 'border-[var(--border-subtle)] text-slate-400'"
            @click="localHeatmapDim = 'weekday_hour'"
          >
            星期 × 24h 画像
          </button>
        </div>
        <div :class="mobileStack ? 'h-[260px]' : 'flex-1 min-h-0'">
          <HeatmapChart
            ref="chartCompRef"
            :dates="heatmapData?.y_labels || heatmapData?.dates || []"
            :hours="heatmapData?.hours || []"
            :cells="heatmapData?.cells || []"
            :min="heatmapData?.min || 0"
            :max="heatmapData?.max || 100"
            :min-lock="cfg.min_lock"
            :max-lock="cfg.max_lock"
            :unit="heatmapData?.unit || 'W'"
            :loading="loading"
          />
        </div>
      </div>

      <!-- 9. Device Quick Grid -->
      <div v-else-if="widget.type === 'device_quick_grid'" class="flex flex-1 min-h-0 flex-col gap-2">
        <div
          v-if="cfg.show_category_pills !== false"
          class="flex items-center gap-1.5 overflow-x-auto no-scrollbar sm:flex-wrap text-[11px] sm:text-[10px] shrink-0 pb-0.5"
          data-no-capture="true"
        >
          <button
            v-for="catOpt in [
              { k: 'all', l: '全部' },
              { k: 'power', l: '插座功耗' },
              { k: 'climate', l: '空调温控' },
              { k: 'env', l: '环境' },
              { k: 'sensor', l: '传感器' },
              { k: 'switch', l: '开关照明' },
            ]"
            :key="catOpt.k"
            class="rounded-full border px-2.5 sm:px-2 py-0.5 whitespace-nowrap shrink-0 transition-colors"
            :class="activeGridCategory === catOpt.k ? 'border-brand bg-brand/10 text-brand font-medium' : 'border-[var(--border-subtle)] text-slate-400'"
            @click="localGridCategory = catOpt.k"
          >
            {{ catOpt.l }}
          </button>
        </div>

        <div
          class="grid gap-2"
          :class="[gridColumnsClass, mobileStack ? '' : 'flex-1 min-h-0 overflow-y-auto pr-1']"
        >
          <button
            v-for="d in filteredGridDevices"
            :key="d.id"
            class="flex flex-col justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 p-2.5 text-left transition-all hover:border-brand/60 hover:shadow-sm"
            :class="!d.is_online ? 'opacity-70' : ''"
            @click="ui.openDeviceDrawer(d.id)"
          >
            <div class="flex items-center justify-between gap-2 w-full">
              <span class="truncate text-xs font-semibold">{{ d.effective_name }}</span>
              <span
                class="h-2 w-2 rounded-full shrink-0"
                :class="d.is_online ? 'bg-emerald-500' : 'bg-rose-500'"
              />
            </div>

            <div class="flex items-center justify-between gap-1 text-[10px] text-slate-400 mt-0.5">
              <span class="truncate">{{ d.room_name || d.home_name || d.model }}</span>
              <span v-if="!d.is_online" class="text-rose-500 font-mono shrink-0">
                {{ formatOfflineAge(d.last_seen_at) }}
              </span>
              <span
                v-else-if="cfg.show_secondary_metric !== false && secondaryMetricForDevice(d)"
                class="rounded bg-[var(--bg-elevated)] px-1 py-0.5 font-mono shrink-0"
              >
                <template v-if="secondaryMetricForDevice(d)!.value_type === 'boolean'">
                  {{ (secondaryMetricForDevice(d)!.last_value_num ?? 0) >= 0.5 ? 'ON' : 'OFF' }}
                </template>
                <template v-else>
                  {{ secondaryMetricForDevice(d)!.last_value_num != null ? Number(secondaryMetricForDevice(d)!.last_value_num).toFixed(0) : '—' }}{{ secondaryMetricForDevice(d)!.unit }}
                </template>
              </span>
            </div>

            <div class="mt-2 flex items-end justify-between gap-2 w-full">
              <div v-if="primaryMetricForDevice(d)" class="min-w-0">
                <div class="font-mono text-base font-bold tabular-nums leading-tight">
                  <template v-if="primaryMetricForDevice(d)!.value_type === 'boolean'">
                    {{ (primaryMetricForDevice(d)!.last_value_num ?? 0) >= 0.5 ? 'ON' : 'OFF' }}
                  </template>
                  <template v-else>
                    {{
                      primaryMetricForDevice(d)!.last_value_num != null
                        ? Number(primaryMetricForDevice(d)!.last_value_num).toFixed(1)
                        : '—'
                    }}
                  </template>
                  <span class="text-[10px] font-normal text-slate-400 ml-0.5">
                    {{ primaryMetricForDevice(d)!.unit }}
                  </span>
                </div>
                <div class="text-[10px] text-slate-400 truncate">
                  {{ primaryMetricForDevice(d)!.effective_name }}
                </div>
              </div>
              <div
                v-if="
                  (cfg.sparkline_hours ?? 2) > 0 &&
                  primaryMetricForDevice(d) &&
                  sparklines[String(primaryMetricForDevice(d)!.id)]
                "
                class="w-16 shrink-0"
              >
                <SparklineMini
                  :values="sparklines[String(primaryMetricForDevice(d)!.id)]"
                  :color="d.category === 'env' ? '#0EA5E9' : '#FF6900'"
                  :height="24"
                />
              </div>
            </div>

            <!-- Power Load Micro Bar -->
            <div
              v-if="cfg.show_load_bar !== false && livePowerOf(d) >= 0"
              class="mt-1.5 h-1 w-full rounded-full bg-[var(--bg-elevated)] overflow-hidden"
            >
              <div
                class="h-full rounded-full transition-all"
                :class="
                  livePowerOf(d) / Number(cfg.max_load_w || 2200) > 0.85
                    ? 'bg-rose-500'
                    : livePowerOf(d) / Number(cfg.max_load_w || 2200) > 0.6
                      ? 'bg-amber-500'
                      : 'bg-brand'
                "
                :style="{ width: `${Math.min(100, Math.max(2, (livePowerOf(d) / Number(cfg.max_load_w || 2200)) * 100))}%` }"
              />
            </div>
          </button>

          <div
            v-if="!filteredGridDevices.length"
            class="col-span-full flex items-center justify-center text-xs text-slate-400 py-8"
          >
            当前筛选条件下暂无设备
          </div>
        </div>
      </div>
    </div>

    <!-- Fullscreen Lightbox Modal -->
    <Teleport to="body">
      <div
        v-if="fullscreenOpen"
        class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 backdrop-blur-xs p-2 sm:p-4 md:p-8"
        @click.self="fullscreenOpen = false"
      >
        <div
          ref="fullscreenCardRef"
          class="obs-card flex h-[92dvh] sm:h-[85vh] w-full max-w-6xl flex-col overflow-hidden shadow-2xl"
        >
          <div class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3.5 sm:px-5 py-2.5 sm:py-3 shrink-0">
            <div class="flex items-center gap-2 min-w-0">
              <span class="truncate text-sm font-semibold">{{ widget.title }}</span>
              <span v-if="scopeOverrideLabel" class="hidden sm:inline-block rounded bg-brand/10 px-2 py-0.5 text-[11px] text-brand shrink-0">
                {{ scopeOverrideLabel }}
              </span>
            </div>
            <div class="flex items-center gap-1 sm:gap-1.5 shrink-0" data-no-capture="true">
              <button class="obs-btn !p-1.5 sm:!px-3 sm:!py-1 !text-xs" title="刷新" @click="fetchData(false)">
                <RefreshCw class="h-3.5 w-3.5" :class="loading ? 'animate-spin' : ''" />
                <span class="hidden sm:inline">刷新</span>
              </button>
              <button class="obs-btn !p-1.5 sm:!px-3 sm:!py-1 !text-xs" title="复制图片" :disabled="capturing" @click="handleCopyImage(true)">
                <Copy class="h-3.5 w-3.5" />
                <span class="hidden sm:inline">复制图片</span>
              </button>
              <button class="obs-btn !p-1.5 sm:!px-3 sm:!py-1 !text-xs" title="保存 PNG" :disabled="capturing" @click="handleSavePng(true)">
                <ImageDown class="h-3.5 w-3.5" />
                <span class="hidden sm:inline">保存 PNG</span>
              </button>
              <button class="obs-btn !p-1.5" aria-label="关闭全屏" @click="fullscreenOpen = false">
                <X class="h-4 w-4" />
              </button>
            </div>
          </div>

          <div class="flex-1 min-h-0 p-3 sm:p-5 flex flex-col">
            <LineAreaChart
              v-if="widget.type === 'realtime_line'"
              ref="fullscreenChartRef"
              :series="lineSeries"
              :persist-key="chartPersistKey"
              :area="cfg.area !== false"
              :dual-axis="Boolean(cfg.dual_axis)"
              :line-style-type="cfg.line_style || 'smooth'"
              :stacked="Boolean(cfg.stacked)"
              :show-zoom="true"
              :show-mark-points="Boolean(cfg.show_mark_points)"
              :show-avg-line="Boolean(cfg.show_avg_line)"
              :threshold-value="cfg.threshold_value"
              :threshold-label="cfg.threshold_label"
              :y-min="cfg.y_min"
              :y-max="cfg.y_max"
              :loading="loading"
            />
            <EnergyBarChart
              v-else-if="widget.type === 'energy_bar'"
              ref="fullscreenChartRef"
              :buckets="energyData?.buckets || []"
              :devices="energyData?.devices || []"
              :persist-key="chartPersistKey"
              :total-kwh-series="energyData?.total_kwh_series || []"
              :total-cost-series="energyData?.total_cost_series || []"
              :currency-symbol="energyData?.tariff?.currency_symbol || '¥'"
              :stacked="cfg.stacked !== false"
              :stack-mode="cfg.stack_mode || (cfg.stacked === false ? 'device_group' : 'device_stack')"
              :display-mode="cfg.display_mode || 'both'"
              :show-values="Boolean(cfg.show_values)"
              :max-devices="Number(cfg.max_devices || 7)"
              :loading="loading"
            />
            <ShareDonutChart
              v-else-if="widget.type === 'share_donut'"
              ref="fullscreenChartRef"
              :items="shareData?.items || []"
              :persist-key="chartPersistKey"
              :unit="shareData?.unit || 'kWh'"
              :chart-style="cfg.chart_style || 'donut'"
              :total-label="cfg.metric_mode === 'cost' ? '总电费' : cfg.metric_mode === 'live_power' ? '总功率' : '总电量'"
              :loading="loading"
              @select="handleShareSelect"
            />
            <StateTimelineChart
              v-else-if="widget.type === 'state_timeline'"
              ref="fullscreenChartRef"
              :tracks="timelineData?.tracks || []"
              :start="timelineData?.start || effTimeRange.start"
              :end="timelineData?.end || effTimeRange.end"
              :show-zoom="true"
              :loading="loading"
              @select-track="handleTimelineTrackSelect"
            />
            <HeatmapChart
              v-else-if="widget.type === 'heatmap_matrix'"
              ref="fullscreenChartRef"
              :dates="heatmapData?.y_labels || heatmapData?.dates || []"
              :hours="heatmapData?.hours || []"
              :cells="heatmapData?.cells || []"
              :min="heatmapData?.min || 0"
              :max="heatmapData?.max || 100"
              :min-lock="cfg.min_lock"
              :max-lock="cfg.max_lock"
              :unit="heatmapData?.unit || 'W'"
              :loading="loading"
            />
            <div v-else class="flex flex-1 items-center justify-center">
              <div class="text-center space-y-2">
                <div class="text-4xl font-mono font-bold text-brand">
                  <template v-if="widget.type === 'kpi_metric'">{{ liveKpiValue.primary }} {{ liveKpiValue.unit }}</template>
                  <template v-else-if="widget.type === 'tariff_cost'">{{ tariffViewData.cur }}{{ tariffViewData.primaryCost.toFixed(2) }}</template>
                  <template v-else-if="widget.type === 'collector_health'">{{ collectorAliveState.label }} ({{ realtime.collectorStatus.last_cycle_ms ?? 0 }}ms)</template>
                  <template v-else>{{ filteredGridDevices.length }} 台设备</template>
                </div>
                <p class="text-xs text-slate-400">可点击右上角直接复制高清图片或保存为 PNG</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
