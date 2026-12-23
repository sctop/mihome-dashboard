<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { apiFetch } from '@/api/client'
import { useRealtimeStore } from '@/stores/realtime'
import DeviceMetricTreePicker from '@/components/common/DeviceMetricTreePicker.vue'
import { WIDGET_TIME_PRESETS, type WidgetTimePreset } from '@/utils/widgetScope'
import type { DashboardWidget, VirtualGroup } from '@/types/api'

const props = defineProps<{
  open: boolean
  editingWidget: DashboardWidget | null
}>()

const emit = defineEmits<{
  close: []
  save: [widget: DashboardWidget]
}>()

const realtime = useRealtimeStore()
const groups = ref<VirtualGroup[]>([])
const activeTab = ref<'basic' | 'source' | 'style'>('basic')

const WIDGET_TYPES = [
  { type: 'realtime_line', label: '实时多曲线折线/面积图', w: 8, h: 8 },
  { type: 'energy_bar', label: '周期能耗堆叠柱图 + 电费曲线', w: 6, h: 7 },
  { type: 'share_donut', label: '房间/设备能耗占比图', w: 4, h: 8 },
  { type: 'state_timeline', label: '设备开关/状态时间轴甘特图', w: 6, h: 7 },
  { type: 'heatmap_matrix', label: '24h × 日期/星期热力分布矩阵', w: 12, h: 7 },
  { type: 'device_quick_grid', label: '设备实时火花线卡片矩阵', w: 12, h: 7 },
  { type: 'kpi_metric', label: '核心数值 KPI 卡片', w: 3, h: 3 },
  { type: 'tariff_cost', label: '电费汇总与预算预测卡片', w: 3, h: 3 },
  { type: 'collector_health', label: '采集引擎健康与存储卡片', w: 3, h: 3 },
] as const

const HEALTH_FIELDS = [
  { key: 'status', label: '状态灯与心跳存活' },
  { key: 'latency', label: '单轮采集耗时 (ms)' },
  { key: 'cadence', label: '活跃指标数与周期' },
  { key: 'mqtt_ws', label: 'MQTT 与 WebSocket 链路' },
  { key: 'throughput', label: '累计写入样本与错误数' },
  { key: 'rate_limit', label: '米家限流退避状态' },
  { key: 'storage', label: 'TimescaleDB 空间与分区' },
]

const COLOR_PRESETS = ['#FF6900', '#0EA5E9', '#10B981', '#8B5CF6', '#F59E0B', '#EC4899', '#EF4444']

const form = reactive({
  type: 'realtime_line' as DashboardWidget['type'],
  title: '新建实时曲线',
  // Universal per-widget scope & time overrides
  home_id: '' as string,
  room_id: '' as string,
  time_preset: 'follow_global' as WidgetTimePreset,

  // Common selectors
  semantic_role: 'power',
  metric_ids: [] as number[],
  group_ids: [] as string[],
  device_ids: [] as string[],

  // 1. KPI
  mode: 'billing_sum', // role_sum | role_avg | billing_sum | metrics_sum | metrics_avg | virtual_group | online_devices
  kpi_group_id: '' as string,
  unit: 'W',
  color: '#FF6900',
  decimals: 1,
  show_sparkline: true,
  warn_threshold: '' as string | number,
  danger_threshold: '' as string | number,

  // 2. Tariff Cost
  period: 'today' as 'today' | 'month' | 'global_range',
  monthly_budget: '' as string | number,
  show_projection: true,
  show_tier: true,

  // 3. Collector Health
  sub_type: 'runtime' as 'runtime' | 'throughput' | 'storage' | 'full' | 'custom',
  health_fields: ['status', 'latency', 'cadence', 'mqtt_ws', 'rate_limit'] as string[],

  // 4. Realtime Line
  area: true,
  dual_axis: false,
  line_style: 'smooth' as 'smooth' | 'straight' | 'step',
  stacked: false,
  show_zoom: true,
  show_stats_strip: false,
  show_mark_points: false,
  show_avg_line: false,
  threshold_value: '' as string | number,
  threshold_label: '警戒线',
  y_min: '' as string | number,
  y_max: '' as string | number,
  granularity: 'auto',
  compare_offset_hours: 0, // 0 | 24 | 168

  // 5. Share Donut
  group_by: 'room' as 'room' | 'device' | 'home',
  chart_style: 'donut' as 'donut' | 'pie' | 'bar_rank',
  metric_mode: 'kwh' as 'kwh' | 'cost' | 'live_power',
  top_n: 0,

  // 6. Energy Bar
  energy_granularity: 'auto' as 'auto' | 'hour' | 'day' | 'month',
  stack_mode: 'device_stack' as 'device_stack' | 'device_group' | 'total_only',
  display_mode: 'both' as 'both' | 'kwh_only' | 'cost_only',
  show_values: false,
  max_devices: 7,

  // 7. State Timeline
  only_active_or_changed: false,
  show_summary_strip: true,
  timeline_zoom: true,
  power_threshold_w: '' as string | number,

  // 8. Heatmap
  heatmap_metric_id: [] as number[],
  heatmap_agg: 'auto' as 'auto' | 'avg' | 'max' | 'sum',
  heatmap_dimension: 'date_hour' as 'date_hour' | 'weekday_hour',
  heatmap_min_lock: '' as string | number,
  heatmap_max_lock: '' as string | number,

  // 9. Device Quick Grid
  category: 'all',
  max_items: 12,
  sort_by: 'power_desc' as 'power_desc' | 'online_first' | 'room' | 'name',
  online_only: false,
  sparkline_hours: 2, // 0 | 1 | 2 | 6 | 24
  show_secondary_metric: true,
  grid_columns: 'auto' as 'auto' | '2' | '3' | '4' | 'compact',
  show_category_pills: true,
  show_load_bar: true,
  max_load_w: 2200,
})

const scopeRooms = computed(() => {
  if (!form.home_id) return realtime.homes.flatMap((h) => h.rooms)
  const h = realtime.homes.find((x) => x.id === form.home_id)
  return h ? h.rooms : []
})

function parseOptNum(val: string | number): number | null {
  if (val === '' || val === null || val === undefined) return null
  const n = Number(val)
  return Number.isFinite(n) ? n : null
}

function resetDefaultsForNew() {
  form.type = 'realtime_line'
  form.title = '实时功率与核心曲线'
  form.home_id = ''
  form.room_id = ''
  form.time_preset = 'follow_global'
  form.semantic_role = 'power'
  form.metric_ids = []
  form.group_ids = []
  form.device_ids = []
  form.mode = 'billing_sum'
  form.kpi_group_id = ''
  form.unit = 'W'
  form.color = '#FF6900'
  form.decimals = 1
  form.show_sparkline = true
  form.warn_threshold = ''
  form.danger_threshold = ''
  form.period = 'today'
  form.monthly_budget = ''
  form.show_projection = true
  form.show_tier = true
  form.sub_type = 'runtime'
  form.health_fields = ['status', 'latency', 'cadence', 'mqtt_ws', 'rate_limit']
  form.area = true
  form.dual_axis = false
  form.line_style = 'smooth'
  form.stacked = false
  form.show_zoom = true
  form.show_stats_strip = false
  form.show_mark_points = false
  form.show_avg_line = false
  form.threshold_value = ''
  form.threshold_label = '警戒线'
  form.y_min = ''
  form.y_max = ''
  form.granularity = 'auto'
  form.compare_offset_hours = 0
  form.group_by = 'room'
  form.chart_style = 'donut'
  form.metric_mode = 'kwh'
  form.top_n = 0
  form.energy_granularity = 'auto'
  form.stack_mode = 'device_stack'
  form.display_mode = 'both'
  form.show_values = false
  form.max_devices = 7
  form.only_active_or_changed = false
  form.show_summary_strip = true
  form.timeline_zoom = true
  form.power_threshold_w = ''
  form.heatmap_metric_id = []
  form.heatmap_agg = 'auto'
  form.heatmap_dimension = 'date_hour'
  form.heatmap_min_lock = ''
  form.heatmap_max_lock = ''
  form.category = 'all'
  form.max_items = 12
  form.sort_by = 'power_desc'
  form.online_only = false
  form.sparkline_hours = 2
  form.show_secondary_metric = true
  form.grid_columns = 'auto'
  form.show_category_pills = true
  form.show_load_bar = true
  form.max_load_w = 2200
}

watch(
  () => props.open,
  async (isOpen) => {
    if (!isOpen) return
    activeTab.value = 'basic'
    try {
      const res = await apiFetch<{ groups: VirtualGroup[] }>('/groups')
      groups.value = res.groups
    } catch {
      groups.value = []
    }

    resetDefaultsForNew()
    if (props.editingWidget) {
      const w = props.editingWidget
      const c = w.config || {}
      form.type = w.type
      form.title = w.title
      form.home_id = c.home_id || ''
      form.room_id = c.room_id || ''
      form.time_preset = (c.time_preset || 'follow_global') as WidgetTimePreset
      form.semantic_role = c.semantic_role || 'power'
      form.metric_ids = [...(c.metric_ids || [])]
      form.group_ids = [...(c.group_ids || [])]
      form.device_ids = [...(c.device_ids || [])]
      form.mode = c.mode || 'role_sum'
      form.kpi_group_id = c.kpi_group_id || ''
      form.unit = c.unit ?? ''
      form.color = c.color || '#FF6900'
      form.decimals = c.decimals ?? 1
      form.show_sparkline = c.show_sparkline !== false
      form.warn_threshold = c.warn_threshold ?? ''
      form.danger_threshold = c.danger_threshold ?? ''
      form.period = c.period || 'today'
      form.monthly_budget = c.monthly_budget ?? ''
      form.show_projection = c.show_projection !== false
      form.show_tier = c.show_tier !== false
      form.sub_type = c.sub_type || 'runtime'
      form.health_fields = Array.isArray(c.health_fields)
        ? [...c.health_fields]
        : ['status', 'latency', 'cadence', 'mqtt_ws', 'rate_limit']
      form.area = c.area !== false
      form.dual_axis = Boolean(c.dual_axis)
      form.line_style = c.line_style || 'smooth'
      form.stacked = Boolean(c.stacked)
      form.show_zoom = c.show_zoom !== false
      form.show_stats_strip = Boolean(c.show_stats_strip)
      form.show_mark_points = Boolean(c.show_mark_points)
      form.show_avg_line = Boolean(c.show_avg_line)
      form.threshold_value = c.threshold_value ?? ''
      form.threshold_label = c.threshold_label || '警戒线'
      form.y_min = c.y_min ?? ''
      form.y_max = c.y_max ?? ''
      form.granularity = c.granularity || 'auto'
      form.compare_offset_hours = Number(c.compare_offset_hours || 0)
      form.group_by = c.group_by || 'room'
      form.chart_style = c.chart_style || 'donut'
      form.metric_mode = c.metric_mode || 'kwh'
      form.top_n = Number(c.top_n || 0)
      form.energy_granularity = c.granularity || 'auto'
      form.stack_mode = c.stack_mode || (c.stacked === false ? 'device_group' : 'device_stack')
      form.display_mode = c.display_mode || 'both'
      form.show_values = Boolean(c.show_values)
      form.max_devices = Number(c.max_devices || 7)
      form.only_active_or_changed = Boolean(c.only_active_or_changed)
      form.show_summary_strip = c.show_summary_strip !== false
      form.timeline_zoom = c.timeline_zoom !== false
      form.power_threshold_w = c.power_threshold_w ?? ''
      form.heatmap_metric_id = c.metric_id ? [Number(c.metric_id)] : []
      form.heatmap_agg = c.agg || 'auto'
      form.heatmap_dimension = c.dimension || 'date_hour'
      form.heatmap_min_lock = c.min_lock ?? ''
      form.heatmap_max_lock = c.max_lock ?? ''
      form.category = c.category || 'all'
      form.max_items = Number(c.max_items || 12)
      form.sort_by = c.sort_by || 'power_desc'
      form.online_only = Boolean(c.online_only)
      form.sparkline_hours = c.sparkline_hours !== undefined ? Number(c.sparkline_hours) : 2
      form.show_secondary_metric = c.show_secondary_metric !== false
      form.grid_columns = c.grid_columns || 'auto'
      form.show_category_pills = c.show_category_pills !== false
      form.show_load_bar = c.show_load_bar !== false
      form.max_load_w = Number(c.max_load_w || 2200)
    }
  },
)

function toggleGroup(id: string) {
  const idx = form.group_ids.indexOf(id)
  if (idx >= 0) form.group_ids.splice(idx, 1)
  else form.group_ids.push(id)
}

function toggleHealthField(k: string) {
  const idx = form.health_fields.indexOf(k)
  if (idx >= 0) form.health_fields.splice(idx, 1)
  else form.health_fields.push(k)
}

function onTypeChange() {
  if (props.editingWidget) return
  const meta = WIDGET_TYPES.find((x) => x.type === form.type)
  if (meta) form.title = meta.label
}

function submit() {
  const meta = WIDGET_TYPES.find((x) => x.type === form.type) || WIDGET_TYPES[0]
  const base = props.editingWidget
  const commonScope = {
    home_id: form.home_id || null,
    room_id: form.room_id || null,
    time_preset: form.time_preset,
  }

  let config: Record<string, any> = { ...commonScope }

  if (form.type === 'kpi_metric') {
    config = {
      ...commonScope,
      mode: form.mode,
      semantic_role: form.semantic_role,
      metric_ids: form.metric_ids,
      kpi_group_id: form.kpi_group_id || null,
      unit: form.unit,
      color: form.color,
      decimals: Number(form.decimals),
      show_sparkline: form.show_sparkline,
      warn_threshold: parseOptNum(form.warn_threshold),
      danger_threshold: parseOptNum(form.danger_threshold),
    }
  } else if (form.type === 'tariff_cost') {
    config = {
      ...commonScope,
      period: form.period,
      monthly_budget: parseOptNum(form.monthly_budget),
      show_projection: form.show_projection,
      show_tier: form.show_tier,
    }
  } else if (form.type === 'collector_health') {
    config = {
      ...commonScope,
      sub_type: form.sub_type,
      health_fields: form.health_fields,
    }
  } else if (form.type === 'realtime_line') {
    config = {
      ...commonScope,
      semantic_role: form.semantic_role,
      metric_ids: form.metric_ids,
      group_ids: form.group_ids,
      area: form.area,
      dual_axis: form.dual_axis,
      line_style: form.line_style,
      stacked: form.stacked,
      show_zoom: form.show_zoom,
      show_stats_strip: form.show_stats_strip,
      show_mark_points: form.show_mark_points,
      show_avg_line: form.show_avg_line,
      threshold_value: parseOptNum(form.threshold_value),
      threshold_label: form.threshold_label || '警戒线',
      y_min: parseOptNum(form.y_min),
      y_max: parseOptNum(form.y_max),
      granularity: form.granularity,
      compare_offset_hours: Number(form.compare_offset_hours || 0),
    }
  } else if (form.type === 'share_donut') {
    config = {
      ...commonScope,
      semantic_role: form.semantic_role,
      group_by: form.group_by,
      chart_style: form.chart_style,
      metric_mode: form.metric_mode,
      device_ids: form.device_ids,
      top_n: Number(form.top_n || 0),
    }
  } else if (form.type === 'energy_bar') {
    config = {
      ...commonScope,
      granularity: form.energy_granularity,
      stack_mode: form.stack_mode,
      stacked: form.stack_mode === 'device_stack',
      display_mode: form.display_mode,
      show_values: form.show_values,
      max_devices: Number(form.max_devices || 7),
      device_ids: form.device_ids,
    }
  } else if (form.type === 'state_timeline') {
    config = {
      ...commonScope,
      metric_ids: form.metric_ids,
      device_ids: form.device_ids,
      only_active_or_changed: form.only_active_or_changed,
      show_summary_strip: form.show_summary_strip,
      timeline_zoom: form.timeline_zoom,
      power_threshold_w: parseOptNum(form.power_threshold_w),
    }
  } else if (form.type === 'heatmap_matrix') {
    config = {
      ...commonScope,
      semantic_role: form.semantic_role,
      metric_id: form.heatmap_metric_id.length ? form.heatmap_metric_id[0] : null,
      device_ids: form.device_ids,
      agg: form.heatmap_agg,
      dimension: form.heatmap_dimension,
      min_lock: parseOptNum(form.heatmap_min_lock),
      max_lock: parseOptNum(form.heatmap_max_lock),
    }
  } else if (form.type === 'device_quick_grid') {
    config = {
      ...commonScope,
      category: form.category,
      device_ids: form.device_ids,
      max_items: Number(form.max_items || 12),
      sort_by: form.sort_by,
      online_only: form.online_only,
      sparkline_hours: Number(form.sparkline_hours),
      show_secondary_metric: form.show_secondary_metric,
      grid_columns: form.grid_columns,
      show_category_pills: form.show_category_pills,
      show_load_bar: form.show_load_bar,
      max_load_w: Number(form.max_load_w || 2200),
    }
  }

  const widget: DashboardWidget = {
    i: base ? base.i : `w-${Date.now().toString(36)}`,
    x: base ? base.x : 0,
    y: base ? base.y : 99,
    w: base ? base.w : meta.w,
    h: base ? base.h : meta.h,
    type: form.type,
    title: form.title.trim() || meta.label,
    config,
  }
  emit('save', widget)
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && props.open) emit('close')
}
onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/55 backdrop-blur-xs p-2 sm:p-4"
      @click.self="emit('close')"
    >
      <div class="w-full max-w-2xl obs-card shadow-2xl overflow-hidden flex flex-col max-h-[92dvh] sm:max-h-[86vh]">
        <!-- Header -->
        <div class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3 sm:py-3.5 shrink-0">
          <h3 class="text-sm font-semibold truncate">
            {{ editingWidget ? '编辑看板组件配置' : '添加新组件到画布' }}
          </h3>
          <button class="obs-btn !p-1.5 sm:!p-1 shrink-0" @click="emit('close')">
            <X class="h-4 w-4" />
          </button>
        </div>

        <!-- 3-Tab Switcher -->
        <div class="flex gap-1 overflow-x-auto no-scrollbar border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 px-3 sm:px-5 py-2 text-xs shrink-0">
          <button
            type="button"
            class="rounded-md px-2.5 sm:px-3 py-1.5 sm:py-1 font-medium whitespace-nowrap shrink-0 transition-colors"
            :class="activeTab === 'basic' ? 'bg-brand text-white' : 'text-slate-500 hover:text-[var(--text-primary)]'"
            @click="activeTab = 'basic'"
          >
            <span class="hidden sm:inline">1. 基础与作用域</span>
            <span class="sm:hidden">1. 基础与范围</span>
          </button>
          <button
            type="button"
            class="rounded-md px-2.5 sm:px-3 py-1.5 sm:py-1 font-medium whitespace-nowrap shrink-0 transition-colors"
            :class="activeTab === 'source' ? 'bg-brand text-white' : 'text-slate-500 hover:text-[var(--text-primary)]'"
            @click="activeTab = 'source'"
          >
            <span class="hidden sm:inline">2. 数据源筛选</span>
            <span class="sm:hidden">2. 数据源</span>
          </button>
          <button
            type="button"
            class="rounded-md px-2.5 sm:px-3 py-1.5 sm:py-1 font-medium whitespace-nowrap shrink-0 transition-colors"
            :class="activeTab === 'style' ? 'bg-brand text-white' : 'text-slate-500 hover:text-[var(--text-primary)]'"
            @click="activeTab = 'style'"
          >
            <span class="hidden sm:inline">3. 样式与高级选项</span>
            <span class="sm:hidden">3. 样式选项</span>
          </button>
        </div>

        <!-- Body -->
        <div class="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4 text-xs">
          <!-- TAB 1: Basic & Per-Widget Scope Override -->
          <template v-if="activeTab === 'basic'">
            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label class="mb-1 block font-medium">组件类型</label>
                <select v-model="form.type" class="obs-input !text-xs" @change="onTypeChange">
                  <option v-for="t in WIDGET_TYPES" :key="t.type" :value="t.type">
                    {{ t.label }}
                  </option>
                </select>
              </div>
              <div>
                <label class="mb-1 block font-medium">组件标题</label>
                <input v-model="form.title" type="text" class="obs-input !text-xs" />
              </div>
            </div>

            <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40 p-3.5 space-y-3">
              <div class="font-semibold text-[11px] uppercase tracking-wider text-slate-400">
                单组件独立作用域与时间范围覆写（留空则跟随顶部全局筛选）
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label class="mb-1 block font-medium">独立家庭范围</label>
                  <select
                    v-model="form.home_id"
                    class="obs-input !text-xs"
                    @change="form.room_id = ''"
                  >
                    <option value="">跟随顶部全局</option>
                    <option v-for="h in realtime.homes" :key="h.id" :value="h.id">
                      {{ h.name }}
                    </option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">独立房间范围</label>
                  <select v-model="form.room_id" class="obs-input !text-xs">
                    <option value="">跟随顶部 / 全部房间</option>
                    <option v-for="r in scopeRooms" :key="r.id" :value="r.id">
                      {{ r.name }}
                    </option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">独立时间窗口</label>
                  <select v-model="form.time_preset" class="obs-input !text-xs">
                    <option v-for="tp in WIDGET_TIME_PRESETS" :key="tp.value" :value="tp.value">
                      {{ tp.label }}
                    </option>
                  </select>
                </div>
              </div>
            </div>
          </template>

          <!-- TAB 2: Data Source Selection per Widget Type -->
          <template v-else-if="activeTab === 'source'">
            <!-- 1. KPI Metric -->
            <template v-if="form.type === 'kpi_metric'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">KPI 数据源模式</label>
                  <select v-model="form.mode" class="obs-input !text-xs">
                    <option value="billing_sum">仅计费设备按类别求和（防串联重复叠加）</option>
                    <option value="role_sum">全部统计设备按类别求和</option>
                    <option value="role_avg">全部统计设备按类别求平均</option>
                    <option value="metrics_sum">指定单个/多个设备指标求和</option>
                    <option value="metrics_avg">指定单个/多个设备指标求平均</option>
                    <option value="virtual_group">绑定虚拟聚合分组</option>
                    <option value="online_devices">在线设备计数</option>
                  </select>
                </div>
                <div v-if="['role_sum', 'role_avg', 'billing_sum'].includes(form.mode)">
                  <label class="mb-1 block font-medium">指标语义类别</label>
                  <select v-model="form.semantic_role" class="obs-input !text-xs">
                    <option value="power">实时功率 (W)</option>
                    <option value="energy">耗电量 (kWh)</option>
                    <option value="temperature">温度 (°C)</option>
                    <option value="humidity">湿度 (%)</option>
                    <option value="pm25">PM2.5</option>
                    <option value="co2">CO2</option>
                    <option value="voltage">电压 (V)</option>
                  </select>
                </div>
                <div v-if="form.mode === 'virtual_group'">
                  <label class="mb-1 block font-medium">选择虚拟聚合分组</label>
                  <select v-model="form.kpi_group_id" class="obs-input !text-xs">
                    <option value="">请选择分组...</option>
                    <option v-for="g in groups" :key="g.id" :value="g.id">
                      {{ g.name }} ({{ g.unit || g.aggregation }})
                    </option>
                  </select>
                </div>
              </div>

              <div v-if="['metrics_sum', 'metrics_avg'].includes(form.mode)">
                <label class="mb-1 block font-medium">选择绑定的设备数值指标</label>
                <DeviceMetricTreePicker
                  :model-value="form.metric_ids"
                  mode="metrics"
                  :value-types="['numeric']"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  empty-hint="请展开设备勾选 1 个或多个数值指标"
                  @update:model-value="form.metric_ids = $event.map(Number)"
                />
              </div>
            </template>

            <!-- 2. Tariff Cost -->
            <template v-else-if="form.type === 'tariff_cost'">
              <div>
                <label class="mb-1 block font-medium">主展示账期</label>
                <select v-model="form.period" class="obs-input !text-xs">
                  <option value="today">今日耗电与电费（底部附本月累计）</option>
                  <option value="month">本月累计耗电与电费（底部附今日）</option>
                  <option value="global_range">跟随当前卡片/顶部时间区间</option>
                </select>
              </div>
            </template>

            <!-- 3. Collector Health -->
            <template v-else-if="form.type === 'collector_health'">
              <div class="space-y-3">
                <div>
                  <label class="mb-1 block font-medium">展示子模式 (sub_type)</label>
                  <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <button
                      v-for="st in [
                        { v: 'runtime', t: '① 极简运行态', d: '状态灯 + 单轮耗时 + 心跳秒数 + 限流告警' },
                        { v: 'throughput', t: '② 采集与吞吐', d: '活跃指标/周期 + MQTT/WS + 样本数/错误数' },
                        { v: 'storage', t: '③ 存储观测', d: 'TimescaleDB 空间 + 估算行数 + 已压缩分区' },
                        { v: 'full', t: '④ 完整面板', d: '全量展示运行态、吞吐与存储（适合大卡片）' },
                        { v: 'custom', t: '⑤ 自定义勾选', d: '自由勾选卡片内显示的字段项' },
                      ]"
                      :key="st.v"
                      type="button"
                      class="rounded-lg border p-2.5 text-left transition-colors"
                      :class="form.sub_type === st.v ? 'border-brand bg-brand/10' : 'border-[var(--border-subtle)]'"
                      @click="form.sub_type = st.v as any"
                    >
                      <div class="font-semibold">{{ st.t }}</div>
                      <div class="text-[10px] text-slate-400 mt-0.5">{{ st.d }}</div>
                    </button>
                  </div>
                </div>

                <div v-if="form.sub_type === 'custom'" class="rounded-lg border border-[var(--border-subtle)] p-3 space-y-2">
                  <div class="font-medium">勾选需要展示的指标项</div>
                  <div class="grid grid-cols-2 gap-1.5">
                    <label
                      v-for="hf in HEALTH_FIELDS"
                      :key="hf.key"
                      class="flex items-center gap-2 cursor-pointer"
                    >
                      <input
                        type="checkbox"
                        :checked="form.health_fields.includes(hf.key)"
                        class="accent-brand"
                        @change="toggleHealthField(hf.key)"
                      />
                      <span>{{ hf.label }}</span>
                    </label>
                  </div>
                </div>
              </div>
            </template>

            <!-- 4. Realtime Line -->
            <template v-else-if="form.type === 'realtime_line'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">默认指标类别（未指定指标/分组时生效）</label>
                  <select v-model="form.semantic_role" class="obs-input !text-xs">
                    <option value="power">实时功率 (W)</option>
                    <option value="energy">耗电量 (kWh)</option>
                    <option value="temperature">温度 (°C)</option>
                    <option value="humidity">湿度 (%)</option>
                    <option value="pm25">PM2.5</option>
                    <option value="co2">CO2</option>
                    <option value="voltage">电压 (V)</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">采样聚合粒度</label>
                  <select v-model="form.granularity" class="obs-input !text-xs">
                    <option value="auto">智能自动（长周期自动走连续聚合）</option>
                    <option value="raw">原始全量点</option>
                    <option value="1m">1 分钟</option>
                    <option value="5m">5 分钟</option>
                    <option value="15m">15 分钟</option>
                    <option value="1h">1 小时</option>
                    <option value="1d">1 天</option>
                  </select>
                </div>
              </div>

              <div v-if="groups.length">
                <label class="mb-1 block font-medium">叠加虚拟聚合分组（支持 5s 实时同步追加）</label>
                <div class="flex flex-wrap gap-1.5">
                  <button
                    v-for="g in groups"
                    :key="g.id"
                    type="button"
                    class="rounded-md border px-2 py-1 text-[11px]"
                    :class="
                      form.group_ids.includes(g.id)
                        ? 'border-brand bg-brand/10 text-brand font-medium'
                        : 'border-[var(--border-subtle)]'
                    "
                    @click="toggleGroup(g.id)"
                  >
                    {{ g.name }}
                  </button>
                </div>
              </div>

              <div>
                <label class="mb-1 block font-medium">指定设备指标（按设备折叠树勾选，留空按上方类别自动全选）</label>
                <DeviceMetricTreePicker
                  :model-value="form.metric_ids"
                  mode="metrics"
                  :value-types="['numeric']"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  @update:model-value="form.metric_ids = $event.map(Number)"
                />
              </div>
            </template>

            <!-- 5. Share Donut -->
            <template v-else-if="form.type === 'share_donut'">
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label class="mb-1 block font-medium">拆分维度</label>
                  <select v-model="form.group_by" class="obs-input !text-xs">
                    <option value="room">按房间</option>
                    <option value="device">按设备</option>
                    <option value="home">按家庭</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">统计口径</label>
                  <select v-model="form.metric_mode" class="obs-input !text-xs">
                    <option value="kwh">耗电量 (kWh)</option>
                    <option value="cost">预估电费 (¥)</option>
                    <option value="live_power">当前实时功率 (W)</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">基础类别</label>
                  <select v-model="form.semantic_role" class="obs-input !text-xs">
                    <option value="power">功率 / 能耗</option>
                    <option value="energy">电表电量</option>
                  </select>
                </div>
              </div>

              <div>
                <label class="mb-1 block font-medium">限定参与占比统计的设备（留空为全部计费/统计设备）</label>
                <DeviceMetricTreePicker
                  :model-value="form.device_ids"
                  mode="devices"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  @update:model-value="form.device_ids = $event.map(String)"
                />
              </div>
            </template>

            <!-- 6. Energy Bar -->
            <template v-else-if="form.type === 'energy_bar'">
              <div>
                <label class="mb-1 block font-medium">限定参与统计的设备（留空默认汇总全部已勾选计费的设备）</label>
                <DeviceMetricTreePicker
                  :model-value="form.device_ids"
                  mode="devices"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  @update:model-value="form.device_ids = $event.map(String)"
                />
              </div>
            </template>

            <!-- 7. State Timeline -->
            <template v-else-if="form.type === 'state_timeline'">
              <div class="rounded-lg border border-brand/25 bg-brand/5 p-3 space-y-2">
                <label class="block font-medium text-brand">功率阈值虚拟运行状态（可选）</label>
                <div class="flex flex-wrap items-center gap-2">
                  <input
                    v-model="form.power_threshold_w"
                    type="number"
                    min="0.1"
                    step="1"
                    placeholder="留空不启用，如填 10"
                    class="obs-input w-full sm:!w-44 !text-xs font-mono"
                  />
                  <span class="text-slate-400">W（功率 ≥ 阈值自动生成“负载运行中”轨道，适合常通电插座）</span>
                </div>
              </div>

              <div>
                <label class="mb-1 block font-medium">筛选状态属性（开关 / 模式 / 门窗 / 人体，留空全选）</label>
                <DeviceMetricTreePicker
                  :model-value="form.metric_ids"
                  mode="metrics"
                  :value-types="['boolean', 'enum']"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  @update:model-value="form.metric_ids = $event.map(Number)"
                />
              </div>
            </template>

            <!-- 8. Heatmap Matrix -->
            <template v-else-if="form.type === 'heatmap_matrix'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">默认语义类别（未指定单指标时生效）</label>
                  <select v-model="form.semantic_role" class="obs-input !text-xs">
                    <option value="power">实时功率 (W)</option>
                    <option value="temperature">温度 (°C)</option>
                    <option value="humidity">湿度 (%)</option>
                    <option value="pm25">PM2.5</option>
                    <option value="co2">CO2</option>
                    <option value="voltage">电压 (V)</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">每小时聚合口径</label>
                  <select v-model="form.heatmap_agg" class="obs-input !text-xs">
                    <option value="auto">智能默认（功率求和 / 环境均值）</option>
                    <option value="avg">均值 (AVG)</option>
                    <option value="max">峰值 (MAX)</option>
                    <option value="sum">总和 (SUM)</option>
                  </select>
                </div>
              </div>

              <div>
                <label class="mb-1 block font-medium">限定参与热力图聚合的设备（多选，留空则按上方语义类别汇总）</label>
                <DeviceMetricTreePicker
                  :model-value="form.device_ids"
                  mode="devices"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  empty-hint="留空则按当前范围自动汇总该类别设备"
                  @update:model-value="form.device_ids = $event.map(String)"
                />
              </div>

              <div>
                <label class="mb-1 block font-medium">或直接绑定单个设备指标（单选，优先级高于上方设备多选）</label>
                <DeviceMetricTreePicker
                  :model-value="form.heatmap_metric_id"
                  mode="metrics"
                  :single="true"
                  :value-types="['numeric']"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  empty-hint="未绑定单指标（将按上方语义类别与设备筛选聚合）"
                  @update:model-value="form.heatmap_metric_id = $event.map(Number)"
                />
              </div>
            </template>

            <!-- 9. Device Quick Grid -->
            <template v-else-if="form.type === 'device_quick_grid'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">默认展示品类（未手动勾选设备时生效）</label>
                  <select v-model="form.category" class="obs-input !text-xs">
                    <option value="all">全部品类</option>
                    <option value="power">功耗插座与排插</option>
                    <option value="env">环境传感器与净化器</option>
                    <option value="climate">空调与温控</option>
                    <option value="sensor">门窗/人体传感器</option>
                    <option value="switch">开关与照明</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">设备排序方式</label>
                  <select v-model="form.sort_by" class="obs-input !text-xs">
                    <option value="power_desc">按实时功率降序</option>
                    <option value="online_first">在线设备优先</option>
                    <option value="room">按房间分组排序</option>
                    <option value="name">按名称字母排序</option>
                  </select>
                </div>
              </div>

              <div>
                <label class="mb-1 block font-medium">手动勾选指定设备（留空按上方品类自动展示）</label>
                <DeviceMetricTreePicker
                  :model-value="form.device_ids"
                  mode="devices"
                  :home-id="form.home_id || null"
                  :room-id="form.room_id || null"
                  @update:model-value="form.device_ids = $event.map(String)"
                />
              </div>
            </template>
          </template>

          <!-- TAB 3: Style & Advanced Options -->
          <template v-else>
            <!-- 1. KPI Style -->
            <template v-if="form.type === 'kpi_metric'">
              <div class="grid grid-cols-2 sm:grid-cols-3 gap-3">
                <div>
                  <label class="mb-1 block font-medium">自定义单位</label>
                  <input v-model="form.unit" placeholder="自动识别如 W / °C" class="obs-input !text-xs" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">小数位数</label>
                  <select v-model.number="form.decimals" class="obs-input !text-xs">
                    <option :value="0">整数 (0 位)</option>
                    <option :value="1">1 位小数</option>
                    <option :value="2">2 位小数</option>
                  </select>
                </div>
                <div class="flex items-end pb-1">
                  <label class="inline-flex items-center gap-2 cursor-pointer">
                    <input v-model="form.show_sparkline" type="checkbox" class="accent-brand" />
                    显示近 2h 火花线与极值
                  </label>
                </div>
              </div>

              <div>
                <label class="mb-1.5 block font-medium">主数值色调</label>
                <div class="flex items-center gap-2">
                  <button
                    v-for="c in COLOR_PRESETS"
                    :key="c"
                    type="button"
                    class="h-6 w-6 rounded-full border-2 transition-transform"
                    :class="form.color === c ? 'scale-110 border-white ring-2 ring-brand' : 'border-transparent'"
                    :style="{ backgroundColor: c }"
                    @click="form.color = c"
                  />
                  <input v-model="form.color" type="color" class="h-6 w-8 rounded border border-[var(--border-subtle)] bg-transparent cursor-pointer" />
                </div>
              </div>

              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">警告阈值（超限变琥珀色，留空关闭）</label>
                  <input v-model="form.warn_threshold" type="number" step="0.1" placeholder="如 1500" class="obs-input !text-xs font-mono" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">危险阈值（超限变红色，留空关闭）</label>
                  <input v-model="form.danger_threshold" type="number" step="0.1" placeholder="如 2200" class="obs-input !text-xs font-mono" />
                </div>
              </div>
            </template>

            <!-- 2. Tariff Cost Style -->
            <template v-else-if="form.type === 'tariff_cost'">
              <div class="space-y-3">
                <div>
                  <label class="mb-1 block font-medium">月度电费预算上限（留空不显示进度条）</label>
                  <input
                    v-model="form.monthly_budget"
                    type="number"
                    min="1"
                    step="10"
                    placeholder="例如 200（元）"
                    class="obs-input w-full sm:!w-48 !text-xs font-mono"
                  />
                </div>
                <div class="flex flex-wrap gap-4">
                  <label class="inline-flex items-center gap-2 cursor-pointer">
                    <input v-model="form.show_projection" type="checkbox" class="accent-brand" />
                    显示月末预计总电费
                  </label>
                  <label class="inline-flex items-center gap-2 cursor-pointer">
                    <input v-model="form.show_tier" type="checkbox" class="accent-brand" />
                    显示当前阶梯档位与剩余额度
                  </label>
                </div>
              </div>
            </template>

            <!-- 3. Collector Health Style -->
            <template v-else-if="form.type === 'collector_health'">
              <p class="text-slate-400">
                已在「2. 数据源筛选」中选择子模式（当前：<b class="text-[var(--text-primary)]">{{ form.sub_type }}</b>）。心跳超过 20 秒未刷新将自动高亮「失联告警」，限流退避将自动显示倒计时。
              </p>
            </template>

            <!-- 4. Realtime Line Style -->
            <template v-else-if="form.type === 'realtime_line'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">折线形态</label>
                  <select v-model="form.line_style" class="obs-input !text-xs">
                    <option value="smooth">平滑曲线</option>
                    <option value="straight">标准折线</option>
                    <option value="step">阶梯折线 (Step)</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">同比 / 环比虚线叠加</label>
                  <select v-model.number="form.compare_offset_hours" class="obs-input !text-xs">
                    <option :value="0">不叠加</option>
                    <option :value="24">叠加昨日 (-24h)</option>
                    <option :value="168">叠加上周 (-7d)</option>
                  </select>
                </div>
              </div>

              <div class="flex flex-wrap gap-x-4 gap-y-2">
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.area" type="checkbox" class="accent-brand" />
                  面积渐变填充
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.stacked" type="checkbox" class="accent-brand" />
                  堆叠面积图
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.dual_axis" type="checkbox" class="accent-brand" />
                  不同单位双 Y 轴
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_zoom" type="checkbox" class="accent-brand" />
                  底部缩放滑块
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_stats_strip" type="checkbox" class="accent-brand" />
                  底部 Min/Avg/Max 统计条
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_mark_points" type="checkbox" class="accent-brand" />
                  标注峰/谷值点
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_avg_line" type="checkbox" class="accent-brand" />
                  均值参考虚线
                </label>
              </div>

              <div class="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div>
                  <label class="mb-1 block font-medium">Y 轴下限</label>
                  <input v-model="form.y_min" type="number" placeholder="自动 (或 0)" class="obs-input !text-xs font-mono" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">Y 轴上限</label>
                  <input v-model="form.y_max" type="number" placeholder="自动" class="obs-input !text-xs font-mono" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">警戒线数值</label>
                  <input v-model="form.threshold_value" type="number" placeholder="如 2000" class="obs-input !text-xs font-mono" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">警戒线文案</label>
                  <input v-model="form.threshold_label" placeholder="警戒线" class="obs-input !text-xs" />
                </div>
              </div>
            </template>

            <!-- 5. Share Donut Style -->
            <template v-else-if="form.type === 'share_donut'">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label class="mb-1 block font-medium">图表展示形态</label>
                  <select v-model="form.chart_style" class="obs-input !text-xs">
                    <option value="donut">经典环形图 (Donut)</option>
                    <option value="pie">实心饼图 (Pie)</option>
                    <option value="bar_rank">横向占比排行条 (Bar Rank)</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">Top N 归并（0 表示展示全部）</label>
                  <input v-model.number="form.top_n" type="number" min="0" max="20" class="obs-input !text-xs font-mono" />
                </div>
              </div>
              <p class="text-[11px] text-slate-400">
                提示：按设备拆分时点击扇区/条形可直接打开设备快览抽屉；按房间拆分时点击可快速切换该房间筛选。
              </p>
            </template>

            <!-- 6. Energy Bar Style -->
            <template v-else-if="form.type === 'energy_bar'">
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label class="mb-1 block font-medium">默认时间粒度</label>
                  <select v-model="form.energy_granularity" class="obs-input !text-xs">
                    <option value="auto">智能自动</option>
                    <option value="hour">按小时</option>
                    <option value="day">按天</option>
                    <option value="month">按月</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">柱图堆叠方式</label>
                  <select v-model="form.stack_mode" class="obs-input !text-xs">
                    <option value="device_stack">按设备堆叠</option>
                    <option value="device_group">按设备分组并列</option>
                    <option value="total_only">仅总量单柱</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">展示口径</label>
                  <select v-model="form.display_mode" class="obs-input !text-xs">
                    <option value="both">电量柱 + 电费折线 (双轴)</option>
                    <option value="kwh_only">仅耗电量柱图</option>
                    <option value="cost_only">仅电费柱图</option>
                  </select>
                </div>
              </div>
              <div class="flex flex-wrap items-center gap-4">
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_values" type="checkbox" class="accent-brand" />
                  在柱顶显示总数值标签
                </label>
                <div class="flex items-center gap-2">
                  <span>最多展示设备数（超出归并“其他”）</span>
                  <input v-model.number="form.max_devices" type="number" min="2" max="20" class="obs-input !w-16 !py-0.5 !text-xs font-mono text-center" />
                </div>
              </div>
            </template>

            <!-- 7. State Timeline Style -->
            <template v-else-if="form.type === 'state_timeline'">
              <div class="space-y-2.5">
                <label class="flex items-center gap-2 cursor-pointer">
                  <input v-model="form.only_active_or_changed" type="checkbox" class="accent-brand" />
                  仅显示区间内有状态变化或活跃运行的轨道（隐藏静止空轨）
                </label>
                <label class="flex items-center gap-2 cursor-pointer">
                  <input v-model="form.show_summary_strip" type="checkbox" class="accent-brand" />
                  在底部显示各轨道累计活跃时长、占比与切换次数紧凑摘要
                </label>
                <label class="flex items-center gap-2 cursor-pointer">
                  <input v-model="form.timeline_zoom" type="checkbox" class="accent-brand" />
                  启用时间轴底部缩放滑块（滚轮/拖拽精确查看秒级切换）
                </label>
              </div>
            </template>

            <!-- 8. Heatmap Style -->
            <template v-else-if="form.type === 'heatmap_matrix'">
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label class="mb-1 block font-medium">热力图维度</label>
                  <select v-model="form.heatmap_dimension" class="obs-input !text-xs">
                    <option value="date_hour">日期 × 24小时（逐日走势）</option>
                    <option value="weekday_hour">星期 × 24小时（7d 习惯画像）</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">锁定色阶下限（留空自动）</label>
                  <input v-model="form.heatmap_min_lock" type="number" placeholder="如 16" class="obs-input !text-xs font-mono" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">锁定色阶上限（留空自动）</label>
                  <input v-model="form.heatmap_max_lock" type="number" placeholder="如 30" class="obs-input !text-xs font-mono" />
                </div>
              </div>
            </template>

            <!-- 9. Device Quick Grid Style -->
            <template v-else-if="form.type === 'device_quick_grid'">
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label class="mb-1 block font-medium">最大展示设备数</label>
                  <input v-model.number="form.max_items" type="number" min="1" max="60" class="obs-input !text-xs font-mono" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">火花线窗口</label>
                  <select v-model.number="form.sparkline_hours" class="obs-input !text-xs">
                    <option :value="0">关闭火花线（更紧凑）</option>
                    <option :value="1">近 1 小时</option>
                    <option :value="2">近 2 小时</option>
                    <option :value="6">近 6 小时</option>
                    <option :value="24">近 24 小时</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">网格列数密度</label>
                  <select v-model="form.grid_columns" class="obs-input !text-xs">
                    <option value="auto">响应式自动 (1~4列)</option>
                    <option value="2">宽卡片 (2列)</option>
                    <option value="3">标准 (3列)</option>
                    <option value="4">高密度 (4列)</option>
                    <option value="compact">极紧凑 (最多5列)</option>
                  </select>
                </div>
              </div>

              <div class="flex flex-wrap gap-x-4 gap-y-2">
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.online_only" type="checkbox" class="accent-brand" />
                  仅显示在线设备
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_secondary_metric" type="checkbox" class="accent-brand" />
                  显示次要属性标签（开关/电压/湿度）
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_category_pills" type="checkbox" class="accent-brand" />
                  显示卡片内品类快捷筛选条
                </label>
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.show_load_bar" type="checkbox" class="accent-brand" />
                  功率设备显示负载进度微条
                </label>
              </div>

              <div v-if="form.show_load_bar" class="flex items-center gap-2">
                <span>高负载参考满额功率</span>
                <input v-model.number="form.max_load_w" type="number" min="100" step="100" class="obs-input !w-24 !py-0.5 !text-xs font-mono text-center" />
                <span class="text-slate-400">W（超过 80% 自动变橙红提示）</span>
              </div>
            </template>
          </template>
        </div>

        <!-- Footer -->
        <div class="flex justify-end gap-2 border-t border-[var(--border-subtle)] px-4 sm:px-5 py-3 pb-safe shrink-0">
          <button class="obs-btn" @click="emit('close')">{{ $t('app.cancel') }}</button>
          <button class="obs-btn-primary" @click="submit">{{ $t('app.save') }}</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
