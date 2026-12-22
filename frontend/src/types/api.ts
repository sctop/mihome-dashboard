export interface AuthStatus {
  setup_completed: boolean
  authenticated: boolean
  demo_mode: boolean
}

export interface MiAccount {
  id: string
  label: string
  auth_type: 'oauth2' | 'micloud' | 'demo'
  mi_user_id: string
  nickname: string | null
  primary_region: string
  detected_regions: string[]
  mqtt_enabled: boolean
  enabled: boolean
  calibration_only: boolean
  status: string
  last_error: string | null
  last_synced_at: string | null
  oauth_expires_at: string | null
  home_count: number
  device_count: number
}

export interface MiRoom {
  id: string
  home_id: string
  mi_room_id: string
  name: string
  poll_enabled: boolean
  stats_enabled: boolean
  device_count: number
}

export interface MiHome {
  id: string
  account_id: string
  mi_home_id: string
  region: string
  name: string
  enabled: boolean
  poll_enabled: boolean
  stats_enabled: boolean
  device_count: number
  enabled_device_count?: number
  rooms: MiRoom[]
}

export interface DeviceMetric {
  id: number
  device_id: string
  siid: number
  piid: number
  prop_key: string
  service_name: string
  display_name: string
  custom_alias: string | null
  effective_name: string
  value_type: 'numeric' | 'boolean' | 'enum' | 'string'
  semantic_role: string
  unit: string
  scale_factor: number
  value_map: Record<string, string> | null
  poll_enabled: boolean
  stats_enabled: boolean
  poll_interval_override: number | null
  last_value_num: number | null
  last_value_text: string | null
  last_updated_at: string | null
}

export interface MiDevice {
  id: string
  account_id: string
  home_id: string | null
  home_name: string | null
  room_id: string | null
  room_name: string | null
  did: string
  region: string
  model: string
  spec_type: string | null
  name: string
  custom_alias: string | null
  effective_name: string
  category: string
  local_ip: string | null
  mac: string | null
  is_online: boolean
  last_seen_at: string | null
  enabled: boolean
  home_enabled?: boolean
  effective_enabled?: boolean
  poll_enabled: boolean
  stats_enabled: boolean
  billing_enabled: boolean
  poll_interval_sec: number
  total_metrics_count: number
  active_metrics_count: number
  metrics: DeviceMetric[]
}

export interface VirtualGroupItem {
  metric_id: number
  weight: number
  metric_name: string
  device_name: string
  unit: string
}

export interface VirtualGroup {
  id: string
  name: string
  description: string | null
  aggregation: 'sum' | 'avg' | 'max' | 'min'
  semantic_role: string
  unit: string
  home_id: string | null
  stats_enabled: boolean
  live_value: number | null
  items: VirtualGroupItem[]
}

export interface DashboardWidget {
  i: string
  x: number
  y: number
  w: number
  h: number
  type:
    | 'kpi_metric'
    | 'tariff_cost'
    | 'collector_health'
    | 'realtime_line'
    | 'share_donut'
    | 'energy_bar'
    | 'state_timeline'
    | 'heatmap_matrix'
    | 'device_quick_grid'
  title: string
  config: Record<string, any>
}

export interface DashboardView {
  id: string
  name: string
  slug: string
  icon: string
  sort_order: number
  is_default: boolean
  kiosk_include: boolean
  layout_json: DashboardWidget[]
  updated_at: string | null
}

export interface TariffPlan {
  id: string
  name: string
  home_id: string | null
  currency: string
  currency_symbol: string
  mode: 'flat' | 'tou' | 'tiered' | 'tou_tiered'
  flat_rate: number
  tou_rules: Array<{ name: string; label: string; start: string; end: string; rate: number }>
  tier_rules: {
    period?: 'monthly' | 'yearly'
    tiers?: Array<{ name?: string; label?: string; upto_kwh: number | null; extra_rate: number }>
  }
  is_default: boolean
}

export interface TimeseriesSeries {
  id: string
  kind: 'metric' | 'virtual_group'
  metric_id?: number
  group_id?: string
  device_id?: string
  device_name?: string
  name: string
  metric_name: string
  semantic_role: string
  value_type: string
  unit: string
  is_comparison?: boolean
  points: Array<{ ts: string; v: number | null; min?: number; max?: number; t?: string | null }>
  stats: { min: number | null; max: number | null; avg: number | null; latest: number | null }
}

export interface CollectorStatus {
  status: string
  active_accounts?: number
  active_metrics?: number
  global_poll_interval_sec?: number
  last_cycle_ms?: number
  total_batches?: number
  total_samples?: number
  total_errors?: number
  rate_limited_buckets?: Array<{ account_id: string; region: string; retry_in_sec: number }>
  mqtt_connected?: number
  mqtt_total?: number
  last_heartbeat_at?: string
}
