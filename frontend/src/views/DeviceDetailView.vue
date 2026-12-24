<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, Download, Save, Wifi, WifiOff } from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import LineAreaChart from '@/components/charts/LineAreaChart.vue'
import StateTimelineChart, { type TimelineTrack } from '@/components/charts/StateTimelineChart.vue'
import type { DeviceMetric, MiDevice, TimeseriesSeries } from '@/types/api'

const route = useRoute()
const router = useRouter()
const filters = useFilterStore()
const realtime = useRealtimeStore()
const toast = useToastStore()

const device = ref<MiDevice | null>(null)
const series = ref<TimeseriesSeries[]>([])
const timeline = ref<{ start: string; end: string; tracks: TimelineTrack[] } | null>(null)
const loading = ref(false)
const saving = ref(false)

let silentInFlight = false

async function loadAll(silent = false) {
  const id = String(route.params.id)
  if (silent && (loading.value || silentInFlight)) return
  if (silent) silentInFlight = true
  else loading.value = true
  try {
    const dev = await apiFetch<MiDevice>(`/devices/${id}?include_disabled=true`)
    device.value = dev

    if (!dev.enabled || dev.home_enabled === false) {
      series.value = []
      timeline.value = null
      return
    }

    const { start, end } = filters.timeRange
    const [tsRes, tlRes] = await Promise.all([
      apiFetch<{ series: TimeseriesSeries[] }>('/metrics/timeseries', {
        method: 'POST',
        body: JSON.stringify({ start, end, device_id: id, granularity: 'auto' }),
      }),
      apiFetch<{ start: string; end: string; tracks: TimelineTrack[] }>(
        `/metrics/timeline${buildQuery({ start, end, device_id: id })}`,
      ),
    ])
    series.value = tsRes.series.filter((s) => s.value_type === 'numeric')
    timeline.value = tlRes
  } finally {
    if (silent) silentInFlight = false
    else loading.value = false
  }
}

async function saveDeviceSettings() {
  if (!device.value) return
  saving.value = true
  try {
    await apiFetch(`/devices/${device.value.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        custom_alias: device.value.custom_alias || '',
        enabled: device.value.enabled,
        poll_enabled: device.value.poll_enabled,
        stats_enabled: device.value.stats_enabled,
        billing_enabled: device.value.billing_enabled,
        poll_interval_sec: Number(device.value.poll_interval_sec),
      }),
    })
    await Promise.all([loadAll(), realtime.fetchInventory()])
    toast.success(`设备「${device.value.effective_name}」配置已保存并热重载`)
  } catch (e: any) {
    toast.fromError(e, '保存设备配置失败')
    await loadAll().catch(() => {})
  } finally {
    saving.value = false
  }
}

async function patchMetric(m: DeviceMetric, patch: Record<string, any>) {
  try {
    await apiFetch(`/metrics/${m.id}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    })
    await loadAll()
    await realtime.fetchInventory()
    toast.success(`属性「${m.effective_name}」配置已保存`)
  } catch (e: any) {
    toast.fromError(e, `更新属性「${m.effective_name}」失败`)
    await loadAll().catch(() => {})
  }
}

function exportDeviceCsv() {
  if (!device.value) return
  const mids = device.value.metrics.filter((m) => m.poll_enabled).map((m) => m.id).join(',')
  const { start, end } = filters.timeRange
  const q = buildQuery({ format: 'csv_wide', granularity: '1m', start, end, metric_ids: mids })
  window.open(`/api/v1/exports/data${q}`, '_blank')
}

watch(() => route.params.id, () => loadAll(false))
watch(() => [filters.timeRange.start, filters.timeRange.end], () => loadAll(filters.lastRefreshSource === 'auto'))
onMounted(() => loadAll(false))
</script>

<template>
  <div v-if="device" class="space-y-4">
    <!-- Top Back + Title -->
    <div class="flex flex-wrap items-start sm:items-center justify-between gap-3">
      <div class="flex items-start sm:items-center gap-2.5 sm:gap-3 min-w-0 flex-1">
        <button class="obs-btn !p-2 shrink-0" aria-label="返回" @click="router.back()">
          <ArrowLeft class="h-4 w-4" />
        </button>
        <div class="min-w-0 flex-1">
          <div class="flex flex-wrap items-center gap-2">
            <h1 class="text-base font-semibold truncate">{{ device.effective_name }}</h1>
            <span
              v-if="!device.enabled"
              class="rounded-full bg-slate-500/15 px-2 py-0.5 text-[11px] text-slate-400 whitespace-nowrap shrink-0"
            >
              已禁用
            </span>
            <span
              v-else-if="device.home_enabled === false"
              class="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-500 whitespace-nowrap shrink-0"
            >
              所属家庭已禁用
            </span>
            <span
              v-else
              class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] whitespace-nowrap shrink-0"
              :class="device.is_online ? 'bg-emerald-500/10 text-emerald-500' : 'bg-rose-500/10 text-rose-500'"
            >
              <Wifi v-if="device.is_online" class="h-3 w-3 shrink-0" />
              <WifiOff v-else class="h-3 w-3 shrink-0" />
              {{ device.is_online ? '在线' : '离线' }}
            </span>
          </div>
          <div class="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] sm:text-xs text-slate-400 font-mono">
            <span>{{ device.home_name }} / {{ device.room_name || '未分配房间' }}</span>
            <span class="hidden sm:inline">·</span>
            <span class="break-words">{{ device.model }}</span>
            <span class="hidden sm:inline">·</span>
            <span class="whitespace-nowrap">DID: {{ device.did }}</span>
          </div>
        </div>
      </div>

      <button class="obs-btn w-full sm:w-auto justify-center" @click="exportDeviceCsv">
        <Download class="h-3.5 w-3.5" /> 导出本设备 CSV
      </button>
    </div>

    <!-- Disabled Banner -->
    <div
      v-if="!device.enabled || device.home_enabled === false"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-600 dark:text-amber-300"
    >
      <span>
        {{
          !device.enabled
            ? '当前设备处于「已禁用」状态：采集已停止，且在全站看板、图表、电费、校准与搜索中隐藏。'
            : '当前设备所属家庭已被禁用，请先在「设备与采集管理」页面重新启用该家庭。'
        }}
      </span>
      <button
        v-if="!device.enabled"
        class="obs-btn-primary !py-1"
        :disabled="saving"
        @click="device.enabled = true; saveDeviceSettings()"
      >
        重新启用此设备
      </button>
    </div>

    <!-- Device Settings Bar -->
    <div class="obs-card p-3.5 sm:p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-7 gap-3 items-end text-xs">
      <div class="grid grid-cols-2 gap-2.5 sm:contents">
        <div>
          <label class="mb-1 block text-slate-400">自定义别名</label>
          <input v-model="device.custom_alias" :placeholder="device.name" class="obs-input !text-xs" />
        </div>
        <div>
          <label class="mb-1 block text-slate-400">采集频率 (秒)</label>
          <input v-model.number="device.poll_interval_sec" type="number" min="2" max="3600" class="obs-input !text-xs font-mono" />
        </div>
      </div>
      <div class="grid grid-cols-2 gap-2 sm:contents">
        <label class="flex items-center gap-2 py-1.5 sm:py-2 cursor-pointer font-medium">
          <input v-model="device.enabled" type="checkbox" class="accent-brand" />
          启用该设备
        </label>
        <label class="flex items-center gap-2 py-1.5 sm:py-2 cursor-pointer">
          <input v-model="device.poll_enabled" type="checkbox" class="accent-brand" />
          启用定时采集
        </label>
        <label class="flex items-center gap-2 py-1.5 sm:py-2 cursor-pointer">
          <input v-model="device.stats_enabled" type="checkbox" class="accent-brand" />
          计入全局统计
        </label>
        <label class="flex items-center gap-2 py-1.5 sm:py-2 cursor-pointer">
          <input v-model="device.billing_enabled" type="checkbox" class="accent-brand" />
          计入电费核算
        </label>
      </div>
      <button class="obs-btn-primary w-full lg:w-auto justify-center" :disabled="saving" @click="saveDeviceSettings">
        <Save class="h-3.5 w-3.5" /> {{ saving ? '保存中...' : '保存设备配置' }}
      </button>
    </div>

    <!-- Numeric History Chart -->
    <div v-if="series.length" class="obs-card p-3.5 sm:p-4">
      <h2 class="mb-3 text-xs font-semibold">设备数值属性历史曲线</h2>
      <div class="h-72 sm:h-80">
        <LineAreaChart
          :series="series"
          :persist-key="device ? `device:${device.id}:detail` : undefined"
          :dual-axis="true"
          :loading="loading"
        />
      </div>
    </div>

    <!-- State Timeline -->
    <div v-if="timeline?.tracks?.length" class="obs-card p-3.5 sm:p-4">
      <h2 class="mb-3 text-xs font-semibold">设备开关与模式状态时间轴</h2>
      <div class="h-52 sm:h-48">
        <StateTimelineChart
          :tracks="timeline.tracks"
          :start="timeline.start"
          :end="timeline.end"
          :loading="loading"
        />
      </div>
    </div>

    <!-- Complete MIoT Spec Property Editor -->
    <div class="obs-card overflow-hidden">
      <div class="border-b border-[var(--border-subtle)] px-3.5 sm:px-4 py-3 text-xs font-semibold">
        MIoT Spec 完整属性树配置 ({{ device.metrics.length }} 项)
      </div>

      <!-- Mobile Property Cards (< md) -->
      <div class="md:hidden divide-y divide-[var(--border-subtle)]">
        <div v-for="m in device.metrics" :key="m.id" class="p-3.5 space-y-2.5 text-xs">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex items-center gap-1.5">
                <span class="font-semibold truncate">{{ m.effective_name }}</span>
                <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[10px] text-slate-400 shrink-0">
                  {{ m.siid }}.{{ m.piid }}
                </span>
              </div>
              <div class="mt-0.5 text-[10px] text-slate-400 truncate">
                {{ m.service_name }} · {{ m.semantic_role }}
              </div>
            </div>
            <div class="font-mono text-sm font-semibold tabular-nums shrink-0 text-right">
              {{ m.last_value_num != null ? m.last_value_num : m.last_value_text || '—' }}
              <span class="text-[11px] font-normal text-slate-400">{{ m.unit }}</span>
            </div>
          </div>

          <div class="grid grid-cols-3 gap-2">
            <div>
              <label class="mb-0.5 block text-[10px] text-slate-400">倍率</label>
              <input
                :value="m.scale_factor"
                type="number"
                step="0.001"
                class="obs-input !py-1 !px-2 !text-[11px] font-mono"
                @change="patchMetric(m, { scale_factor: Number(($event.target as HTMLInputElement).value) })"
              />
            </div>
            <div>
              <label class="mb-0.5 block text-[10px] text-slate-400">单位</label>
              <input
                :value="m.unit"
                class="obs-input !py-1 !px-2 !text-[11px]"
                @change="patchMetric(m, { unit: ($event.target as HTMLInputElement).value })"
              />
            </div>
            <div>
              <label class="mb-0.5 block text-[10px] text-slate-400">频率 (s)</label>
              <input
                :value="m.poll_interval_override ?? ''"
                type="number"
                min="2"
                placeholder="跟随设备"
                class="obs-input !py-1 !px-2 !text-[11px] font-mono"
                @change="
                  ($event.target as HTMLInputElement).value
                    ? patchMetric(m, { poll_interval_override: Number(($event.target as HTMLInputElement).value) })
                    : patchMetric(m, { clear_interval_override: true })
                "
              />
            </div>
          </div>

          <div class="flex items-center gap-5 pt-0.5 text-[11px]">
            <label class="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                :checked="m.poll_enabled"
                class="accent-brand"
                @change="patchMetric(m, { poll_enabled: !m.poll_enabled })"
              />
              开启采集
            </label>
            <label class="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                :checked="m.stats_enabled"
                class="accent-brand"
                @change="patchMetric(m, { stats_enabled: !m.stats_enabled })"
              />
              计入统计
            </label>
          </div>
        </div>
      </div>

      <!-- Desktop Table (>= md) -->
      <div class="hidden md:block overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 text-slate-500">
            <tr>
              <th class="px-3 py-2">siid.piid</th>
              <th class="px-3 py-2">属性名称 / 服务</th>
              <th class="px-3 py-2">语义角色</th>
              <th class="px-3 py-2">最新值</th>
              <th class="px-3 py-2">倍率 / 单位</th>
              <th class="px-3 py-2">单属性频率 (s)</th>
              <th class="px-3 py-2 text-center">采集</th>
              <th class="px-3 py-2 text-center">统计</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-[var(--border-subtle)]">
            <tr v-for="m in device.metrics" :key="m.id">
              <td class="px-3 py-2 font-mono text-slate-400">{{ m.siid }}.{{ m.piid }}</td>
              <td class="px-3 py-2">
                <div class="font-medium">{{ m.effective_name }}</div>
                <div class="text-[10px] text-slate-400">{{ m.service_name }} · {{ m.prop_key }}</div>
              </td>
              <td class="px-3 py-2 font-mono text-[11px]">{{ m.semantic_role }}</td>
              <td class="px-3 py-2 font-mono font-semibold tabular-nums">
                {{ m.last_value_num != null ? m.last_value_num : m.last_value_text || '—' }} {{ m.unit }}
              </td>
              <td class="px-3 py-2">
                <div class="flex items-center gap-1">
                  <input
                    :value="m.scale_factor"
                    type="number"
                    step="0.001"
                    class="obs-input !w-16 !py-0.5 !text-[11px] font-mono"
                    @change="patchMetric(m, { scale_factor: Number(($event.target as HTMLInputElement).value) })"
                  />
                  <input
                    :value="m.unit"
                    class="obs-input !w-14 !py-0.5 !text-[11px]"
                    @change="patchMetric(m, { unit: ($event.target as HTMLInputElement).value })"
                  />
                </div>
              </td>
              <td class="px-3 py-2">
                <input
                  :value="m.poll_interval_override ?? ''"
                  type="number"
                  min="2"
                  placeholder="跟随设备"
                  class="obs-input !w-20 !py-0.5 !text-[11px] font-mono"
                  @change="
                    ($event.target as HTMLInputElement).value
                      ? patchMetric(m, { poll_interval_override: Number(($event.target as HTMLInputElement).value) })
                      : patchMetric(m, { clear_interval_override: true })
                  "
                />
              </td>
              <td class="px-3 py-2 text-center">
                <input
                  type="checkbox"
                  :checked="m.poll_enabled"
                  class="accent-brand"
                  @change="patchMetric(m, { poll_enabled: !m.poll_enabled })"
                />
              </td>
              <td class="px-3 py-2 text-center">
                <input
                  type="checkbox"
                  :checked="m.stats_enabled"
                  class="accent-brand"
                  @change="patchMetric(m, { stats_enabled: !m.stats_enabled })"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
