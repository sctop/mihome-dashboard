import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'

import AppShell from '@/layouts/AppShell.vue'
import SetupView from '@/views/SetupView.vue'
import LoginView from '@/views/LoginView.vue'
import DashboardView from '@/views/DashboardView.vue'
import EnergyTariffView from '@/views/EnergyTariffView.vue'
import AnalyticsView from '@/views/AnalyticsView.vue'
import TimelineView from '@/views/TimelineView.vue'
import DevicesView from '@/views/DevicesView.vue'
import DeviceDetailView from '@/views/DeviceDetailView.vue'
import ExportView from '@/views/ExportView.vue'
import SettingsView from '@/views/SettingsView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/setup', name: 'setup', component: SetupView, meta: { public: true } },
    { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
    {
      path: '/',
      component: AppShell,
      children: [
        { path: '', name: 'dashboard', component: DashboardView },
        { path: 'energy', name: 'energy', component: EnergyTariffView },
        { path: 'analytics', name: 'analytics', component: AnalyticsView },
        { path: 'timeline', name: 'timeline', component: TimelineView },
        { path: 'devices', name: 'devices', component: DevicesView },
        { path: 'devices/:id', name: 'device-detail', component: DeviceDetailView },
        { path: 'exports', name: 'exports', component: ExportView },
        { path: 'settings', name: 'settings', component: SettingsView },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  const ui = useUiStore()

  if (!auth.loaded) {
    try {
      await auth.checkStatus()
    } catch {
      // Allow reaching login/setup on transient errors
    }
  }

  if (to.query.kiosk === '1' && !ui.kioskMode) {
    ui.kioskMode = true
  }

  if (!auth.setupCompleted) {
    if (to.name !== 'setup') return { name: 'setup' }
    return true
  }

  if (to.name === 'setup') {
    return auth.authenticated ? { name: 'dashboard' } : { name: 'login' }
  }

  if (!auth.authenticated && !to.meta.public) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  if (auth.authenticated && to.name === 'login') {
    return { name: 'dashboard' }
  }

  return true
})

export default router
