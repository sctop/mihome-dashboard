<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import {
  Settings,
  Plus,
  RefreshCw,
  Trash2,
  Database,
  Shield,
  Monitor,
  Check,
  Gauge,
  AlertTriangle,
  X,
  Eye,
  EyeOff,
  Copy,
} from 'lucide-vue-next'
import { apiFetch } from '@/api/client'
import {
  FRONTEND_REFRESH_PRESETS,
  formatRefreshSec,
  useFilterStore,
} from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import { useUiStore } from '@/stores/ui'
import AccountLoginModal from '@/components/accounts/AccountLoginModal.vue'
import type { MiAccount } from '@/types/api'

const filters = useFilterStore()
const realtime = useRealtimeStore()
const toast = useToastStore()
const ui = useUiStore()
const frontendRefreshInput = ref<number>(filters.refreshIntervalSec)
watch(
  () => filters.refreshIntervalSec,
  (v) => {
    frontendRefreshInput.value = v
  },
)

const accounts = ref<MiAccount[]>([])
const systemStatus = ref<any>(null)
const loginModalOpen = ref(false)
const syncingId = ref<string | null>(null)

const retentionForm = reactive({
  forever: false,
  raw_retention_days: 180,
  compress_after_days: 7,
})

const pollForm = reactive({
  global_poll_interval_sec: 5,
  energy_max_gap_sec: 0,
  apply_to_all_devices: true,
  reset_metric_overrides: true,
  rebuild_energy_rollups: false,
})
const currentPollConfig = reactive({
  global_poll_interval_sec: 5,
  energy_max_gap_sec: 0,
  overridden_devices: 0,
  overridden_metrics: 0,
})
const showPollWarningDialog = ref(false)
const savingPollConfig = ref(false)
const rebuildingRollups = ref(false)
const POLL_PRESETS = [2, 5, 10, 15, 30, 60]
const GAP_PRESETS = [
  { label: '0s (不限制)', value: 0 },
  { label: '300s (5分)', value: 300 },
  { label: '900s (15分)', value: 900 },
]

const pwForm = reactive({
  current_password: '',
  new_password: '',
  confirm_password: '',
})
const showPw = reactive({
  current: false,
  next: false,
  confirm: false,
})
const pwError = ref('')
const pwOk = ref('')
const savingPw = ref(false)
const DOCKER_RESET_PW_CMD = 'docker compose exec web python -m app.cli reset-password'

const pwTooShort = computed(
  () => pwForm.new_password.length > 0 && pwForm.new_password.length < 8,
)
const pwMismatch = computed(
  () =>
    pwForm.confirm_password.length > 0 &&
    pwForm.new_password !== pwForm.confirm_password,
)
const pwMatched = computed(
  () =>
    pwForm.new_password.length >= 8 &&
    pwForm.confirm_password.length > 0 &&
    pwForm.new_password === pwForm.confirm_password,
)
const pwSameAsCurrent = computed(
  () =>
    pwForm.current_password.length > 0 &&
    pwForm.new_password.length > 0 &&
    pwForm.new_password === pwForm.current_password,
)
const canSubmitPassword = computed(
  () =>
    !savingPw.value &&
    pwForm.current_password.length > 0 &&
    pwForm.new_password.length >= 8 &&
    pwForm.new_password === pwForm.confirm_password,
)

async function copyResetPwCmd() {
  try {
    await navigator.clipboard.writeText(DOCKER_RESET_PW_CMD)
    toast.success('重置密码命令已复制到剪贴板')
  } catch {
    toast.info(DOCKER_RESET_PW_CMD)
  }
}

async function loadAll() {
  const [accRes, sysRes] = await Promise.all([
    apiFetch<{ accounts: MiAccount[] }>('/accounts'),
    apiFetch<any>('/system/status'),
  ])
  accounts.value = accRes.accounts
  systemStatus.value = sysRes
  if (sysRes.retention) {
    retentionForm.forever = sysRes.retention.raw_retention_days == null
    retentionForm.raw_retention_days = sysRes.retention.raw_retention_days ?? 180
    retentionForm.compress_after_days = sysRes.retention.compress_after_days ?? 7
  }
  if (sysRes.collector_config) {
    currentPollConfig.global_poll_interval_sec = Number(sysRes.collector_config.global_poll_interval_sec ?? 5)
    currentPollConfig.energy_max_gap_sec = Number(sysRes.collector_config.energy_max_gap_sec ?? 0)
    currentPollConfig.overridden_devices = Number(sysRes.collector_config.overridden_devices ?? 0)
    currentPollConfig.overridden_metrics = Number(sysRes.collector_config.overridden_metrics ?? 0)
    pollForm.global_poll_interval_sec = currentPollConfig.global_poll_interval_sec
    pollForm.energy_max_gap_sec = currentPollConfig.energy_max_gap_sec
  }
}

async function syncAccount(id: string) {
  syncingId.value = id
  try {
    const res = await apiFetch<any>(`/accounts/${id}/sync`, { method: 'POST' })
    toast.success(
      `同步成功：发现 ${res.summary.homes} 个家庭、${res.summary.devices} 台设备、${res.summary.metrics} 项属性`,
    )
    await Promise.all([loadAll(), realtime.fetchInventory()])
  } catch (e: any) {
    toast.fromError(e, '同步设备失败')
  } finally {
    syncingId.value = null
  }
}

async function toggleAccount(acc: MiAccount, field: 'enabled' | 'mqtt_enabled') {
  try {
    await apiFetch(`/accounts/${acc.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ [field]: !acc[field] }),
    })
    await Promise.all([loadAll(), realtime.fetchInventory()])
    if (field === 'mqtt_enabled') {
      toast.success(`账号「${acc.label}」MQTT 实时推送已${!acc.mqtt_enabled ? '开启' : '关闭'}`)
    } else {
      toast.success(`账号「${acc.label}」已${!acc.enabled ? '启用' : '禁用'}`)
    }
  } catch (e: any) {
    toast.fromError(e, `更新账号「${acc.label}」失败`)
    await loadAll().catch(() => {})
  }
}

async function setAccountMode(acc: MiAccount, mode: 'active' | 'calibration_only' | 'disabled') {
  const payload =
    mode === 'disabled'
      ? { enabled: false, calibration_only: false }
      : mode === 'calibration_only'
        ? { enabled: true, calibration_only: true }
        : { enabled: true, calibration_only: false }
  try {
    await apiFetch(`/accounts/${acc.id}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
    await Promise.all([loadAll(), realtime.fetchInventory()])
    toast.success(
      mode === 'disabled'
        ? `账号「${acc.label}」已完全禁用（停止采集并在全站隐藏）`
        : mode === 'calibration_only'
          ? `账号「${acc.label}」已切换为「仅用于电费校准」`
          : `账号「${acc.label}」已恢复正常采集与展示`,
    )
  } catch (e: any) {
    toast.fromError(e, `切换账号「${acc.label}」模式失败`)
    await loadAll().catch(() => {})
  }
}

function accountModeOf(acc: MiAccount): 'active' | 'calibration_only' | 'disabled' {
  if (!acc.enabled) return 'disabled'
  if (acc.calibration_only) return 'calibration_only'
  return 'active'
}

async function deleteAccount(acc: MiAccount) {
  if (!window.confirm(`确认移除账号「${acc.label}」及其关联设备配置？`)) return
  try {
    await apiFetch(`/accounts/${acc.id}`, { method: 'DELETE' })
    await Promise.all([loadAll(), realtime.fetchInventory()])
    toast.success(`账号「${acc.label}」已移除`)
  } catch (e: any) {
    toast.fromError(e, `移除账号「${acc.label}」失败`)
  }
}

async function saveRetention() {
  try {
    await apiFetch('/system/retention', {
      method: 'PUT',
      body: JSON.stringify({
        raw_retention_days: retentionForm.forever ? null : Number(retentionForm.raw_retention_days),
        compress_after_days: Number(retentionForm.compress_after_days),
      }),
    })
    toast.success('TimescaleDB 压缩与数据留存策略已实时生效')
    await loadAll()
  } catch (e: any) {
    toast.fromError(e, '更新数据留存策略失败')
  }
}

function requestSaveCollectorConfig() {
  const interval = Number(pollForm.global_poll_interval_sec)
  const gap = Number(pollForm.energy_max_gap_sec)
  if (!Number.isFinite(interval) || interval < 2 || interval > 86400) {
    toast.warning('全局采集周期需设置在 2 ~ 86400 秒之间')
    return
  }
  if (!Number.isFinite(gap) || gap < 0 || gap > 86400) {
    toast.warning('断流判定阈值需设置在 0 ~ 86400 秒之间（0 表示不限制）')
    return
  }
  showPollWarningDialog.value = true
}

async function confirmSaveCollectorConfig() {
  savingPollConfig.value = true
  try {
    const res = await apiFetch<any>('/system/collector-config', {
      method: 'PUT',
      body: JSON.stringify({
        global_poll_interval_sec: Math.round(Number(pollForm.global_poll_interval_sec)),
        energy_max_gap_sec: Math.round(Number(pollForm.energy_max_gap_sec)),
        apply_to_all_devices: pollForm.apply_to_all_devices,
        reset_metric_overrides: pollForm.reset_metric_overrides,
        rebuild_energy_rollups: pollForm.rebuild_energy_rollups,
      }),
    })
    showPollWarningDialog.value = false
    pollForm.rebuild_energy_rollups = false
    await Promise.all([loadAll(), realtime.fetchInventory(), realtime.fetchSystemStatus()])
    const extra = res.rollup_rebuild
      ? `，并已重算 ${res.rollup_rebuild.rows_upserted} 条小时电量预聚合`
      : ''
    toast.success(
      `全局采集速度已设为 ${res.collector_config.global_poll_interval_sec}s（断流阈值 ${res.collector_config.energy_max_gap_sec}s）并热重载采集器${extra}`,
    )
  } catch (e: any) {
    toast.fromError(e, '更新采集速度配置失败')
  } finally {
    savingPollConfig.value = false
  }
}

async function rebuildEnergyRollupsNow() {
  rebuildingRollups.value = true
  try {
    const res = await apiFetch<any>('/system/rebuild-energy-rollups', { method: 'POST' })
    await loadAll()
    toast.success(
      `小时级电量预聚合重建完成：处理 ${res.summary.hours_processed} 小时、写入 ${res.summary.rows_upserted} 条记录`,
    )
  } catch (e: any) {
    toast.fromError(e, '重建电量预聚合失败')
  } finally {
    rebuildingRollups.value = false
  }
}

async function changePassword() {
  pwError.value = ''
  pwOk.value = ''
  if (!pwForm.current_password) {
    pwError.value = '请输入当前密码'
    toast.warning(pwError.value)
    return
  }
  if (pwForm.new_password.length < 8) {
    pwError.value = '新密码至少需要 8 位字符'
    toast.warning(pwError.value)
    return
  }
  if (pwForm.new_password !== pwForm.confirm_password) {
    pwError.value = '两次输入的新密码不一致'
    toast.warning(pwError.value)
    return
  }
  savingPw.value = true
  try {
    await apiFetch('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({
        current_password: pwForm.current_password,
        new_password: pwForm.new_password,
      }),
    })
    pwOk.value = '管理员密码已更新，其他历史会话已自动失效'
    toast.success(pwOk.value)
    pwForm.current_password = ''
    pwForm.new_password = ''
    pwForm.confirm_password = ''
    showPw.current = false
    showPw.next = false
    showPw.confirm = false
  } catch (e: any) {
    pwError.value = e.detail || e.message
    toast.fromError(e, '修改密码失败')
  } finally {
    savingPw.value = false
  }
}

function applyFrontendRefreshSec(sec: number) {
  const n = Number(sec)
  if (!Number.isFinite(n) || n < 0 || (n > 0 && n < 2) || n > 3600) {
    toast.warning('前端刷新周期需设为 0（即时推送）或 2 ~ 3600 秒')
    return
  }
  filters.setRefreshIntervalSec(n)
  frontendRefreshInput.value = filters.refreshIntervalSec
  toast.success(
    filters.refreshIntervalSec === 0
      ? '前端已切换为「即时推送」（跟随后端 WebSocket 到达）'
      : `前端页面实时刷新周期已设为每 ${formatRefreshSec(filters.refreshIntervalSec)}（不影响后端 ${currentPollConfig.global_poll_interval_sec}s 采集）`,
  )
}

function handleAccountBound() {
  toast.success('小米账号绑定成功')
  loadAll()
  realtime.fetchInventory()
}

onMounted(loadAll)
</script>

<template>
  <div class="space-y-5 max-w-5xl">
    <div class="flex items-center justify-between">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <Settings class="h-4 w-4 text-brand" />
          系统与小米多账号设置
        </h1>
        <p class="text-xs text-slate-400">
          管理多个小米账号（官方 OAuth2/MQTT 与传统扫码/密码）、TimescaleDB 时序压缩留存及安全选项
        </p>
      </div>
    </div>

    <!-- Section 1: Xiaomi Accounts -->
    <div class="obs-card overflow-hidden">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3.5">
        <div class="text-sm font-semibold">已绑定小米账号 ({{ accounts.length }})</div>
        <button class="obs-btn-primary" @click="loginModalOpen = true">
          <Plus class="h-3.5 w-3.5" /> 绑定新小米账号
        </button>
      </div>

      <div class="divide-y divide-[var(--border-subtle)]">
        <div
          v-for="acc in accounts"
          :key="acc.id"
          class="flex flex-col lg:flex-row lg:items-center justify-between gap-3 px-4 sm:px-5 py-3.5 text-xs"
        >
          <div class="space-y-1.5 min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="font-semibold text-sm break-words">{{ acc.label }}</span>
              <span class="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-[10px] uppercase text-brand whitespace-nowrap shrink-0">
                {{ acc.auth_type }}
              </span>
              <span
                class="rounded px-1.5 py-0.5 text-[10px] whitespace-nowrap shrink-0"
                :class="
                  !acc.enabled
                    ? 'bg-slate-500/15 text-slate-400'
                    : acc.calibration_only
                      ? 'bg-sky-500/15 text-sky-500'
                      : acc.status === 'active'
                        ? 'bg-emerald-500/10 text-emerald-500'
                        : 'bg-rose-500/10 text-rose-500'
                "
              >
                {{
                  !acc.enabled
                    ? '已禁用'
                    : acc.calibration_only
                      ? '仅用于电费校准'
                      : acc.status
                }}
              </span>
            </div>
            <div v-if="acc.detected_regions?.length" class="flex flex-wrap items-center gap-1">
              <span
                v-for="reg in acc.detected_regions"
                :key="reg"
                class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-500 dark:text-slate-400"
              >
                {{ reg }}
              </span>
            </div>
            <div class="text-slate-400 font-mono text-[11px] break-words">
              UID: {{ acc.mi_user_id }}
              <template v-if="!acc.calibration_only">
                · {{ acc.home_count }} 家庭 / {{ acc.device_count }} 设备
              </template>
              <template v-else> · 不采集数据，仅作为电费校准 Provider</template>
              <span v-if="acc.last_synced_at && !acc.calibration_only" class="block sm:inline">
                <span class="hidden sm:inline"> · </span>上次同步 {{ new Date(acc.last_synced_at).toLocaleString() }}
              </span>
            </div>
            <div v-if="acc.last_error" class="text-rose-500 break-words">{{ acc.last_error }}</div>
          </div>

          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <label v-if="acc.auth_type === 'oauth2' && acc.enabled" class="inline-flex items-center gap-1 cursor-pointer mr-1 whitespace-nowrap">
              <input
                type="checkbox"
                :checked="acc.mqtt_enabled"
                class="accent-brand"
                @change="toggleAccount(acc, 'mqtt_enabled')"
              />
              MQTT
            </label>

            <!-- Account Mode Segmented Selector -->
            <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px]">
              <button
                class="rounded-md px-2 py-1 whitespace-nowrap transition-colors"
                :class="
                  accountModeOf(acc) === 'active'
                    ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 font-medium'
                    : 'text-slate-400 hover:text-[var(--text-primary)]'
                "
                @click="setAccountMode(acc, 'active')"
              >
                正常采集
              </button>
              <button
                v-if="acc.auth_type === 'micloud'"
                class="rounded-md px-2 py-1 whitespace-nowrap transition-colors"
                :class="
                  accountModeOf(acc) === 'calibration_only'
                    ? 'bg-sky-500/15 text-sky-600 dark:text-sky-400 font-medium'
                    : 'text-slate-400 hover:text-[var(--text-primary)]'
                "
                @click="setAccountMode(acc, 'calibration_only')"
              >
                仅电费校准
              </button>
              <button
                class="rounded-md px-2 py-1 whitespace-nowrap transition-colors"
                :class="
                  accountModeOf(acc) === 'disabled'
                    ? 'bg-slate-500/20 text-slate-600 dark:text-slate-300 font-medium'
                    : 'text-slate-400 hover:text-[var(--text-primary)]'
                "
                @click="setAccountMode(acc, 'disabled')"
              >
                已禁用
              </button>
            </div>

            <button
              v-if="acc.enabled && !acc.calibration_only"
              class="obs-btn"
              :disabled="syncingId === acc.id"
              @click="syncAccount(acc.id)"
            >
              <RefreshCw class="h-3.5 w-3.5" :class="syncingId === acc.id ? 'animate-spin' : ''" />
              同步设备
            </button>
            <button class="obs-btn text-rose-500" aria-label="移除账号" @click="deleteAccount(acc)">
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div v-if="!accounts.length" class="p-8 text-center text-xs text-slate-400">
          尚未绑定任何小米账号，点击右上角「绑定新小米账号」开始接入。
        </div>
      </div>
    </div>

    <!-- Section 2: Global Collector Speed & Energy Rollup Settings -->
    <div class="obs-card p-4 sm:p-5 space-y-4 text-xs">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-sm font-semibold">
          <Gauge class="h-4 w-4 text-brand" />
          后端采集速度与累计电量积分配置
        </div>
        <div class="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
          <span class="rounded bg-[var(--bg-elevated)] px-2 py-0.5 text-[var(--text-primary)]">
            后端采集 {{ currentPollConfig.global_poll_interval_sec }}s
          </span>
          <span class="rounded bg-emerald-500/10 px-2 py-0.5 text-emerald-600 dark:text-emerald-400">
            前端刷新 {{ formatRefreshSec(filters.refreshIntervalSec) }}
          </span>
          <span class="rounded bg-[var(--bg-elevated)] px-2 py-0.5">
            断流阈值 {{ currentPollConfig.energy_max_gap_sec === 0 ? '0s (不限制)' : `${currentPollConfig.energy_max_gap_sec}s` }}
          </span>
          <span v-if="currentPollConfig.overridden_devices || currentPollConfig.overridden_metrics">
            局部覆盖：{{ currentPollConfig.overridden_devices }} 设备 / {{ currentPollConfig.overridden_metrics }} 属性
          </span>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <!-- Global Poll Interval -->
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 p-3.5 space-y-2.5">
          <div class="flex flex-wrap items-center justify-between gap-1">
            <label class="font-semibold">后端全局采集周期（秒）</label>
            <span class="text-[11px] text-slate-400">仅控制 collector 轮询入库，与前端刷新独立</span>
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-for="sec in POLL_PRESETS"
              :key="sec"
              type="button"
              class="rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors"
              :class="
                pollForm.global_poll_interval_sec === sec
                  ? 'border-brand bg-brand/10 text-brand font-semibold'
                  : 'border-[var(--border-subtle)] text-slate-500 hover:text-[var(--text-primary)]'
              "
              @click="pollForm.global_poll_interval_sec = sec"
            >
              {{ sec }}s{{ sec === 5 ? ' 默认' : '' }}
            </button>
            <div class="flex items-center gap-1 ml-auto">
              <input
                v-model.number="pollForm.global_poll_interval_sec"
                type="number"
                min="2"
                max="86400"
                class="obs-input !w-20 !py-1 !text-xs font-mono text-center"
              />
              <span class="text-slate-400">秒</span>
            </div>
          </div>
          <div class="space-y-1.5 pt-1 text-[11px] text-slate-500 dark:text-slate-400">
            <label class="flex items-center gap-2 cursor-pointer">
              <input v-model="pollForm.apply_to_all_devices" type="checkbox" class="accent-brand" />
              一键同步应用到全部现有设备（取消勾选则仅作为新同步设备的默认值）
            </label>
            <label class="flex items-center gap-2 cursor-pointer">
              <input v-model="pollForm.reset_metric_overrides" type="checkbox" class="accent-brand" />
              同时重置各属性的单独频率覆盖（让全部活跃指标严格遵循此全局周期）
            </label>
          </div>
        </div>

        <!-- Energy Max Gap Threshold -->
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 p-3.5 space-y-2.5">
          <div class="flex flex-wrap items-center justify-between gap-1">
            <label class="font-semibold">功率积分断流判定阈值（秒）</label>
            <span class="text-[11px] text-slate-400">默认 0s（不截断）</span>
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-for="gp in GAP_PRESETS"
              :key="gp.value"
              type="button"
              class="rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors"
              :class="
                pollForm.energy_max_gap_sec === gp.value
                  ? 'border-sky-500 bg-sky-500/10 text-sky-500 font-semibold'
                  : 'border-[var(--border-subtle)] text-slate-500 hover:text-[var(--text-primary)]'
              "
              @click="pollForm.energy_max_gap_sec = gp.value"
            >
              {{ gp.label }}
            </button>
            <div class="flex items-center gap-1 ml-auto">
              <input
                v-model.number="pollForm.energy_max_gap_sec"
                type="number"
                min="0"
                max="86400"
                class="obs-input !w-20 !py-1 !text-xs font-mono text-center"
              />
              <span class="text-slate-400">秒</span>
            </div>
          </div>
          <p class="text-[11px] text-slate-400 leading-relaxed">
            设为 <b class="font-mono text-[var(--text-primary)]">0</b> 表示不限制断流跨度，按相邻样本真实时间差直接做梯形积分；填入正数（如 <b class="font-mono">300</b>）时，单段间隔超过该值将判定为采集断流并跳过该段电量积分。
          </p>
        </div>
      </div>

      <!-- Energy Rollup Status & Action Bar -->
      <div class="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3">
        <div class="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
          <span class="rounded bg-emerald-500/10 px-2 py-0.5 text-emerald-500 font-medium">
            小时级电量预聚合已启用
          </span>
          <span class="font-mono">
            {{ systemStatus?.energy_rollups?.row_count ?? 0 }} 条小时记录
          </span>
          <span v-if="systemStatus?.energy_rollups?.oldest_hour" class="hidden sm:inline font-mono">
            ({{ new Date(systemStatus.energy_rollups.oldest_hour).toLocaleDateString() }} ~
            {{ new Date(systemStatus.energy_rollups.newest_hour).toLocaleTimeString() }})
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <button
            class="obs-btn flex-1 sm:flex-none"
            :disabled="rebuildingRollups"
            @click="rebuildEnergyRollupsNow"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="rebuildingRollups ? 'animate-spin' : ''" />
            {{ rebuildingRollups ? '重建中...' : '立即重建电量预聚合' }}
          </button>
          <button class="obs-btn-primary flex-1 sm:flex-none" @click="requestSaveCollectorConfig">
            <Check class="h-3.5 w-3.5" /> 保存并应用采集设置
          </button>
        </div>
      </div>
    </div>

    <!-- Section 3: TimescaleDB Storage & Retention -->
    <div class="obs-card p-4 sm:p-5 space-y-4 text-xs">
      <div class="flex items-center gap-2 text-sm font-semibold">
        <Database class="h-4 w-4 text-sky-500" />
        TimescaleDB 时序存储观测与留存/压缩策略
      </div>

      <div v-if="systemStatus?.storage" class="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div class="rounded-lg bg-[var(--bg-elevated)]/70 p-3">
          <div class="text-slate-400">Hypertable 占用空间</div>
          <div class="mt-1 font-mono text-base font-semibold tabular-nums">
            {{ systemStatus.storage.hypertable_size_pretty }}
          </div>
        </div>
        <div class="rounded-lg bg-[var(--bg-elevated)]/70 p-3">
          <div class="text-slate-400">原始样本估算行数</div>
          <div class="mt-1 font-mono text-base font-semibold tabular-nums">
            {{ Number(systemStatus.storage.approx_sample_rows).toLocaleString() }}
          </div>
        </div>
        <div class="rounded-lg bg-[var(--bg-elevated)]/70 p-3">
          <div class="text-slate-400">分区 Chunk（已压缩/总计）</div>
          <div class="mt-1 font-mono text-base font-semibold tabular-nums">
            {{ systemStatus.storage.compressed_chunks }} / {{ systemStatus.storage.chunk_count }}
          </div>
        </div>
        <div class="rounded-lg bg-[var(--bg-elevated)]/70 p-3">
          <div class="text-slate-400">连续聚合视图</div>
          <div class="mt-1 font-mono text-sm font-semibold text-emerald-500">1m / 1h / 1d 永久保留</div>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end border-t border-[var(--border-subtle)] pt-4">
        <div>
          <label class="mb-1 block font-medium">原始 5s 数据自动压缩阈值 (天)</label>
          <input v-model.number="retentionForm.compress_after_days" type="number" min="1" max="365" class="obs-input !text-xs font-mono" />
        </div>
        <div>
          <div class="mb-1 flex items-center justify-between">
            <label class="font-medium">原始 5s 数据保留天数</label>
            <label class="inline-flex items-center gap-1 cursor-pointer text-[11px]">
              <input v-model="retentionForm.forever" type="checkbox" class="accent-brand" />
              永久保留
            </label>
          </div>
          <input
            v-model.number="retentionForm.raw_retention_days"
            :disabled="retentionForm.forever"
            type="number"
            min="7"
            max="3650"
            class="obs-input !text-xs font-mono disabled:opacity-40"
          />
        </div>
        <button class="obs-btn-primary !py-2" @click="saveRetention">
          <Check class="h-3.5 w-3.5" /> 应用 TimescaleDB 策略
        </button>
      </div>
    </div>

    <!-- Section 3 & 4: Kiosk/UI Preferences & Admin Security -->
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div class="obs-card p-4 sm:p-5 space-y-3.5 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-sm font-semibold">
            <Monitor class="h-4 w-4 text-brand shrink-0" />
            <span>前端刷新频率、界面偏好与 Kiosk 轮播</span>
          </div>
          <span class="rounded bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-600 dark:text-emerald-400 whitespace-nowrap">
            本机独立配置
          </span>
        </div>

        <!-- Decoupled Frontend Refresh Interval -->
        <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 p-3 space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-1">
            <label class="font-semibold">前端数据实时刷新周期（秒）</label>
            <span class="font-mono text-[10px] text-slate-400">
              后端 {{ currentPollConfig.global_poll_interval_sec }}s · 前端 {{ formatRefreshSec(filters.refreshIntervalSec) }}
            </span>
          </div>
          <div class="flex flex-wrap items-center gap-1.5">
            <button
              v-for="p in FRONTEND_REFRESH_PRESETS"
              :key="p.value"
              type="button"
              class="rounded-md border px-2 py-1 font-mono text-[11px] transition-colors"
              :class="
                filters.refreshIntervalSec === p.value
                  ? 'border-emerald-500 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold'
                  : 'border-[var(--border-subtle)] text-slate-500 hover:text-[var(--text-primary)]'
              "
              @click="applyFrontendRefreshSec(p.value)"
            >
              {{ p.labelZh }}
            </button>
            <div class="flex items-center gap-1 ml-auto">
              <input
                v-model.number="frontendRefreshInput"
                type="number"
                min="0"
                max="3600"
                class="obs-input !w-16 !py-1 !text-xs font-mono text-center"
                @keyup.enter="applyFrontendRefreshSec(frontendRefreshInput)"
              />
              <button class="obs-btn !py-1 !px-2" @click="applyFrontendRefreshSec(frontendRefreshInput)">
                应用
              </button>
            </div>
          </div>
          <p class="text-[11px] text-slate-400 leading-relaxed">
            可与后端采集频率完全分离（例如后端保持 5s 写入，前端设为 10s 或 30s 批量静默刷新，减少浏览器重绘；设为 <b>0</b> 则跟随 WebSocket 实时推送）。修改仅作用于当前浏览器，不触发后端采集变更。
          </p>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="mb-1 block font-medium">深浅主题</label>
            <select
              :value="ui.theme"
              class="obs-input !text-xs"
              @change="ui.setTheme(($event.target as HTMLSelectElement).value as any); toast.success('界面主题偏好已保存')"
            >
              <option value="system">跟随系统</option>
              <option value="light">浅色极简模式</option>
              <option value="dark">深色观测模式</option>
            </select>
          </div>
          <div>
            <label class="mb-1 block font-medium">Kiosk 多看板自动轮播间隔</label>
            <select
              :value="ui.kioskAutoRotateSec"
              class="obs-input !text-xs"
              @change="ui.setKioskRotate(Number(($event.target as HTMLSelectElement).value)); toast.success('Kiosk 轮播间隔已更新')"
            >
              <option :value="0">关闭轮播（停留当前看板）</option>
              <option :value="15">每 15 秒切换</option>
              <option :value="30">每 30 秒切换</option>
              <option :value="60">每 60 秒切换</option>
              <option :value="120">每 2 分钟切换</option>
            </select>
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2 pt-1">
          <button class="obs-btn" @click="ui.toggleDensity(); toast.success(`已切换为${ui.density === 'compact' ? '紧凑' : '标准'}信息密度`)">
            信息密度：{{ ui.density === 'compact' ? '紧凑' : '标准' }}（点击切换）
          </button>
          <button class="obs-btn" @click="ui.toggleLocale(); toast.success(`界面语言已切换为 ${ui.locale}`)">
            界面语言：{{ ui.locale }}（切换中/英）
          </button>
        </div>
      </div>

      <div class="obs-card p-4 sm:p-5 space-y-3 text-xs flex flex-col justify-between">
        <div class="space-y-3">
          <div class="flex items-center gap-2 text-sm font-semibold">
            <Shield class="h-4 w-4 text-emerald-500" />
            修改 WebUI 管理员密码
          </div>
          <div v-if="pwError" class="rounded bg-rose-500/10 px-3 py-1.5 text-rose-500">{{ pwError }}</div>
          <div v-if="pwOk" class="rounded bg-emerald-500/10 px-3 py-1.5 text-emerald-500">{{ pwOk }}</div>

          <div class="relative">
            <input
              v-model="pwForm.current_password"
              :type="showPw.current ? 'text' : 'password'"
              autocomplete="current-password"
              placeholder="当前密码"
              class="obs-input !pr-9 !text-xs"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-[var(--text-primary)]"
              :aria-label="showPw.current ? '隐藏当前密码' : '显示当前密码'"
              :title="showPw.current ? '隐藏密码' : '显示密码'"
              @click="showPw.current = !showPw.current"
            >
              <EyeOff v-if="showPw.current" class="h-3.5 w-3.5" />
              <Eye v-else class="h-3.5 w-3.5" />
            </button>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div class="relative">
              <input
                v-model="pwForm.new_password"
                :type="showPw.next ? 'text' : 'password'"
                autocomplete="new-password"
                placeholder="新密码（至少 8 位）"
                class="obs-input !pr-9 !text-xs"
                :class="pwTooShort ? '!border-amber-500/70' : ''"
              />
              <button
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-[var(--text-primary)]"
                :aria-label="showPw.next ? '隐藏新密码' : '显示新密码'"
                :title="showPw.next ? '隐藏密码' : '显示密码'"
                @click="showPw.next = !showPw.next"
              >
                <EyeOff v-if="showPw.next" class="h-3.5 w-3.5" />
                <Eye v-else class="h-3.5 w-3.5" />
              </button>
            </div>

            <div class="relative">
              <input
                v-model="pwForm.confirm_password"
                :type="showPw.confirm ? 'text' : 'password'"
                autocomplete="new-password"
                placeholder="确认新密码"
                class="obs-input !pr-9 !text-xs"
                :class="
                  pwMismatch
                    ? '!border-rose-500/70'
                    : pwMatched
                      ? '!border-emerald-500/60'
                      : ''
                "
              />
              <button
                type="button"
                class="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-[var(--text-primary)]"
                :aria-label="showPw.confirm ? '隐藏确认密码' : '显示确认密码'"
                :title="showPw.confirm ? '隐藏密码' : '显示密码'"
                @click="showPw.confirm = !showPw.confirm"
              >
                <EyeOff v-if="showPw.confirm" class="h-3.5 w-3.5" />
                <Eye v-else class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <!-- Real-time password validation feedback -->
          <div
            v-if="pwTooShort || pwMismatch || pwMatched || pwSameAsCurrent"
            class="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]"
          >
            <span v-if="pwTooShort" class="inline-flex items-center gap-1 text-amber-500">
              <AlertTriangle class="h-3 w-3 shrink-0" />
              新密码至少需要 8 位字符（当前 {{ pwForm.new_password.length }}/8）
            </span>
            <span v-if="pwMismatch" class="inline-flex items-center gap-1 text-rose-500">
              <X class="h-3 w-3 shrink-0" />
              两次输入的新密码不一致
            </span>
            <span v-else-if="pwMatched" class="inline-flex items-center gap-1 text-emerald-500">
              <Check class="h-3 w-3 shrink-0" />
              两次输入的新密码一致
            </span>
            <span v-if="pwSameAsCurrent" class="inline-flex items-center gap-1 text-amber-500">
              <AlertTriangle class="h-3 w-3 shrink-0" />
              新密码与当前密码相同
            </span>
          </div>

          <button
            class="obs-btn-primary w-full sm:w-auto justify-center disabled:opacity-50 disabled:cursor-not-allowed"
            :disabled="!canSubmitPassword"
            @click="changePassword"
          >
            {{ savingPw ? '更新中...' : '更新管理员密码' }}
          </button>
        </div>

        <!-- Forgot password hint for Docker deployment -->
        <div class="border-t border-[var(--border-subtle)]/70 pt-2.5 text-[11px] leading-relaxed text-slate-400">
          <span>忘记当前密码？可在宿主机 Docker 环境中执行：</span>
          <span class="mt-1 inline-flex max-w-full items-center gap-1 rounded bg-[var(--bg-elevated)]/80 px-2 py-0.5 font-mono text-[10px] text-slate-600 dark:text-slate-300">
            <code class="truncate">{{ DOCKER_RESET_PW_CMD }}</code>
            <button
              type="button"
              class="shrink-0 rounded p-0.5 text-slate-400 hover:text-brand"
              title="复制重置命令"
              aria-label="复制重置密码命令"
              @click="copyResetPwCmd"
            >
              <Copy class="h-3 w-3" />
            </button>
          </span>
        </div>
      </div>
    </div>

    <AccountLoginModal
      :open="loginModalOpen"
      :prefer-calibration-only="accounts.some((a) => a.auth_type === 'oauth2' && a.enabled)"
      @close="loginModalOpen = false"
      @success="handleAccountBound"
    />

    <!-- Global Poll Speed Change Warning Confirmation Dialog -->
    <Teleport to="body">
      <div
        v-if="showPollWarningDialog"
        class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-xs p-2 sm:p-4"
        @click.self="!savingPollConfig && (showPollWarningDialog = false)"
      >
        <div class="w-full max-w-lg obs-card shadow-2xl overflow-hidden text-xs flex flex-col max-h-[92dvh]">
          <div class="flex items-center justify-between gap-2 border-b border-amber-500/30 bg-amber-500/10 px-4 sm:px-5 py-3.5 shrink-0">
            <div class="flex items-center gap-2 text-sm font-semibold text-amber-600 dark:text-amber-400 min-w-0">
              <AlertTriangle class="h-4 w-4 shrink-0" />
              <span class="truncate">调整采集速度与积分参数风险提示</span>
            </div>
            <button
              class="obs-btn !p-1 shrink-0"
              :disabled="savingPollConfig"
              @click="showPollWarningDialog = false"
            >
              <X class="h-4 w-4" />
            </button>
          </div>

          <div class="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4 leading-relaxed">
            <p class="text-[var(--text-primary)] font-medium">
              修改全局采集速度或断流判定阈值可能会对时序数据点位置与累计计算产生以下影响，请确认后继续：
            </p>

            <ul class="space-y-2 rounded-lg border border-amber-500/25 bg-amber-500/5 p-3.5 text-[11px] text-slate-600 dark:text-slate-300 list-disc pl-6">
              <li>
                <b>数据点位置与对齐变化</b>：调整采集间隔后，切换时间点前后的样本密度与时间戳对齐位置会发生变化，短周期精细图表或固定分桶视图在交界处可能出现疏密不均或阶跃过渡。
              </li>
              <li>
                <b>累计电量与功耗积分误差</b>：对依赖实时功率梯形积分（W → kWh）的设备，较长的采集周期可能漏掉短时负载尖峰；若修改了断流阈值，系统将按新阈值自动重算历史小时级电量预聚合表，历史电量/电费可能小幅变化。
              </li>
              <li>
                <b>云端接口限流风险</b>：若周期设置过短（例如低于 5 秒）且在线设备较多，可能触发米家云端频控并导致自动退避重试。
              </li>
            </ul>

            <div class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 p-3 space-y-1.5 font-mono text-[11px]">
              <div class="flex justify-between">
                <span class="text-slate-400 font-sans">全局采集周期</span>
                <span>
                  {{ currentPollConfig.global_poll_interval_sec }}s
                  <span class="text-brand font-semibold"> → {{ pollForm.global_poll_interval_sec }}s</span>
                </span>
              </div>
              <div class="flex justify-between">
                <span class="text-slate-400 font-sans">积分断流阈值</span>
                <span>
                  {{ currentPollConfig.energy_max_gap_sec }}s
                  <span class="text-sky-500 font-semibold">
                    → {{ pollForm.energy_max_gap_sec }}s{{ pollForm.energy_max_gap_sec === 0 ? ' (不限制)' : '' }}
                  </span>
                </span>
              </div>
              <div class="flex justify-between">
                <span class="text-slate-400 font-sans">同步生效范围</span>
                <span class="font-sans">
                  {{ pollForm.apply_to_all_devices ? '全部现有设备' : '仅新同步设备' }}
                  {{ pollForm.reset_metric_overrides ? ' + 重置属性覆盖' : '（保留属性覆盖）' }}
                </span>
              </div>
            </div>

            <label class="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400 cursor-pointer">
              <input v-model="pollForm.rebuild_energy_rollups" type="checkbox" class="accent-brand" />
              保存后同时全量重建历史小时级电量预聚合表（修改断流阈值时会自动重建）
            </label>
          </div>

          <div class="flex justify-end gap-2 border-t border-[var(--border-subtle)] px-5 py-3">
            <button
              class="obs-btn"
              :disabled="savingPollConfig"
              @click="showPollWarningDialog = false"
            >
              取消
            </button>
            <button
              class="obs-btn-primary !bg-amber-600 hover:!bg-amber-500"
              :disabled="savingPollConfig"
              @click="confirmSaveCollectorConfig"
            >
              <Check class="h-3.5 w-3.5" />
              {{ savingPollConfig ? '正在应用并热重载...' : '已知晓风险，确认修改' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
