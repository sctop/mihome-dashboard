<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ChevronDown,
  ChevronRight,
  Search,
  CheckSquare,
  Square,
  MinusSquare,
} from 'lucide-vue-next'
import { useRealtimeStore } from '@/stores/realtime'

const props = withDefaults(
  defineProps<{
    mode?: 'metrics' | 'devices'
    modelValue: Array<number | string>
    single?: boolean
    valueTypes?: string[]
    categories?: string[]
    homeId?: string | null
    roomId?: string | null
    placeholder?: string
    emptyHint?: string
  }>(),
  {
    mode: 'metrics',
    single: false,
    homeId: null,
    roomId: null,
    placeholder: '搜索设备或指标...',
    emptyHint: '留空则默认按当前范围自动全选',
  },
)

const emit = defineEmits<{
  'update:modelValue': [val: Array<number | string>]
}>()

const realtime = useRealtimeStore()
const search = ref('')
const expandedIds = ref<Set<string>>(new Set())

const filteredDeviceGroups = computed(() => {
  const q = search.value.trim().toLowerCase()
  return realtime.devices
    .filter((d) => {
      if (props.homeId && d.home_id !== props.homeId) return false
      if (props.roomId && d.room_id !== props.roomId) return false
      if (props.categories?.length && !props.categories.includes(d.category)) return false
      return true
    })
    .map((d) => {
      const metrics = d.metrics.filter((m) => {
        if (!m.poll_enabled) return false
        if (props.valueTypes?.length && !props.valueTypes.includes(m.value_type)) return false
        if (!q) return true
        return (
          d.effective_name.toLowerCase().includes(q) ||
          (d.room_name || '').toLowerCase().includes(q) ||
          (d.home_name || '').toLowerCase().includes(q) ||
          m.effective_name.toLowerCase().includes(q) ||
          m.semantic_role.toLowerCase().includes(q)
        )
      })
      const deviceMatchesQ =
        !q ||
        d.effective_name.toLowerCase().includes(q) ||
        (d.room_name || '').toLowerCase().includes(q) ||
        (d.home_name || '').toLowerCase().includes(q) ||
        d.model.toLowerCase().includes(q)
      return {
        device: d,
        metrics,
        deviceMatchesQ,
      }
    })
    .filter((g) => (props.mode === 'devices' ? g.deviceMatchesQ : g.metrics.length > 0))
})

function toggleExpand(id: string) {
  const next = new Set(expandedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expandedIds.value = next
}

function expandAll() {
  expandedIds.value = new Set(filteredDeviceGroups.value.map((g) => g.device.id))
}

function collapseAll() {
  expandedIds.value = new Set()
}

function isSelected(val: number | string): boolean {
  return props.modelValue.includes(val)
}

function toggleValue(val: number | string) {
  if (props.single) {
    emit('update:modelValue', isSelected(val) ? [] : [val])
    return
  }
  const next = [...props.modelValue]
  const idx = next.indexOf(val)
  if (idx >= 0) next.splice(idx, 1)
  else next.push(val)
  emit('update:modelValue', next)
}

function deviceMetricsState(mids: number[]): 'all' | 'some' | 'none' {
  if (!mids.length) return 'none'
  const hit = mids.filter((id) => props.modelValue.includes(id)).length
  if (hit === 0) return 'none'
  if (hit === mids.length) return 'all'
  return 'some'
}

function toggleAllDeviceMetrics(mids: number[]) {
  if (props.single) return
  const st = deviceMetricsState(mids)
  const cur = new Set(props.modelValue)
  if (st === 'all') {
    for (const id of mids) cur.delete(id)
  } else {
    for (const id of mids) cur.add(id)
  }
  emit('update:modelValue', Array.from(cur))
}

function selectAll() {
  if (props.single) return
  if (props.mode === 'devices') {
    emit(
      'update:modelValue',
      filteredDeviceGroups.value.map((g) => g.device.id),
    )
  } else {
    emit(
      'update:modelValue',
      filteredDeviceGroups.value.flatMap((g) => g.metrics.map((m) => m.id)),
    )
  }
}

function clearAll() {
  emit('update:modelValue', [])
}
</script>

<template>
  <div class="space-y-2">
    <div class="flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
      <span class="text-slate-400">
        {{ modelValue.length ? `已选 ${modelValue.length} 项` : emptyHint }}
      </span>
      <div class="flex items-center gap-1">
        <template v-if="mode === 'metrics'">
          <button type="button" class="obs-btn !py-0.5 !px-1.5 !text-[10px]" @click="expandAll">
            展开
          </button>
          <button type="button" class="obs-btn !py-0.5 !px-1.5 !text-[10px]" @click="collapseAll">
            折叠
          </button>
        </template>
        <button
          v-if="!single"
          type="button"
          class="obs-btn !py-0.5 !px-1.5 !text-[10px]"
          @click="selectAll"
        >
          全选
        </button>
        <button
          v-if="modelValue.length"
          type="button"
          class="obs-btn !py-0.5 !px-1.5 !text-[10px] text-rose-500"
          @click="clearAll"
        >
          清空
        </button>
      </div>
    </div>

    <div class="relative">
      <Search class="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
      <input
        v-model="search"
        type="text"
        :placeholder="placeholder"
        class="obs-input !pl-8 !py-1 !text-xs"
      />
    </div>

    <!-- Mode A: Device Multi-select -->
    <div
      v-if="mode === 'devices'"
      class="max-h-44 overflow-y-auto rounded-lg border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]"
    >
      <label
        v-for="g in filteredDeviceGroups"
        :key="g.device.id"
        class="flex items-center justify-between gap-2 px-3 py-1.5 hover:bg-[var(--bg-elevated)]/60 cursor-pointer text-xs"
      >
        <div class="flex items-center gap-2 min-w-0">
          <input
            type="checkbox"
            :checked="isSelected(g.device.id)"
            class="accent-brand shrink-0"
            @change="toggleValue(g.device.id)"
          />
          <span
            class="h-1.5 w-1.5 rounded-full shrink-0"
            :class="g.device.is_online ? 'bg-emerald-500' : 'bg-rose-500'"
          />
          <div class="flex flex-col sm:flex-row sm:items-center sm:gap-1.5 min-w-0">
            <span class="font-medium truncate">{{ g.device.effective_name }}</span>
            <span class="text-[10px] text-slate-400 truncate">
              {{ g.device.home_name || '—' }} / {{ g.device.room_name || '未分配' }}
            </span>
          </div>
        </div>
        <span class="rounded bg-[var(--bg-elevated)] px-1.5 py-0.5 text-[10px] text-slate-400 shrink-0">
          {{ g.device.category }}
        </span>
      </label>
      <div v-if="!filteredDeviceGroups.length" class="p-4 text-center text-[11px] text-slate-400">
        当前范围暂无匹配设备
      </div>
    </div>

    <!-- Mode B: Collapsible Device -> Metrics Accordion Tree -->
    <div
      v-else
      class="max-h-52 overflow-y-auto rounded-lg border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]"
    >
      <div v-for="g in filteredDeviceGroups" :key="g.device.id">
        <div class="flex items-center justify-between gap-2 bg-[var(--bg-canvas)]/50 px-2.5 py-1.5 hover:bg-[var(--bg-elevated)]/50">
          <div class="flex items-center gap-1.5 min-w-0">
            <button
              type="button"
              class="text-slate-400 hover:text-brand shrink-0"
              @click="toggleExpand(g.device.id)"
            >
              <ChevronDown v-if="expandedIds.has(g.device.id)" class="h-3.5 w-3.5" />
              <ChevronRight v-else class="h-3.5 w-3.5" />
            </button>
            <button
              v-if="!single"
              type="button"
              class="text-brand shrink-0"
              @click="toggleAllDeviceMetrics(g.metrics.map((m) => m.id))"
            >
              <CheckSquare
                v-if="deviceMetricsState(g.metrics.map((m) => m.id)) === 'all'"
                class="h-3.5 w-3.5"
              />
              <MinusSquare
                v-else-if="deviceMetricsState(g.metrics.map((m) => m.id)) === 'some'"
                class="h-3.5 w-3.5"
              />
              <Square v-else class="h-3.5 w-3.5 text-slate-400" />
            </button>
            <button
              type="button"
              class="flex flex-col sm:flex-row sm:items-center sm:gap-1.5 min-w-0 text-left"
              @click="toggleExpand(g.device.id)"
            >
              <span class="font-medium truncate max-w-full">{{ g.device.effective_name }}</span>
              <span class="text-[10px] text-slate-400 truncate max-w-full">{{ g.device.room_name || g.device.home_name }}</span>
            </button>
          </div>
          <span class="font-mono text-[10px] text-slate-400 shrink-0">
            {{ g.metrics.filter((m) => isSelected(m.id)).length }}/{{ g.metrics.length }}
          </span>
        </div>

        <div
          v-if="expandedIds.has(g.device.id)"
          class="grid grid-cols-1 sm:grid-cols-2 gap-1 px-3 sm:px-6 py-2 bg-[var(--bg-surface)]"
        >
          <label
            v-for="m in g.metrics"
            :key="m.id"
            class="flex items-center justify-between gap-1.5 rounded px-2 py-1 hover:bg-[var(--bg-elevated)]/60 cursor-pointer text-[11px]"
          >
            <div class="flex items-center gap-1.5 min-w-0">
              <input
                :type="single ? 'radio' : 'checkbox'"
                :checked="isSelected(m.id)"
                class="accent-brand shrink-0"
                @change="toggleValue(m.id)"
              />
              <span class="truncate">{{ m.effective_name }}</span>
            </div>
            <span class="font-mono text-[10px] text-slate-400 shrink-0">
              {{ m.unit || m.semantic_role }}
            </span>
          </label>
        </div>
      </div>

      <div v-if="!filteredDeviceGroups.length" class="p-4 text-center text-[11px] text-slate-400">
        当前范围暂无匹配指标
      </div>
    </div>
  </div>
</template>
