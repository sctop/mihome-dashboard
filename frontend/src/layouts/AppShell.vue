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
  MoreHorizontal,
} from 'lucide-vue-next'
import { useUiStore } from '@/stores/ui'
import { useAuthStore } from '@/stores/auth'
import {
  FRONTEND_REFRESH_PRESETS,
  formatRefreshSec,
  useFilterStore,
  type TimePreset,
} from '@/stores/filters'
import { useRealtimeStore } from '@/stores/realtime'
import { useDashboardStore } from '@/stores/dashboards'
import { usePreferencesStore } from '@/stores/preferences'
import { useToastStore } from '@/stores/toast'
import CommandPalette from '@/components/common/CommandPalette.vue'
import DeviceDrawer from '@/components/devices/DeviceDrawer.vue'

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const auth = useAuthStore()
const filters = useFilterStore()
const realtime = useRealtimeStore()
const dashboards = useDashboardStore()
const preferences = usePreferencesStore()
const toast = useToastStore()

const showCustomTime = ref(false)
const customStartInput = ref('')
const customEndInput = ref('')
const clockText = ref(new Date().toLocaleTimeString())
let clockTimer: number | null = null
let kioskRotateTimer: number | null = null
let frontendRefreshTimer: number | null = null
let lastStatusPollAt = 0

const navItems = [
  { name: 'dashboard', path: '/', labelKey: 'nav.dashboard', shortZh: '看板', shortEn: 'Home', icon: LayoutDashboard },
  { name: 'energy', path: '/energy', labelKey: 'nav.energy', shortZh: '能耗', shortEn: 'Energy', icon: Zap },
  { name: 'analytics', path: '/analytics', labelKey: 'nav.analytics', shortZh: '分析', shortEn: 'Charts', icon: TrendingUp },
  { name: 'timeline', path: '/timeline', labelKey: 'nav.timeline', shortZh: '时间轴', shortEn: 'Timeline', icon: GanttChart },
  { name: 'devices', path: '/devices', labelKey: 'nav.devices', shortZh: '设备', shortEn: 'Devices', icon: Cpu },
  { name: 'exports', path: '/exports', labelKey: 'nav.exports', shortZh: '导出', shortEn: 'Export', icon: Download },
  { name: 'settings', path: '/settings', labelKey: 'nav.settings', shortZh: '设置', shortEn: 'Settings', icon: Settings },
]

const bottomNavItems = [
  navItems[0], // dashboard
  navItems[1], // energy
  navItems[2], // analytics
  navItems[4], // devices
]

const isMoreRouteActive = computed(() =>
  ['timeline', 'exports', 'settings'].includes(String(route.name || '')),
)

const mobilePageTitle = computed(() => {
  const n = String(route.name || '')
  if (n === 'device-detail') {
    return ui.locale === 'en-US' ? 'Device Detail' : '设备详情'
  }
  const hit = navItems.find((x) => x.name === n)
  return hit ? hit.labelKey : 'app.title'
})

const isMobilePageTitleKey = computed(() => String(route.name || '') !== 'device-detail')

const showMobileFilterStrip = computed(() =>
  ['dashboard', 'energy', 'analytics', 'timeline', 'device-detail'].includes(
    String(route.name || ''),
  ),
)

const isNavActive = (name: string) =>
  route.name === name || (name === 'devices' && route.name === 'device-detail')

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

const backendPollSec = computed(() => realtime.collectorStatus.global_poll_interval_sec ?? 5)

const refreshOptions = computed(() => {
  const base = FRONTEND_REFRESH_PRESETS.map((p) => ({
    value: p.value,
    label: ui.locale === 'en-US' ? p.labelEn : p.labelZh,
  }))
  if (!base.some((o) => o.value === filters.refreshIntervalSec)) {
    base.push({
      value: filters.refreshIntervalSec,
      label: formatRefreshSec(filters.refreshIntervalSec, ui.locale),
    })
    base.sort((a, b) => a.value - b.value)
  }
  return base
})

function handleRefreshIntervalChange(val: number) {
  filters.setRefreshIntervalSec(val)
  const label = formatRefreshSec(filters.refreshIntervalSec, ui.locale)
  toast.success(
    filters.refreshIntervalSec === 0
      ? '前端已切换为「即时推送」（跟随后端 WebSocket 实时到达）'
      : `前端实时刷新已设为每 ${label}（后端采集仍保持 ${backendPollSec.value}s）`,
  )
}

function handleManualRefresh() {
  realtime.flushBufferedLive()
  realtime.fetchSystemStatus()
  lastStatusPollAt = Date.now()
  filters.triggerRefresh()
}

function setupFrontendRefreshTimer() {
  if (frontendRefreshTimer) {
    window.clearInterval(frontendRefreshTimer)
    frontendRefreshTimer = null
  }
  if (!filters.liveEnabled) return

  // When switching to instant push or resuming live, flush buffered WS data immediately
  if (filters.refreshIntervalSec === 0) {
    realtime.flushBufferedLive()
    frontendRefreshTimer = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return
      const now = Date.now()
      if (now - lastStatusPollAt >= 15000) {
        lastStatusPollAt = now
        realtime.fetchSystemStatus()
      }
      if (now - filters.lastRefreshAt >= 30000) {
        filters.triggerAutoRefresh()
      }
    }, 5000)
    return
  }

  const ms = filters.refreshIntervalSec * 1000
  frontendRefreshTimer = window.setInterval(() => {
    if (document.visibilityState !== 'visible') return
    realtime.flushBufferedLive()
    filters.triggerAutoRefresh()
    const now = Date.now()
    if (now - lastStatusPollAt >= Math.max(ms, 10000)) {
      lastStatusPollAt = now
      realtime.fetchSystemStatus()
    }
  }, ms)
}

function handleVisibilityChange() {
  if (document.visibilityState !== 'visible' || !filters.liveEnabled) return
  realtime.flushBufferedLive()
  const elapsedMs = Date.now() - filters.lastRefreshAt
  const targetMs = filters.refreshIntervalSec > 0 ? filters.refreshIntervalSec * 1000 : 15000
  if (elapsedMs >= targetMs) {
    filters.triggerAutoRefresh()
    realtime.fetchSystemStatus()
    lastStatusPollAt = Date.now()
  }
}

function applyCustomRange() {
  if (!customStartInput.value || !customEndInput.value) return
  filters.setCustomRange(customStartInput.value, customEndInput.value)
  showCustomTime.value = false
}

async function handleLogout() {
  ui.mobileMenuOpen = false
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

watch(() => route.fullPath, () => {
  ui.mobileMenuOpen = false
  showCustomTime.value = false
})
watch(() => [ui.kioskMode, ui.kioskAutoRotateSec], setupKioskCarousel)
watch(
  () => [filters.liveEnabled, filters.refreshIntervalSec],
  ([enabled], [prevEnabled]) => {
    if (enabled && prevEnabled === false) {
      realtime.flushBufferedLive()
    }
    setupFrontendRefreshTimer()
  },
)

function handleGlobalKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    if (showCustomTime.value) showCustomTime.value = false
    else if (ui.mobileMenuOpen) ui.mobileMenuOpen = false
  }
}

onMounted(async () => {
  realtime.connectWs()
  await Promise.all([
    realtime.fetchInventory().catch(() => {}),
    realtime.fetchSystemStatus().catch(() => {}),
    preferences.fetchFromServer().catch(() => {}),
  ])
  lastStatusPollAt = Date.now()
  clockTimer = window.setInterval(() => {
    clockText.value = new Date().toLocaleTimeString()
  }, 1000)
  setupFrontendRefreshTimer()
  setupKioskCarousel()
  document.addEventListener('visibilitychange', handleVisibilityChange)
  window.addEventListener('keydown', handleGlobalKeydown)
})

onUnmounted(() => {
  if (clockTimer) window.clearInterval(clockTimer)
  if (kioskRotateTimer) window.clearInterval(kioskRotateTimer)
  if (frontendRefreshTimer) window.clearInterval(frontendRefreshTimer)
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  window.removeEventListener('keydown', handleGlobalKeydown)
})
</script>

<template>
  <div class="flex h-[100dvh] w-full overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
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
          <div class="truncate text-[10px] text-slate-400 font-mono tabular-nums">
            采集 {{ backendPollSec }}s · 刷新 {{ formatRefreshSec(filters.refreshIntervalSec, ui.locale) }}
          </div>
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
            isNavActive(item.name)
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
        <div class="fixed inset-0 bg-slate-950/55 backdrop-blur-[1px]" @click="ui.mobileMenuOpen = false" />
        <div class="relative z-10 flex h-[100dvh] w-[280px] max-w-[84vw] flex-col bg-[var(--bg-surface)] border-r border-[var(--border-subtle)] p-3.5 pb-safe shadow-2xl">
          <div class="flex items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)] shrink-0">
            <div class="flex items-center gap-2.5 min-w-0">
              <div class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand text-white font-bold text-sm shadow-sm">
                M
              </div>
              <div class="min-w-0">
                <div class="truncate text-sm font-semibold">{{ $t('app.title') }}</div>
                <div class="truncate text-[10px] text-slate-400 font-mono tabular-nums">
                  采集 {{ backendPollSec }}s · 刷新 {{ formatRefreshSec(filters.refreshIntervalSec, ui.locale) }}
                </div>
              </div>
            </div>
            <button class="obs-btn !p-1.5 shrink-0" aria-label="关闭菜单" @click="ui.mobileMenuOpen = false">
              <X class="h-4 w-4" />
            </button>
          </div>

          <nav class="mt-3 flex-1 overflow-y-auto space-y-1">
            <RouterLink
              v-for="item in navItems"
              :key="item.name"
              :to="item.path"
              class="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors"
              :class="isNavActive(item.name) ? 'bg-brand/10 text-brand' : 'text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]'"
              @click="ui.mobileMenuOpen = false"
            >
              <component :is="item.icon" class="h-4 w-4 shrink-0" />
              <span class="truncate">{{ $t(item.labelKey) }}</span>
            </RouterLink>
          </nav>

          <!-- Mobile Drawer Footer: Collector Health + Quick Preferences + Logout -->
          <div class="mt-3 space-y-2.5 border-t border-[var(--border-subtle)] pt-3 shrink-0">
            <!-- Collector Health -->
            <div class="rounded-lg bg-[var(--bg-elevated)]/70 px-3 py-2 text-[11px]">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2 min-w-0">
                  <span class="h-2 w-2 rounded-full shrink-0" :class="collectorBadge.dot" />
                  <span class="font-medium truncate">{{ $t(collectorBadge.textKey) }}</span>
                </div>
                <span class="font-mono text-[10px] text-slate-400 tabular-nums shrink-0">
                  {{ realtime.collectorStatus.last_cycle_ms ?? 0 }} ms
                </span>
              </div>
              <div class="mt-1 flex items-center justify-between font-mono text-[10px] text-slate-400 tabular-nums">
                <span>{{ realtime.collectorStatus.active_metrics ?? 0 }} 活跃指标</span>
                <span>WS {{ realtime.wsConnected ? 'ON' : 'OFF' }}</span>
              </div>
            </div>

            <!-- Frontend Refresh Cadence -->
            <div class="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-2.5 py-1.5 text-xs">
              <span class="text-[11px] text-slate-400 shrink-0">前端刷新</span>
              <select
                :value="filters.refreshIntervalSec"
                class="bg-transparent font-mono text-xs outline-none cursor-pointer text-right"
                @change="handleRefreshIntervalChange(Number(($event.target as HTMLSelectElement).value))"
              >
                <option v-for="opt in refreshOptions" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </option>
              </select>
            </div>

            <!-- Quick Preference Toggles -->
            <div class="grid grid-cols-4 gap-1.5">
              <button
                class="obs-btn !px-1.5 !py-2 flex-col gap-0.5 text-[10px]"
                @click="ui.toggleTheme()"
              >
                <Sun v-if="ui.isDark" class="h-3.5 w-3.5 text-amber-400" />
                <Moon v-else class="h-3.5 w-3.5" />
                <span>{{ ui.isDark ? '浅色' : '深色' }}</span>
              </button>
              <button
                class="obs-btn !px-1.5 !py-2 flex-col gap-0.5 text-[10px]"
                @click="ui.toggleDensity()"
              >
                <Rows3 class="h-3.5 w-3.5" :class="ui.density === 'compact' ? 'text-brand' : ''" />
                <span>{{ ui.density === 'compact' ? '紧凑' : '标准' }}</span>
              </button>
              <button
                class="obs-btn !px-1.5 !py-2 flex-col gap-0.5 text-[10px]"
                @click="ui.toggleLocale()"
              >
                <Languages class="h-3.5 w-3.5" />
                <span>{{ ui.locale === 'zh-CN' ? 'EN' : '中文' }}</span>
              </button>
              <button
                class="obs-btn !px-1.5 !py-2 flex-col gap-0.5 text-[10px]"
                @click="ui.mobileMenuOpen = false; ui.enterKiosk()"
              >
                <Maximize2 class="h-3.5 w-3.5" />
                <span>Kiosk</span>
              </button>
            </div>

            <button class="obs-btn w-full justify-center !py-2 text-rose-500" @click="handleLogout">
              <LogOut class="h-4 w-4" /> {{ $t('app.logout') }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Main Column -->
    <div class="flex flex-1 flex-col min-w-0 overflow-hidden">
      <!-- Mobile Sticky Top Header (< md) -->
      <header
        v-if="!ui.kioskMode"
        class="md:hidden shrink-0 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur pt-safe"
      >
        <!-- Mobile Row 1: Menu + Page Title + Quick Actions -->
        <div class="flex h-12 items-center justify-between gap-2 px-3">
          <div class="flex items-center gap-2 min-w-0">
            <button
              class="obs-btn !p-0 h-8 w-8 shrink-0"
              aria-label="打开导航菜单"
              @click="ui.mobileMenuOpen = true"
            >
              <Menu class="h-4 w-4" />
            </button>
            <div class="min-w-0 truncate text-sm font-semibold tracking-tight">
              {{ isMobilePageTitleKey ? $t(mobilePageTitle) : mobilePageTitle }}
            </div>
          </div>

          <div class="flex items-center gap-1 shrink-0">
            <!-- Live Status & Pause/Resume Pill -->
            <button
              class="inline-flex h-8 items-center gap-1.5 rounded-lg border px-2 text-[11px] font-mono transition-colors"
              :class="
                filters.liveEnabled
                  ? 'border-emerald-500/40 bg-emerald-500/5 text-emerald-600 dark:text-emerald-400'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] text-slate-400'
              "
              :title="filters.liveEnabled ? '暂停自动刷新' : '恢复自动刷新'"
              @click="filters.toggleLive()"
            >
              <span
                class="h-1.5 w-1.5 rounded-full shrink-0"
                :class="
                  filters.liveEnabled && realtime.wsConnected
                    ? 'bg-emerald-500 animate-pulse'
                    : 'bg-slate-400'
                "
              />
              <span>{{ filters.liveEnabled ? formatRefreshSec(filters.refreshIntervalSec, ui.locale) : $t('app.paused') }}</span>
            </button>

            <button
              class="obs-btn !p-0 h-8 w-8 shrink-0"
              :title="$t('app.refresh')"
              aria-label="刷新数据"
              @click="handleManualRefresh"
            >
              <RefreshCw class="h-3.5 w-3.5" />
            </button>

            <button
              class="obs-btn !p-0 h-8 w-8 shrink-0"
              title="快速搜索"
              aria-label="快速搜索"
              @click="ui.commandPaletteOpen = true"
            >
              <Search class="h-3.5 w-3.5" />
            </button>

            <button
              class="obs-btn !p-0 h-8 w-8 shrink-0"
              title="切换深浅主题"
              aria-label="切换主题"
              @click="ui.toggleTheme()"
            >
              <Sun v-if="ui.isDark" class="h-3.5 w-3.5 text-amber-400" />
              <Moon v-else class="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <!-- Mobile Row 2: Compact Global Scope & Time Filter Strip (only on filter-driven views) -->
        <div
          v-if="showMobileFilterStrip"
          class="flex items-center gap-1.5 px-3 pb-2"
        >
          <select
            v-if="route.name !== 'device-detail'"
            :value="filters.homeId || ''"
            aria-label="筛选家庭"
            class="obs-input flex-1 min-w-0 !py-1 !px-2 !text-xs truncate"
            @change="filters.setHome(($event.target as HTMLSelectElement).value || null)"
          >
            <option value="">{{ $t('app.allHomes') }}</option>
            <option v-for="h in realtime.homes" :key="h.id" :value="h.id">
              {{ h.name }} ({{ h.region.toUpperCase() }})
            </option>
          </select>

          <select
            v-if="route.name !== 'device-detail' && availableRooms.length"
            :value="filters.roomId || ''"
            aria-label="筛选房间"
            class="obs-input flex-1 min-w-0 !py-1 !px-2 !text-xs truncate"
            @change="filters.setRoom(($event.target as HTMLSelectElement).value || null)"
          >
            <option value="">{{ $t('app.allRooms') }}</option>
            <option v-for="r in availableRooms" :key="r.id" :value="r.id">
              {{ r.name }}
            </option>
          </select>

          <span
            v-if="route.name === 'device-detail'"
            class="text-[11px] text-slate-400 shrink-0"
          >
            统计时间范围
          </span>

          <select
            :value="filters.preset"
            aria-label="选择时间范围"
            class="obs-input !w-auto shrink-0 !py-1 !px-2 !text-xs"
            :class="route.name === 'device-detail' ? 'ml-auto' : 'max-w-[104px]'"
            @change="
              ($event.target as HTMLSelectElement).value === 'custom'
                ? (showCustomTime = true)
                : filters.setPreset(($event.target as HTMLSelectElement).value as TimePreset)
            "
          >
            <option v-for="p in timePresets" :key="p" :value="p">{{ $t(`time.${p}`) }}</option>
            <option value="custom">{{ $t('time.custom') }}</option>
          </select>
        </div>
      </header>

      <!-- Desktop Sticky Top Utility Bar (>= md) -->
      <header
        v-if="!ui.kioskMode"
        class="hidden md:flex h-14 shrink-0 items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur px-3.5 lg:px-5"
      >
        <!-- Left: Home & Room Scope Switchers -->
        <div class="flex items-center gap-1.5 lg:gap-2 min-w-0 flex-1">
          <select
            :value="filters.homeId || ''"
            class="obs-input !w-auto min-w-[84px] max-w-[130px] lg:max-w-[150px] !py-1 !px-2 !text-xs truncate"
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
            class="obs-input !w-auto min-w-[78px] max-w-[115px] lg:max-w-[135px] !py-1 !px-2 !text-xs truncate"
            @change="filters.setRoom(($event.target as HTMLSelectElement).value || null)"
          >
            <option value="">{{ $t('app.allRooms') }}</option>
            <option v-for="r in availableRooms" :key="r.id" :value="r.id">
              {{ r.name }}
            </option>
          </select>
        </div>

        <!-- Center/Right: Global Time Range + Live 5s + Search + Controls -->
        <div class="flex items-center gap-1 lg:gap-1.5 shrink-0">
          <!-- Time Range Presets -->
          <div class="relative flex items-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-0.5">
            <button
              v-for="p in timePresets"
              :key="p"
              class="hidden xl:inline-block rounded-md px-2 py-1 text-[11px] font-medium transition-colors"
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
              class="xl:hidden bg-transparent px-1.5 py-0.5 text-xs outline-none"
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
              class="hidden xl:inline-block rounded-md px-2 py-1 text-[11px] font-medium"
              :class="filters.preset === 'custom' ? 'bg-[var(--bg-surface)] text-brand shadow-sm' : 'text-slate-500'"
              @click="showCustomTime = !showCustomTime"
            >
              {{ $t('time.custom') }}
            </button>

            <!-- Custom Date Popover (Desktop) -->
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

          <!-- Decoupled Frontend Live Toggle + Refresh Interval Selector -->
          <div
            class="inline-flex items-center rounded-lg border bg-[var(--bg-surface)] overflow-hidden"
            :class="filters.liveEnabled ? 'border-emerald-500/40' : 'border-[var(--border-subtle)]'"
          >
            <button
              class="inline-flex items-center gap-1.5 px-2 lg:px-2.5 py-1.5 text-xs font-medium transition-colors hover:bg-[var(--bg-elevated)]"
              :class="filters.liveEnabled ? 'text-emerald-600 dark:text-emerald-400' : 'text-[var(--text-primary)]'"
              :title="
                filters.liveEnabled
                  ? `暂停前端自动刷新（当前：${formatRefreshSec(filters.refreshIntervalSec, ui.locale)}；后端采集：${backendPollSec}s）`
                  : '恢复前端自动刷新'
              "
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
              <span class="hidden lg:inline">{{ filters.liveEnabled ? $t('app.live') : $t('app.paused') }}</span>
              <Pause v-if="filters.liveEnabled" class="h-3 w-3" />
              <Play v-else class="h-3 w-3" />
            </button>
            <select
              :value="filters.refreshIntervalSec"
              class="border-l border-[var(--border-subtle)] bg-transparent px-1.5 py-1.5 font-mono text-[11px] outline-none cursor-pointer hover:bg-[var(--bg-elevated)]"
              :title="`前端页面刷新频率（独立于后端 ${backendPollSec}s 采集周期）`"
              @change="handleRefreshIntervalChange(Number(($event.target as HTMLSelectElement).value))"
            >
              <option v-for="opt in refreshOptions" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </option>
            </select>
          </div>

          <button class="obs-btn !p-1.5" :title="$t('app.refresh')" @click="handleManualRefresh">
            <RefreshCw class="h-3.5 w-3.5" />
          </button>

          <!-- Ctrl+K Search -->
          <button
            class="flex obs-btn !p-1.5 lg:!px-2.5 text-slate-400"
            title="快速搜索 (⌘K)"
            @click="ui.commandPaletteOpen = true"
          >
            <Search class="h-3.5 w-3.5" />
            <kbd class="hidden lg:inline text-[10px] font-mono">⌘K</kbd>
          </button>

          <!-- Density Toggle -->
          <button
            class="hidden lg:inline-flex obs-btn !p-1.5"
            :title="ui.density === 'compact' ? $t('app.compact') : $t('app.comfortable')"
            @click="ui.toggleDensity()"
          >
            <Rows3 class="h-3.5 w-3.5" :class="ui.density === 'compact' ? 'text-brand' : ''" />
          </button>

          <!-- Locale Toggle -->
          <button
            class="hidden lg:inline-flex obs-btn !p-1.5"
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
            class="hidden lg:inline-flex obs-btn !p-1.5"
            :title="$t('app.kiosk')"
            @click="ui.enterKiosk()"
          >
            <Maximize2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      <!-- Mobile Custom Date Modal (< md) -->
      <Teleport to="body">
        <div
          v-if="showCustomTime"
          class="fixed inset-0 z-50 md:hidden flex items-center justify-center bg-slate-950/55 backdrop-blur-xs p-4"
          @click.self="showCustomTime = false"
        >
          <div class="w-full max-w-sm obs-card p-4 shadow-2xl space-y-3">
            <div class="flex items-center justify-between">
              <span class="text-sm font-semibold">{{ $t('time.custom') }}</span>
              <button class="obs-btn !p-1" @click="showCustomTime = false">
                <X class="h-4 w-4" />
              </button>
            </div>
            <div class="space-y-2 text-xs">
              <div>
                <label class="mb-1 block text-slate-400">开始时间</label>
                <input v-model="customStartInput" type="datetime-local" class="obs-input !text-xs" />
              </div>
              <div>
                <label class="mb-1 block text-slate-400">结束时间</label>
                <input v-model="customEndInput" type="datetime-local" class="obs-input !text-xs" />
              </div>
            </div>
            <div class="flex justify-end gap-2 pt-1">
              <button class="obs-btn" @click="showCustomTime = false">{{ $t('app.cancel') }}</button>
              <button class="obs-btn-primary" @click="applyCustomRange">{{ $t('time.apply') }}</button>
            </div>
          </div>
        </div>
      </Teleport>

      <!-- Kiosk Floating Subtle Overlay Pill -->
      <div
        v-if="ui.kioskMode"
        class="fixed right-3 sm:right-4 top-3 z-50 flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)]/85 backdrop-blur px-3 py-1.5 text-xs shadow-lg opacity-60 sm:opacity-35 hover:opacity-100 transition-opacity"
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
        <button class="ml-1 inline-flex items-center gap-1 text-brand font-medium whitespace-nowrap" @click="ui.exitKiosk()">
          <Minimize2 class="h-3.5 w-3.5" />
          {{ $t('app.exitKiosk') }}
        </button>
      </div>

      <!-- Page Viewport -->
      <main class="flex-1 overflow-y-auto overflow-x-hidden p-3 md:p-5">
        <RouterView />
      </main>

      <!-- Mobile Bottom Navigation Bar (< md) -->
      <nav
        v-if="!ui.kioskMode"
        aria-label="移动端主导航"
        class="md:hidden shrink-0 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)]/95 backdrop-blur pb-safe"
      >
        <div class="grid h-14 grid-cols-5 items-stretch">
          <RouterLink
            v-for="item in bottomNavItems"
            :key="item.name"
            :to="item.path"
            class="flex flex-col items-center justify-center gap-0.5 text-[10px] font-medium transition-colors"
            :class="isNavActive(item.name) ? 'text-brand' : 'text-slate-500 dark:text-slate-400'"
          >
            <component :is="item.icon" class="h-4 w-4" />
            <span class="truncate">{{ ui.locale === 'en-US' ? item.shortEn : item.shortZh }}</span>
          </RouterLink>
          <button
            type="button"
            class="flex flex-col items-center justify-center gap-0.5 text-[10px] font-medium transition-colors"
            :class="isMoreRouteActive || ui.mobileMenuOpen ? 'text-brand' : 'text-slate-500 dark:text-slate-400'"
            @click="ui.mobileMenuOpen = true"
          >
            <MoreHorizontal class="h-4 w-4" />
            <span>{{ ui.locale === 'en-US' ? 'More' : '更多' }}</span>
          </button>
        </div>
      </nav>
    </div>

    <!-- Global Command Palette & Device Slide-Over Drawer -->
    <CommandPalette />
    <DeviceDrawer />
  </div>
</template>
