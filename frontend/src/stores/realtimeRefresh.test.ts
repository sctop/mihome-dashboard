import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { formatRefreshSec, useFilterStore } from './filters'
import { useRealtimeStore } from './realtime'

describe('decoupled frontend refresh & WS buffering', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('buffers backend 5s WS pushes when frontend refresh interval is 10s and flushes all chronological batches on tick', () => {
    const filters = useFilterStore()
    const realtime = useRealtimeStore()
    filters.liveEnabled = true
    filters.setRefreshIntervalSec(10)

    realtime.ingestWsMessage({
      channel: 'metrics',
      points: [{ m: 1, d: 'dev-1', ts: '2026-12-23T01:00:05Z', v: 120.5, t: null, q: 0 }],
    })
    realtime.ingestWsMessage({
      channel: 'metrics',
      points: [{ m: 1, d: 'dev-1', ts: '2026-12-23T01:00:10Z', v: 135.2, t: null, q: 0 }],
    })
    realtime.ingestWsMessage({
      channel: 'collector',
      status: { status: 'ok', last_cycle_ms: 42 },
    })

    // Still buffered — UI state must not mutate early
    expect(realtime.batchSeq).toBe(0)
    expect(realtime.bufferedBatchCount).toBe(2)
    expect(realtime.latestMetrics[1]).toBeUndefined()

    // Flush on the 10s frontend refresh tick
    const flushed = realtime.flushBufferedLive()
    expect(flushed).toBe(true)
    expect(realtime.batchSeq).toBe(1)
    expect(realtime.bufferedBatchCount).toBe(0)
    expect(realtime.latestMetrics[1]?.v).toBe(135.2)
    expect(realtime.latestBatches).toHaveLength(2)
    expect(realtime.latestBatches[0][0].v).toBe(120.5)
    expect(realtime.latestBatches[1][0].v).toBe(135.2)
    expect(realtime.collectorStatus.last_cycle_ms).toBe(42)
  })

  it('applies WS pushes immediately when refreshIntervalSec is 0 (instant push) and live is enabled', () => {
    const filters = useFilterStore()
    const realtime = useRealtimeStore()
    filters.liveEnabled = true
    filters.setRefreshIntervalSec(0)

    realtime.ingestWsMessage({
      channel: 'metrics',
      points: [{ m: 2, d: 'dev-2', ts: '2026-12-23T01:00:05Z', v: 22.4, t: null, q: 0 }],
    })

    expect(realtime.batchSeq).toBe(1)
    expect(realtime.bufferedBatchCount).toBe(0)
    expect(realtime.latestMetrics[2]?.v).toBe(22.4)
  })

  it('holds WS pushes while paused even in instant push mode', () => {
    const filters = useFilterStore()
    const realtime = useRealtimeStore()
    filters.setRefreshIntervalSec(0)
    filters.liveEnabled = false

    realtime.ingestWsMessage({
      channel: 'metrics',
      points: [{ m: 3, d: 'dev-3', ts: '2026-12-23T01:00:05Z', v: 50, t: null, q: 0 }],
    })

    expect(realtime.batchSeq).toBe(0)
    expect(realtime.bufferedBatchCount).toBe(1)
    expect(realtime.latestMetrics[3]).toBeUndefined()
  })

  it('normalizes custom intervals and formats display labels cleanly', () => {
    const filters = useFilterStore()
    filters.setRefreshIntervalSec(1)
    expect(filters.refreshIntervalSec).toBe(2)
    filters.setRefreshIntervalSec(99999)
    expect(filters.refreshIntervalSec).toBe(3600)
    filters.setRefreshIntervalSec(0)
    expect(filters.refreshIntervalSec).toBe(0)

    expect(formatRefreshSec(0, 'zh-CN')).toBe('即时推送')
    expect(formatRefreshSec(10, 'zh-CN')).toBe('10s')
    expect(formatRefreshSec(300, 'zh-CN')).toBe('5分')
    expect(formatRefreshSec(300, 'en-US')).toBe('5m')
  })
})
