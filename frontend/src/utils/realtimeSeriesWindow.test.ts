import { describe, expect, it } from 'vitest'
import {
  AGG_WINDOW_RESYNC_MS,
  RAW_WINDOW_RESYNC_MS,
  appendAndPruneSeriesPoints,
  getRealtimeResyncIntervalMs,
  isFixedStartRollingPreset,
  isRollingTimeWindow,
  recomputeSeriesStats,
  shouldResyncRealtimeLine,
} from './realtimeSeriesWindow'

describe('realtimeSeriesWindow', () => {
  it('detects rolling vs fixed custom time windows accurately', () => {
    expect(isRollingTimeWindow(undefined, '24h')).toBe(true)
    expect(isRollingTimeWindow('follow_global', 'custom')).toBe(false)
    expect(isRollingTimeWindow('24h', 'custom')).toBe(true)
    expect(isFixedStartRollingPreset('this_month')).toBe(true)
    expect(isFixedStartRollingPreset('24h')).toBe(false)
  })

  it('prunes old points by rolling time span instead of prematurely shrinking 24h aggregated series', () => {
    const endMs = Date.parse('2026-12-25T12:00:00Z')
    const spanMs = 24 * 3600 * 1000
    const startMs = endMs - spanMs

    // Simulate 288 5-minute buckets covering the full 24h window
    const initial = Array.from({ length: 288 }, (_, i) => ({
      ts: new Date(startMs + i * 5 * 60_000).toISOString(),
      v: 100,
    }))

    // Append 60 raw 5-second points (5 minutes of live telemetry)
    let pts = initial
    for (let i = 1; i <= 60; i++) {
      pts = appendAndPruneSeriesPoints(
        pts,
        { ts: new Date(endMs + i * 5_000).toISOString(), v: 120 },
        { windowStartMs: startMs, windowEndMs: endMs },
      )
    }

    // Only the oldest bucket that fell outside [latest - 24h] should be pruned;
    // the chart still spans ~24h rather than collapsing to 1h!
    const firstTs = Date.parse(pts[0].ts)
    const lastTs = Date.parse(pts[pts.length - 1].ts)
    expect(lastTs - firstTs).toBeGreaterThanOrEqual(23.9 * 3600 * 1000)
    expect(pts.length).toBe(288 - 1 + 60)
  })

  it('enforces a hard maxPoints cap to prevent unbounded memory growth', () => {
    const baseMs = Date.parse('2026-12-25T00:00:00Z')
    const initial = Array.from({ length: 10 }, (_, i) => ({
      ts: new Date(baseMs + i * 1000).toISOString(),
      v: i,
    }))

    const pruned = appendAndPruneSeriesPoints(
      initial,
      { ts: new Date(baseMs + 10_000).toISOString(), v: 10 },
      { windowStartMs: baseMs - 3600_000, windowEndMs: baseMs + 10_000, maxPoints: 5 },
    )
    expect(pruned).toHaveLength(5)
    expect(pruned[0].v).toBe(6)
    expect(pruned[4].v).toBe(10)
  })

  it('triggers periodic silent resync on expected cadence', () => {
    const oneHour = 3600 * 1000
    const oneDay = 24 * oneHour
    expect(getRealtimeResyncIntervalMs(oneHour, 'auto')).toBe(RAW_WINDOW_RESYNC_MS)
    expect(getRealtimeResyncIntervalMs(oneDay, 'auto')).toBe(AGG_WINDOW_RESYNC_MS)

    const t0 = 1_700_000_000_000
    // Before 5m on a 24h window: skip full fetch, rely on WS
    expect(
      shouldResyncRealtimeLine({
        lastFullFetchAt: t0,
        nowMs: t0 + AGG_WINDOW_RESYNC_MS - 1000,
        spanMs: oneDay,
        granularity: 'auto',
        wsConnected: true,
        refreshIntervalSec: 10,
        hasSeries: true,
        hasComparison: false,
      }),
    ).toBe(false)

    // At 5m on a 24h window: trigger silent resync to fold live 5s tail into CAGG buckets
    expect(
      shouldResyncRealtimeLine({
        lastFullFetchAt: t0,
        nowMs: t0 + AGG_WINDOW_RESYNC_MS,
        spanMs: oneDay,
        granularity: 'auto',
        wsConnected: true,
        refreshIntervalSec: 10,
        hasSeries: true,
        hasComparison: false,
      }),
    ).toBe(true)
  })

  it('recomputes accurate min/max/avg/latest stats after pruning spikes', () => {
    const stats = recomputeSeriesStats(
      [{ v: 10 }, { v: null }, { v: 20 }, { v: 30 }],
      null,
    )
    expect(stats).toEqual({ min: 10, max: 30, avg: 20, latest: 30 })
  })
})
