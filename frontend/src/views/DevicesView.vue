<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  Cpu,
  Home,
  DoorOpen,
  Layers,
  Plus,
  Trash2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Search,
} from 'lucide-vue-next'
import { apiFetch } from '@/api/client'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import { useUiStore } from '@/stores/ui'
import type { DeviceMetric, MiDevice, MiHome, MiRoom, VirtualGroup } from '@/types/api'

const realtime = useRealtimeStore()
const toast = useToastStore()
const ui = useUiStore()

const activeTab = ref<'hierarchy' | 'groups'>('hierarchy')
const search = ref('')
const homeFilter = ref<string>('all')
const statusFilter = ref<'all' | 'enabled' | 'disabled'>('all')
const expandedDevices = ref<Set<string>>(new Set())
const selectedDeviceIds = ref<Set<string>>(new Set())
const bulkInterval = ref(5)
const showDisabledHomes = ref(false)

// Full management inventory (includes disabled homes & disabled devices for active accounts)
const manageHomes = ref<MiHome[]>([])
const manageDevices = ref<MiDevice[]>([])

const groups = ref<VirtualGroup[]>([])
const showGroupModal = ref(false)
const editingGroupId = ref<string | null>(null)

const groupForm = reactive({
  name: '',
  description: '',
  aggregation: 'sum' as VirtualGroup['aggregation'],
  semantic_role: 'power',
  unit: 'W',
  metric_ids: [] as number[],
})

function isEffectivelyEnabled(d: MiDevice): boolean {
  return d.enabled && d.home_enabled !== false
}

const enabledHomes = computed(() => manageHomes.value.filter((h) => h.enabled))
const disabledHomes = computed(() => manageHomes.value.filter((h) => !h.enabled))
const enabledHomeCount = computed(() => enabledHomes.value.length)
const enabledDeviceCount = computed(() => manageDevices.value.filter(isEffectivelyEnabled).length)
const disabledDeviceCount = computed(() => manageDevices.value.length - enabledDeviceCount.value)

const filteredDevices = computed(() => {
  const q = search.value.trim().toLowerCase()
  return manageDevices.value.filter((d) => {
    if (homeFilter.value !== 'all') {
      if (homeFilter.value === '__unassigned__') {
        if (d.home_id) return false
      } else if (d.home_id !== homeFilter.value) {
        return false
      }
    }
    if (statusFilter.value === 'enabled' && !isEffectivelyEnabled(d)) return false
    if (statusFilter.value === 'disabled' && isEffectivelyEnabled(d)) return false
    if (!q) return true
    return (
      d.effective_name.toLowerCase().includes(q) ||
      d.model.toLowerCase().includes(q) ||
      (d.room_name || '').toLowerCase().includes(q) ||
      (d.home_name || '').toLowerCase().includes(q)
    )
  })
})

const allFilteredSelected = computed(
  () =>
    filteredDevices.value.length > 0 &&
    filteredDevices.value.every((d) => selectedDeviceIds.value.has(d.id)),
)

const allNumericMetrics = computed(() =>
  realtime.devices.flatMap((d) =>
    d.metrics
      .filter((m) => m.value_type === 'numeric')
      .map((m) => ({
        id: m.id,
        label: `${d.effective_name} · ${m.effective_name} (${m.unit || m.semantic_role})`,
        poll_enabled: m.poll_enabled,
      })),
  ),
)

async function loadManagementInventory() {
  const res = await apiFetch<{ homes: MiHome[]; devices: MiDevice[] }>(
    '/inventory?include_disabled=true',
  )
  manageHomes.value = res.homes
  manageDevices.value = res.devices
}

async function refreshAllInventory() {
  await Promise.all([loadManagementInventory(), realtime.fetchInventory(), loadGroups()])
}

function toggleExpand(devId: string) {
  const next = new Set(expandedDevices.value)
  if (next.has(devId)) next.delete(devId)
  else next.add(devId)
  expandedDevices.value = next
}

function toggleSelectDevice(devId: string) {
  const next = new Set(selectedDeviceIds.value)
  if (next.has(devId)) next.delete(devId)
  else next.add(devId)
  selectedDeviceIds.value = next
}

function toggleSelectAllFiltered() {
  const next = new Set(selectedDeviceIds.value)
  if (allFilteredSelected.value) {
    for (const d of filteredDevices.value) next.delete(d.id)
  } else {
    for (const d of filteredDevices.value) next.add(d.id)
  }
  selectedDeviceIds.value = next
}

async function patchHome(h: MiHome, patch: Partial<MiHome>) {
  try {
    await apiFetch(`/homes/${h.id}`, { method: 'PATCH', body: JSON.stringify(patch) })
    await refreshAllInventory()
    if (typeof patch.enabled === 'boolean') {
      toast.success(
        patch.enabled
          ? `家庭「${h.name}」已启用，下属设备恢复采集与展示`
          : `家庭「${h.name}」已禁用，已停止采集并在全站隐藏`,
      )
    } else if (typeof patch.poll_enabled === 'boolean') {
      toast.success(`家庭「${h.name}」已${patch.poll_enabled ? '开启' : '暂停'}采集`)
    } else if (typeof patch.stats_enabled === 'boolean') {
      toast.success(`家庭「${h.name}」已${patch.stats_enabled ? '计入' : '移出'}全局统计`)
    } else {
      toast.success(`家庭「${h.name}」配置已更新`)
    }
  } catch (e: any) {
    toast.fromError(e, `更新家庭「${h.name}」失败`)
    await loadManagementInventory().catch(() => {})
  }
}

async function patchRoom(r: MiRoom, patch: Partial<MiRoom>) {
  try {
    await apiFetch(`/rooms/${r.id}`, { method: 'PATCH', body: JSON.stringify(patch) })
    await refreshAllInventory()
    if (typeof patch.poll_enabled === 'boolean') {
      toast.success(`房间「${r.name}」已${patch.poll_enabled ? '开启' : '暂停'}采集`)
    } else if (typeof patch.stats_enabled === 'boolean') {
      toast.success(`房间「${r.name}」已${patch.stats_enabled ? '计入' : '移出'}统计`)
    } else {
      toast.success(`房间「${r.name}」配置已更新`)
    }
  } catch (e: any) {
    toast.fromError(e, `更新房间「${r.name}」失败`)
    await loadManagementInventory().catch(() => {})
  }
}

async function patchDevice(d: MiDevice, patch: Record<string, any>) {
  try {
    await apiFetch(`/devices/${d.id}`, { method: 'PATCH', body: JSON.stringify(patch) })
    await refreshAllInventory()
    if (typeof patch.enabled === 'boolean') {
      toast.success(
        patch.enabled
          ? `设备「${d.effective_name}」已启用`
          : `设备「${d.effective_name}」已禁用，停止采集并在全站隐藏`,
      )
    } else if (typeof patch.poll_enabled === 'boolean') {
      toast.success(`设备「${d.effective_name}」已${patch.poll_enabled ? '开启' : '暂停'}采集`)
    } else if (typeof patch.stats_enabled === 'boolean') {
      toast.success(`设备「${d.effective_name}」已${patch.stats_enabled ? '计入' : '移出'}统计`)
    } else if (typeof patch.billing_enabled === 'boolean') {
      toast.success(`设备「${d.effective_name}」已${patch.billing_enabled ? '计入' : '移出'}电费核算`)
    } else if (typeof patch.poll_interval_sec === 'number') {
      toast.success(`设备「${d.effective_name}」采集周期已设为 ${patch.poll_interval_sec}s`)
    } else {
      toast.success(`设备「${d.effective_name}」配置已保存`)
    }
  } catch (e: any) {
    toast.fromError(e, `更新设备「${d.effective_name}」失败`)
    await loadManagementInventory().catch(() => {})
  }
}

async function patchMetric(m: DeviceMetric, patch: Record<string, any>) {
  try {
    await apiFetch(`/metrics/${m.id}`, { method: 'PATCH', body: JSON.stringify(patch) })
    await refreshAllInventory()
    if (typeof patch.poll_enabled === 'boolean') {
      toast.success(`属性「${m.effective_name}」已${patch.poll_enabled ? '开启' : '暂停'}采集`)
    } else if (typeof patch.stats_enabled === 'boolean') {
      toast.success(`属性「${m.effective_name}」已${patch.stats_enabled ? '计入' : '移出'}统计`)
    } else {
      toast.success(`属性「${m.effective_name}」配置已更新`)
    }
  } catch (e: any) {
    toast.fromError(e, `更新属性「${m.effective_name}」失败`)
    await loadManagementInventory().catch(() => {})
  }
}

async function applyBulk(patch: Record<string, any>) {
  if (!selectedDeviceIds.value.size) return
  const count = selectedDeviceIds.value.size
  try {
    await apiFetch('/devices/bulk-update', {
      method: 'POST',
      body: JSON.stringify({ device_ids: Array.from(selectedDeviceIds.value), ...patch }),
    })
    await refreshAllInventory()
    selectedDeviceIds.value = new Set()
    if (typeof patch.enabled === 'boolean') {
      toast.success(patch.enabled ? `已批量启用 ${count} 台设备` : `已批量禁用 ${count} 台设备`)
    } else if (typeof patch.poll_enabled === 'boolean') {
      toast.success(`已为 ${count} 台设备${patch.poll_enabled ? '开启' : '暂停'}采集`)
    } else if (typeof patch.stats_enabled === 'boolean') {
      toast.success(`已将 ${count} 台设备${patch.stats_enabled ? '计入' : '移出'}统计`)
    } else if (typeof patch.billing_enabled === 'boolean') {
      toast.success(`已将 ${count} 台设备${patch.billing_enabled ? '计入' : '移出'}电费核算`)
    } else if (typeof patch.poll_interval_sec === 'number') {
      toast.success(`已将 ${count} 台设备采集周期设为 ${patch.poll_interval_sec}s`)
    } else {
      toast.success(`已批量更新 ${count} 台设备配置`)
    }
  } catch (e: any) {
    toast.fromError(e, '批量更新设备失败')
    await loadManagementInventory().catch(() => {})
  }
}

async function loadGroups() {
  const res = await apiFetch<{ groups: VirtualGroup[] }>('/groups')
  groups.value = res.groups
}

function openGroupModal(g?: VirtualGroup) {
  if (g) {
    editingGroupId.value = g.id
    groupForm.name = g.name
    groupForm.description = g.description || ''
    groupForm.aggregation = g.aggregation
    groupForm.semantic_role = g.semantic_role
    groupForm.unit = g.unit
    groupForm.metric_ids = g.items.map((x) => x.metric_id)
  } else {
    editingGroupId.value = null
    groupForm.name = ''
    groupForm.description = ''
    groupForm.aggregation = 'sum'
    groupForm.semantic_role = 'power'
    groupForm.unit = 'W'
    groupForm.metric_ids = []
  }
  showGroupModal.value = true
}

function toggleGroupMetric(mid: number) {
  const idx = groupForm.metric_ids.indexOf(mid)
  if (idx >= 0) groupForm.metric_ids.splice(idx, 1)
  else groupForm.metric_ids.push(mid)
}

async function saveGroup() {
  if (!groupForm.name.trim()) {
    toast.warning('请输入虚拟分组名称')
    return
  }
  const payload = {
    name: groupForm.name,
    description: groupForm.description || null,
    aggregation: groupForm.aggregation,
    semantic_role: groupForm.semantic_role,
    unit: groupForm.unit,
    items: groupForm.metric_ids.map((id) => ({ metric_id: id, weight: 1.0 })),
  }
  try {
    const isEdit = Boolean(editingGroupId.value)
    if (editingGroupId.value) {
      await apiFetch(`/groups/${editingGroupId.value}`, { method: 'PUT', body: JSON.stringify(payload) })
    } else {
      await apiFetch('/groups', { method: 'POST', body: JSON.stringify(payload) })
    }
    showGroupModal.value = false
    await loadGroups()
    toast.success(isEdit ? `虚拟分组「${groupForm.name}」已更新` : `虚拟分组「${groupForm.name}」已创建`)
  } catch (e: any) {
    toast.fromError(e, '保存虚拟分组失败')
  }
}

async function deleteGroup(id: string) {
  if (!window.confirm('确认删除该虚拟聚合分组？')) return
  try {
    await apiFetch(`/groups/${id}`, { method: 'DELETE' })
    await loadGroups()
    toast.success('虚拟聚合分组已删除')
  } catch (e: any) {
    toast.fromError(e, '删除虚拟分组失败')
  }
}

onMounted(async () => {
  await refreshAllInventory()
})
</script>

<template>
  <div class="space-y-4">
    <!-- Header + Tabs -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-base font-semibold flex items-center gap-2">
          <Cpu class="h-4 w-4 text-brand" />
          家庭 / 房间 / 设备三级采集配置与虚拟分组
        </h1>
        <p class="text-xs text-slate-400">
          支持对家庭与设备一键启用/禁用（禁用后完全停止采集并在全站隐藏），并独立控制采集、统计与计费；修改后 1 秒内热重载至 Collector
        </p>
      </div>

      <div class="flex w-full sm:w-auto items-center gap-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1 text-xs">
        <button
          class="flex-1 sm:flex-none rounded-md px-2.5 sm:px-3 py-1.5 sm:py-1 font-medium whitespace-nowrap text-center"
          :class="activeTab === 'hierarchy' ? 'bg-brand text-white' : 'text-slate-500'"
          @click="activeTab = 'hierarchy'"
        >
          家庭与设备 ({{ enabledDeviceCount }}/{{ manageDevices.length }})
        </button>
        <button
          class="flex-1 sm:flex-none rounded-md px-2.5 sm:px-3 py-1.5 sm:py-1 font-medium whitespace-nowrap text-center"
          :class="activeTab === 'groups' ? 'bg-brand text-white' : 'text-slate-500'"
          @click="activeTab = 'groups'"
        >
          虚拟分组 ({{ groups.length }})
        </button>
      </div>
    </div>

    <!-- TAB 1: 3-Level Hierarchy & MIoT Property Tree -->
    <template v-if="activeTab === 'hierarchy'">
      <!-- Level 1 & 2: Homes & Rooms Matrix -->
      <div v-if="manageHomes.length" class="space-y-2.5">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs text-slate-400 px-0.5">
          <span>
            家庭列表：已启用
            <strong class="text-[var(--text-primary)] font-mono">{{ enabledHomeCount }}</strong> /
            <span class="font-mono">{{ manageHomes.length }}</span> 个
          </span>
          <span class="text-[11px]">禁用家庭会同步隐藏其下全部设备并停止采集</span>
        </div>

        <!-- Enabled Homes -->
        <div v-if="enabledHomes.length" class="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div
            v-for="h in enabledHomes"
            :key="h.id"
            class="obs-card p-3.5 sm:p-4 space-y-3 transition-opacity"
          >
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
              <div class="flex items-center gap-1.5 sm:gap-2 min-w-0">
                <Home class="h-4 w-4 shrink-0 text-brand" />
                <span class="font-semibold text-sm truncate">
                  {{ h.name }}
                </span>
                <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[10px] uppercase shrink-0">
                  {{ h.region }}
                </span>
                <span class="text-[11px] text-slate-400 font-mono whitespace-nowrap shrink-0">
                  {{ h.enabled_device_count ?? h.device_count }}/{{ h.device_count }} 设备
                </span>
              </div>

              <div class="flex flex-wrap items-center gap-2.5 text-xs">
                <label class="inline-flex items-center gap-1 cursor-pointer whitespace-nowrap">
                  <input
                    type="checkbox"
                    :checked="h.poll_enabled"
                    class="accent-brand"
                    @change="patchHome(h, { poll_enabled: !h.poll_enabled })"
                  />
                  采集
                </label>
                <label class="inline-flex items-center gap-1 cursor-pointer whitespace-nowrap">
                  <input
                    type="checkbox"
                    :checked="h.stats_enabled"
                    class="accent-brand"
                    @change="patchHome(h, { stats_enabled: !h.stats_enabled })"
                  />
                  统计
                </label>

                <!-- Home Enable / Disable Segmented Toggle -->
                <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px]">
                  <button
                    class="rounded-md px-2 py-0.5 whitespace-nowrap transition-colors bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 font-medium"
                  >
                    已启用
                  </button>
                  <button
                    class="rounded-md px-2 py-0.5 whitespace-nowrap transition-colors text-slate-400 hover:text-[var(--text-primary)]"
                    @click="patchHome(h, { enabled: false })"
                  >
                    已禁用
                  </button>
                </div>
              </div>
            </div>

            <!-- Rooms inside Enabled Home -->
            <div v-if="h.rooms.length" class="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <div
                v-for="r in h.rooms"
                :key="r.id"
                class="flex items-center justify-between rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3 py-2 text-xs"
              >
                <div class="flex items-center gap-1.5 min-w-0">
                  <DoorOpen class="h-3.5 w-3.5 text-slate-400 shrink-0" />
                  <span class="truncate font-medium">{{ r.name }}</span>
                  <span class="text-[10px] text-slate-400 shrink-0">({{ r.device_count }})</span>
                </div>
                <div class="flex items-center gap-2.5 shrink-0 text-[11px]">
                  <label class="inline-flex items-center gap-1 cursor-pointer">
                    <input
                      type="checkbox"
                      :checked="r.poll_enabled"
                      class="accent-brand"
                      @change="patchRoom(r, { poll_enabled: !r.poll_enabled })"
                    />
                    采
                  </label>
                  <label class="inline-flex items-center gap-1 cursor-pointer">
                    <input
                      type="checkbox"
                      :checked="r.stats_enabled"
                      class="accent-brand"
                      @change="patchRoom(r, { stats_enabled: !r.stats_enabled })"
                    />
                    统
                  </label>
                </div>
              </div>
            </div>
            <div v-else class="text-[11px] text-slate-400">暂无房间划分</div>
          </div>
        </div>

        <!-- Collapsible Disabled Homes Drawer (avoids ~650px of vertical scroll waste on mobile) -->
        <div v-if="disabledHomes.length" class="obs-card overflow-hidden border-dashed">
          <button
            type="button"
            class="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-xs text-slate-500 hover:bg-[var(--bg-elevated)]/40 transition-colors"
            @click="showDisabledHomes = !showDisabledHomes"
          >
            <div class="flex items-center gap-2 min-w-0">
              <ChevronDown v-if="showDisabledHomes" class="h-4 w-4 shrink-0" />
              <ChevronRight v-else class="h-4 w-4 shrink-0" />
              <span class="font-medium truncate">
                已禁用家庭 ({{ disabledHomes.length }} 个)
              </span>
              <span class="hidden sm:inline text-[11px] text-slate-400">
                已停止采集并在全站隐藏
              </span>
            </div>
            <span class="text-[11px] text-brand shrink-0 whitespace-nowrap">
              {{ showDisabledHomes ? '收起' : '展开管理' }}
            </span>
          </button>

          <div
            v-if="showDisabledHomes"
            class="grid grid-cols-1 lg:grid-cols-2 gap-2.5 border-t border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40 p-3"
          >
            <div
              v-for="h in disabledHomes"
              :key="h.id"
              class="rounded-lg border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface)]/70 p-3 space-y-2 opacity-80"
            >
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-1.5 min-w-0">
                  <Home class="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  <span class="font-semibold text-xs text-slate-400 line-through truncate">
                    {{ h.name }}
                  </span>
                  <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono text-[10px] uppercase shrink-0">
                    {{ h.region }}
                  </span>
                  <span class="text-[10px] text-slate-400 font-mono whitespace-nowrap shrink-0">
                    {{ h.device_count }} 设备
                  </span>
                </div>
                <button
                  class="obs-btn !py-1 !px-2.5 text-emerald-600 dark:text-emerald-400 shrink-0"
                  @click="patchHome(h, { enabled: true })"
                >
                  重新启用
                </button>
              </div>
              <div class="text-[11px] text-slate-400">
                该家庭及其下 {{ h.device_count }} 台设备已停止采集并在看板、图表与导出中隐藏。
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Level 3: Devices & Expandable MIoT Spec Property Tree -->
      <div class="obs-card overflow-hidden">
        <div class="flex flex-col lg:flex-row lg:flex-wrap lg:items-center justify-between gap-2.5 border-b border-[var(--border-subtle)] px-3.5 sm:px-4 py-3">
          <div class="flex flex-wrap items-center gap-2 w-full lg:w-auto">
            <div class="flex items-center gap-2 w-full sm:w-auto">
              <label class="inline-flex items-center gap-1.5 text-xs text-slate-400 cursor-pointer shrink-0 whitespace-nowrap">
                <input
                  type="checkbox"
                  :checked="allFilteredSelected"
                  class="accent-brand"
                  @change="toggleSelectAllFiltered"
                />
                全选
              </label>

              <div class="relative flex-1 sm:w-56 sm:flex-none">
                <Search class="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  v-model="search"
                  type="text"
                  placeholder="筛选设备名 / 房间 / 型号..."
                  class="obs-input !pl-8 !py-1 !text-xs"
                />
              </div>
            </div>

            <select v-model="homeFilter" class="obs-input w-full sm:!w-auto sm:max-w-[160px] !py-1 !text-xs">
              <option value="all">全部家庭</option>
              <option v-for="h in manageHomes" :key="h.id" :value="h.id">
                {{ h.name }}{{ h.enabled ? '' : ' (已禁用)' }}
              </option>
              <option value="__unassigned__">未分配家庭</option>
            </select>

            <div class="flex w-full sm:w-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px]">
              <button
                class="flex-1 sm:flex-none rounded-md px-2 py-1 sm:py-0.5 whitespace-nowrap text-center"
                :class="statusFilter === 'all' ? 'bg-[var(--bg-surface)] text-brand font-medium shadow-xs' : 'text-slate-400'"
                @click="statusFilter = 'all'"
              >
                全部 ({{ manageDevices.length }})
              </button>
              <button
                class="flex-1 sm:flex-none rounded-md px-2 py-1 sm:py-0.5 whitespace-nowrap text-center"
                :class="statusFilter === 'enabled' ? 'bg-[var(--bg-surface)] text-emerald-500 font-medium shadow-xs' : 'text-slate-400'"
                @click="statusFilter = 'enabled'"
              >
                已启用 ({{ enabledDeviceCount }})
              </button>
              <button
                class="flex-1 sm:flex-none rounded-md px-2 py-1 sm:py-0.5 whitespace-nowrap text-center"
                :class="statusFilter === 'disabled' ? 'bg-[var(--bg-surface)] text-slate-500 font-medium shadow-xs' : 'text-slate-400'"
                @click="statusFilter = 'disabled'"
              >
                已禁用 ({{ disabledDeviceCount }})
              </button>
            </div>
          </div>

          <div v-if="selectedDeviceIds.size" class="flex flex-wrap items-center gap-1.5 text-xs">
            <span class="text-brand font-medium">已选 {{ selectedDeviceIds.size }} 台:</span>
            <button class="obs-btn !py-1 text-emerald-600 dark:text-emerald-400" @click="applyBulk({ enabled: true })">
              启用设备
            </button>
            <button class="obs-btn !py-1 text-slate-500" @click="applyBulk({ enabled: false })">
              禁用设备
            </button>
            <button class="obs-btn !py-1" @click="applyBulk({ poll_enabled: true })">开启采集</button>
            <button class="obs-btn !py-1" @click="applyBulk({ poll_enabled: false })">暂停采集</button>
            <button class="obs-btn !py-1" @click="applyBulk({ stats_enabled: true })">计入统计</button>
            <button class="obs-btn !py-1" @click="applyBulk({ stats_enabled: false })">移出统计</button>
            <button class="obs-btn !py-1" @click="applyBulk({ billing_enabled: true })">计入电费</button>
            <button class="obs-btn !py-1" @click="applyBulk({ billing_enabled: false })">移出电费</button>
            <div class="flex items-center gap-1">
              <input v-model.number="bulkInterval" type="number" min="2" class="obs-input !w-14 !py-0.5 !text-xs font-mono" />
              <button class="obs-btn-primary !py-1" @click="applyBulk({ poll_interval_sec: bulkInterval })">
                设频率(s)
              </button>
            </div>
          </div>
        </div>

        <div class="divide-y divide-[var(--border-subtle)]">
          <div
            v-for="d in filteredDevices"
            :key="d.id"
            class="text-xs transition-opacity"
            :class="!isEffectivelyEnabled(d) ? 'bg-[var(--bg-canvas)]/40 opacity-70' : ''"
          >
            <!-- Device Row -->
            <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5 px-3.5 sm:px-4 py-3 hover:bg-[var(--bg-elevated)]/40">
              <div class="flex items-start sm:items-center gap-2 min-w-0">
                <input
                  type="checkbox"
                  :checked="selectedDeviceIds.has(d.id)"
                  class="accent-brand mt-0.5 sm:mt-0 shrink-0"
                  @change="toggleSelectDevice(d.id)"
                />
                <button class="text-slate-400 hover:text-brand shrink-0 mt-0.5 sm:mt-0" @click="toggleExpand(d.id)">
                  <ChevronDown v-if="expandedDevices.has(d.id)" class="h-4 w-4" />
                  <ChevronRight v-else class="h-4 w-4" />
                </button>
                <span
                  class="h-2 w-2 rounded-full shrink-0 mt-1.5 sm:mt-0"
                  :class="
                    !isEffectivelyEnabled(d)
                      ? 'bg-slate-400'
                      : d.is_online
                        ? 'bg-emerald-500'
                        : 'bg-rose-500'
                  "
                />
                <div class="min-w-0 flex-1">
                  <div class="flex flex-wrap items-center gap-1.5">
                    <span
                      class="font-semibold truncate max-w-full"
                      :class="!isEffectivelyEnabled(d) ? 'text-slate-400 line-through' : ''"
                    >
                      {{ d.effective_name }}
                    </span>
                    <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 text-[10px] text-slate-400 shrink-0">
                      {{ d.category }}
                    </span>
                    <span class="font-mono text-[10px] text-slate-400 shrink-0">{{ d.region.toUpperCase() }}</span>
                    <span
                      v-if="!d.enabled"
                      class="rounded bg-slate-500/15 px-1.5 py-0.5 text-[10px] text-slate-400 whitespace-nowrap shrink-0"
                    >
                      已禁用
                    </span>
                    <span
                      v-else-if="d.home_enabled === false"
                      class="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-500 whitespace-nowrap shrink-0"
                    >
                      所属家庭已禁用
                    </span>
                  </div>
                  <div class="mt-0.5 text-[11px] text-slate-400 break-words">
                    {{ d.home_name || '—' }} / {{ d.room_name || '未分配' }} · {{ d.model }} ·
                    活跃属性 {{ d.active_metrics_count }}/{{ d.total_metrics_count }}
                  </div>
                </div>
              </div>

              <div class="flex flex-wrap items-center justify-between lg:justify-end gap-x-3 gap-y-2 w-full lg:w-auto pt-2 lg:pt-0 border-t lg:border-t-0 border-[var(--border-subtle)]/50">
                <div v-if="isEffectivelyEnabled(d)" class="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
                  <div class="flex items-center gap-1">
                    <span class="text-slate-400">周期</span>
                    <input
                      :value="d.poll_interval_sec"
                      type="number"
                      min="2"
                      class="obs-input !w-12 sm:!w-14 !py-0.5 !px-1.5 !text-xs font-mono text-center"
                      @change="patchDevice(d, { poll_interval_sec: Number(($event.target as HTMLInputElement).value) })"
                    />
                    <span class="text-slate-400">s</span>
                  </div>

                  <label class="inline-flex items-center gap-1 cursor-pointer whitespace-nowrap">
                    <input
                      type="checkbox"
                      :checked="d.poll_enabled"
                      class="accent-brand"
                      @change="patchDevice(d, { poll_enabled: !d.poll_enabled })"
                    />
                    采集
                  </label>

                  <label class="inline-flex items-center gap-1 cursor-pointer whitespace-nowrap">
                    <input
                      type="checkbox"
                      :checked="d.stats_enabled"
                      class="accent-brand"
                      @change="patchDevice(d, { stats_enabled: !d.stats_enabled })"
                    />
                    统计
                  </label>

                  <label class="inline-flex items-center gap-1 cursor-pointer whitespace-nowrap" title="是否计入电费与耗电量核算">
                    <input
                      type="checkbox"
                      :checked="d.billing_enabled"
                      class="accent-brand"
                      @change="patchDevice(d, { billing_enabled: !d.billing_enabled })"
                    />
                    计费
                  </label>
                </div>
                <span v-else class="text-[11px] text-slate-400">
                  {{ !d.enabled ? '已停止采集并在全站隐藏' : '因所属家庭禁用而暂停' }}
                </span>

                <div class="flex items-center gap-2 shrink-0 ml-auto lg:ml-0">
                  <!-- Device Enable / Disable Segmented Toggle -->
                  <div class="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5 text-[11px]">
                    <button
                      class="rounded-md px-2 py-0.5 whitespace-nowrap transition-colors"
                      :class="
                        d.enabled
                          ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 font-medium'
                          : 'text-slate-400 hover:text-[var(--text-primary)]'
                      "
                      @click="!d.enabled && patchDevice(d, { enabled: true })"
                    >
                      已启用
                    </button>
                    <button
                      class="rounded-md px-2 py-0.5 whitespace-nowrap transition-colors"
                      :class="
                        !d.enabled
                          ? 'bg-slate-500/20 text-slate-600 dark:text-slate-300 font-medium'
                          : 'text-slate-400 hover:text-[var(--text-primary)]'
                      "
                      @click="d.enabled && patchDevice(d, { enabled: false })"
                    >
                      已禁用
                    </button>
                  </div>

                  <button
                    v-if="isEffectivelyEnabled(d)"
                    class="obs-btn !py-1 !px-2.5"
                    @click="ui.openDeviceDrawer(d.id)"
                  >
                    <ExternalLink class="h-3 w-3" /> 快览
                  </button>
                </div>
              </div>
            </div>

            <!-- Expanded MIoT Property Tree -->
            <div
              v-if="expandedDevices.has(d.id)"
              class="border-t border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 px-3 sm:px-8 py-3"
            >
              <div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2">
                <div
                  v-for="m in d.metrics"
                  :key="m.id"
                  class="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2"
                >
                  <div class="min-w-0">
                    <div class="flex items-center gap-1.5">
                      <span class="font-medium truncate">{{ m.effective_name }}</span>
                      <span class="font-mono text-[10px] text-slate-400">{{ m.siid }}.{{ m.piid }}</span>
                    </div>
                    <div class="text-[10px] text-slate-400 font-mono">
                      {{ m.semantic_role }} · {{ m.last_value_num ?? m.last_value_text ?? '—' }} {{ m.unit }}
                    </div>
                  </div>
                  <div class="flex items-center gap-2 shrink-0 text-[11px]">
                    <label class="inline-flex items-center gap-1 cursor-pointer">
                      <input
                        type="checkbox"
                        :checked="m.poll_enabled"
                        class="accent-brand"
                        @change="patchMetric(m, { poll_enabled: !m.poll_enabled })"
                      />
                      采
                    </label>
                    <label class="inline-flex items-center gap-1 cursor-pointer">
                      <input
                        type="checkbox"
                        :checked="m.stats_enabled"
                        class="accent-brand"
                        @change="patchMetric(m, { stats_enabled: !m.stats_enabled })"
                      />
                      统
                    </label>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div v-if="!filteredDevices.length" class="p-8 text-center text-xs text-slate-400">
            当前筛选条件下暂无设备
          </div>
        </div>
      </div>
    </template>

    <!-- TAB 2: Virtual Aggregation Groups -->
    <template v-else>
      <div class="flex justify-end">
        <button class="obs-btn-primary" @click="openGroupModal()">
          <Plus class="h-3.5 w-3.5" /> 创建虚拟聚合分组
        </button>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
        <div v-for="g in groups" :key="g.id" class="obs-card p-4 flex flex-col justify-between space-y-3">
          <div>
            <div class="flex items-start justify-between gap-2">
              <div class="flex items-center gap-2">
                <Layers class="h-4 w-4 text-brand" />
                <h3 class="text-sm font-semibold">{{ g.name }}</h3>
              </div>
              <span class="rounded bg-brand/10 px-1.5 py-0.5 font-mono text-[10px] uppercase text-brand">
                {{ g.aggregation }}
              </span>
            </div>
            <p v-if="g.description" class="mt-1 text-xs text-slate-400">{{ g.description }}</p>

            <div class="mt-3 font-mono text-2xl font-bold tabular-nums text-brand">
              {{ g.live_value != null ? g.live_value.toFixed(1) : '—' }}
              <span class="text-xs font-normal text-slate-400">{{ g.unit }}</span>
            </div>

            <div class="mt-3 flex flex-wrap gap-1">
              <span
                v-for="it in g.items"
                :key="it.metric_id"
                class="rounded bg-[var(--bg-elevated)] px-2 py-0.5 text-[10px]"
              >
                {{ it.device_name }} · {{ it.metric_name }}
              </span>
            </div>
          </div>

          <div class="flex justify-end gap-2 border-t border-[var(--border-subtle)] pt-2.5">
            <button class="obs-btn !py-1" @click="openGroupModal(g)">编辑</button>
            <button class="obs-btn !py-1 text-rose-500" @click="deleteGroup(g.id)">
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      <!-- Group Editor Modal -->
      <Teleport to="body">
        <div
          v-if="showGroupModal"
          class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-2 sm:p-4"
          @click.self="showGroupModal = false"
        >
          <div class="w-full max-w-lg obs-card shadow-2xl overflow-hidden text-xs flex flex-col max-h-[92dvh]">
            <div class="border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3 sm:py-3.5 font-semibold text-sm shrink-0">
              {{ editingGroupId ? '编辑虚拟聚合分组' : '新建虚拟聚合分组' }}
            </div>
            <div class="p-4 sm:p-5 space-y-3 flex-1 overflow-y-auto">
              <div>
                <label class="mb-1 block font-medium">分组名称</label>
                <input v-model="groupForm.name" placeholder="例如：书房机柜总功率" class="obs-input !text-xs" />
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <div>
                  <label class="mb-1 block font-medium">聚合算法</label>
                  <select v-model="groupForm.aggregation" class="obs-input !text-xs">
                    <option value="sum">求和 (SUM)</option>
                    <option value="avg">平均 (AVG)</option>
                    <option value="max">最大值 (MAX)</option>
                    <option value="min">最小值 (MIN)</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">语义类型</label>
                  <select v-model="groupForm.semantic_role" class="obs-input !text-xs">
                    <option value="power">功率</option>
                    <option value="energy">电量</option>
                    <option value="temperature">温度</option>
                    <option value="humidity">湿度</option>
                  </select>
                </div>
                <div>
                  <label class="mb-1 block font-medium">单位</label>
                  <input v-model="groupForm.unit" class="obs-input !text-xs" />
                </div>
              </div>
              <div>
                <label class="mb-1 block font-medium">包含的设备指标</label>
                <div class="max-h-48 overflow-y-auto rounded-lg border border-[var(--border-subtle)] p-2 space-y-1">
                  <label
                    v-for="m in allNumericMetrics"
                    :key="m.id"
                    class="flex items-center gap-2 py-0.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      :checked="groupForm.metric_ids.includes(m.id)"
                      class="accent-brand"
                      @change="toggleGroupMetric(m.id)"
                    />
                    <span class="truncate">{{ m.label }}</span>
                  </label>
                </div>
              </div>
            </div>
            <div class="flex justify-end gap-2 border-t border-[var(--border-subtle)] px-5 py-3">
              <button class="obs-btn" @click="showGroupModal = false">取消</button>
              <button class="obs-btn-primary" @click="saveGroup">保存分组</button>
            </div>
          </div>
        </div>
      </Teleport>
    </template>
  </div>
</template>
