<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Search, Cpu, LayoutDashboard, Zap, Activity, Download, Settings, Sun, Moon, Maximize2, X } from 'lucide-vue-next'
import { useUiStore } from '@/stores/ui'
import { useRealtimeStore } from '@/stores/realtime'

const router = useRouter()
const ui = useUiStore()
const realtime = useRealtimeStore()
const query = ref('')
const inputRef = ref<HTMLInputElement | null>(null)

const pages = [
  { label: '自由看板 / Dashboards', path: '/', icon: LayoutDashboard },
  { label: '能耗与电费 / Energy & Tariff', path: '/energy', icon: Zap },
  { label: '多维对比分析 / Analytics & Compare', path: '/analytics', icon: Activity },
  { label: '状态时间轴 / State Timeline', path: '/timeline', icon: Activity },
  { label: '设备与采集管理 / Devices & Polling', path: '/devices', icon: Cpu },
  { label: '数据导出中心 / Export Center', path: '/exports', icon: Download },
  { label: '系统与账号设置 / System & Settings', path: '/settings', icon: Settings },
]

const filteredPages = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return pages
  return pages.filter((p) => p.label.toLowerCase().includes(q))
})

const filteredDevices = computed(() => {
  const q = query.value.trim().toLowerCase()
  const list = realtime.devices
  if (!q) return list.slice(0, 6)
  return list
    .filter(
      (d) =>
        d.effective_name.toLowerCase().includes(q) ||
        (d.room_name || '').toLowerCase().includes(q) ||
        d.model.toLowerCase().includes(q),
    )
    .slice(0, 8)
})

function onKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault()
    ui.commandPaletteOpen = !ui.commandPaletteOpen
  } else if (e.key === 'Escape' && ui.commandPaletteOpen) {
    ui.commandPaletteOpen = false
  }
}

watch(
  () => ui.commandPaletteOpen,
  (open) => {
    if (open) {
      query.value = ''
      setTimeout(() => inputRef.value?.focus(), 30)
    }
  },
)

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))

function goPage(path: string) {
  ui.commandPaletteOpen = false
  router.push(path)
}

function openDevice(id: string) {
  ui.commandPaletteOpen = false
  ui.openDeviceDrawer(id)
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="ui.commandPaletteOpen"
      class="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/50 backdrop-blur-xs pt-[6vh] sm:pt-[12vh] px-3 sm:px-4"
      @click.self="ui.commandPaletteOpen = false"
    >
      <div class="w-full max-w-xl obs-card shadow-2xl overflow-hidden">
        <div class="flex items-center gap-2.5 border-b border-[var(--border-subtle)] px-3.5 sm:px-4 py-3">
          <Search class="h-4 w-4 text-slate-400 shrink-0" />
          <input
            ref="inputRef"
            v-model="query"
            type="text"
            :placeholder="$t('app.searchPlaceholder')"
            class="w-full min-w-0 bg-transparent text-sm outline-none"
          />
          <kbd class="hidden sm:inline-block rounded border border-[var(--border-subtle)] px-1.5 py-0.5 text-[10px] text-slate-400 shrink-0">ESC</kbd>
          <button
            type="button"
            class="sm:hidden rounded-md p-1 text-slate-400 hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] shrink-0"
            aria-label="关闭搜索"
            @click="ui.commandPaletteOpen = false"
          >
            <X class="h-4 w-4" />
          </button>
        </div>

        <div class="max-h-[70dvh] sm:max-h-[60vh] overflow-y-auto p-2 space-y-3">
          <div v-if="filteredDevices.length">
            <div class="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-slate-400">
              设备快览 / Devices
            </div>
            <button
              v-for="d in filteredDevices"
              :key="d.id"
              class="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-[var(--bg-elevated)] transition-colors"
              @click="openDevice(d.id)"
            >
              <div class="flex items-center gap-2 min-w-0">
                <span
                  class="h-2 w-2 rounded-full shrink-0"
                  :class="d.is_online ? 'bg-emerald-500' : 'bg-rose-500'"
                />
                <span class="truncate font-medium">{{ d.effective_name }}</span>
                <span class="text-xs text-slate-400 truncate">{{ d.room_name || d.home_name }}</span>
              </div>
              <span class="hidden sm:inline font-mono text-xs text-slate-400 shrink-0">{{ d.model }}</span>
            </button>
          </div>

          <div v-if="filteredPages.length">
            <div class="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-slate-400">
              页面导航 / Pages
            </div>
            <button
              v-for="p in filteredPages"
              :key="p.path"
              class="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-[var(--bg-elevated)] transition-colors"
              @click="goPage(p.path)"
            >
              <component :is="p.icon" class="h-4 w-4 text-slate-400" />
              <span>{{ p.label }}</span>
            </button>
          </div>

          <div>
            <div class="px-2 pb-1 text-[11px] font-medium uppercase tracking-wider text-slate-400">
              快捷操作 / Actions
            </div>
            <div class="flex flex-wrap gap-1.5 px-2 pt-1">
              <button class="obs-btn" @click="ui.toggleTheme(); ui.commandPaletteOpen = false">
                <Sun v-if="ui.isDark" class="h-3.5 w-3.5" />
                <Moon v-else class="h-3.5 w-3.5" />
                切换深/浅主题
              </button>
              <button class="obs-btn" @click="ui.toggleDensity(); ui.commandPaletteOpen = false">
                切换紧凑/标准密度
              </button>
              <button class="obs-btn" @click="ui.commandPaletteOpen = false; ui.enterKiosk()">
                <Maximize2 class="h-3.5 w-3.5" />
                进入 Kiosk 大屏模式
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
