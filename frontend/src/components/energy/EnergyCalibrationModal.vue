<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { X, SlidersHorizontal, CloudDownload, Check, Clock, AlertCircle, ExternalLink, RotateCcw } from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  open: boolean
  homeId: string | null
}>()

const emit = defineEmits<{
  close: []
  saved: []
}>()

const router = useRouter()
const toast = useToastStore()
const loading = ref(false)
const saving = ref(false)
const syncing = ref(false)
const error = ref('')
const statusMsg = ref('')

const providers = ref<
  Array<{ id: string; label: string; auth_type: string; calibration_only?: boolean; status: string }>
>([])
const devices = ref<
  Array<{
    device_id: string
    device_name: string
    did: string
    model: string
    billing_enabled: boolean
    energy_scale_factor: number
    energy_offset_kwh: number
  }>
>([])
const cloudPreview = ref<any>(null)

const form = reactive({
  as_of_local: '',
  today_base_kwh: 0,
  month_base_kwh: 0,
  year_prior_kwh: 0,
  source: 'manual',
  provider_account_id: '',
  auto_sync_enabled: false,
  auto_sync_interval_min: 60,
})

function toLocalInput(iso: string | null): string {
  const d = iso ? new Date(iso) : new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function setAsOfNow() {
  form.as_of_local = toLocalInput(null)
}

async function loadCalibration() {
  loading.value = true
  error.value = ''
  statusMsg.value = ''
  cloudPreview.value = null
  try {
    const q = buildQuery({ home_id: props.homeId })
    const res = await apiFetch<any>(`/tariffs/calibration${q}`)
    providers.value = res.providers || []
    devices.value = res.devices || []

    const b = res.baseline || {}
    form.as_of_local = toLocalInput(b.as_of)
    form.today_base_kwh = Number(b.today_base_kwh || 0)
    form.month_base_kwh = Number(b.month_base_kwh || 0)
    form.year_prior_kwh = Number(b.year_prior_kwh || 0)
    form.source = b.source || 'manual'
    form.provider_account_id = b.provider_account_id || providers.value[0]?.id || ''
    form.auto_sync_enabled = Boolean(b.auto_sync_enabled)
    form.auto_sync_interval_min = Number(b.auto_sync_interval_min || 60)
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    loading.value = false
  }
}

async function fetchFromProvider(applyDirectly: boolean) {
  if (!form.provider_account_id) return
  syncing.value = true
  error.value = ''
  statusMsg.value = ''
  try {
    const res = await apiFetch<{ result: any }>('/tariffs/calibration/sync-provider', {
      method: 'POST',
      body: JSON.stringify({
        provider_account_id: form.provider_account_id,
        home_id: props.homeId,
        apply: applyDirectly,
        apply_device_offsets: applyDirectly,
      }),
    })
    const r = res.result
    cloudPreview.value = r

    // Auto-fill Layer A inputs from Provider B!
    form.as_of_local = toLocalInput(r.as_of)
    form.today_base_kwh = Number(r.today_base_kwh || 0)
    form.month_base_kwh = Number(r.month_base_kwh || 0)
    form.year_prior_kwh = Number(r.year_prior_kwh || 0)
    form.source = 'micloud_stats'

    if (Array.isArray(r.per_device)) {
      for (const pd of r.per_device) {
        const target = devices.value.find((d) => d.device_id === pd.device_id)
        if (target && pd.status === 'ok') {
          target.energy_offset_kwh = Number(pd.today_kwh || 0)
        }
      }
    }

    if (applyDirectly) {
      statusMsg.value = `已从米家云端自动拉取并应用校准（匹配 ${r.matched_devices}/${r.total_devices} 台计费设备）`
      toast.success(statusMsg.value)
      emit('saved')
    } else {
      statusMsg.value = `已从米家云端拉取并自动填充下方表单（匹配 ${r.matched_devices}/${r.total_devices} 台设备），核对无误后点击「保存并应用」即可生效。`
      toast.info(`已拉取云端电量（匹配 ${r.matched_devices}/${r.total_devices} 台设备），请确认后保存`)
    }
  } catch (e: any) {
    error.value = e.detail || e.message
    toast.fromError(e, '拉取云端电量失败')
  } finally {
    syncing.value = false
  }
}

function applySuggestedScales() {
  if (!cloudPreview.value?.per_device) return
  for (const pd of cloudPreview.value.per_device) {
    const target = devices.value.find((d) => d.device_id === pd.device_id)
    if (target && pd.status === 'ok' && pd.suggested_scale > 0.5 && pd.suggested_scale < 2.0) {
      target.energy_scale_factor = Number(pd.suggested_scale)
    }
  }
  toast.info('已填入建议校准倍率，点击「保存并应用校准」生效')
}

async function saveCalibration() {
  saving.value = true
  error.value = ''
  try {
    const asOfIso = form.as_of_local ? new Date(form.as_of_local).toISOString() : new Date().toISOString()
    await apiFetch('/tariffs/calibration', {
      method: 'PUT',
      body: JSON.stringify({
        home_id: props.homeId,
        as_of: asOfIso,
        today_base_kwh: Number(form.today_base_kwh || 0),
        month_base_kwh: Number(form.month_base_kwh || 0),
        year_prior_kwh: Number(form.year_prior_kwh || 0),
        source: form.source,
        provider_account_id: form.provider_account_id || null,
        auto_sync_enabled: form.auto_sync_enabled,
        auto_sync_interval_min: Number(form.auto_sync_interval_min || 60),
        devices: devices.value.map((d) => ({
          device_id: d.device_id,
          energy_scale_factor: Number(d.energy_scale_factor || 1.0),
          energy_offset_kwh: Number(d.energy_offset_kwh || 0.0),
        })),
      }),
    })
    toast.success('电量底数与校准参数已保存并应用')
    emit('saved')
    emit('close')
  } catch (e: any) {
    error.value = e.detail || e.message
    toast.fromError(e, '保存校准配置失败')
  } finally {
    saving.value = false
  }
}

function resetBaselineZeros() {
  form.today_base_kwh = 0
  form.month_base_kwh = 0
  form.year_prior_kwh = 0
  form.source = 'manual'
  setAsOfNow()
  for (const d of devices.value) {
    d.energy_scale_factor = 1.0
    d.energy_offset_kwh = 0
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) loadCalibration()
  },
)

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
      class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-xs p-2 sm:p-4"
      @click.self="emit('close')"
    >
      <div class="w-full max-w-2xl obs-card shadow-2xl overflow-hidden text-xs flex flex-col max-h-[92dvh] sm:max-h-[88vh]">
        <div class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3 sm:py-3.5 shrink-0">
          <div class="flex items-center gap-2 text-sm font-semibold min-w-0">
            <SlidersHorizontal class="h-4 w-4 text-brand shrink-0" />
            <span class="truncate">电量基础值与米家云端自动校准</span>
          </div>
          <button class="obs-btn !p-1.5 sm:!p-1 shrink-0" @click="emit('close')">
            <X class="h-4 w-4" />
          </button>
        </div>

        <div class="flex-1 overflow-y-auto p-4 sm:p-5 space-y-5">
          <div v-if="error" class="rounded-lg bg-rose-500/10 border border-rose-500/20 px-3 py-2 text-rose-500">
            {{ error }}
          </div>
          <div v-if="statusMsg" class="rounded-lg bg-emerald-500/10 border border-emerald-500/20 px-3 py-2 text-emerald-600 dark:text-emerald-300">
            {{ statusMsg }}
          </div>

          <!-- Section B: Auto-Calibration Data Provider (Mi Cloud /v2/user/statistics) -->
          <div class="rounded-xl border border-sky-500/30 bg-sky-500/5 p-3.5 sm:p-4 space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="font-semibold text-sky-600 dark:text-sky-400 flex items-center gap-1.5">
                <CloudDownload class="h-4 w-4 shrink-0" />
                <span>自动校准源（Provider）：米家云端统计接口</span>
              </div>
              <span class="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] text-sky-600 dark:text-sky-300 whitespace-nowrap">
                支持跨账号按 DID 校准 OAuth2 设备
              </span>
            </div>

            <template v-if="providers.length">
              <div class="flex flex-col sm:flex-row sm:flex-wrap items-stretch sm:items-center gap-2">
                <select v-model="form.provider_account_id" class="obs-input w-full sm:!w-auto sm:flex-1 !text-xs">
                  <option v-for="p in providers" :key="p.id" :value="p.id">
                    {{ p.label }} ({{ p.calibration_only ? '仅电费校准' : p.auth_type }})
                  </option>
                </select>
                <div class="grid grid-cols-1 sm:flex gap-2">
                  <button
                    class="obs-btn !border-sky-500/50 text-sky-600 dark:text-sky-400 justify-center"
                    :disabled="syncing"
                    @click="fetchFromProvider(false)"
                  >
                    <CloudDownload class="h-3.5 w-3.5 shrink-0" :class="syncing ? 'animate-bounce' : ''" />
                    {{ syncing ? '正在拉取云端数据...' : '拉取并填充下方表单' }}
                  </button>
                  <button
                    class="obs-btn-primary justify-center"
                    :disabled="syncing"
                    @click="fetchFromProvider(true)"
                  >
                    一键自动校准并应用
                  </button>
                </div>
              </div>

              <div class="flex flex-wrap items-center gap-4 pt-1 text-[11px]">
                <label class="inline-flex items-center gap-1.5 cursor-pointer">
                  <input v-model="form.auto_sync_enabled" type="checkbox" class="accent-brand" />
                  开启后台低频定时自动校准（不增加 5s 轮询压力）
                </label>
                <div v-if="form.auto_sync_enabled" class="flex items-center gap-1.5">
                  <span class="text-slate-400">周期</span>
                  <select v-model.number="form.auto_sync_interval_min" class="obs-input !w-auto !py-0.5 !text-[11px]">
                    <option :value="60">每 1 小时</option>
                    <option :value="180">每 3 小时</option>
                    <option :value="360">每 6 小时</option>
                    <option :value="720">每 12 小时</option>
                  </select>
                </div>
              </div>

              <!-- Cloud preview breakdown table -->
              <div v-if="cloudPreview?.per_device?.length" class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
                <div class="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 bg-[var(--bg-elevated)]/60 text-[11px]">
                  <span class="font-medium">云端统计预览 vs 本地 5s 积分</span>
                  <button class="text-brand hover:underline whitespace-nowrap" @click="applySuggestedScales">
                    应用建议校准倍率
                  </button>
                </div>
                <div class="overflow-x-auto">
                  <table class="w-full text-left text-[11px] whitespace-nowrap">
                  <thead class="text-slate-400 border-b border-[var(--border-subtle)]">
                    <tr>
                      <th class="px-2.5 py-1.5">设备</th>
                      <th class="px-2.5 py-1.5">Key</th>
                      <th class="px-2.5 py-1.5 text-right">云端今日</th>
                      <th class="px-2.5 py-1.5 text-right">本地今日</th>
                      <th class="px-2.5 py-1.5 text-right">云端本月</th>
                      <th class="px-2.5 py-1.5 text-right">云端本年</th>
                    </tr>
                  </thead>
                  <tbody class="divide-y divide-[var(--border-subtle)] font-mono tabular-nums">
                    <tr v-for="pd in cloudPreview.per_device" :key="pd.device_id">
                      <td class="px-2.5 py-1.5 font-sans font-medium">{{ pd.device_name }}</td>
                      <td class="px-2.5 py-1.5 text-slate-400">{{ pd.stat_key || pd.status }}</td>
                      <td class="px-2.5 py-1.5 text-right text-brand">{{ pd.today_kwh }}</td>
                      <td class="px-2.5 py-1.5 text-right text-slate-400">{{ pd.local_today_kwh }}</td>
                      <td class="px-2.5 py-1.5 text-right">{{ pd.month_kwh }}</td>
                      <td class="px-2.5 py-1.5 text-right">{{ pd.year_kwh }}</td>
                    </tr>
                  </tbody>
                  </table>
                </div>
              </div>
            </template>

            <div v-else class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
              <div class="flex items-start gap-2 max-w-md">
                <AlertCircle class="h-4 w-4 text-sky-500 shrink-0 mt-0.5" />
                <span>
                  官方 OAuth2 网关未开放历史电量统计接口。若希望<b>免手填自动校准</b>，可在「系统与账号设置」通过<b>扫码登录</b>绑定同一小米账号（可关闭该账号的 5s 轮询，仅作低频云端电量校准源）。
                </span>
              </div>
              <button
                class="obs-btn shrink-0"
                @click="emit('close'); router.push('/settings')"
              >
                <ExternalLink class="h-3.5 w-3.5 text-brand" /> 去扫码绑定校准源
              </button>
            </div>
          </div>

          <!-- Section A: Manual / Unified Baseline Form -->
          <div class="space-y-3">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="font-semibold text-xs sm:text-sm">账期电量基础值（基准点前以底数为准，基准点后自动叠加 5s 实时积分）</span>
              <button
                type="button"
                class="obs-btn !py-1 !px-2.5 !text-[11px] text-slate-500 hover:text-rose-500 hover:border-rose-500/40 shrink-0"
                @click="resetBaselineZeros"
              >
                <RotateCcw class="h-3 w-3" />
                清空重置为 0
              </button>
            </div>

            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <div class="mb-1 flex items-center justify-between">
                  <label class="font-medium">基准生效时间点 (as_of)</label>
                  <button class="text-[11px] text-brand flex items-center gap-0.5" @click="setAsOfNow">
                    <Clock class="h-3 w-3" /> 设为现在
                  </button>
                </div>
                <input v-model="form.as_of_local" type="datetime-local" class="obs-input !text-xs font-mono" />
              </div>

              <div>
                <label class="mb-1 block font-medium">今日已用电量底数 (kWh)</label>
                <input v-model.number="form.today_base_kwh" type="number" step="0.01" min="0" class="obs-input !text-xs font-mono" />
                <p class="mt-0.5 text-[10px] text-slate-400">仅在基准日期当天生效，次日自动归零从本地采集重新累计</p>
              </div>

              <div>
                <label class="mb-1 block font-medium">本月已用电量底数 (kWh)</label>
                <input v-model.number="form.month_base_kwh" type="number" step="0.01" min="0" class="obs-input !text-xs font-mono" />
                <p class="mt-0.5 text-[10px] text-slate-400">仅在当月生效，用于补齐本系统部署前当月已消耗的电量</p>
              </div>

              <div>
                <label class="mb-1 block font-medium">本年累计阶梯底数 (kWh)</label>
                <input v-model.number="form.year_prior_kwh" type="number" step="0.1" min="0" class="obs-input !text-xs font-mono" />
                <p class="mt-0.5 text-[10px] text-slate-400">用于精准判定年阶梯电价当前档位（如第一档/第二档/第三档）</p>
              </div>
            </div>
          </div>

          <!-- Per-device Scale Factor Calibration -->
          <div v-if="devices.length" class="space-y-2">
            <div class="font-semibold">单设备功率积分校准倍率（默认 1.00，可用于修正插座与电表的固定误差）</div>
            <div class="rounded-lg border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]">
              <div
                v-for="d in devices"
                :key="d.device_id"
                class="flex flex-wrap items-center justify-between gap-2 px-3 py-2"
              >
                <div class="flex items-center gap-1.5 min-w-0">
                  <span class="font-medium truncate">{{ d.device_name }}</span>
                  <span
                    class="rounded px-1.5 py-0.5 text-[10px] whitespace-nowrap shrink-0"
                    :class="d.billing_enabled ? 'bg-brand/10 text-brand' : 'bg-[var(--bg-elevated)] text-slate-400'"
                  >
                    {{ d.billing_enabled ? '计费中' : '未计费' }}
                  </span>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                  <span class="text-slate-400 whitespace-nowrap">校准倍率</span>
                  <input
                    v-model.number="d.energy_scale_factor"
                    type="number"
                    step="0.01"
                    min="0.1"
                    max="10"
                    class="obs-input !w-20 !py-0.5 !text-xs font-mono text-center"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 border-t border-[var(--border-subtle)] px-4 sm:px-5 py-3 pb-safe shrink-0">
          <span class="text-[11px] text-slate-400">
            来源标记：<b class="font-mono">{{ form.source }}</b>
          </span>
          <div class="flex items-center justify-end gap-2">
            <button class="obs-btn" @click="emit('close')">取消</button>
            <button class="obs-btn-primary" :disabled="saving" @click="saveCalibration">
              <Check class="h-3.5 w-3.5" /> {{ saving ? '保存中...' : '保存并应用校准' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
