import { defineStore } from 'pinia'
import { ref } from 'vue'
import { apiFetch, buildWsUrl } from '@/api/client'
import { useFilterStore } from '@/stores/filters'
import type { CollectorStatus, MiDevice, MiHome } from '@/types/api'

export interface LiveSamplePoint {
  m: number
  d: string | null
  ts: string
  v: number | null
  t: string | null
  q: number
}

const MAX_BUFFERED_BATCHES = 300

export const useRealtimeStore = defineStore('realtime', () => {
  const wsConnected = ref(false)
  const lastPulseAt = ref<number>(0)
  const collectorStatus = ref<CollectorStatus>({ status: 'starting' })
  const storageStats = ref<any>(null)
  const latestMetrics = ref<Record<number, LiveSamplePoint>>({})
  const latestBatch = ref<LiveSamplePoint[]>([])
  const latestBatches = ref<LiveSamplePoint[][]>([])
  const batchSeq = ref(0)
  const bufferedBatchCount = ref(0)

  const homes = ref<MiHome[]>([])
  const devices = ref<MiDevice[]>([])
  const inventoryLoaded = ref(false)

  let socket: WebSocket | null = null
  let reconnectTimer: ReturnType<typeof globalThis.setTimeout> | null = null
  let pingTimer: ReturnType<typeof globalThis.setInterval> | null = null
  let intentionalClose = false

  // Pending WS buffer used when frontend refresh cadence is decoupled from backend polling (or paused)
  let pendingMetricBatches: LiveSamplePoint[][] = []
  let pendingCollectorStatus: CollectorStatus | null = null

  function applyMetricBatches(batches: LiveSamplePoint[][]) {
    if (!batches.length) return
    const next = { ...latestMetrics.value }
    const byMetric = new Map<number, LiveSamplePoint>()
    const flattened: LiveSamplePoint[] = []

    for (const batch of batches) {
      for (const pt of batch) {
        next[pt.m] = pt
        byMetric.set(pt.m, pt)
        flattened.push(pt)
      }
    }

    latestMetrics.value = next
    latestBatch.value = flattened
    latestBatches.value = batches
    batchSeq.value++
    lastPulseAt.value = Date.now()

    // Sync latest live values back into devices array in place
    for (const d of devices.value) {
      for (const m of d.metrics) {
        const hit = byMetric.get(m.id)
        if (hit && hit.q !== 2) {
          m.last_value_num = hit.v
          m.last_value_text = hit.t
          m.last_updated_at = hit.ts
          d.is_online = true
          d.last_seen_at = hit.ts
        }
      }
    }
  }

  function ingestWsMessage(msg: any) {
    const filters = useFilterStore()
    const immediate = filters.liveEnabled && filters.refreshIntervalSec === 0

    if (msg.channel === 'metrics' && Array.isArray(msg.points) && msg.points.length > 0) {
      const pts = msg.points as LiveSamplePoint[]
      if (immediate) {
        if (pendingMetricBatches.length > 0) {
          const all = [...pendingMetricBatches, pts]
          pendingMetricBatches = []
          bufferedBatchCount.value = 0
          applyMetricBatches(all)
        } else {
          applyMetricBatches([pts])
        }
      } else {
        pendingMetricBatches.push(pts)
        if (pendingMetricBatches.length > MAX_BUFFERED_BATCHES) {
          pendingMetricBatches.shift()
        }
        bufferedBatchCount.value = pendingMetricBatches.length
      }
    } else if (msg.channel === 'collector' && msg.status) {
      if (immediate) {
        pendingCollectorStatus = null
        collectorStatus.value = msg.status
      } else {
        pendingCollectorStatus = msg.status
      }
    }
  }

  function flushBufferedLive(): boolean {
    let flushed = false
    if (pendingMetricBatches.length > 0) {
      const batches = pendingMetricBatches
      pendingMetricBatches = []
      bufferedBatchCount.value = 0
      applyMetricBatches(batches)
      flushed = true
    }
    if (pendingCollectorStatus) {
      collectorStatus.value = pendingCollectorStatus
      pendingCollectorStatus = null
      flushed = true
    }
    return flushed
  }

  async function fetchInventory() {
    const res = await apiFetch<{ homes: MiHome[]; devices: MiDevice[] }>('/inventory')
    homes.value = res.homes
    devices.value = res.devices
    inventoryLoaded.value = true

    // Keep global home/room filters valid if the currently selected home was just disabled
    const filters = useFilterStore()
    if (filters.homeId && !res.homes.some((h) => h.id === filters.homeId)) {
      filters.setHome(null)
    } else if (
      filters.roomId &&
      !res.homes.some((h) => h.rooms.some((r) => r.id === filters.roomId))
    ) {
      filters.setRoom(null)
    }

    // Hydrate latestMetrics cache from inventory snapshot
    const map: Record<number, LiveSamplePoint> = { ...latestMetrics.value }
    for (const dev of res.devices) {
      for (const m of dev.metrics) {
        if (m.last_updated_at) {
          map[m.id] = {
            m: m.id,
            d: dev.id,
            ts: m.last_updated_at,
            v: m.last_value_num,
            t: m.last_value_text,
            q: 0,
          }
        }
      }
    }
    latestMetrics.value = map
  }

  async function fetchSystemStatus() {
    try {
      const res = await apiFetch<{ collector: CollectorStatus; storage?: any }>('/system/status')
      if (res.collector) {
        collectorStatus.value = res.collector
      }
      if (res.storage) {
        storageStats.value = res.storage
      }
    } catch {
      // Ignore transient errors
    }
  }

  function connectWs() {
    if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
      return
    }
    intentionalClose = false
    const ws = new WebSocket(buildWsUrl())
    socket = ws

    ws.onopen = () => {
      wsConnected.value = true
      if (pingTimer) globalThis.clearInterval(pingTimer)
      pingTimer = globalThis.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send('ping')
        }
      }, 25000)
    }

    ws.onmessage = (ev) => {
      if (ev.data === 'pong') return
      try {
        ingestWsMessage(JSON.parse(ev.data))
      } catch {
        // Ignore malformed message
      }
    }

    ws.onclose = () => {
      wsConnected.value = false
      if (pingTimer) {
        globalThis.clearInterval(pingTimer)
        pingTimer = null
      }
      if (!intentionalClose) {
        reconnectTimer = globalThis.setTimeout(connectWs, 3000)
      }
    }

    ws.onerror = () => {
      ws.close()
    }
  }

  function disconnectWs() {
    intentionalClose = true
    if (reconnectTimer) globalThis.clearTimeout(reconnectTimer)
    if (pingTimer) globalThis.clearInterval(pingTimer)
    if (socket) {
      socket.close()
      socket = null
    }
    wsConnected.value = false
  }

  return {
    wsConnected,
    lastPulseAt,
    collectorStatus,
    storageStats,
    latestMetrics,
    latestBatch,
    latestBatches,
    batchSeq,
    bufferedBatchCount,
    homes,
    devices,
    inventoryLoaded,
    ingestWsMessage,
    flushBufferedLive,
    fetchInventory,
    fetchSystemStatus,
    connectWs,
    disconnectWs,
  }
})
