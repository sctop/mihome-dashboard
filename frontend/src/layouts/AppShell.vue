<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  LayoutDashboard,
  Zap,
  TrendingUp,
  GanttChart,
  Cpu,
  Download,
  Settings,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Sun,
  Moon,
  Languages,
  Maximize2,
  Minimize2,
  LogOut,
  Menu,
  X,
  Rows3,
  Pause,
  Play,
  Activity,
  RefreshCw,
} from 'lucide-vue-next'
import { useUiStore } from '@/stores/ui'
import { useAuthStore } from '@/stores/auth'
import { useFilterStore, type TimePreset } from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useDashboardStore } from '@/stores/dashboards'
import CommandPalette from '@/components/common/CommandPalette.vue'
import DeviceDrawer from '@/components/devices/DeviceDrawer.vue'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const auth = useAuthStore()
const filters = useFilterStore()
const realtime = useRealtimeStore()
const dashboards = useDashboardStore()

const showCustomTime = ref(false)
const customStartInput = ref('')
const customEndInput = ref('')
const clockText = ref(new Date().toLocaleTimeString())
let clockTimer: number | null = null
let kioskRotateTimer: number | null = null
let statusPollTimer: number | null = null

const navItems = [
  { name: 'dashboard', path: '/', labelKey: 'nav.dashboard', icon: LayoutDashboard },
  { name: 'energy', path: '/energy', labelKey: 'nav.energy', icon: Zap },
  { name: 'analytics', path: '/analytics', labelKey: 'nav.analytics', icon: TrendingUp },
  { name: 'timeline', path: '/timeline', labelKey: 'nav.timeline', icon: GanttChart },
  { name: 'devices', path: '/devices', labelKey: 'nav.devices', icon: Cpu },
  { name: 'exports', path: '/exports', labelKey: 'nav.exports', icon: Download },
  { name: 'settings', path: '/settings', labelKey: 'nav.settings', icon: Settings },
]

const timePresets: TimePreset[] = ['15m', '1h', '6h', '24h', '7d', '30d', '90d']

const availableRooms = computed(() => {
  if (!filters.homeId) {
    return realtime.homes.flatMap((h) => h.rooms)
  }
  const h = realtime.homes.find((x) => x.id === filters.homeId)
  return h ? h.rooms : []
})

const collectorBadge = computed(() => {
  const s = realtime.collectorStatus.status || 'starting'
  if (s === 'ok') return { dot: 'bg-emerald-500', textKey: 'collector.ok' }
  if (s === 'degraded') return { dot: 'bg-amber-500', textKey: 'collector.degraded' }
  if (s === 'idle') return { dot: 'bg-slate-400', textKey: 'collector.idle' }
  return { dot: 'bg-sky-500 animate-pulse', textKey: 'collector.starting' }
})

function applyCustomRange() {
  if (!customStartInput.value || !customEndInput.value) return
  filters.setCustomRange(customStartInput.value, customEndInput.value)
  showCustomTime.value = false
}

async function handleLogout() {
  realtime.disconnectWs()
  await auth.logout()
  router.push('/login')
}

function setupKioskCarousel() {
  if (kioskRotateTimer) {
    window.clearInterval(kioskRotateTimer)
    kioskRotateTimer = null
  }
  if (ui.kioskMode && ui.kioskAutoRotateSec > 0) {
    kioskRotateTimer = window.setInterval(() => {
      dashboards.rotateNextKioskView()
    }, ui.kioskAutoRotateSec * 1000)
  }
}

watch(() => [ui.kioskMode, ui.kioskAutoRotateSec], setupKioskCarousel)

onMounted(async () => {
  realtime.connectWs()
  await Promise.all([
    realtime.fetchInventory().catch(() => {}),
    realtime.fetchSystemStatus().catch(() => {}),
  ])
  clockTimer = window.setInterval(() => {
    clockText.value = new Date().toLocaleTimeString()
  }, 1000)
  statusPollTimer = window.setInterval(() => {
    if (filters.liveEnabled) {
      realtime.fetchSystemStatus()
    }
  }, 15000)
  setupKioskCarousel()
})

onUnmounted(() => {
  if (clockTimer) window.clearInterval(clockTimer)
  if (kioskRotateTimer) window.clearInterval(kioskRotateTimer)
  if (statusPollTimer) window.clearInterval(statusPollTimer)
})
</script>

<template>
  <div class="flex h-screen w-screen overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
    <!-- Desktop Left Collapsible Sidebar -->
    <aside
      v-if="!ui.kioskMode"
      class="hidden md:flex flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] transition-all duration-200 shrink-0"
      :class="ui.sidebarCollapsed ? 'w-[60px]' : 'w-[224px]'"
    >
      <!-- Brand -->
      <div class="flex h-14 items-center gap-2.5 border-b border-[var(--border-subtle)] px-3.5">
        <div class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand text-white font-bold text-sm shadow-sm">
          M
        </div>
        <div v-if="!ui.sidebarCollapsed" class="min-w-0">
          <div class="truncate text-sm font-semibold tracking-tight">{{ $t('app.title') }}</div>
          <div class="truncate text-[10px] text-slate-400">5s Telemetry · TSDB</div>
        </div>
      </div>

      <!-- Nav links -->
      <nav class="flex-1 overflow-y-auto p-2 space-y-1">
        <RouterLink
          v-for="item in navItems"
          :key="item.name"
          :to="item.path"
          class="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium transition-colors"
          :class="
            route.name === item.name
              ? 'bg-brand/10 text-brand'
              : 'text-slate-600 dark:text-slate-300 hover:bg-[var(--bg-elevated)]'
          "
          :title="ui.sidebarCollapsed ? $t(item.labelKey) : undefined"
        >
          <component :is="item.icon" class="h-4 w-4 shrink-0" />
          <span v-if="!ui.sidebarCollapsed" class="truncate">{{ $t(item.labelKey) }}</span>
        </RouterLink>
      </nav>

      <!-- Bottom Collector Health & Collapse -->
      <div class="border-t border-[var(--border-subtle)] p-2 space-y-2">
        <div
          class="rounded-lg bg-[var(--bg-elevated)]/70 p-2 text-[11px]"
          :class="ui.sidebarCollapsed ? 'flex justify-center' : ''"
          :title="`${$t(collectorBadge.textKey)} · ${realtime.collectorStatus.last_cycle_ms ?? 0}ms`"
        >
          <div class="flex items-center gap-2">
            <span class="h-2 w-2 rounded-full shrink-0" :class="collectorBadge.dot" />
            <span v-if="!ui.sidebarCollapsed" class="font-medium truncate">
              {{ $t(collectorBadge.textKey) }}
            </span>
          </div>
          <div
            v-if="!ui.sidebarCollapsed"
            class="mt-1 flex items-center justify-between font-mono text-[10px] text-slate-400 tabular-nums"
          >
            <span>{{ realtime.collectorStatus.active_metrics ?? 0 }} 指标</span>
            <span>{{ realtime.collectorStatus.last_cycle_ms ?? 0 }} ms</span>
          </div>
        </div>

        <div class="flex items-center justify-between gap-1">
          <button
            class="flex flex-1 items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs text-slate-500 hover:bg-[var(--bg-elevated)]"
            @click="ui.toggleSidebar()"
          >
            <PanelLeftOpen v-if="ui.sidebarCollapsed" class="h-4 w-4" />
            <PanelLeftClose v-else class="h-4 w-4" />
            <span v-if="!ui.sidebarCollapsed">{{ $t('app.collapseNav') }}</span>
          </button>
          <button
            v-if="!ui.sidebarCollapsed"
            class="rounded-lg p-1.5 text-slate-400 hover:bg-rose-500/10 hover:text-rose-500"
            :title="$t('app.logout')"
            @click="handleLogout"
          >
            <LogOut class="h-4 w-4" />
          </button>
        </div>
      </div>
    </aside>

    <!-- Mobile Navigation Drawer -->
    <Teleport to="body">
      <div
        v-if="ui.mobileMenuOpen && !ui.kioskMode"
        class="fixed inset-0 z-50 md:hidden flex"
      >
        <div class="fixed inset-0 bg-slate-950/50" @click="ui.mobileMenuOpen = false" />
        <div class="relative z-10 flex w-64 flex-col bg-[var(--bg-surface)] border-r border-[var(--border-subtle)] p-3">
          <div class="flex items-center justify-between pb-3 border-b border-[var(--border-subtle)]">
            <span class="font-semibold text-sm">{{ $t('app.title') }}</span>
            <button class="obs-btn !p-1" @click="ui.mobileMenuOpen = false">
              <X class="h-4 w-4" />
            </button>
          </div>
          <nav class="mt-3 flex-1 space-y-1">
            <RouterLink
              v-for="item in navItems"
              :key="item.name"
              :to="item.path"
              class="flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm font-medium"
              :class="route.name === item.name ? 'bg-brand/10 text-brand' : 'hover:bg-[var(--bg-elevated)]'"
              @click="ui.mobileMenuOpen = false"
            >
              <component :is="item.icon" class="h-4 w-4" />
              {{ $t(item.labelKey) }}
            </RouterLink>
          </nav>
          <button class="obs-btn w-full justify-center text-rose-500" @click="handleLogout">
            <LogOut class="h-4 w-4" /> {{ $t('app.logout') }}
          </button>
        </div>
      </div>
    </Teleport>

    <!-- Main Column -->
    <div class="flex flex-1 flex-col min-w-0 overflow-hidden">
      <!-- Sticky Top Utility Bar -->
      <header
        v-if="!ui.kioskMode"
        class="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur px-3 md:px-5"
      >
        <!-- Left: Mobile hamburger + Home & Room Scope Switchers -->
        <div class="flex items-center gap-2 min-w-0">
          <button class="obs-btn md:hidden !p-1.5" @click="ui.mobileMenuOpen = true">
            <Menu class="h-4 w-4" />
          </button>

          <select
            :value="filters.homeId || ''"
            class="obs-input !w-auto max-w-[145px] !py-1 !text-xs"
            @change="filters.setHome(($event.target as HTMLSelectElement).value || null)"
          >
            <option value="">{{ $t('app.allHomes') }}</option>
            <option v-for="h in realtime.homes" :key="h.id" :value="h.id">
              {{ h.name }} ({{ h.region.toUpperCase() }})
            </option>
          </select>

          <select
            v-if="availableRooms.length"
            :value="filters.roomId || ''"
            class="hidden sm:block obs-input !w-auto max-w-[130px] !py-1 !text-xs"
            @change="filters.setRoom(($event.target as HTMLSelectElement).value || null)"
          >
            <option value="">{{ $t('app.allRooms') }}</option>
            <option v-for="r in availableRooms" :key="r.id" :value="r.id">
              {{ r.name }}
            </option>
          </select>
        </div>

        <!-- Center/Right: Global Time Range + Live 5s + Search + Controls -->
        <div class="flex items-center gap-1.5 shrink-0">
          <!-- Time Range Presets -->
          <div class="relative flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5">
            <button
              v-for="p in timePresets"
              :key="p"
              class="hidden lg:inline-block rounded-md px-2 py-1 text-[11px] font-medium transition-colors"
              :class="
                filters.preset === p
                  ? 'bg-[var(--bg-surface)] text-brand shadow-sm'
                  : 'text-slate-500 hover:text-[var(--text-primary)]'
              "
              @click="filters.setPreset(p)"
            >
              {{ p }}
            </button>
            <select
              :value="filters.preset"
              class="lg:hidden bg-transparent px-1.5 py-0.5 text-xs outline-none"
              @change="
                ($event.target as HTMLSelectElement).value === 'custom'
                  ? (showCustomTime = true)
                  : filters.setPreset(($event.target as HTMLSelectElement).value as TimePreset)
              "
            >
              <option v-for="p in timePresets" :key="p" :value="p">{{ $t(`time.${p}`) }}</option>
              <option value="custom">{{ $t('time.custom') }}</option>
            </select>
            <button
              class="hidden lg:inline-block rounded-md px-2 py-1 text-[11px] font-medium"
              :class="filters.preset === 'custom' ? 'bg-[var(--bg-surface)] text-brand shadow-sm' : 'text-slate-500'"
              @click="showCustomTime = !showCustomTime"
            >
              {{ $t('time.custom') }}
            </button>

            <!-- Custom Date Popover -->
            <div
              v-if="showCustomTime"
              class="absolute right-0 top-10 z-40 w-72 obs-card p-3 shadow-xl space-y-2.5"
            >
              <div class="text-xs font-semibold">{{ $t('time.custom') }}</div>
              <div class="space-y-1.5 text-xs">
                <label class="block text-slate-400">开始时间</label>
                <input v-model="customStartInput" type="datetime-local" class="obs-input !text-xs" />
                <label class="block text-slate-400">结束时间</label>
                <input v-model="customEndInput" type="datetime-local" class="obs-input !text-xs" />
              </div>
              <div class="flex justify-end gap-1.5 pt-1">
                <button class="obs-btn" @click="showCustomTime = false">{{ $t('app.cancel') }}</button>
                <button class="obs-btn-primary" @click="applyCustomRange">{{ $t('time.apply') }}</button>
              </div>
            </div>
          </div>

          <!-- Live 5s Toggle -->
          <button
            class="obs-btn !px-2.5"
            :class="filters.liveEnabled ? '!border-emerald-500/40 text-emerald-600 dark:text-emerald-400' : ''"
            @click="filters.toggleLive()"
          >
            <span
              class="h-2 w-2 rounded-full"
              :class="
                filters.liveEnabled && realtime.wsConnected
                  ? 'bg-emerald-500 animate-pulse'
                  : 'bg-slate-400'
              "
            />
            <span class="hidden sm:inline">{{ filters.liveEnabled ? $t('app.live') : $t('app.paused') }}</span>
            <Pause v-if="filters.liveEnabled" class="h-3 w-3" />
            <Play v-else class="h-3 w-3" />
          </button>

          <button class="obs-btn !p-1.5" :title="$t('app.refresh')" @click="filters.triggerRefresh()">
            <RefreshCw class="h-3.5 w-3.5" />
          </button>

          <!-- Ctrl+K Search -->
          <button
            class="hidden md:flex obs-btn !px-2.5 text-slate-400"
            @click="ui.commandPaletteOpen = true"
          >
            <Search class="h-3.5 w-3.5" />
            <kbd class="text-[10px] font-mono">⌘K</kbd>
          </button>

          <!-- Density Toggle -->
          <button
            class="hidden sm:inline-flex obs-btn !p-1.5"
            :title="ui.density === 'compact' ? $t('app.compact') : $t('app.comfortable')"
            @click="ui.toggleDensity()"
          >
            <Rows3 class="h-3.5 w-3.5" :class="ui.density === 'compact' ? 'text-brand' : ''" />
          </button>

          <!-- Locale Toggle -->
          <button
            class="hidden sm:inline-flex obs-btn !p-1.5"
            :title="ui.locale"
            @click="ui.toggleLocale()"
          >
            <Languages class="h-3.5 w-3.5" />
          </button>

          <!-- Theme Toggle -->
          <button class="obs-btn !p-1.5" @click="ui.toggleTheme()">
            <Sun v-if="ui.isDark" class="h-3.5 w-3.5 text-amber-400" />
            <Moon v-else class="h-3.5 w-3.5" />
          </button>

          <!-- Kiosk Mode -->
          <button
            class="hidden md:inline-flex obs-btn !p-1.5"
            :title="$t('app.kiosk')"
            @click="ui.enterKiosk()"
          >
            <Maximize2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      <!-- Kiosk Floating Subtle Overlay Pill -->
      <div
        v-if="ui.kioskMode"
        class="fixed right-4 top-3 z-50 flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)]/85 backdrop-blur px-3 py-1.5 text-xs shadow-lg opacity-35 hover:opacity-100 transition-opacity"
      >
        <span class="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
        <span class="font-mono tabular-nums">{{ clockText }}</span>
        <select
          :value="ui.kioskAutoRotateSec"
          class="bg-transparent text-[11px] outline-none border-l border-[var(--border-subtle)] pl-2"
          @change="ui.setKioskRotate(Number(($event.target as HTMLSelectElement).value))"
        >
          <option :value="0">不轮播</option>
          <option :value="15">15s 轮播</option>
          <option :value="30">30s 轮播</option>
          <option :value="60">60s 轮播</option>
        </select>
        <button class="ml-1 inline-flex items-center gap-1 text-brand font-medium" @click="ui.exitKiosk()">
          <Minimize2 class="h-3.5 w-3.5" />
          {{ $t('app.exitKiosk') }}
        </button>
      </div>

      <!-- Page Viewport -->
      <main class="flex-1 overflow-y-auto p-3 md:p-5">
        <RouterView />
      </main>
    </div>

    <!-- Global Command Palette & Device Slide-Over Drawer -->
    <CommandPalette />
    <DeviceDrawer />
  </div>
</template>
