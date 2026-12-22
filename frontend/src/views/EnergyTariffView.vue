<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { Zap, Download, Plus, Trash2, Check, Coins, Camera, SlidersHorizontal } from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import EnergyBarChart from '@/components/charts/EnergyBarChart.vue'
import ShareDonutChart from '@/components/charts/ShareDonutChart.vue'
import EnergyCalibrationModal from '@/components/energy/EnergyCalibrationModal.vue'
import type { TariffPlan } from '@/types/api'

const filters = useFilterStore()
const realtime = useRealtimeStore()
const toast = useToastStore()

const granularity = ref<'auto' | 'hour' | 'day' | 'month'>('auto')
const loading = ref(false)
const energyData = ref<any>(null)
const shareData = ref<any>(null)
const plans = ref<TariffPlan[]>([])
const showTariffEditor = ref(false)
const showCalibrationModal = ref(false)
const editingPlanId = ref<string | null>(null)
const barChartRef = ref<any>(null)
const togglingDeviceId = ref<string | null>(null)

async function toggleBillingDevice(deviceId: string, currentEnabled: boolean) {
  togglingDeviceId.value = deviceId
  const cand = (energyData.value?.billing_candidates || []).find((c: any) => c.device_id === deviceId)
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
  const cands: Array<{ device_id: string }> = energyData.value?.billing_candidates || []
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
    const q = buildQuery({
      start,
      end,
      granularity: granularity.value,
      home_id: filters.homeId,
      room_id: filters.roomId,
    })
    const [eRes, sRes, tRes] = await Promise.all([
      apiFetch(`/metrics/energy${q}`),
      apiFetch(
        `/metrics/share${buildQuery({
          start,
          end,
          group_by: 'room',
          semantic_role: 'power',
          home_id: filters.homeId,
          room_id: filters.roomId,
        })}`,
      ),
      apiFetch<{ plans: TariffPlan[] }>('/tariffs'),
    ])
    energyData.value = eRes
    shareData.value = sRes
    plans.value = tRes.plans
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
  const { start, end } = filters.timeRange
  const q = buildQuery({ format: fmt, start, end, home_id: filters.homeId })
  window.open(`/api/v1/exports/tariff-bill${q}`, '_blank')
}

watch(() => [filters.homeId, filters.roomId, granularity.value], () => loadData(false))
watch(() => [filters.timeRange.start, filters.timeRange.end], () => loadData(filters.lastRefreshSource === 'auto'))
onMounted(() => loadData(false))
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
      <div class="flex flex-wrap items-center gap-2">
        <div class="flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5 text-xs">
          <button
            v-for="g in (['auto', 'hour', 'day', 'month'] as const)"
            :key="g"
            class="rounded-md px-2.5 py-1"
            :class="granularity === g ? 'bg-brand text-white' : 'text-slate-500'"
            @click="granularity = g"
          >
            {{ g === 'auto' ? '自动' : g === 'hour' ? '按小时' : g === 'day' ? '按天' : '按月' }}
          </button>
        </div>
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

    <!-- Billing Device Selector Strip -->
    <div v-if="energyData?.billing_candidates?.length" class="obs-card p-3.5 space-y-2.5">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex items-center gap-2">
          <span class="font-semibold">参与电费核算的设备</span>
          <span class="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-[11px] text-brand tabular-nums">
            已选 {{ energyData.billing_candidates.filter((c: any) => c.billing_enabled).length }} /
            {{ energyData.billing_candidates.length }} 台
          </span>
          <span class="hidden md:inline text-[11px] text-slate-400">
            点击切换，可取消勾选串联总插座以避免与分插座重复计费（不影响实时功率曲线）
          </span>
        </div>
        <div class="flex items-center gap-1.5">
          <button class="obs-btn !py-1 !text-[11px]" @click="setAllBillingDevices(true)">全选</button>
          <button class="obs-btn !py-1 !text-[11px]" @click="setAllBillingDevices(false)">全不选</button>
        </div>
      </div>

      <div class="flex flex-wrap gap-2">
        <button
          v-for="cand in energyData.billing_candidates"
          :key="cand.device_id"
          :disabled="togglingDeviceId === cand.device_id"
          class="inline-flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition-all"
          :class="
            cand.billing_enabled
              ? 'border-brand/60 bg-brand/10 text-[var(--text-primary)] font-medium'
              : 'border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 text-slate-400 opacity-75 hover:opacity-100'
          "
          @click="toggleBillingDevice(cand.device_id, cand.billing_enabled)"
        >
          <span
            class="flex h-3.5 w-3.5 items-center justify-center rounded border text-[10px]"
            :class="
              cand.billing_enabled
                ? 'border-brand bg-brand text-white'
                : 'border-slate-400/60 bg-transparent'
            "
          >
            <Check v-if="cand.billing_enabled" class="h-2.5 w-2.5" />
          </span>
          <span>{{ cand.device_name }}</span>
          <span class="text-[10px] text-slate-400">{{ cand.room_name }}</span>
          <span
            v-if="cand.live_power_w != null"
            class="rounded bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] tabular-nums"
            :class="cand.billing_enabled ? 'text-brand' : 'text-slate-400'"
          >
            {{ cand.live_power_w.toFixed(1) }} W
          </span>
        </button>
      </div>
    </div>

    <!-- Tariff KPI Strip -->
    <div v-if="energyData?.tariff" class="grid grid-cols-2 lg:grid-cols-4 gap-3">
      <div class="obs-card p-4">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs text-slate-400">区间总耗电量</span>
          <span
            v-if="energyData.calibration?.applied"
            class="rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-500 font-medium"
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

      <div class="obs-card p-4">
        <div class="text-xs text-slate-400">预估总电费</div>
        <div class="mt-1 font-mono text-2xl font-bold tabular-nums text-amber-500">
          {{ energyData.tariff.currency_symbol }}{{ energyData.tariff.total_cost.toFixed(2) }}
        </div>
        <div class="mt-1 text-[11px] text-slate-400 tabular-nums">
          基础 {{ energyData.tariff.currency_symbol }}{{ energyData.tariff.base_cost.toFixed(2) }} · 阶梯加价
          {{ energyData.tariff.currency_symbol }}{{ energyData.tariff.tier_surcharge.toFixed(2) }}
        </div>
      </div>

      <div class="obs-card p-4 col-span-2">
        <div class="text-xs text-slate-400 mb-2">峰平谷分时电价拆解</div>
        <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
          <div
            v-for="b in energyData.tariff.tou_breakdown"
            :key="b.name"
            class="rounded-lg bg-[var(--bg-elevated)]/70 px-3 py-2 text-xs"
          >
            <div class="flex items-center justify-between">
              <span class="font-medium">{{ b.label }}</span>
              <span class="font-mono text-[10px] text-slate-400">{{ b.rate }}/kWh</span>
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
      <div class="obs-card p-4 lg:col-span-2 flex flex-col">
        <div class="mb-3 flex items-center justify-between">
          <h2 class="text-xs font-semibold">设备用电量堆叠柱图 & 预估电费走势</h2>
          <button
            class="obs-btn !p-1"
            @click="barChartRef?.exportPng('energy-tariff.png')"
          >
            <Camera class="h-3.5 w-3.5" />
          </button>
        </div>
        <div class="h-80">
          <EnergyBarChart
            ref="barChartRef"
            :buckets="energyData?.buckets || []"
            :devices="energyData?.devices || []"
            :total-cost-series="energyData?.total_cost_series || []"
            :currency-symbol="energyData?.tariff?.currency_symbol || '¥'"
            :loading="loading"
          />
        </div>
      </div>

      <div class="obs-card p-4 flex flex-col">
        <h2 class="mb-3 text-xs font-semibold">按房间用电占比</h2>
        <div class="h-80">
          <ShareDonutChart
            :items="shareData?.items || []"
            unit="kWh"
            total-label="总电量"
            :loading="loading"
          />
        </div>
      </div>
    </div>

    <!-- Device Billing Ranking Table -->
    <div class="obs-card overflow-hidden">
      <div class="border-b border-[var(--border-subtle)] px-4 py-3 flex items-center justify-between">
        <h2 class="text-xs font-semibold">各设备能耗与电费分摊明细</h2>
        <span class="text-[11px] text-slate-400">仅汇总上方已勾选“计入电费”的设备，避免串联总插座与分插座重复计费</span>
      </div>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)]/50 text-slate-500">
            <tr>
              <th class="px-4 py-2.5">设备名称</th>
              <th class="px-4 py-2.5">家庭 / 房间</th>
              <th class="px-4 py-2.5 text-right">耗电量 (kWh)</th>
              <th class="px-4 py-2.5 text-right">预估电费</th>
              <th class="px-4 py-2.5 w-48">占比</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-[var(--border-subtle)]">
            <tr
              v-for="d in energyData?.devices || []"
              :key="d.device_id"
              class="hover:bg-[var(--bg-elevated)]/40"
            >
              <td class="px-4 py-2.5 font-medium">
                <div class="flex items-center gap-2">
                  <span>{{ d.device_name }}</span>
                  <span
                    v-if="d.calc_source"
                    class="rounded px-1.5 py-0.5 text-[10px] font-normal"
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
              <td class="px-4 py-2.5 text-slate-400">{{ d.home_name }} / {{ d.room_name }}</td>
              <td class="px-4 py-2.5 text-right font-mono tabular-nums">{{ d.kwh.toFixed(4) }}</td>
              <td class="px-4 py-2.5 text-right font-mono tabular-nums text-amber-500 font-medium">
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
        class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 backdrop-blur-xs p-4"
        @click.self="showTariffEditor = false"
      >
        <div class="w-full max-w-2xl obs-card shadow-2xl overflow-hidden">
          <div class="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-3.5">
            <h3 class="text-sm font-semibold">电价计费方案配置</h3>
            <div class="flex items-center gap-2">
              <button class="obs-btn" @click="openEditPlan()">
                <Plus class="h-3.5 w-3.5" /> 新建方案
              </button>
              <button class="obs-btn" @click="showTariffEditor = false">关闭</button>
            </div>
          </div>

          <div class="max-h-[75vh] overflow-y-auto p-5 space-y-4 text-xs">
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

            <div class="grid grid-cols-2 gap-3">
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
            <div v-if="planForm.mode === 'tou' || planForm.mode === 'tou_tiered'" class="space-y-2">
              <div class="flex items-center justify-between">
                <span class="font-semibold">峰平谷时段规则（支持跨午夜如 22:00 ~ 08:00）</span>
                <button
                  class="obs-btn !py-1"
                  @click="planForm.tou_rules.push({ name: 'custom', label: '平时', start: '12:00', end: '14:00', rate: 0.55 })"
                >
                  <Plus class="h-3 w-3" /> 添加时段
                </button>
              </div>
              <div
                v-for="(r, idx) in planForm.tou_rules"
                :key="idx"
                class="grid grid-cols-5 gap-2 items-center"
              >
                <input v-model="r.label" placeholder="名称" class="obs-input !text-xs" />
                <input v-model="r.start" placeholder="08:00" class="obs-input !text-xs font-mono" />
                <input v-model="r.end" placeholder="22:00" class="obs-input !text-xs font-mono" />
                <input v-model.number="r.rate" type="number" step="0.001" placeholder="元/度" class="obs-input !text-xs font-mono" />
                <button class="obs-btn text-rose-500 justify-center" @click="planForm.tou_rules.splice(idx, 1)">
                  <Trash2 class="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            <!-- Tiered Rules -->
            <div v-if="planForm.mode === 'tiered' || planForm.mode === 'tou_tiered'" class="space-y-2">
              <div class="flex items-center justify-between">
                <span class="font-semibold">阶梯加价档位</span>
                <select v-model="planForm.tier_period" class="obs-input !w-28 !py-1 !text-xs">
                  <option value="yearly">按年累计</option>
                  <option value="monthly">按月累计</option>
                </select>
              </div>
              <div v-for="(t, idx) in planForm.tiers" :key="idx" class="grid grid-cols-3 gap-2">
                <input v-model="t.label" placeholder="档位名称" class="obs-input !text-xs" />
                <input
                  v-model="t.upto_kwh"
                  type="number"
                  placeholder="上限 kWh (留空无穷)"
                  class="obs-input !text-xs font-mono"
                />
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

          <div class="flex justify-end gap-2 border-t border-[var(--border-subtle)] px-5 py-3">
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
