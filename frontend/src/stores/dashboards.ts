import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { apiFetch } from '@/api/client'
import type { DashboardView, DashboardWidget } from '@/types/api'

export const useDashboardStore = defineStore('dashboards', () => {
  const views = ref<DashboardView[]>([])
  const activeViewId = ref<string | null>(null)
  const loading = ref(false)
  const editMode = ref(false)

  const activeView = computed(
    () => views.value.find((v) => v.id === activeViewId.value) || views.value[0] || null,
  )

  async function fetchDashboards() {
    loading.value = true
    try {
      const res = await apiFetch<{ dashboards: DashboardView[] }>('/dashboards')
      views.value = res.dashboards
      if (!activeViewId.value || !views.value.some((v) => v.id === activeViewId.value)) {
        const def = views.value.find((v) => v.is_default) || views.value[0]
        activeViewId.value = def ? def.id : null
      }
    } finally {
      loading.value = false
    }
  }

  function setActiveView(id: string) {
    activeViewId.value = id
  }

  function rotateNextKioskView() {
    const eligible = views.value.filter((v) => v.kiosk_include)
    if (eligible.length <= 1) return
    const idx = eligible.findIndex((v) => v.id === activeViewId.value)
    const next = eligible[(idx + 1) % eligible.length]
    activeViewId.value = next.id
  }

  async function createView(name: string, icon = 'layout-grid') {
    const res = await apiFetch<{ dashboard: DashboardView }>('/dashboards', {
      method: 'POST',
      body: JSON.stringify({ name, icon, kiosk_include: true, layout_json: [] }),
    })
    views.value.push(res.dashboard)
    activeViewId.value = res.dashboard.id
    return res.dashboard
  }

  async function saveLayout(viewId: string, layout: DashboardWidget[]) {
    const res = await apiFetch<{ dashboard: DashboardView }>(`/dashboards/${viewId}`, {
      method: 'PUT',
      body: JSON.stringify({ layout_json: layout }),
    })
    const idx = views.value.findIndex((v) => v.id === viewId)
    if (idx !== -1) views.value[idx] = res.dashboard
  }

  async function updateViewMeta(
    viewId: string,
    payload: { name?: string; kiosk_include?: boolean; is_default?: boolean },
  ) {
    const res = await apiFetch<{ dashboard: DashboardView }>(`/dashboards/${viewId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
    const idx = views.value.findIndex((v) => v.id === viewId)
    if (idx !== -1) views.value[idx] = res.dashboard
  }

  async function resetDefault(viewId: string) {
    const res = await apiFetch<{ dashboard: DashboardView }>(
      `/dashboards/${viewId}/reset-default`,
      { method: 'POST' },
    )
    const idx = views.value.findIndex((v) => v.id === viewId)
    if (idx !== -1) views.value[idx] = res.dashboard
  }

  async function deleteView(viewId: string) {
    await apiFetch(`/dashboards/${viewId}`, { method: 'DELETE' })
    views.value = views.value.filter((v) => v.id !== viewId)
    if (activeViewId.value === viewId) {
      activeViewId.value = views.value[0]?.id || null
    }
  }

  return {
    views,
    activeViewId,
    activeView,
    loading,
    editMode,
    fetchDashboards,
    setActiveView,
    rotateNextKioskView,
    createView,
    saveLayout,
    updateViewMeta,
    resetDefault,
    deleteView,
  }
})
