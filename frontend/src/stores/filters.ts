import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export type TimePreset = '15m' | '1h' | '6h' | '24h' | '7d' | '30d' | '90d' | 'custom'
export type RefreshSource = 'manual' | 'auto'

export const FRONTEND_REFRESH_PRESETS: Array<{ value: number; labelZh: string; labelEn: string }> = [
  { value: 0, labelZh: '即时推送', labelEn: 'Instant Push' },
  { value: 5, labelZh: '5s', labelEn: '5s' },
  { value: 10, labelZh: '10s', labelEn: '10s' },
  { value: 15, labelZh: '15s', labelEn: '15s' },
  { value: 30, labelZh: '30s', labelEn: '30s' },
  { value: 60, labelZh: '1m', labelEn: '1m' },
  { value: 300, labelZh: '5m', labelEn: '5m' },
]

const REFRESH_STORAGE_KEY = 'mihome_frontend_refresh_sec'

const PRESET_MS: Record<Exclude<TimePreset, 'custom'>, number> = {
  '15m': 15 * 60 * 1000,
  '1h': 60 * 60 * 1000,
  '6h': 6 * 3600 * 1000,
  '24h': 24 * 3600 * 1000,
  '7d': 7 * 86400 * 1000,
  '30d': 30 * 86400 * 1000,
  '90d': 90 * 86400 * 1000,
}

function readStoredRefreshSec(): number {
  try {
    if (typeof localStorage === 'undefined') return 5
    const raw = localStorage.getItem(REFRESH_STORAGE_KEY)
    if (raw === null) return 5
    const n = Number(raw)
    if (!Number.isFinite(n) || n < 0) return 5
    return n === 0 ? 0 : Math.min(3600, Math.max(2, Math.round(n)))
  } catch {
    return 5
  }
}

export function formatRefreshSec(sec: number, locale: 'zh-CN' | 'en-US' = 'zh-CN'): string {
  if (sec <= 0) return locale === 'en-US' ? 'Instant' : '即时推送'
  if (sec >= 60 && sec % 60 === 0) {
    const mins = sec / 60
    return locale === 'en-US' ? `${mins}m` : `${mins}分`
  }
  return `${sec}s`
}

export const useFilterStore = defineStore('filters', () => {
  const homeId = ref<string | null>(null)
  const roomId = ref<string | null>(null)
  const preset = ref<TimePreset>('24h')
  const customStart = ref<string>('')
  const customEnd = ref<string>('')
  const liveEnabled = ref<boolean>(true)
  // Independent frontend real-time refresh cadence in seconds (0 = follow backend WS push immediately)
  const refreshIntervalSec = ref<number>(readStoredRefreshSec())
  const refreshTick = ref<number>(0)
  const lastRefreshSource = ref<RefreshSource>('manual')
  const lastRefreshAt = ref<number>(Date.now())

  const timeRange = computed(() => {
    // Depend on refreshTick so preset windows advance smoothly when triggered
    void refreshTick.value
    if (preset.value === 'custom' && customStart.value && customEnd.value) {
      return {
        start: new Date(customStart.value).toISOString(),
        end: new Date(customEnd.value).toISOString(),
      }
    }
    const end = new Date()
    const ms = PRESET_MS[preset.value === 'custom' ? '24h' : preset.value]
    const start = new Date(end.getTime() - ms)
    return {
      start: start.toISOString(),
      end: end.toISOString(),
    }
  })

  function setHome(id: string | null) {
    homeId.value = id
    roomId.value = null
  }

  function setRoom(id: string | null) {
    roomId.value = id
  }

  function setPreset(p: TimePreset) {
    preset.value = p
    lastRefreshSource.value = 'manual'
    lastRefreshAt.value = Date.now()
    refreshTick.value++
  }

  function setCustomRange(startIso: string, endIso: string) {
    customStart.value = startIso
    customEnd.value = endIso
    preset.value = 'custom'
    lastRefreshSource.value = 'manual'
    lastRefreshAt.value = Date.now()
    refreshTick.value++
  }

  function setRefreshIntervalSec(sec: number) {
    const normalized =
      !Number.isFinite(sec) || sec <= 0 ? 0 : Math.min(3600, Math.max(2, Math.round(sec)))
    refreshIntervalSec.value = normalized
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(REFRESH_STORAGE_KEY, String(normalized))
      }
    } catch {
      // Ignore storage errors
    }
  }

  function toggleLive() {
    liveEnabled.value = !liveEnabled.value
  }

  function triggerRefresh() {
    lastRefreshSource.value = 'manual'
    lastRefreshAt.value = Date.now()
    refreshTick.value++
  }

  function triggerAutoRefresh() {
    lastRefreshSource.value = 'auto'
    lastRefreshAt.value = Date.now()
    refreshTick.value++
  }

  return {
    homeId,
    roomId,
    preset,
    customStart,
    customEnd,
    liveEnabled,
    refreshIntervalSec,
    refreshTick,
    lastRefreshSource,
    lastRefreshAt,
    timeRange,
    setHome,
    setRoom,
    setPreset,
    setCustomRange,
    setRefreshIntervalSec,
    toggleLive,
    triggerRefresh,
    triggerAutoRefresh,
  }
})
