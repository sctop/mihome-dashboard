import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import { apiFetch } from '@/api/client'

export interface EnergyPreferences {
  granularity: 'auto' | 'hour' | 'day' | 'month'
  share_group_by: 'room' | 'device'
  selector_tab: 'view' | 'billing'
  filter_open: boolean
  view_device_ids: string[] | null
}

export interface AnalyticsPreferences {
  selected_metric_ids: number[] | null
  selected_group_ids: string[]
  granularity: string
  dual_axis: boolean
  compare_enabled: boolean
  compare_offset_hours: number
  heatmap_role: string
  heatmap_dimension: 'date_hour' | 'weekday_hour'
  heatmap_agg: 'auto' | 'sum' | 'avg' | 'max'
  heatmap_filter_open: boolean
  heatmap_devices_by_role: Record<string, string[]>
}

export interface TimelinePreferences {
  filter_open: boolean
  filter_mode: 'devices' | 'metrics'
  device_ids: string[] | null
  metric_ids: number[]
  only_active_or_changed: boolean
  power_threshold_w: string
}

export type ChartLegendsPreferences = Record<string, string[]>

export interface UiPreferences {
  energy: EnergyPreferences
  analytics: AnalyticsPreferences
  timeline: TimelinePreferences
  chart_legends: ChartLegendsPreferences
}

export type PreferenceSection = 'energy' | 'analytics' | 'timeline'

const CACHE_KEY = 'mihome_server_preferences_cache_v1'
const LEGACY_KEYS = {
  energyViewDevices: 'mihome_energy_view_device_ids_v1',
  energyFilterOpen: 'mihome_energy_filter_open_v1',
  analyticsHeatmap: 'mihome_analytics_heatmap_devices_v1',
  timelineFilter: 'mihome_timeline_filter_v1',
} as const

export function createDefaultPreferences(): UiPreferences {
  return {
    energy: {
      granularity: 'auto',
      share_group_by: 'room',
      selector_tab: 'view',
      filter_open: true,
      view_device_ids: null,
    },
    analytics: {
      selected_metric_ids: null,
      selected_group_ids: [],
      granularity: 'auto',
      dual_axis: true,
      compare_enabled: false,
      compare_offset_hours: 24,
      heatmap_role: 'power',
      heatmap_dimension: 'date_hour',
      heatmap_agg: 'auto',
      heatmap_filter_open: true,
      heatmap_devices_by_role: {},
    },
    timeline: {
      filter_open: true,
      filter_mode: 'devices',
      device_ids: null,
      metric_ids: [],
      only_active_or_changed: false,
      power_threshold_w: '',
    },
    chart_legends: {},
  }
}

function sanitizeEnergy(raw: any, base: EnergyPreferences): EnergyPreferences {
  if (!raw || typeof raw !== 'object') return base
  const out: EnergyPreferences = { ...base }
  if (raw.granularity === 'auto' || raw.granularity === 'hour' || raw.granularity === 'day' || raw.granularity === 'month') {
    out.granularity = raw.granularity
  }
  if (raw.share_group_by === 'room' || raw.share_group_by === 'device') {
    out.share_group_by = raw.share_group_by
  }
  if (raw.selector_tab === 'view' || raw.selector_tab === 'billing') {
    out.selector_tab = raw.selector_tab
  }
  if (typeof raw.filter_open === 'boolean') {
    out.filter_open = raw.filter_open
  }
  if (raw.view_device_ids === null) {
    out.view_device_ids = null
  } else if (Array.isArray(raw.view_device_ids)) {
    out.view_device_ids = raw.view_device_ids.map(String)
  }
  return out
}

function sanitizeAnalytics(raw: any, base: AnalyticsPreferences): AnalyticsPreferences {
  if (!raw || typeof raw !== 'object') return base
  const out: AnalyticsPreferences = { ...base }
  if (raw.selected_metric_ids === null) {
    out.selected_metric_ids = null
  } else if (Array.isArray(raw.selected_metric_ids)) {
    out.selected_metric_ids = raw.selected_metric_ids.map(Number).filter(Number.isFinite)
  }
  if (Array.isArray(raw.selected_group_ids)) {
    out.selected_group_ids = raw.selected_group_ids.map(String)
  }
  if (typeof raw.granularity === 'string' && raw.granularity) {
    out.granularity = raw.granularity
  }
  if (typeof raw.dual_axis === 'boolean') {
    out.dual_axis = raw.dual_axis
  }
  if (typeof raw.compare_enabled === 'boolean') {
    out.compare_enabled = raw.compare_enabled
  }
  if (typeof raw.compare_offset_hours === 'number' && Number.isFinite(raw.compare_offset_hours) && raw.compare_offset_hours > 0) {
    out.compare_offset_hours = raw.compare_offset_hours
  }
  if (typeof raw.heatmap_role === 'string' && raw.heatmap_role) {
    out.heatmap_role = raw.heatmap_role
  }
  if (raw.heatmap_dimension === 'date_hour' || raw.heatmap_dimension === 'weekday_hour') {
    out.heatmap_dimension = raw.heatmap_dimension
  }
  if (raw.heatmap_agg === 'auto' || raw.heatmap_agg === 'sum' || raw.heatmap_agg === 'avg' || raw.heatmap_agg === 'max') {
    out.heatmap_agg = raw.heatmap_agg
  }
  if (typeof raw.heatmap_filter_open === 'boolean') {
    out.heatmap_filter_open = raw.heatmap_filter_open
  }
  if (raw.heatmap_devices_by_role && typeof raw.heatmap_devices_by_role === 'object' && !Array.isArray(raw.heatmap_devices_by_role)) {
    const map: Record<string, string[]> = {}
    for (const [k, v] of Object.entries(raw.heatmap_devices_by_role)) {
      if (Array.isArray(v)) map[k] = v.map(String)
    }
    out.heatmap_devices_by_role = map
  }
  return out
}

function sanitizeTimeline(raw: any, base: TimelinePreferences): TimelinePreferences {
  if (!raw || typeof raw !== 'object') return base
  const out: TimelinePreferences = { ...base }
  if (typeof raw.filter_open === 'boolean') {
    out.filter_open = raw.filter_open
  }
  if (raw.filter_mode === 'devices' || raw.filter_mode === 'metrics') {
    out.filter_mode = raw.filter_mode
  }
  if (raw.device_ids === null) {
    out.device_ids = null
  } else if (Array.isArray(raw.device_ids)) {
    out.device_ids = raw.device_ids.map(String)
  }
  if (Array.isArray(raw.metric_ids)) {
    out.metric_ids = raw.metric_ids.map(Number).filter(Number.isFinite)
  }
  if (typeof raw.only_active_or_changed === 'boolean') {
    out.only_active_or_changed = raw.only_active_or_changed
  }
  if (typeof raw.power_threshold_w === 'string') {
    out.power_threshold_w = raw.power_threshold_w
  }
  return out
}

function sanitizeChartLegends(raw: any): ChartLegendsPreferences {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
  const out: ChartLegendsPreferences = {}
  const entries = Object.entries(raw)
  for (const [chartKey, list] of entries) {
    if (!chartKey || !Array.isArray(list)) continue
    const deduped = Array.from(
      new Set(
        list
          .filter((x): x is string => typeof x === 'string')
          .map((x) => x.trim())
          .filter(Boolean),
      ),
    ).slice(0, 200)
    if (deduped.length > 0) {
      out[chartKey] = deduped
    }
    if (Object.keys(out).length >= 200) break
  }
  return out
}

function readLocalCacheWithLegacyMigration(): { prefs: UiPreferences; migratedLegacy: boolean } {
  const defaults = createDefaultPreferences()
  try {
    if (typeof localStorage === 'undefined') {
      return { prefs: defaults, migratedLegacy: false }
    }
    const rawCache = localStorage.getItem(CACHE_KEY)
    if (rawCache) {
      const parsed = JSON.parse(rawCache)
      return {
        prefs: {
          energy: sanitizeEnergy(parsed?.energy, defaults.energy),
          analytics: sanitizeAnalytics(parsed?.analytics, defaults.analytics),
          timeline: sanitizeTimeline(parsed?.timeline, defaults.timeline),
          chart_legends: sanitizeChartLegends(parsed?.chart_legends),
        },
        migratedLegacy: false,
      }
    }

    // One-time migration from earlier local-only keys if present
    let migrated = false
    const rawEnergyIds = localStorage.getItem(LEGACY_KEYS.energyViewDevices)
    if (rawEnergyIds) {
      const arr = JSON.parse(rawEnergyIds)
      if (Array.isArray(arr)) {
        defaults.energy.view_device_ids = arr.map(String)
        migrated = true
      }
    }
    const rawEnergyOpen = localStorage.getItem(LEGACY_KEYS.energyFilterOpen)
    if (rawEnergyOpen !== null) {
      defaults.energy.filter_open = rawEnergyOpen === '1'
      migrated = true
    }
    const rawHeatmap = localStorage.getItem(LEGACY_KEYS.analyticsHeatmap)
    if (rawHeatmap) {
      const parsed = JSON.parse(rawHeatmap)
      if (parsed && typeof parsed === 'object') {
        defaults.analytics = sanitizeAnalytics(
          { heatmap_devices_by_role: parsed },
          defaults.analytics,
        )
        migrated = true
      }
    }
    const rawTimeline = localStorage.getItem(LEGACY_KEYS.timelineFilter)
    if (rawTimeline) {
      const parsed = JSON.parse(rawTimeline)
      if (parsed && typeof parsed === 'object') {
        defaults.timeline = sanitizeTimeline(
          {
            filter_mode: parsed.mode,
            device_ids: parsed.deviceIds,
            metric_ids: parsed.metricIds,
            only_active_or_changed: parsed.onlyActiveOrChanged,
            power_threshold_w: parsed.powerThresholdW,
          },
          defaults.timeline,
        )
        migrated = true
      }
    }
    return { prefs: defaults, migratedLegacy: migrated }
  } catch {
    return { prefs: defaults, migratedLegacy: false }
  }
}

function writeLocalCache(prefs: UiPreferences) {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(CACHE_KEY, JSON.stringify(prefs))
    }
  } catch {
    // ignore storage errors
  }
}

export const usePreferencesStore = defineStore('preferences', () => {
  const initial = readLocalCacheWithLegacyMigration()
  const energy = reactive<EnergyPreferences>(initial.prefs.energy)
  const analytics = reactive<AnalyticsPreferences>(initial.prefs.analytics)
  const timeline = reactive<TimelinePreferences>(initial.prefs.timeline)
  const chart_legends = reactive<ChartLegendsPreferences>(initial.prefs.chart_legends)

  const loaded = ref(false)
  const loading = ref(false)
  const syncing = ref(false)
  let fetchPromise: Promise<void> | null = null
  let flushTimer: ReturnType<typeof setTimeout> | null = null
  let hadLegacyMigration = initial.migratedLegacy

  // Track fields modified locally so an in-flight GET never clobbers fresh user clicks
  const dirtyFields = new Set<string>()
  let pendingPatch: Record<string, Record<string, any>> = {}

  function snapshot(): UiPreferences {
    return {
      energy: { ...energy, view_device_ids: energy.view_device_ids ? [...energy.view_device_ids] : null },
      analytics: {
        ...analytics,
        selected_metric_ids: analytics.selected_metric_ids ? [...analytics.selected_metric_ids] : null,
        selected_group_ids: [...analytics.selected_group_ids],
        heatmap_devices_by_role: Object.fromEntries(
          Object.entries(analytics.heatmap_devices_by_role).map(([k, v]) => [k, [...v]]),
        ),
      },
      timeline: {
        ...timeline,
        device_ids: timeline.device_ids ? [...timeline.device_ids] : null,
        metric_ids: [...timeline.metric_ids],
      },
      chart_legends: Object.fromEntries(
        Object.entries(chart_legends).map(([k, v]) => [k, [...v]]),
      ),
    }
  }

  function applySectionFromServer<S extends PreferenceSection>(
    section: S,
    target: UiPreferences[S],
    sanitized: UiPreferences[S],
  ) {
    for (const key of Object.keys(sanitized) as Array<keyof UiPreferences[S]>) {
      const fullKey = `${section}.${String(key)}`
      if (dirtyFields.has(fullKey)) continue
      ;(target as any)[key] = sanitized[key]
    }
  }

  function applyChartLegendsFromServer(sanitized: ChartLegendsPreferences) {
    for (const existingKey of Object.keys(chart_legends)) {
      if (dirtyFields.has(`chart_legends.${existingKey}`)) continue
      if (!Object.prototype.hasOwnProperty.call(sanitized, existingKey)) {
        delete chart_legends[existingKey]
      }
    }
    for (const [chartKey, hiddenList] of Object.entries(sanitized)) {
      if (dirtyFields.has(`chart_legends.${chartKey}`)) continue
      chart_legends[chartKey] = [...hiddenList]
    }
  }

  async function flushNow(): Promise<void> {
    if (flushTimer) {
      clearTimeout(flushTimer)
      flushTimer = null
    }
    const keys = Object.keys(pendingPatch)
    if (!keys.length) return

    const toSend = pendingPatch
    pendingPatch = {}
    syncing.value = true
    try {
      await apiFetch('/system/preferences', {
        method: 'PATCH',
        body: JSON.stringify({ preferences: toSend }),
      })
      for (const [sec, fields] of Object.entries(toSend)) {
        for (const f of Object.keys(fields)) {
          // Only clear dirty flag if no newer edit queued for the same field while in flight
          if (!pendingPatch[sec] || !(f in pendingPatch[sec])) {
            dirtyFields.delete(`${sec}.${f}`)
          }
        }
      }
    } catch {
      // Re-queue failed patch so the next interaction retries cleanly without losing state
      for (const [sec, fields] of Object.entries(toSend)) {
        pendingPatch[sec] = { ...fields, ...(pendingPatch[sec] || {}) }
      }
    } finally {
      syncing.value = false
    }
  }

  function scheduleFlush(delayMs = 250) {
    if (flushTimer) clearTimeout(flushTimer)
    flushTimer = setTimeout(() => {
      void flushNow()
    }, delayMs)
  }

  function patch<S extends PreferenceSection>(section: S, fields: Partial<UiPreferences[S]>) {
    const target = section === 'energy' ? energy : section === 'analytics' ? analytics : timeline
    const sectionPending = pendingPatch[section] || (pendingPatch[section] = {})
    for (const [k, v] of Object.entries(fields)) {
      ;(target as any)[k] = v
      sectionPending[k] = v
      dirtyFields.add(`${section}.${k}`)
    }
    writeLocalCache(snapshot())
    scheduleFlush()
  }

  function getChartHiddenKeys(chartKey: string): string[] {
    if (!chartKey) return []
    return chart_legends[chartKey] || []
  }

  function setChartHiddenKeys(chartKey: string, hiddenKeys: string[]) {
    if (!chartKey) return
    const normalized = Array.from(
      new Set(
        hiddenKeys
          .filter((x): x is string => typeof x === 'string')
          .map((x) => x.trim())
          .filter(Boolean),
      ),
    ).slice(0, 200)
    const current = chart_legends[chartKey] || []
    if (
      normalized.length === current.length &&
      normalized.every((k, idx) => k === current[idx])
    ) {
      return
    }
    const sectionPending = pendingPatch.chart_legends || (pendingPatch.chart_legends = {})
    if (normalized.length === 0) {
      delete chart_legends[chartKey]
      sectionPending[chartKey] = null
    } else {
      chart_legends[chartKey] = normalized
      sectionPending[chartKey] = normalized
    }
    dirtyFields.add(`chart_legends.${chartKey}`)
    writeLocalCache(snapshot())
    scheduleFlush()
  }

  function clearChartLegend(chartKey: string) {
    if (!chartKey) return
    if (!Object.prototype.hasOwnProperty.call(chart_legends, chartKey)) return
    setChartHiddenKeys(chartKey, [])
  }

  function clearChartLegendsByPrefix(prefix: string) {
    if (!prefix) return
    const matching = Object.keys(chart_legends).filter((k) => k.startsWith(prefix))
    if (!matching.length) return
    const sectionPending = pendingPatch.chart_legends || (pendingPatch.chart_legends = {})
    for (const chartKey of matching) {
      delete chart_legends[chartKey]
      sectionPending[chartKey] = null
      dirtyFields.add(`chart_legends.${chartKey}`)
    }
    writeLocalCache(snapshot())
    scheduleFlush()
  }

  async function fetchFromServer(force = false): Promise<void> {
    if (loaded.value && !force) return
    if (fetchPromise && !force) return fetchPromise

    loading.value = true
    fetchPromise = (async () => {
      try {
        const res = await apiFetch<{ preferences?: Record<string, any> }>('/system/preferences')
        const serverPrefs = res?.preferences && typeof res.preferences === 'object' ? res.preferences : {}
        const hasServerData = Object.keys(serverPrefs).length > 0

        if (hasServerData) {
          const defaults = createDefaultPreferences()
          if (serverPrefs.energy) {
            applySectionFromServer('energy', energy, sanitizeEnergy(serverPrefs.energy, defaults.energy))
          }
          if (serverPrefs.analytics) {
            applySectionFromServer(
              'analytics',
              analytics,
              sanitizeAnalytics(serverPrefs.analytics, defaults.analytics),
            )
          }
          if (serverPrefs.timeline) {
            applySectionFromServer(
              'timeline',
              timeline,
              sanitizeTimeline(serverPrefs.timeline, defaults.timeline),
            )
          }
          if (Object.prototype.hasOwnProperty.call(serverPrefs, 'chart_legends')) {
            applyChartLegendsFromServer(sanitizeChartLegends(serverPrefs.chart_legends))
          }
          writeLocalCache(snapshot())
          hadLegacyMigration = false
        } else if (hadLegacyMigration) {
          // Seed server once from migrated browser preferences so nothing is lost on upgrade
          hadLegacyMigration = false
          const snap = snapshot()
          pendingPatch = {
            energy: { ...snap.energy, ...(pendingPatch.energy || {}) },
            analytics: { ...snap.analytics, ...(pendingPatch.analytics || {}) },
            timeline: { ...snap.timeline, ...(pendingPatch.timeline || {}) },
          }
          writeLocalCache(snap)
          await flushNow()
        }
        loaded.value = true
      } catch {
        // Keep local warm cache if offline / unauthenticated
      } finally {
        loading.value = false
        fetchPromise = null
      }
    })()

    return fetchPromise
  }

  function ensureLoaded() {
    if (!loaded.value && !loading.value) {
      void fetchFromServer(false)
    }
  }

  return {
    energy,
    analytics,
    timeline,
    chart_legends,
    loaded,
    loading,
    syncing,
    patch,
    getChartHiddenKeys,
    setChartHiddenKeys,
    clearChartLegend,
    clearChartLegendsByPrefix,
    fetchFromServer,
    ensureLoaded,
    flushNow,
  }
})
