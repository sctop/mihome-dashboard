<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import {
  Zap,
  Download,
  Plus,
  Trash2,
  Check,
  Coins,
  Camera,
  SlidersHorizontal,
  Filter,
  Search,
  RotateCcw,
} from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { usePreferencesStore } from '@/stores/preferences'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import EnergyBarChart from '@/components/charts/EnergyBarChart.vue'
import ShareDonutChart from '@/components/charts/ShareDonutChart.vue'
import EnergyCalibrationModal from '@/components/energy/EnergyCalibrationModal.vue'
import type { TariffPlan } from '@/types/api'

const filters = useFilterStore()
const prefs = usePreferencesStore()
const realtime = useRealtimeStore()
const toast = useToastStore()

const granularity = computed<'auto' | 'hour' | 'day' | 'month'>({
  get: () => prefs.energy.granularity,
  set: (v) => prefs.patch('energy', { granularity: v }),
})
const shareGroupBy = computed<'room' | 'device'>({
  get: () => prefs.energy.share_group_by,
  set: (v) => prefs.patch('energy', { share_group_by: v }),
})
const selectorTab = computed<'view' | 'billing'>({
  get: () => prefs.energy.selector_tab,
  set: (v) => prefs.patch('energy', { selector_tab: v }),
})
const filterOpen = computed<boolean>({
  get: () => prefs.energy.filter_open,
  set: (v) => prefs.patch('energy', { filter_open: v }),
})
const viewSelectedDeviceIds = computed<string[] | null>({
  get: () => prefs.energy.view_device_ids,
  set: (v) => prefs.patch('energy', { view_device_ids: v }),
})
const deviceSearch = ref('')

function toggleFilterOpen() {
  filterOpen.value = !filterOpen.value
}

const loading = ref(false)
const energyData = ref<any>(null)
const shareData = ref<any>(null)
const plans = ref<TariffPlan[]>([])
const showTariffEditor = ref(false)
const showCalibrationModal = ref(false)
const editingPlanId = ref<string | null>(null)
const barChartRef = ref<any>(null)
const togglingDeviceId = ref<string | null>(null)

const billingCandidates = computed<any[]>(() => energyData.value?.billing_candidates || [])

const filteredCandidates = computed(() => {
  const q = deviceSearch.value.trim().toLowerCase()
  if (!q) return billingCandidates.value
  return billingCandidates.value.filter(
    (c: any) =>
      String(c.device_name || '').toLowerCase().includes(q) ||
      String(c.room_name || '').toLowerCase().includes(q) ||
      String(c.home_name || '').toLowerCase().includes(q),
  )
})

const isViewFilterActive = computed(() => viewSelectedDeviceIds.value !== null)

// Effective devices currently included in view filter mode
const effectiveViewDeviceIds = computed<string[]>(() => {
  const cands = billingCandidates.value
  if (viewSelectedDeviceIds.value !== null) {
    if (!cands.length) return viewSelectedDeviceIds.value
    const validSet = new Set(cands.map((c: any) => c.device_id))
    return viewSelectedDeviceIds.value.filter((id) => validSet.has(id))
  }
  return cands.filter((c: any) => c.billing_enabled).map((c: any) => c.device_id)
})

const hasEmptyViewFilter = computed(
  () => viewSelectedDeviceIds.value !== null && effectiveViewDeviceIds.value.length === 0,
)

function setViewDeviceIds(ids: string[] | null) {
  viewSelectedDeviceIds.value = ids
}

function toggleViewDevice(deviceId: string) {
  const cur = new Set(effectiveViewDeviceIds.value)
  if (cur.has(deviceId)) cur.delete(deviceId)
  else cur.add(deviceId)
  setViewDeviceIds(Array.from(cur))
}

function selectAllViewDevices() {
  setViewDeviceIds(billingCandidates.value.map((c: any) => c.device_id))
}

function clearViewDevices() {
  setViewDeviceIds([])
}

function resetViewFilterToBilling() {
  setViewDeviceIds(null)
}

async function toggleBillingDevice(deviceId: string, currentEnabled: boolean) {
  togglingDeviceId.value = deviceId
  const cand = billingCandidates.value.find((c: any) => c.device_id === deviceId)
  try {
    await apiFetch(`/devices/${deviceId}`, {
      method: 'PATCH',
      body: JSON.stringify({ billing_enabled: !currentEnabled }),
    })
    await Promise.all([loadData(), realtime.fetchInventory()])
    toast.success(`设备「${cand?.device_name || ''}」已${!currentEnabled ? '计入' : '移出'}电费核算`)
  } catch (e: any) {
    toast.fromError(e, '更新设备计费状态失败')
  } finally {
    togglingDeviceId.value = null
  }
}

async function setAllBillingDevices(enableAll: boolean) {
  const cands: Array<{ device_id: string }> = billingCandidates.value
  if (!cands.length) return
  const candidateIds = cands.map((x) => x.device_id)
  try {
    await apiFetch('/devices/billing-selection', {
      method: 'POST',
      body: JSON.stringify({
        enabled_device_ids: enableAll ? candidateIds : [],
        candidate_device_ids: candidateIds,
      }),
    })
    await Promise.all([loadData(), realtime.fetchInventory()])
    toast.success(enableAll ? `已全选 ${candidateIds.length} 台设备计入电费` : '已取消全部设备计费勾选')
  } catch (e: any) {
    toast.fromError(e, '批量更新计费设备失败')
  }
}

const planForm = reactive({
  name: '居民峰谷阶梯电价',
  home_id: '' as string,
  currency: 'CNY',
  currency_symbol: '¥',
  mode: 'tou_tiered' as TariffPlan['mode'],
  flat_rate: 0.55,
  is_default: true,
  tou_rules: [
    { name: 'peak', label: '峰时', start: '08:00', end: '22:00', rate: 0.617 },
    { name: 'valley', label: '谷时', start: '22:00', end: '08:00', rate: 0.307 },
  ],
  tier_period: 'yearly' as 'monthly' | 'yearly',
  tiers: [
    { name: 'tier1', label: '第一档', upto_kwh: 2760 as number | null, extra_rate: 0.0 },
    { name: 'tier2', label: '第二档', upto_kwh: 4800 as number | null, extra_rate: 0.05 },
    { name: 'tier3', label: '第三档', upto_kwh: null as number | null, extra_rate: 0.3 },
  ],
})

let silentInFlight = false

async function loadData(silent = false) {
  if (silent && (loading.value || silentInFlight)) return
  if (silent) silentInFlight = true
  else loading.value = true
  try {
    const { start, end } = filters.timeRange
    const activeDeviceIdsParam =
      viewSelectedDeviceIds.value !== null && effectiveViewDeviceIds.value.length > 0
        ? effectiveViewDeviceIds.value.join(',')
        : null

    if (hasEmptyViewFilter.value && billingCandidates.value.length > 0) {
      // Explicit empty view filter: preserve billing_candidates list while zeroing metrics
      const curTariff = energyData.value?.tariff
      energyData.value = {
        ...(energyData.value || {}),
        buckets: [],
        total_kwh_series: [],
        total_cost_series: [],
        devices: [],
        calibration: { applied: false, mode: 'none', base_kwh: 0, post_as_of_kwh: 0 },
        tariff: {
          plan_name: curTariff?.plan_name || '默认电价',
          mode: curTariff?.mode || 'flat',
          currency_symbol: curTariff?.currency_symbol || '¥',
          total_kwh: 0,
          total_cost: 0,
          base_cost: 0,
          tier_surcharge: 0,
          tier_level: 1,
          tou_breakdown: [],
        },
      }
      shareData.value = { group_by: shareGroupBy.value, unit: 'kWh', total: 0, items: [] }
      return
    }

    const q = buildQuery({
      start,
      end,
      granularity: granularity.value,
      home_id: filters.homeId,
      room_id: filters.roomId,
      device_ids: activeDeviceIdsParam,
    })
    const [eRes, sRes, tRes] = await Promise.all([
      apiFetch<any>(`/metrics/energy${q}`),
      apiFetch<any>(
        `/metrics/share${buildQuery({
          start,
          end,
          group_by: shareGroupBy.value,
          semantic_role: 'power',
          home_id: filters.homeId,
          room_id: filters.roomId,
          device_ids: activeDeviceIdsParam,
        })}`,
      ),
      apiFetch<{ plans: TariffPlan[] }>('/tariffs'),
    ])
    energyData.value = eRes
    shareData.value = sRes
    plans.value = tRes.plans

    // Re-check after billing_candidates hydrated (e.g. cold reload with explicit empty view filter)
    if (hasEmptyViewFilter.value) {
      const curTariff = eRes?.tariff
      energyData.value = {
        ...eRes,
        buckets: [],
        total_kwh_series: [],
        total_cost_series: [],
        devices: [],
        calibration: { applied: false, mode: 'none', base_kwh: 0, post_as_of_kwh: 0 },
        tariff: {
          plan_name: curTariff?.plan_name || '默认电价',
          mode: curTariff?.mode || 'flat',
          currency_symbol: curTariff?.currency_symbol || '¥',
          total_kwh: 0,
          total_cost: 0,
          base_cost: 0,
          tier_surcharge: 0,
          tier_level: 1,
          tou_breakdown: [],
        },
      }
      shareData.value = { group_by: shareGroupBy.value, unit: 'kWh', total: 0, items: [] }
    }
  } finally {
    if (silent) silentInFlight = false
    else loading.value = false
  }
}

function openEditPlan(plan?: TariffPlan) {
  if (plan) {
    editingPlanId.value = plan.id
    planForm.name = plan.name
    planForm.home_id = plan.home_id || ''
    planForm.currency = plan.currency
    planForm.currency_symbol = plan.currency_symbol
    planForm.mode = plan.mode
    planForm.flat_rate = plan.flat_rate
    planForm.is_default = plan.is_default
    planForm.tou_rules = JSON.parse(JSON.stringify(plan.tou_rules || []))
    planForm.tier_period = plan.tier_rules?.period || 'yearly'
    planForm.tiers = JSON.parse(JSON.stringify(plan.tier_rules?.tiers || []))
  } else {
    editingPlanId.value = null
  }
  showTariffEditor.value = true
}

async function savePlan() {
  const payload = {
    name: planForm.name,
    home_id: planForm.home_id || null,
    currency: planForm.currency,
    currency_symbol: planForm.currency_symbol,
    mode: planForm.mode,
    flat_rate: Number(planForm.flat_rate),
    is_default: planForm.is_default,
    tou_rules: planForm.tou_rules.map((r) => ({ ...r, rate: Number(r.rate) })),
    tier_rules: {
      period: planForm.tier_period,
      tiers: planForm.tiers.map((t) => ({
        ...t,
        upto_kwh: t.upto_kwh === null || (t.upto_kwh as any) === '' ? null : Number(t.upto_kwh),
        extra_rate: Number(t.extra_rate),
      })),
    },
  }
  try {
    const isEdit = Boolean(editingPlanId.value)
    if (editingPlanId.value) {
      await apiFetch(`/tariffs/${editingPlanId.value}`, {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
    } else {
      await apiFetch('/tariffs', { method: 'POST', body: JSON.stringify(payload) })
    }
    showTariffEditor.value = false
    await loadData()
    toast.success(isEdit ? `电价方案「${planForm.name}」已更新` : `电价方案「${planForm.name}」已创建`)
  } catch (e: any) {
    toast.fromError(e, '保存电价方案失败')
  }
}

async function deletePlan(id: string) {
  if (!window.confirm('确认删除该电价方案？')) return
  try {
    await apiFetch(`/tariffs/${id}`, { method: 'DELETE' })
    await loadData()
    toast.success('电价方案已删除')
  } catch (e: any) {
    toast.fromError(e, '删除电价方案失败')
  }
}

function downloadBill(fmt: 'csv' | 'json') {
  if (hasEmptyViewFilter.value) {
    toast.info('当前未选择任何设备，请先在筛选器中勾选设备')
    return
  }
  const { start, end } = filters.timeRange
  const activeDeviceIdsParam =
    viewSelectedDeviceIds.value !== null && effectiveViewDeviceIds.value.length > 0
      ? effectiveViewDeviceIds.value.join(',')
      : null
  const q = buildQuery({
    format: fmt,
    start,
    end,
    home_id: filters.homeId,
    room_id: filters.roomId,
    device_ids: activeDeviceIdsParam,
  })
  window.open(`/api/v1/exports/tariff-bill${q}`, '_blank')
}

watch(
  () => [
    filters.homeId,
    filters.roomId,
    granularity.value,
    shareGroupBy.value,
    viewSelectedDeviceIds.value === null ? '__billing__' : viewSelectedDeviceIds.value.join(','),
  ],
  () => loadData(false),
)
watch(() => [filters.timeRange.start, filters.timeRange.end], () => loadData(filters.lastRefreshSource === 'auto'))
onMounted(() => {
  prefs.ensureLoaded()
  void loadData(false)
})
</script>

<template>
  <div class="space-y-4">
    <!-- Top Action Header -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <Zap class="h-4 w-4 text-brand" />
          能耗统计与峰谷/阶梯电费核算
        </h1>
        <p class="text-xs text-slate-400">
          自动兼容累计电量读数与实时功率积分估算，按所选时间范围核算分时及阶梯电费
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
        <div class="flex w-full sm:w-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5 text-xs">
          <button
            v-for="g in (['auto', 'hour', 'day', 'month'] as const)"
            :key="g"
            class="flex-1 sm:flex-none rounded-md px-2.5 py-1 whitespace-nowrap text-center"
            :class="granularity === g ? 'bg-brand text-white' : 'text-slate-500'"
            @click="granularity = g"
          >
            {{ g === 'auto' ? '自动' : g === 'hour' ? '按小时' : g === 'day' ? '按天' : '按月' }}
          </button>
        </div>
        <button
          v-if="billingCandidates.length"
          type="button"
          class="obs-btn"
          :class="filterOpen ? 'border-brand/50 text-brand' : ''"
          @click="toggleFilterOpen"
        >
          <Filter class="h-3.5 w-3.5" />
          设备筛选
          <span
            class="rounded px-1 py-0.5 font-mono text-[10px] tabular-nums"
            :class="
              hasEmptyViewFilter
                ? 'bg-amber-500/15 text-amber-500'
                : isViewFilterActive
                  ? 'bg-sky-500/15 text-sky-500'
                  : 'bg-brand/10 text-brand'
            "
          >
            {{ effectiveViewDeviceIds.length }}/{{ billingCandidates.length }}
          </span>
        </button>
        <button class="obs-btn" @click="showCalibrationModal = true">
          <SlidersHorizontal class="h-3.5 w-3.5 text-sky-500" />
          底数与云端校准
        </button>
        <button class="obs-btn" @click="openEditPlan(plans[0])">
          <Coins class="h-3.5 w-3.5 text-amber-500" />
          配置电价规则
        </button>
        <button class="obs-btn" @click="downloadBill('csv')">
          <Download class="h-3.5 w-3.5" />
          导出账单 CSV
        </button>
      </div>
    </div>

    <!-- Device View Filter & Global Billing Selector Strip -->
    <div v-if="filterOpen && billingCandidates.length" class="obs-card p-3.5 space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex flex-wrap items-center gap-2">
          <div class="flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px]">
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-md px-2 py-0.5 transition-colors"
              :class="selectorTab === 'view' ? 'bg-brand text-white font-medium' : 'text-slate-500'"
              @click="selectorTab = 'view'"
            >
              <Filter class="h-3 w-3" />
              本页设备筛选
            </button>
            <button
              type="button"
              class="rounded-md px-2 py-0.5 transition-colors"
              :class="selectorTab === 'billing' ? 'bg-brand text-white font-medium' : 'text-slate-500'"
              @click="selectorTab = 'billing'"
            >
              全局计费设备配置
            </button>
          </div>

          <span
            class="rounded px-1.5 py-0.5 font-mono text-[11px] tabular-nums"
            :class="
              selectorTab === 'view' && hasEmptyViewFilter
                ? 'bg-amber-500/15 text-amber-500'
                : 'bg-brand/10 text-brand'
            "
          >
            <template v-if="selectorTab === 'view'">
              已纳入 {{ effectiveViewDeviceIds.length }} / {{ billingCandidates.length }} 台
            </template>
            <template v-else>
              计费 {{ billingCandidates.filter((c: any) => c.billing_enabled).length }} /
              {{ billingCandidates.length }} 台
            </template>
          </span>

          <span
            v-if="isViewFilterActive"
            class="rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-500 font-medium"
          >
            仅当前页临时筛选（不影响全局计费）
          </span>
          <span v-else class="hidden md:inline text-[11px] text-slate-400">
            <template v-if="selectorTab === 'view'">
              自由勾选仅在本页分析的设备（默认跟随全局计费设备），不改动全局电费配置
            </template>
            <template v-else>
              点击切换全局计费开关，可取消勾选串联总插座以避免与分插座重复计费
            </template>
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-1.5">
          <template v-if="selectorTab === 'view'">
            <button class="obs-btn !py-1 !text-[11px]" @click="selectAllViewDevices">全选</button>
            <button class="obs-btn !py-1 !text-[11px]" @click="clearViewDevices">全不选</button>
            <button
              v-if="isViewFilterActive"
              class="obs-btn !py-1 !text-[11px] text-sky-500"
              @click="resetViewFilterToBilling"
            >
              <RotateCcw class="h-3 w-3" />
              恢复跟随计费设备
            </button>
          </template>
          <template v-else>
            <button class="obs-btn !py-1 !text-[11px]" @click="setAllBillingDevices(true)">全选计费</button>
            <button class="obs-btn !py-1 !text-[11px]" @click="setAllBillingDevices(false)">全不选</button>
          </template>
        </div>
      </div>

      <div v-if="billingCandidates.length > 8" class="relative max-w-xs">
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
          :key="cand.device_id"
          :disabled="selectorTab === 'billing' && togglingDeviceId === cand.device_id"
          class="inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition-all"
          :class="
            (selectorTab === 'view' ? effectiveViewDeviceIds.includes(cand.device_id) : cand.billing_enabled)
              ? 'border-brand/60 bg-brand/10 text-[var(--text-primary)] font-medium'
              : 'border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 text-slate-400 opacity-75 hover:opacity-100'
          "
          @click="
            selectorTab === 'view'
              ? toggleViewDevice(cand.device_id)
              : toggleBillingDevice(cand.device_id, cand.billing_enabled)
          "
        >
          <span
            class="flex h-3.5 w-3.5 items-center justify-center rounded border text-[10px]"
            :class="
              (selectorTab === 'view' ? effectiveViewDeviceIds.includes(cand.device_id) : cand.billing_enabled)
                ? 'border-brand bg-brand text-white'
                : 'border-slate-400/60 bg-transparent'
            "
          >
            <Check
              v-if="selectorTab === 'view' ? effectiveViewDeviceIds.includes(cand.device_id) : cand.billing_enabled"
              class="h-2.5 w-2.5"
            />
          </span>
          <span>{{ cand.device_name }}</span>
          <span class="text-[10px] text-slate-400">{{ cand.room_name }}</span>
          <span
            v-if="selectorTab === 'view' && cand.billing_enabled"
            class="rounded bg-emerald-500/10 px-1 py-0.5 text-[10px] text-emerald-500"
          >
            计费
          </span>
          <span
            v-if="cand.live_power_w != null"
            class="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] tabular-nums"
            :class="
              (selectorTab === 'view' ? effectiveViewDeviceIds.includes(cand.device_id) : cand.billing_enabled)
                ? 'text-brand'
                : 'text-slate-400'
            "
          >
            {{ cand.live_power_w.toFixed(1) }} W
          </span>
        </button>
      </div>

      <div v-else class="py-2 text-center text-[11px] text-slate-400">
        无匹配搜索条件的设备
      </div>
    </div>

    <!-- Tariff KPI Strip -->
    <div v-if="energyData?.tariff" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
      <div class="obs-card p-3.5 sm:p-4 min-w-0">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs text-slate-400">区间总耗电量</span>
          <span
            v-if="energyData.calibration?.applied"
            class="rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-500 font-medium whitespace-nowrap shrink-0"
          >
            {{ energyData.calibration.source === 'micloud_stats' ? '云端校准' : '底数校准' }}
          </span>
        </div>
        <div class="mt-1 font-mono text-2xl font-bold tabular-nums text-brand">
          {{ energyData.tariff.total_kwh.toFixed(3) }}
          <span class="text-xs font-normal text-slate-400">kWh</span>
        </div>
        <div class="mt-1 text-[11px] text-slate-400">
          <template v-if="energyData.calibration?.applied && energyData.calibration.base_kwh > 0">
            底数 {{ energyData.calibration.base_kwh }} + 增量 {{ energyData.calibration.post_as_of_kwh }} kWh
          </template>
          <template v-else>
            方案: {{ energyData.tariff.plan_name }}
          </template>
        </div>
      </div>

      <div class="obs-card p-3.5 sm:p-4 min-w-0">
        <div class="text-xs text-slate-400">预估总电费</div>
        <div class="mt-1 font-mono text-2xl font-bold tabular-nums text-amber-500">
          {{ energyData.tariff.currency_symbol }}{{ energyData.tariff.total_cost.toFixed(2) }}
        </div>
        <div class="mt-1 text-[11px] text-slate-400 tabular-nums">
          基础 {{ energyData.tariff.currency_symbol }}{{ energyData.tariff.base_cost.toFixed(2) }} · 阶梯加价
          {{ energyData.tariff.currency_symbol }}{{ energyData.tariff.tier_surcharge.toFixed(2) }}
        </div>
      </div>

      <div class="obs-card p-3.5 sm:p-4 sm:col-span-2 min-w-0">
        <div class="text-xs text-slate-400 mb-2">峰平谷分时电价拆解</div>
        <div class="grid grid-cols-1 min-[400px]:grid-cols-2 sm:grid-cols-3 gap-2">
          <div
            v-for="b in energyData.tariff.tou_breakdown"
            :key="b.name"
            class="rounded-lg bg-[var(--bg-elevated)]/70 px-3 py-2 text-xs"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium">{{ b.label }}</span>
              <span class="font-mono text-[10px] text-slate-400 shrink-0">{{ b.rate }}/kWh</span>
            </div>
            <div class="mt-1 font-mono font-semibold tabular-nums">
              {{ b.kwh.toFixed(2) }} kWh · {{ energyData.tariff.currency_symbol }}{{ b.cost.toFixed(2) }}
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- Main Energy Bar + Room Share -->
    <div class="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <div class="obs-card p-3.5 sm:p-4 lg:col-span-2 flex flex-col min-w-0">
        <div class="mb-3 flex items-center justify-between gap-2">
          <h2 class="text-xs font-semibold truncate">设备用电量堆叠柱图 & 预估电费走势</h2>
          <button
            class="obs-btn !p-1 shrink-0"
            @click="barChartRef?.exportPng('energy-tariff.png')"
          >
            <Camera class="h-3.5 w-3.5" />
          </button>
        </div>
        <div class="h-72 sm:h-80">
          <EnergyBarChart
            ref="barChartRef"
            :buckets="energyData?.buckets || []"
            :devices="energyData?.devices || []"
            persist-key="energy:bar"
            :total-cost-series="energyData?.total_cost_series || []"
            :currency-symbol="energyData?.tariff?.currency_symbol || '¥'"
            :loading="loading"
          />
        </div>
      </div>

      <div class="obs-card p-3.5 sm:p-4 flex flex-col min-w-0">
        <div class="mb-3 flex items-center justify-between gap-2">
          <h2 class="text-xs font-semibold truncate">
            {{ shareGroupBy === 'room' ? '按房间用电占比' : '按设备用电占比' }}
          </h2>
          <div class="flex rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px] shrink-0">
            <button
              type="button"
              class="rounded px-2 py-0.5 whitespace-nowrap"
              :class="shareGroupBy === 'room' ? 'bg-brand text-white' : 'text-slate-500'"
              @click="shareGroupBy = 'room'"
            >
              按房间
            </button>
            <button
              type="button"
              class="rounded px-2 py-0.5 whitespace-nowrap"
              :class="shareGroupBy === 'device' ? 'bg-brand text-white' : 'text-slate-500'"
              @click="shareGroupBy = 'device'"
            >
              按设备
            </button>
          </div>
        </div>
        <div class="h-72 sm:h-80">
          <ShareDonutChart
            :items="shareData?.items || []"
            :persist-key="`energy:share:${shareGroupBy}`"
            unit="kWh"
            total-label="总电量"
            :loading="loading"
          />
        </div>
      </div>
    </div>

    <!-- Device Billing Ranking Table / Mobile Cards -->
    <div class="obs-card overflow-hidden">
      <div class="border-b border-[var(--border-subtle)] px-3.5 sm:px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-1">
        <h2 class="text-xs font-semibold">各设备能耗与电费分摊明细</h2>
        <span class="text-[11px] text-slate-400 leading-snug">
          {{
            isViewFilterActive
              ? '当前仅汇总上方「本页设备筛选」中已勾选的设备'
              : '仅汇总已勾选「计入电费」的设备，避免串联总插座与分插座重复计费'
          }}
        </span>
      </div>

      <!-- Mobile Card List (< sm) -->
      <div class="sm:hidden divide-y divide-[var(--border-subtle)]">
        <div
          v-for="d in energyData?.devices || []"
          :key="d.device_id"
          class="p-3.5 space-y-2 text-xs"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="font-semibold text-[var(--text-primary)]">{{ d.device_name }}</span>
                <span
                  v-if="d.calc_source"
                  class="rounded px-1.5 py-0.5 text-[10px] font-normal whitespace-nowrap"
                  :class="
                    d.calc_source === 'power_integral'
                      ? 'bg-sky-500/10 text-sky-500'
                      : 'bg-emerald-500/10 text-emerald-500'
                  "
                >
                  {{ d.calc_source === 'power_integral' ? '5s 功率积分' : '电表读数' }}
                </span>
              </div>
              <div class="mt-0.5 text-[11px] text-slate-400 truncate">
                {{ d.home_name }} / {{ d.room_name }}
              </div>
            </div>
            <div class="text-right shrink-0">
              <div class="font-mono text-sm font-semibold tabular-nums text-amber-500">
                {{ energyData?.tariff?.currency_symbol }}{{ d.cost.toFixed(2) }}
              </div>
              <div class="font-mono text-[11px] text-slate-400 tabular-nums">
                {{ d.kwh.toFixed(4) }} kWh
              </div>
            </div>
          </div>

          <div class="flex items-center gap-2">
            <div class="h-1.5 flex-1 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
              <div class="h-full rounded-full bg-brand" :style="{ width: `${d.share_pct}%` }" />
            </div>
            <span class="font-mono text-[11px] tabular-nums w-11 text-right text-slate-500">
              {{ d.share_pct }}%
            </span>
          </div>
        </div>
        <div v-if="!(energyData?.devices || []).length" class="p-6 text-center text-xs text-slate-400">
          当前筛选区间暂无设备能耗记录
        </div>
      </div>

      <!-- Desktop Table (>= sm) -->
      <div class="hidden sm:block overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 text-slate-500">
            <tr>
              <th class="px-4 py-2.5 whitespace-nowrap">设备名称</th>
              <th class="px-4 py-2.5 whitespace-nowrap">家庭 / 房间</th>
              <th class="px-4 py-2.5 text-right whitespace-nowrap">耗电量 (kWh)</th>
              <th class="px-4 py-2.5 text-right whitespace-nowrap">预估电费</th>
              <th class="px-4 py-2.5 w-48 whitespace-nowrap">占比</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-[var(--border-subtle)]">
            <tr
              v-for="d in energyData?.devices || []"
              :key="d.device_id"
              class="hover:bg-[var(--bg-elevated)]/40"
            >
              <td class="px-4 py-2.5 font-medium whitespace-nowrap">
                <div class="flex items-center gap-2">
                  <span>{{ d.device_name }}</span>
                  <span
                    v-if="d.calc_source"
                    class="rounded px-1.5 py-0.5 text-[10px] font-normal whitespace-nowrap"
                    :class="
                      d.calc_source === 'power_integral'
                        ? 'bg-sky-500/10 text-sky-500'
                        : 'bg-emerald-500/10 text-emerald-500'
                    "
                  >
                    {{ d.calc_source === 'power_integral' ? '5s 功率积分' : '电表读数' }}
                  </span>
                </div>
              </td>
              <td class="px-4 py-2.5 text-slate-400 whitespace-nowrap">{{ d.home_name }} / {{ d.room_name }}</td>
              <td class="px-4 py-2.5 text-right font-mono tabular-nums whitespace-nowrap">{{ d.kwh.toFixed(4) }}</td>
              <td class="px-4 py-2.5 text-right font-mono tabular-nums text-amber-500 font-medium whitespace-nowrap">
                {{ energyData?.tariff?.currency_symbol }}{{ d.cost.toFixed(2) }}
              </td>
              <td class="px-4 py-2.5">
                <div class="flex items-center gap-2">
                  <div class="h-1.5 flex-1 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
                    <div class="h-full rounded-full bg-brand" :style="{ width: `${d.share_pct}%` }" />
                  </div>
                  <span class="font-mono text-[11px] tabular-nums w-10 text-right">{{ d.share_pct }}%</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Tariff Plan Configuration Modal -->
    <Teleport to="body">
      <div
        v-if="showTariffEditor"
        class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 backdrop-blur-xs p-2 sm:p-4"
        @click.self="showTariffEditor = false"
      >
        <div class="w-full max-w-2xl obs-card shadow-2xl overflow-hidden flex flex-col max-h-[92dvh] sm:max-h-[88vh]">
          <div class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3 sm:py-3.5 shrink-0">
            <h3 class="text-sm font-semibold truncate">电价计费方案配置</h3>
            <div class="flex items-center gap-1.5 shrink-0">
              <button class="obs-btn !py-1" @click="openEditPlan()">
                <Plus class="h-3.5 w-3.5" /> 新建方案
              </button>
              <button class="obs-btn !py-1" @click="showTariffEditor = false">关闭</button>
            </div>
          </div>

          <div class="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4 text-xs">
            <!-- Existing Plans Switcher -->
            <div v-if="plans.length" class="flex flex-wrap gap-1.5">
              <div
                v-for="p in plans"
                :key="p.id"
                class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 cursor-pointer"
                :class="editingPlanId === p.id ? 'border-brand bg-brand/10 text-brand' : 'border-[var(--border-subtle)]'"
                @click="openEditPlan(p)"
              >
                <span>{{ p.name }}</span>
                <button v-if="plans.length > 1" class="text-rose-400" @click.stop="deletePlan(p.id)">
                  <Trash2 class="h-3 w-3" />
                </button>
              </div>
            </div>

            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label class="mb-1 block font-medium">方案名称</label>
                <input v-model="planForm.name" class="obs-input !text-xs" />
              </div>
              <div>
                <label class="mb-1 block font-medium">计费模式</label>
                <select v-model="planForm.mode" class="obs-input !text-xs">
                  <option value="flat">单一电价</option>
                  <option value="tou">峰平谷分时电价</option>
                  <option value="tiered">阶梯电价</option>
                  <option value="tou_tiered">峰平谷 + 阶梯组合电价</option>
                </select>
              </div>
              <div>
                <label class="mb-1 block font-medium">适用家庭（留空为全局默认）</label>
                <select v-model="planForm.home_id" class="obs-input !text-xs">
                  <option value="">全局默认</option>
                  <option v-for="h in realtime.homes" :key="h.id" :value="h.id">{{ h.name }}</option>
                </select>
              </div>
              <div class="grid grid-cols-2 gap-2">
                <div>
                  <label class="mb-1 block font-medium">基础单价</label>
                  <input v-model.number="planForm.flat_rate" type="number" step="0.001" class="obs-input !text-xs" />
                </div>
                <div>
                  <label class="mb-1 block font-medium">货币符号</label>
                  <input v-model="planForm.currency_symbol" class="obs-input !text-xs" />
                </div>
              </div>
            </div>

            <!-- TOU Time Slots -->
            <div v-if="planForm.mode === 'tou' || planForm.mode === 'tou_tiered'" class="space-y-2.5">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="font-semibold">峰平谷时段规则（支持跨午夜如 22:00 ~ 08:00）</span>
                <button
                  class="obs-btn !py-1 shrink-0 whitespace-nowrap"
                  @click="planForm.tou_rules.push({ name: 'custom', label: '平时', start: '12:00', end: '14:00', rate: 0.55 })"
                >
                  <Plus class="h-3 w-3" /> 添加时段
                </button>
              </div>

              <div
                v-for="(r, idx) in planForm.tou_rules"
                :key="idx"
                class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40 p-2.5 sm:border-0 sm:bg-transparent sm:p-0 space-y-2 sm:space-y-0 sm:grid sm:grid-cols-5 sm:gap-2 sm:items-center"
              >
                <div class="flex items-center gap-2 sm:contents">
                  <div class="flex-1 sm:contents">
                    <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">时段名称</label>
                    <input v-model="r.label" placeholder="名称" class="obs-input !text-xs" />
                  </div>
                  <div class="w-28 sm:w-auto sm:contents">
                    <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">单价 (元/度)</label>
                    <input v-model.number="r.rate" type="number" step="0.001" placeholder="元/度" class="obs-input !text-xs font-mono sm:order-4" />
                  </div>
                  <button
                    class="obs-btn text-rose-500 justify-center mt-4 sm:mt-0 sm:order-5 shrink-0 !px-2.5"
                    aria-label="删除时段"
                    @click="planForm.tou_rules.splice(idx, 1)"
                  >
                    <Trash2 class="h-3.5 w-3.5" />
                  </button>
                </div>
                <div class="grid grid-cols-2 gap-2 sm:contents">
                  <div>
                    <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">开始时间</label>
                    <input v-model="r.start" placeholder="08:00" class="obs-input !text-xs font-mono sm:order-2" />
                  </div>
                  <div>
                    <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">结束时间</label>
                    <input v-model="r.end" placeholder="22:00" class="obs-input !text-xs font-mono sm:order-3" />
                  </div>
                </div>
              </div>
            </div>

            <!-- Tiered Rules -->
            <div v-if="planForm.mode === 'tiered' || planForm.mode === 'tou_tiered'" class="space-y-2.5">
              <div class="flex items-center justify-between gap-2">
                <span class="font-semibold">阶梯加价档位</span>
                <select v-model="planForm.tier_period" class="obs-input !w-28 !py-1 !text-xs shrink-0">
                  <option value="yearly">按年累计</option>
                  <option value="monthly">按月累计</option>
                </select>
              </div>
              <div
                v-for="(t, idx) in planForm.tiers"
                :key="idx"
                class="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40 p-2.5 sm:border-0 sm:bg-transparent sm:p-0 grid grid-cols-1 sm:grid-cols-3 gap-2"
              >
                <div>
                  <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">档位名称</label>
                  <input v-model="t.label" placeholder="档位名称" class="obs-input !text-xs" />
                </div>
                <div class="grid grid-cols-2 gap-2 sm:contents">
                  <div>
                    <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">上限 kWh</label>
                    <input
                      v-model="t.upto_kwh"
                      type="number"
                      placeholder="上限 kWh (留空无穷)"
                      class="obs-input !text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label class="sm:hidden mb-0.5 block text-[10px] text-slate-400">每度加价</label>
                    <input
                      v-model.number="t.extra_rate"
                      type="number"
                      step="0.01"
                      placeholder="每度加价"
                      class="obs-input !text-xs font-mono"
                    />
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div class="flex justify-end gap-2 border-t border-[var(--border-subtle)] px-4 sm:px-5 py-3 pb-safe shrink-0">
            <button class="obs-btn" @click="showTariffEditor = false">取消</button>
            <button class="obs-btn-primary" @click="savePlan">
              <Check class="h-3.5 w-3.5" /> 保存电价方案
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <EnergyCalibrationModal
      :open="showCalibrationModal"
      :home-id="filters.homeId"
      @close="showCalibrationModal = false"
      @saved="loadData(); filters.triggerRefresh()"
    />
  </div>
</template>
