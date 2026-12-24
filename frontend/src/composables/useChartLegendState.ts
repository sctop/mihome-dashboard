import { computed, ref, watch } from 'vue'
import { usePreferencesStore } from '@/stores/preferences'

export interface LegendItemRef {
  key: string
  name: string
}

/**
 * Compute updated hidden keys from an ECharts `legendselectchanged` event.
 * Only keys present in `currentItems` are toggled; previously hidden keys that are
 * temporarily absent (e.g. due to room/time filtering or overflow bucketing) are preserved.
 */
export function computeNextHiddenKeys(
  previousHidden: readonly string[],
  currentItems: readonly LegendItemRef[],
  selectedByName: Record<string, boolean> | undefined | null,
): string[] {
  if (!selectedByName || typeof selectedByName !== 'object') {
    return [...previousHidden]
  }
  const next = new Set(previousHidden)
  for (const item of currentItems) {
    if (!item.key || !item.name) continue
    if (Object.prototype.hasOwnProperty.call(selectedByName, item.name)) {
      if (selectedByName[item.name] === false) {
        next.add(item.key)
      } else {
        next.delete(item.key)
      }
    }
  }
  return Array.from(next)
}

/**
 * Build an explicit ECharts `legend.selected` map for all currently displayed items.
 * Stale keys in `hiddenKeys` that do not exist in `currentItems` are naturally ignored.
 */
export function buildLegendSelectedMap(
  currentItems: readonly LegendItemRef[],
  hiddenKeys: ReadonlySet<string>,
): Record<string, boolean> {
  const keysByName = new Map<string, string[]>()
  for (const item of currentItems) {
    if (!item.name) continue
    const list = keysByName.get(item.name)
    if (list) list.push(item.key)
    else keysByName.set(item.name, [item.key])
  }

  const selected: Record<string, boolean> = {}
  for (const [name, keys] of keysByName.entries()) {
    selected[name] = !keys.every((k) => hiddenKeys.has(k))
  }
  return selected
}

/**
 * Manage persistent legend visibility for any ECharts component.
 * - When `persistKey` is provided, state syncs reactively via `usePreferencesStore`
 *   (persisted on server + warm localStorage cache + synced across inline/fullscreen instances).
 * - When `persistKey` is omitted, state still persists in memory across auto-refreshes.
 */
export function useChartLegendState(
  getPersistKey: () => string | undefined,
  getItems: () => LegendItemRef[],
) {
  const prefs = usePreferencesStore()
  const localHidden = ref<string[]>([])

  watch(
    getPersistKey,
    (key) => {
      if (key) {
        prefs.ensureLoaded()
      }
    },
    { immediate: true },
  )

  const hiddenKeys = computed<string[]>(() => {
    const key = getPersistKey()
    if (key) return prefs.getChartHiddenKeys(key)
    return localHidden.value
  })

  const hiddenKeySet = computed<Set<string>>(() => new Set(hiddenKeys.value))

  const legendSelected = computed<Record<string, boolean>>(() =>
    buildLegendSelectedMap(getItems(), hiddenKeySet.value),
  )

  function handleLegendSelectChanged(params: { selected?: Record<string, boolean> } | null | undefined) {
    const nextHidden = computeNextHiddenKeys(hiddenKeys.value, getItems(), params?.selected)
    const key = getPersistKey()
    if (key) {
      prefs.setChartHiddenKeys(key, nextHidden)
    } else {
      localHidden.value = nextHidden
    }
  }

  return {
    hiddenKeys,
    hiddenKeySet,
    legendSelected,
    handleLegendSelectChanged,
  }
}
