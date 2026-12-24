<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { GridLayout, GridItem } from 'grid-layout-plus'
import {
  Plus,
  Pencil,
  Check,
  RotateCcw,
  Trash2,
  Sparkles,
  Settings,
  Maximize2,
} from 'lucide-vue-next'
import { apiFetch, buildQuery } from '@/api/client'
import { useDashboardStore } from '@/stores/dashboards'
import { useFilterStore } from '@/stores/filters'
import { usePreferencesStore } from '@/stores/preferences'
import { useRealtimeStore } from '@/stores/realtime'
import { useToastStore } from '@/stores/toast'
import { useUiStore } from '@/stores/ui'
import { useViewport } from '@/composables/useViewport'
import DashboardWidgetCard from '@/components/widgets/DashboardWidgetCard.vue'
import WidgetConfigModal from '@/components/widgets/WidgetConfigModal.vue'
import type { DashboardWidget } from '@/types/api'

const router = useRouter()
const dashboards = useDashboardStore()
const filters = useFilterStore()
const prefs = usePreferencesStore()
const realtime = useRealtimeStore()
const toast = useToastStore()
const ui = useUiStore()

const DESKTOP_BREAKPOINTS = { lg: 900, md: 680, sm: 440, xs: 320, xxs: 0 }
const DESKTOP_COLS = { lg: 12, md: 12, sm: 6, xs: 1, xxs: 1 }

function cloneWidgets(items: DashboardWidget[]): DashboardWidget[] {
  return JSON.parse(JSON.stringify(items || []))
}

// Canonical 12-column layout (source of truth; never mutated by GridLayout responsive clamping)
const localLayout = ref<DashboardWidget[]>([])
// Ephemeral display copy bound to GridLayout on desktop viewports (>= 768px)
const gridLayoutItems = ref<DashboardWidget[]>([])
const gridResetNonce = ref(0)
const activeBreakpoint = ref<keyof typeof DESKTOP_COLS>('lg')
const overviewSummary = ref<any>(null)
const widgetModalOpen = ref(false)
const editingWidget = ref<DashboardWidget | null>(null)
const creatingTab = ref(false)
const newTabName = ref('')
const { isMobile: isMobileViewport } = useViewport()
const demoLoading = ref(false)
const dashboardsLoading = ref(dashboards.views.length === 0)

const activeDesktopCols = computed(() => DESKTOP_COLS[activeBreakpoint.value] ?? 12)
const canDrag = computed(
  () =>
    dashboards.editMode &&
    !isMobileViewport.value &&
    activeDesktopCols.value === 12 &&
    !ui.kioskMode,
)

const gridGap = computed(() => (ui.density === 'compact' ? [8, 8] : [14, 14]))

const mobileOrderedLayout = computed(() =>
  [...localLayout.value].sort((a, b) => a.y - b.y || a.x - b.x),
)

function resetDesktopGridFromCanonical(bumpKey = false) {
  gridLayoutItems.value = cloneWidgets(localLayout.value)
  if (bumpKey) gridResetNonce.value++
}

function handleBreakpointChanged(newBreakpoint: string) {
  if (newBreakpoint in DESKTOP_COLS) {
    activeBreakpoint.value = newBreakpoint as keyof typeof DESKTOP_COLS
  }
}

// Only persist user-driven drag/resize coordinates back to canonical 12-col layout
async function syncDesktopGridToCanonical() {
  if (!dashboards.editMode || isMobileViewport.value || activeDesktopCols.value !== 12) return
  await nextTick()
  const posById = new Map(gridLayoutItems.value.map((it) => [it.i, it]))
  localLayout.value = localLayout.value.map((w) => {
    const pos = posById.get(w.i)
    if (!pos) return w
    return { ...w, x: pos.x, y: pos.y, w: pos.w, h: pos.h }
  })
}

async function handleWidgetMove(id: string, delta: -1 | 1) {
  const ordered = [...mobileOrderedLayout.value]
  const idx = ordered.findIndex((w) => w.i === id)
  const targetIdx = idx + delta
  if (idx < 0 || targetIdx < 0 || targetIdx >= ordered.length) return
  const [moved] = ordered.splice(idx, 1)
  ordered.splice(targetIdx, 0, moved)
  // Reassign sequential y coordinates preserving each widget's height
  let curY = 0
  const yMap = new Map<string, number>()
  for (const w of ordered) {
    yMap.set(w.i, curY)
    curY += Math.max(1, w.h || 3)
  }
  localLayout.value = localLayout.value.map((w) => ({
    ...w,
    y: yMap.get(w.i) ?? w.y,
  }))
  resetDesktopGridFromCanonical(true)
  if (dashboards.activeView) {
    try {
      await dashboards.saveLayout(dashboards.activeView.id, localLayout.value)
    } catch (e: any) {
      toast.fromError(e, '更新组件顺序失败')
    }
  }
}

async function fetchOverviewSummary() {
  try {
    const q = buildQuery({
      home_id: filters.homeId,
      room_id: filters.roomId,
    })
    overviewSummary.value = await apiFetch(`/metrics/overview-summary${q}`)
  } catch {
    // Ignore transient errors
  }
}

watch(
  () => dashboards.activeView,
  (view) => {
    localLayout.value = view ? cloneWidgets(view.layout_json || []) : []
    activeBreakpoint.value = 'lg'
    resetDesktopGridFromCanonical(true)
  },
  { immediate: true },
)

// Whenever transitioning back from mobile stack to desktop GridLayout,
// synchronously seed GridLayout with a pristine clone of the canonical 12-col layout
watch(
  isMobileViewport,
  (mobile) => {
    if (!mobile) {
      activeBreakpoint.value = 'lg'
      resetDesktopGridFromCanonical(true)
    }
  },
  { flush: 'sync' },
)

watch(() => [filters.homeId, filters.roomId, filters.refreshTick], fetchOverviewSummary)

async function toggleEditMode() {
  if (dashboards.editMode && dashboards.activeView) {
    await syncDesktopGridToCanonical()
    try {
      await dashboards.saveLayout(dashboards.activeView.id, localLayout.value)
      dashboards.editMode = false
      toast.success('看板布局已保存')
    } catch (e: any) {
      toast.fromError(e, '保存看板布局失败')
    }
  } else {
    dashboards.editMode = true
  }
}

function openAddWidget() {
  editingWidget.value = null
  widgetModalOpen.value = true
}

function openConfigureWidget(w: DashboardWidget) {
  editingWidget.value = w
  widgetModalOpen.value = true
}

async function handleWidgetSave(widget: DashboardWidget) {
  const idx = localLayout.value.findIndex((x) => x.i === widget.i)
  const isEdit = idx >= 0
  if (isEdit) {
    localLayout.value[idx] = widget
  } else {
    // Place at bottom neatly
    const maxY = localLayout.value.reduce((acc, item) => Math.max(acc, item.y + item.h), 0)
    localLayout.value.push({ ...widget, y: maxY })
  }
  resetDesktopGridFromCanonical(true)
  widgetModalOpen.value = false
  if (dashboards.activeView) {
    try {
      await dashboards.saveLayout(dashboards.activeView.id, localLayout.value)
      toast.success(isEdit ? `组件「${widget.title}」已更新` : `已添加组件「${widget.title}」`)
    } catch (e: any) {
      toast.fromError(e, '保存看板组件失败')
    }
  }
}

async function handleWidgetDuplicate(widget: DashboardWidget) {
  const maxY = localLayout.value.reduce((acc, item) => Math.max(acc, item.y + item.h), 0)
  const copy: DashboardWidget = {
    ...JSON.parse(JSON.stringify(widget)),
    i: `w-${Date.now().toString(36)}`,
    y: maxY,
    title: `${widget.title} (副本)`,
  }
  localLayout.value.push(copy)
  resetDesktopGridFromCanonical(true)
  if (dashboards.activeView) {
    try {
      await dashboards.saveLayout(dashboards.activeView.id, localLayout.value)
      toast.success(`已复制组件「${widget.title}」`)
    } catch (e: any) {
      toast.fromError(e, '复制组件失败')
    }
  }
}

async function handleWidgetRemove(id: string) {
  localLayout.value = localLayout.value.filter((x) => x.i !== id)
  resetDesktopGridFromCanonical(true)
  if (dashboards.activeView) {
    const viewId = dashboards.activeView.id
    try {
      await dashboards.saveLayout(viewId, localLayout.value)
      prefs.clearChartLegend(`dashboard:${viewId}:${id}`)
      toast.success('组件已移除并保存布局')
    } catch (e: any) {
      toast.fromError(e, '移除组件失败')
    }
  }
}

async function handleResetDefault() {
  if (!dashboards.activeView) return
  if (!window.confirm('确认将当前看板恢复为开箱默认模板吗？')) return
  const viewId = dashboards.activeView.id
  try {
    await dashboards.resetDefault(viewId)
    prefs.clearChartLegendsByPrefix(`dashboard:${viewId}:`)
    toast.success('已恢复为默认看板模板')
  } catch (e: any) {
    toast.fromError(e, '恢复默认模板失败')
  }
}

async function handleCreateTab() {
  const name = newTabName.value.trim()
  if (!name) return
  try {
    await dashboards.createView(name)
    newTabName.value = ''
    creatingTab.value = false
    dashboards.editMode = true
    toast.success(`已创建看板页签「${name}」`)
  } catch (e: any) {
    toast.fromError(e, '创建看板失败')
  }
}

async function handleDeleteActiveTab() {
  if (!dashboards.activeView || dashboards.views.length <= 1) return
  const viewId = dashboards.activeView.id
  const viewName = dashboards.activeView.name
  if (!window.confirm(`确认删除看板页签「${viewName}」？`)) return
  try {
    await dashboards.deleteView(viewId)
    prefs.clearChartLegendsByPrefix(`dashboard:${viewId}:`)
    dashboards.editMode = false
    toast.success(`已删除看板页签「${viewName}」`)
  } catch (e: any) {
    toast.fromError(e, '删除看板失败')
  }
}

async function enableDemoPreview() {
  demoLoading.value = true
  try {
    await apiFetch('/accounts/demo', { method: 'POST' })
    await Promise.all([realtime.fetchInventory(), fetchOverviewSummary()])
    filters.triggerRefresh()
    toast.success('演示账号与历史数据已生成')
  } catch (e: any) {
    toast.fromError(e, '生成演示数据失败')
  } finally {
    demoLoading.value = false
  }
}

onMounted(async () => {
  prefs.ensureLoaded()
  try {
    await Promise.all([dashboards.fetchDashboards(), fetchOverviewSummary()])
  } finally {
    dashboardsLoading.value = false
  }
})
</script>

<template>
  <div class="space-y-3">
    <!-- Onboarding Banner when no devices bound yet -->
    <div
      v-if="realtime.inventoryLoaded && realtime.devices.length === 0 && !ui.kioskMode"
      class="obs-card border-brand/40 bg-brand/5 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
    >
      <div class="space-y-1">
        <div class="flex items-center gap-2 text-sm font-semibold text-brand">
          <Sparkles class="h-4 w-4" />
          尚未绑定小米账号或设备
        </div>
        <p class="text-xs text-slate-500 dark:text-slate-400">
          前往「系统与账号设置」通过小米官方 OAuth2、扫码或密码登录绑定你的米家账号（支持中国区/国际区自动检测）；或者一键载入多区域演示设备立即体验实时 5s 监控与电费看板。
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <button class="obs-btn" :disabled="demoLoading" @click="enableDemoPreview">
          <Sparkles class="h-3.5 w-3.5 text-brand" />
          {{ demoLoading ? '正在生成演示数据...' : '一键体验演示数据' }}
        </button>
        <button class="obs-btn-primary" @click="router.push('/settings')">
          <Settings class="h-3.5 w-3.5" />
          绑定小米账号
        </button>
      </div>
    </div>

    <!-- Dashboard Tabs & Canvas Controls Bar -->
    <div
      v-if="!ui.kioskMode"
      class="flex flex-col sm:flex-row sm:flex-wrap sm:items-center justify-between gap-2"
    >
      <!-- Multi-View Tabs -->
      <div class="flex items-center gap-1 sm:gap-1.5 overflow-x-auto no-scrollbar pb-0.5 min-w-0">
        <button
          v-for="view in dashboards.views"
          :key="view.id"
          class="rounded-lg border px-2.5 sm:px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0"
          :class="
            dashboards.activeViewId === view.id
              ? 'border-brand/50 bg-brand/10 text-brand'
              : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] text-slate-600 dark:text-slate-300 hover:bg-[var(--bg-elevated)]'
          "
          @click="dashboards.setActiveView(view.id)"
        >
          {{ view.name }}
        </button>

        <div v-if="creatingTab" class="flex items-center gap-1 shrink-0">
          <input
            v-model="newTabName"
            type="text"
            placeholder="看板名称"
            class="obs-input !w-28 sm:!w-32 !py-1 !text-xs"
            @keyup.enter="handleCreateTab"
          />
          <button class="obs-btn-primary !py-1 !px-2" @click="handleCreateTab">
            <Check class="h-3.5 w-3.5" />
          </button>
          <button class="obs-btn !py-1 !px-2" @click="creatingTab = false">取消</button>
        </div>
        <button
          v-else
          class="obs-btn !px-2.5 sm:!px-3 !py-1.5 border-dashed text-slate-400 hover:text-brand shrink-0 whitespace-nowrap"
          @click="creatingTab = true"
        >
          <Plus class="h-3.5 w-3.5" />
          {{ $t('app.newTab') }}
        </button>
      </div>

      <!-- Canvas Edit Controls -->
      <div class="flex flex-wrap items-center gap-1.5">
        <template v-if="dashboards.editMode">
          <button class="obs-btn" @click="openAddWidget">
            <Plus class="h-3.5 w-3.5 text-brand" />
            {{ $t('app.addWidget') }}
          </button>
          <button class="obs-btn" @click="handleResetDefault">
            <RotateCcw class="h-3.5 w-3.5" />
            <span class="hidden sm:inline">{{ $t('app.resetTemplate') }}</span>
            <span class="sm:hidden">恢复默认</span>
          </button>
          <button
            v-if="dashboards.views.length > 1"
            class="obs-btn text-rose-500 hover:bg-rose-500/10"
            title="删除当前看板"
            @click="handleDeleteActiveTab"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </template>

        <button
          :class="dashboards.editMode ? 'obs-btn-primary' : 'obs-btn'"
          @click="toggleEditMode"
        >
          <Check v-if="dashboards.editMode" class="h-3.5 w-3.5" />
          <Pencil v-else class="h-3.5 w-3.5" />
          {{ dashboards.editMode ? $t('app.lockLayout') : $t('app.editLayout') }}
        </button>

        <button class="obs-btn hidden lg:inline-flex" @click="ui.enterKiosk(30)">
          <Maximize2 class="h-3.5 w-3.5" />
          {{ $t('app.kiosk') }}
        </button>
      </div>
    </div>

    <!-- Mobile Responsive Stack Layout (< 768px): zero hydration overflow, natural heights -->
    <div v-if="localLayout.length && isMobileViewport" class="flex flex-col gap-3">
      <DashboardWidgetCard
        v-for="(item, idx) in mobileOrderedLayout"
        :key="item.i"
        :widget="item"
        :view-id="dashboards.activeView?.id"
        :edit-mode="dashboards.editMode"
        :overview-summary="overviewSummary"
        :mobile-stack="true"
        :can-move-up="idx > 0"
        :can-move-down="idx < mobileOrderedLayout.length - 1"
        @configure="openConfigureWidget"
        @duplicate="handleWidgetDuplicate"
        @remove="handleWidgetRemove"
        @move-up="handleWidgetMove(item.i, -1)"
        @move-down="handleWidgetMove(item.i, 1)"
      />
    </div>

    <!-- Desktop Freeform Drag & Resize Grid Canvas (>= 768px) -->
    <div v-else-if="localLayout.length" class="-mx-1">
      <GridLayout
        :key="`${dashboards.activeViewId || 'default'}-${gridResetNonce}`"
        v-model:layout="gridLayoutItems"
        :col-num="12"
        :row-height="36"
        :margin="gridGap"
        :is-draggable="canDrag"
        :is-resizable="canDrag"
        :responsive="true"
        :breakpoints="DESKTOP_BREAKPOINTS"
        :cols="DESKTOP_COLS"
        :vertical-compact="true"
        :use-css-transforms="true"
        @breakpoint-changed="handleBreakpointChanged"
      >
        <GridItem
          v-for="item in gridLayoutItems"
          :key="item.i"
          :i="item.i"
          :x="item.x"
          :y="item.y"
          :w="item.w"
          :h="item.h"
          :min-w="Math.min(2, activeDesktopCols)"
          :min-h="2"
          drag-allow-from=".widget-drag-handle"
          @moved="syncDesktopGridToCanonical"
          @resized="syncDesktopGridToCanonical"
        >
          <DashboardWidgetCard
            :widget="item"
            :view-id="dashboards.activeView?.id"
            :edit-mode="dashboards.editMode"
            :overview-summary="overviewSummary"
            @configure="openConfigureWidget"
            @duplicate="handleWidgetDuplicate"
            @remove="handleWidgetRemove"
          />
        </GridItem>
      </GridLayout>
    </div>

    <!-- Initial Loading Skeleton (avoids empty-state flash on cold load) -->
    <div v-else-if="dashboardsLoading" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
      <div v-for="n in 4" :key="n" class="obs-card p-4 space-y-3 animate-pulse">
        <div class="h-3.5 w-24 rounded bg-[var(--bg-elevated)]" />
        <div class="h-7 w-32 rounded bg-[var(--bg-elevated)]" />
        <div class="h-3 w-full rounded bg-[var(--bg-elevated)]" />
      </div>
      <div class="obs-card p-4 md:col-span-2 lg:col-span-4 h-64 animate-pulse space-y-3">
        <div class="h-3.5 w-40 rounded bg-[var(--bg-elevated)]" />
        <div class="h-48 w-full rounded-lg bg-[var(--bg-elevated)]/70" />
      </div>
    </div>

    <!-- Empty custom tab state -->
    <div v-else class="obs-card flex flex-col items-center justify-center py-20 text-center space-y-3">
      <p class="text-sm text-slate-400">当前自定义看板画布为空</p>
      <button class="obs-btn-primary" @click="dashboards.editMode = true; openAddWidget()">
        <Plus class="h-4 w-4" />
        {{ $t('app.addWidget') }}
      </button>
    </div>

    <WidgetConfigModal
      :open="widgetModalOpen"
      :editing-widget="editingWidget"
      @close="widgetModalOpen = false"
      @save="handleWidgetSave"
    />
  </div>
</template>
