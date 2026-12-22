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

export const useRealtimeStore = defineStore('realtime', () => {
  const wsConnected = ref(false)
  const lastPulseAt = ref<number>(0)
  const collectorStatus = ref<CollectorStatus>({ status: 'starting' })
  const storageStats = ref<any>(null)
  const latestMetrics = ref<Record<number, LiveSamplePoint>>({})
  const latestBatch = ref<LiveSamplePoint[]>([])
  const batchSeq = ref(0)

  const homes = ref<MiHome[]>([])
  const devices = ref<MiDevice[]>([])
  const inventoryLoaded = ref(false)

  let socket: WebSocket | null = null
  let reconnectTimer: number | null = null
  let pingTimer: number | null = null
  let intentionalClose = false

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
      if (pingTimer) window.clearInterval(pingTimer)
      pingTimer = window.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send('ping')
        }
      }, 25000)
    }

    ws.onmessage = (ev) => {
      if (ev.data === 'pong') return
      try {
        const msg = JSON.parse(ev.data)
        if (msg.channel === 'metrics' && Array.isArray(msg.points)) {
          const next = { ...latestMetrics.value }
          for (const pt of msg.points as LiveSamplePoint[]) {
            next[pt.m] = pt
          }
          latestMetrics.value = next
          latestBatch.value = msg.points
          batchSeq.value++
          lastPulseAt.value = Date.now()

          // Sync live values back into devices array in place
          const byMetric = new Map<number, LiveSamplePoint>()
          for (const pt of msg.points as LiveSamplePoint[]) {
            byMetric.set(pt.m, pt)
          }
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
        } else if (msg.channel === 'collector' && msg.status) {
          collectorStatus.value = msg.status
        }
      } catch {
        // Ignore malformed message
      }
    }

    ws.onclose = () => {
      wsConnected.value = false
      if (pingTimer) {
        window.clearInterval(pingTimer)
        pingTimer = null
      }
      if (!intentionalClose) {
        reconnectTimer = window.setTimeout(connectWs, 3000)
      }
    }

    ws.onerror = () => {
      ws.close()
    }
  }

  function disconnectWs() {
    intentionalClose = true
    if (reconnectTimer) window.clearTimeout(reconnectTimer)
    if (pingTimer) window.clearInterval(pingTimer)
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
    batchSeq,
    homes,
    devices,
    inventoryLoaded,
    fetchInventory,
    fetchSystemStatus,
    connectWs,
    disconnectWs,
  }
})
