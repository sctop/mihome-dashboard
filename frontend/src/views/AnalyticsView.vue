<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { TrendingUp, Camera, Layers, GitCompare } from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import LineAreaChart from '@/components/charts/LineAreaChart.vue'
import HeatmapChart from '@/components/charts/HeatmapChart.vue'
import type { TimeseriesSeries, VirtualGroup } from '@/types/api'

const filters = useFilterStore()
const realtime = useRealtimeStore()

const selectedMetricIds = ref<number[]>([])
const selectedGroupIds = ref<string[]>([])
const groups = ref<VirtualGroup[]>([])
const dualAxis = ref(true)
const granularity = ref('auto')
const compareEnabled = ref(false)
const compareOffsetHours = ref(24)

const loading = ref(false)
const series = ref<TimeseriesSeries[]>([])
const heatmapRole = ref('power')
const heatmapData = ref<any>(null)
const lineChartRef = ref<any>(null)

const numericMetrics = computed(() =>
  realtime.devices.flatMap((d) =>
    d.metrics
      .filter((m) => m.poll_enabled && m.value_type === 'numeric')
      .map((m) => ({
        id: m.id,
        deviceName: d.effective_name,
        metricName: m.effective_name,
        unit: m.unit,
        role: m.semantic_role,
      })),
  ),
)

function toggleMetric(id: number) {
  const idx = selectedMetricIds.value.indexOf(id)
  if (idx >= 0) selectedMetricIds.value.splice(idx, 1)
  else selectedMetricIds.value.push(id)
}

function toggleGroup(id: string) {
  const idx = selectedGroupIds.value.indexOf(id)
  if (idx >= 0) selectedGroupIds.value.splice(idx, 1)
  else selectedGroupIds.value.push(id)
}

let silentInFlight = false

async function runQuery(silent = false) {
  if (silent && (loading.value || silentInFlight)) return
  if (silent) silentInFlight = true
  else loading.value = true
  try {
    const { start, end } = filters.timeRange
    if (compareEnabled.value && selectedMetricIds.value.length > 0) {
      const res = await apiFetch<{
        current_series: TimeseriesSeries[]
        previous_series: TimeseriesSeries[]
      }>('/metrics/compare', {
        method: 'POST',
        body: JSON.stringify({
          metric_ids: selectedMetricIds.value,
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
          semantic_role:
            selectedMetricIds.value.length || selectedGroupIds.value.length ? null : 'power',
          home_id: filters.homeId,
          room_id: filters.roomId,
          granularity: granularity.value,
        }),
      })
      series.value = res.series
    }

    const hq = buildQuery({
      start,
      end,
      semantic_role: heatmapRole.value,
      home_id: filters.homeId,
      room_id: filters.roomId,
    })
    heatmapData.value = await apiFetch(`/metrics/heatmap${hq}`)
  } finally {
    if (silent) silentInFlight = false
    else loading.value = false
  }
}

watch(
  () => [
    selectedMetricIds.value,
    selectedGroupIds.value,
    granularity.value,
    compareEnabled.value,
    compareOffsetHours.value,
    heatmapRole.value,
    filters.homeId,
    filters.roomId,
  ],
  () => runQuery(false),
  { deep: true },
)

watch(
  () => [filters.timeRange.start, filters.timeRange.end],
  () => runQuery(filters.lastRefreshSource === 'auto'),
)

onMounted(async () => {
  try {
    const res = await apiFetch<{ groups: VirtualGroup[] }>('/groups')
    groups.value = res.groups
  } catch {
    // ignore
  }
  // Auto-select first 2 distinct-role metrics (e.g. power + temp) if available
  const p = numericMetrics.value.find((m) => m.role === 'power')
  const t = numericMetrics.value.find((m) => m.role === 'temperature')
  if (p) selectedMetricIds.value.push(p.id)
  if (t) selectedMetricIds.value.push(t.id)
  await runQuery()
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
          支持任意多台设备与虚拟分组同屏对比、不同单位自动双 Y 轴、原始 5s 钻取及 24h 热力图
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 text-xs">
        <select v-model="granularity" class="obs-input !w-auto !py-1 !text-xs">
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

        <select v-if="compareEnabled" v-model.number="compareOffsetHours" class="obs-input !w-auto !py-1 !text-xs">
          <option :value="24">对比昨日 (-24h)</option>
          <option :value="168">对比上周 (-7d)</option>
          <option :value="720">对比上月 (-30d)</option>
        </select>
      </div>
    </div>

    <!-- Selector + Main Overlay Chart -->
    <div class="grid grid-cols-1 lg:grid-cols-4 gap-4">
      <!-- Metric & Virtual Group Picker -->
      <div class="obs-card p-3.5 space-y-3 max-h-[460px] flex flex-col">
        <div class="flex items-center justify-between text-xs font-semibold">
          <span>选择叠加指标</span>
          <button
            class="text-[11px] text-slate-400 hover:text-brand"
            @click="selectedMetricIds = []; selectedGroupIds = []"
          >
            清空
          </button>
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
              class="accent-brand"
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
        </div>
      </div>

      <!-- Overlay Chart + Stats Summary -->
      <div class="obs-card p-4 lg:col-span-3 flex flex-col gap-3">
        <div class="flex items-center justify-between">
          <span class="text-xs font-semibold">多曲线对比分析图（支持鼠标滚轮/拖拽框选缩放）</span>
          <button class="obs-btn !p-1" @click="lineChartRef?.exportPng('analytics-compare.png')">
            <Camera class="h-3.5 w-3.5" />
          </button>
        </div>

        <div class="h-80">
          <LineAreaChart
            ref="lineChartRef"
            :series="series"
            :dual-axis="dualAxis"
            :area="false"
            :loading="loading"
          />
        </div>

        <!-- Summary Stats Strip per Series -->
        <div v-if="series.length" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 border-t border-[var(--border-subtle)] pt-3">
          <div
            v-for="s in series"
            :key="s.id"
            class="rounded-lg bg-[var(--bg-elevated)]/60 px-3 py-2 text-xs"
          >
            <div class="truncate font-medium">{{ s.name }}</div>
            <div class="mt-1 flex items-center justify-between font-mono text-[11px] text-slate-400 tabular-nums">
              <span>Min {{ s.stats.min ?? '—' }}</span>
              <span>Avg {{ s.stats.avg ?? '—' }}</span>
              <span>Max {{ s.stats.max ?? '—' }} {{ s.unit }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 24h x Date Heatmap -->
    <div class="obs-card p-4 space-y-3">
      <div class="flex items-center justify-between">
        <h2 class="text-xs font-semibold">24 小时 × 日期分布热力图</h2>
        <select v-model="heatmapRole" class="obs-input !w-auto !py-1 !text-xs">
          <option value="power">全屋总功率 (W)</option>
          <option value="temperature">平均温度 (°C)</option>
          <option value="humidity">平均湿度 (%)</option>
          <option value="pm25">PM2.5 浓度</option>
        </select>
      </div>
      <div class="h-72">
        <HeatmapChart
          :dates="heatmapData?.dates || []"
          :hours="heatmapData?.hours || []"
          :cells="heatmapData?.cells || []"
          :min="heatmapData?.min || 0"
          :max="heatmapData?.max || 100"
          :unit="heatmapData?.unit || ''"
          :loading="loading"
        />
      </div>
    </div>
  </div>
</template>
