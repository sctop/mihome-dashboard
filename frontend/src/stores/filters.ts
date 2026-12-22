import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export type TimePreset = '15m' | '1h' | '6h' | '24h' | '7d' | '30d' | '90d' | 'custom'

const PRESET_MS: Record<Exclude<TimePreset, 'custom'>, number> = {
  '15m': 15 * 60 * 1000,
  '1h': 60 * 60 * 1000,
  '6h': 6 * 3600 * 1000,
  '24h': 24 * 3600 * 1000,
  '7d': 7 * 86400 * 1000,
  '30d': 30 * 86400 * 1000,
  '90d': 90 * 86400 * 1000,
}

export const useFilterStore = defineStore('filters', () => {
  const homeId = ref<string | null>(null)
  const roomId = ref<string | null>(null)
  const preset = ref<TimePreset>('24h')
  const customStart = ref<string>('')
  const customEnd = ref<string>('')
  const liveEnabled = ref<boolean>(true)
  const refreshTick = ref<number>(0)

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
    refreshTick.value++
  }

  function setCustomRange(startIso: string, endIso: string) {
    customStart.value = startIso
    customEnd.value = endIso
    preset.value = 'custom'
    refreshTick.value++
  }

  function toggleLive() {
    liveEnabled.value = !liveEnabled.value
  }

  function triggerRefresh() {
    refreshTick.value++
  }

  return {
    homeId,
    roomId,
    preset,
    customStart,
    customEnd,
    liveEnabled,
    refreshTick,
    timeRange,
    setHome,
    setRoom,
    setPreset,
    setCustomRange,
    toggleLive,
    triggerRefresh,
  }
})
