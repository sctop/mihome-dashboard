<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { X, ExternalLink, Wifi, WifiOff, Clock, RefreshCw } from 'lucide-vue-next'
import { apiFetch } from '@/api/client'
import { useUiStore } from '@/stores/ui'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import LineAreaChart from '@/components/charts/LineAreaChart.vue'
import type { MiDevice, TimeseriesSeries } from '@/types/api'

const ui = useUiStore()
const realtime = useRealtimeStore()
const toast = useToastStore()
const router = useRouter()

const device = ref<MiDevice | null>(null)
const series = ref<TimeseriesSeries[]>([])
const loading = ref(false)
const savingMetricId = ref<number | null>(null)

async function loadDrawerData(deviceId: string) {
  loading.value = true
  try {
    const dev = await apiFetch<MiDevice>(`/devices/${deviceId}`)
    device.value = dev

    const numericMids = dev.metrics
      .filter((m) => m.poll_enabled && m.value_type === 'numeric')
      .slice(0, 3)
      .map((m) => m.id)

    if (numericMids.length) {
      const end = new Date()
      const start = new Date(end.getTime() - 2 * 3600 * 1000)
      const ts = await apiFetch<{ series: TimeseriesSeries[] }>('/metrics/timeseries', {
        method: 'POST',
        body: JSON.stringify({
          start: start.toISOString(),
          end: end.toISOString(),
          metric_ids: numericMids,
          granularity: 'auto',
        }),
      })
      series.value = ts.series
    } else {
      series.value = []
    }
  } finally {
    loading.value = false
  }
}

watch(
  () => ui.activeDrawerDeviceId,
  (id) => {
    if (id) loadDrawerData(id)
    else {
      device.value = null
      series.value = []
    }
  },
)

// Reflect 5s WebSocket live updates inside open drawer
const liveMetrics = computed(() => {
  if (!device.value) return []
  return device.value.metrics.map((m) => {
    const live = realtime.latestMetrics[m.id]
    return {
      ...m,
      last_value_num: live ? live.v : m.last_value_num,
      last_value_text: live ? live.t : m.last_value_text,
      last_updated_at: live ? live.ts : m.last_updated_at,
    }
  })
})

async function toggleMetricPoll(metricId: number, current: boolean) {
  savingMetricId.value = metricId
  const target = device.value?.metrics.find((x) => x.id === metricId)
  try {
    await apiFetch(`/metrics/${metricId}`, {
      method: 'PATCH',
      body: JSON.stringify({ poll_enabled: !current }),
    })
    if (target) target.poll_enabled = !current
    await realtime.fetchInventory()
    toast.success(`属性「${target?.effective_name || metricId}」已${!current ? '开启' : '暂停'}采集`)
  } catch (e: any) {
    toast.fromError(e, '切换属性采集状态失败')
  } finally {
    savingMetricId.value = null
  }
}

function formatVal(m: { value_type: string; last_value_num: number | null; last_value_text: string | null; unit: string; value_map: Record<string, string> | null }) {
  if (m.value_type === 'boolean') {
    const on = (m.last_value_num ?? 0) >= 0.5 || m.last_value_text === 'true'
    return on ? '开启 / ON' : '关闭 / OFF'
  }
  if (m.value_type === 'enum' && m.value_map && m.last_value_text != null) {
    return m.value_map[m.last_value_text] || m.last_value_text
  }
  if (m.last_value_num != null) {
    return `${Number(m.last_value_num).toFixed(2).replace(/\.00$/, '')} ${m.unit || ''}`.trim()
  }
  return m.last_value_text || '—'
}

function openFullDetail() {
  if (!device.value) return
  const id = device.value.id
  ui.closeDeviceDrawer()
  router.push(`/devices/${id}`)
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && ui.activeDrawerDeviceId) {
    ui.closeDeviceDrawer()
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div
        v-if="ui.activeDrawerDeviceId"
        class="fixed inset-0 z-40 bg-slate-950/40 backdrop-blur-[1px]"
        @click="ui.closeDeviceDrawer()"
      />
    </Transition>

    <Transition name="slide-right">
      <aside
        v-if="ui.activeDrawerDeviceId"
        class="fixed right-0 top-0 bottom-0 z-50 flex w-full max-w-[480px] flex-col border-l border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-2xl"
      >
        <!-- Header -->
        <div class="border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3.5 space-y-2 shrink-0">
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <h2 class="truncate text-base font-semibold">
                {{ device?.effective_name || $t('app.loading') }}
              </h2>
              <span
                v-if="device"
                class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap shrink-0"
                :class="
                  device.is_online
                    ? 'bg-emerald-500/10 text-emerald-500'
                    : 'bg-rose-500/10 text-rose-500'
                "
              >
                <Wifi v-if="device.is_online" class="h-3 w-3 shrink-0" />
                <WifiOff v-else class="h-3 w-3 shrink-0" />
                {{ device.is_online ? $t('devices.online') : $t('devices.offline') }}
              </span>
            </div>
            <button class="obs-btn !p-1.5 shrink-0" aria-label="关闭抽屉" @click="ui.closeDeviceDrawer()">
              <X class="h-4 w-4" />
            </button>
          </div>

          <div class="flex items-center justify-between gap-2">
            <p v-if="device" class="text-xs text-slate-500 dark:text-slate-400 font-mono truncate min-w-0">
              {{ device.home_name || '—' }} / {{ device.room_name || '未分配房间' }} · {{ device.model }} · {{ device.region.toUpperCase() }}
            </p>
            <button class="obs-btn-primary !py-1 !px-2.5 shrink-0" @click="openFullDetail">
              <ExternalLink class="h-3 w-3" />
              <span class="hidden sm:inline">{{ $t('devices.drawerDetailBtn') }}</span>
              <span class="sm:hidden">详情页</span>
            </button>
          </div>
        </div>

        <!-- Body -->
        <div class="flex-1 overflow-y-auto p-4 sm:p-5 pb-safe space-y-4 sm:space-y-5">
          <!-- Meta chips -->
          <div v-if="device" class="grid grid-cols-3 gap-2 text-xs">
            <div class="rounded-lg border border-[var(--border-subtle)] p-2 sm:p-2.5 min-w-0">
              <div class="text-[11px] text-slate-400 truncate">采集频率</div>
              <div class="mt-0.5 flex items-center gap-1 font-mono font-semibold tabular-nums">
                <Clock class="h-3.5 w-3.5 text-brand shrink-0" />
                {{ device.poll_interval_sec }}s
              </div>
            </div>
            <div class="rounded-lg border border-[var(--border-subtle)] p-2 sm:p-2.5 min-w-0">
              <div class="text-[11px] text-slate-400 truncate">活跃属性</div>
              <div class="mt-0.5 font-mono font-semibold tabular-nums">
                {{ device.active_metrics_count }} / {{ device.total_metrics_count }}
              </div>
            </div>
            <div class="rounded-lg border border-[var(--border-subtle)] p-2 sm:p-2.5 min-w-0">
              <div class="text-[11px] text-slate-400 truncate">局域网 IP</div>
              <div class="mt-0.5 font-mono font-medium truncate">
                {{ device.local_ip || 'Cloud' }}
              </div>
            </div>
          </div>

          <!-- 2h Mini Trend Chart -->
          <div v-if="series.length" class="obs-card p-3">
            <div class="mb-2 flex items-center justify-between text-xs font-medium text-slate-500">
              <span>近 2 小时核心指标曲线</span>
              <button
                class="text-slate-400 hover:text-brand p-1"
                @click="ui.activeDrawerDeviceId && loadDrawerData(ui.activeDrawerDeviceId)"
              >
                <RefreshCw class="h-3.5 w-3.5" />
              </button>
            </div>
            <div class="h-48 sm:h-44">
              <LineAreaChart
                :series="series"
                :persist-key="device ? `device:${device.id}:drawer` : undefined"
                :show-zoom="false"
                :loading="loading"
              />
            </div>
          </div>

          <!-- Full MIoT Property Table -->
          <div>
            <div class="mb-2 flex items-center justify-between">
              <h3 class="text-xs font-semibold uppercase tracking-wider text-slate-400">
                全部 MIoT 属性实时值 ({{ liveMetrics.length }})
              </h3>
              <span class="text-[11px] text-slate-400">siid.piid · 快速启停采集</span>
            </div>

            <div class="divide-y divide-[var(--border-subtle)] rounded-lg border border-[var(--border-subtle)]">
              <div
                v-for="m in liveMetrics"
                :key="m.id"
                class="flex items-center justify-between gap-3 px-3 py-2.5 text-xs hover:bg-[var(--bg-elevated)]/60"
              >
                <div class="min-w-0">
                  <div class="flex items-center gap-1.5">
                    <span class="font-medium truncate">{{ m.effective_name }}</span>
                    <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                      {{ m.siid }}.{{ m.piid }}
                    </span>
                  </div>
                  <div class="mt-0.5 text-[11px] text-slate-400">
                    {{ m.service_name }} · {{ m.semantic_role }}
                  </div>
                </div>

                <div class="flex items-center gap-3 shrink-0">
                  <div class="text-right">
                    <div class="font-mono font-semibold tabular-nums text-sm">
                      {{ formatVal(m) }}
                    </div>
                    <div v-if="m.last_updated_at" class="text-[10px] text-slate-400 tabular-nums">
                      {{ new Date(m.last_updated_at).toLocaleTimeString() }}
                    </div>
                  </div>
                  <button
                    class="h-5 w-9 rounded-full p-0.5 transition-colors"
                    :class="m.poll_enabled ? 'bg-brand' : 'bg-slate-300 dark:bg-slate-700'"
                    :disabled="savingMetricId === m.id"
                    :title="m.poll_enabled ? '暂停采集此属性' : '启用采集此属性'"
                    @click="toggleMetricPoll(m.id, m.poll_enabled)"
                  >
                    <span
                      class="block h-4 w-4 rounded-full bg-white shadow transition-transform"
                      :class="m.poll_enabled ? 'translate-x-4' : 'translate-x-0'"
                    />
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </aside>
    </Transition>
  </Teleport>
</template>

<style scoped>
.fade-enter-active,
.fade-leave-active {
  transition: opacity 180ms ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
.slide-right-enter-active,
.slide-right-leave-active {
  transition: transform 220ms cubic-bezier(0.16, 1, 0.3, 1);
}
.slide-right-enter-from,
.slide-right-leave-to {
  transform: translateX(100%);
}
</style>
