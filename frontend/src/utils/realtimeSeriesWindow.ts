import type { TimePreset } from '@/stores/filters'

export const DEFAULT_MAX_LIVE_SERIES_POINTS = 2000
export const RAW_WINDOW_RESYNC_MS = 10 * 60 * 1000 // 10 min for raw 5s windows (<= 2h)
export const AGG_WINDOW_RESYNC_MS = 5 * 60 * 1000 // 5 min for aggregated windows (> 2h)

export function isRollingTimeWindow(
  widgetTimePreset: string | null | undefined,
  globalPreset: TimePreset,
): boolean {
  if (widgetTimePreset && widgetTimePreset !== 'follow_global') {
    return true
  }
  return globalPreset !== 'custom'
}

export function isFixedStartRollingPreset(widgetTimePreset: string | null | undefined): boolean {
  return widgetTimePreset === 'this_month' || widgetTimePreset === 'this_year'
}

export function getRealtimeResyncIntervalMs(
  spanMs: number,
  granularity?: string | null,
): number {
  const g = (granularity || 'auto').toLowerCase()
  if (g === 'raw' || g === '5s') return RAW_WINDOW_RESYNC_MS
  if (g === 'auto' && spanMs <= 2 * 3600 * 1000) return RAW_WINDOW_RESYNC_MS
  return AGG_WINDOW_RESYNC_MS
}

export function shouldResyncRealtimeLine(params: {
  lastFullFetchAt: number
  nowMs: number
  spanMs: number
  granularity?: string | null
  wsConnected: boolean
  refreshIntervalSec: number
  hasSeries: boolean
  hasComparison: boolean
}): boolean {
  if (!params.hasSeries) return true
  if (params.hasComparison) return true
  if (!params.wsConnected) return true
  if (params.refreshIntervalSec >= 60) return true
  if (params.lastFullFetchAt <= 0) return true

  const resyncIntervalMs = getRealtimeResyncIntervalMs(params.spanMs, params.granularity)
  return params.nowMs - params.lastFullFetchAt >= resyncIntervalMs
}

export function appendAndPruneSeriesPoints<T extends { ts: string; v: number | null }>(
  points: readonly T[],
  newPoint: T,
  opts: {
    windowStartMs: number
    windowEndMs: number
    fixedStart?: boolean
    maxPoints?: number
  },
): T[] {
  const nextPts = [...points, newPoint]
  const ptMs = Date.parse(newPoint.ts)
  const spanMs = Math.max(60_000, opts.windowEndMs - opts.windowStartMs)
  const cutoffMs = opts.fixedStart
    ? opts.windowStartMs
    : Number.isFinite(ptMs)
      ? ptMs - spanMs
      : opts.windowStartMs

  let firstKeepIdx = 0
  // Always keep at least the newly appended point
  while (firstKeepIdx < nextPts.length - 1) {
    const tsMs = Date.parse(nextPts[firstKeepIdx].ts)
    if (!Number.isFinite(tsMs) || tsMs >= cutoffMs) break
    firstKeepIdx++
  }

  let pruned = firstKeepIdx > 0 ? nextPts.slice(firstKeepIdx) : nextPts
  const maxPoints = opts.maxPoints ?? DEFAULT_MAX_LIVE_SERIES_POINTS
  if (maxPoints > 0 && pruned.length > maxPoints) {
    pruned = pruned.slice(pruned.length - maxPoints)
  }
  return pruned
}

export function recomputeSeriesStats(
  points: ReadonlyArray<{ v: number | null }>,
  fallbackLatest: number | null,
): { min: number | null; max: number | null; avg: number | null; latest: number | null } {
  let min: number | null = null
  let max: number | null = null
  let sum = 0
  let count = 0
  let latest: number | null = fallbackLatest

  for (const p of points) {
    if (p.v == null || !Number.isFinite(p.v)) continue
    if (min === null || p.v < min) min = p.v
    if (max === null || p.v > max) max = p.v
    sum += p.v
    count++
    latest = p.v
  }

  return {
    min: min !== null ? Number(min.toFixed(3)) : null,
    max: max !== null ? Number(max.toFixed(3)) : null,
    avg: count > 0 ? Number((sum / count).toFixed(3)) : null,
    latest: latest !== null ? Number(latest.toFixed(3)) : null,
  }
}
