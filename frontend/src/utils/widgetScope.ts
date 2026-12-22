export type WidgetTimePreset =
  | 'follow_global'
  | '15m'
  | '1h'
  | '6h'
  | '24h'
  | '7d'
  | '30d'
  | 'this_month'
  | 'this_year'

export const WIDGET_TIME_PRESETS: Array<{ value: WidgetTimePreset; label: string }> = [
  { value: 'follow_global', label: '跟随顶部全局时间' },
  { value: '15m', label: '近 15 分钟' },
  { value: '1h', label: '近 1 小时' },
  { value: '6h', label: '近 6 小时' },
  { value: '24h', label: '近 24 小时' },
  { value: '7d', label: '近 7 天' },
  { value: '30d', label: '近 30 天' },
  { value: 'this_month', label: '本月至今' },
  { value: 'this_year', label: '今年至今' },
]

export function resolveWidgetTimeRange(
  preset: string | undefined,
  globalRange: { start: string; end: string },
): { start: string; end: string } {
  const p = (preset || 'follow_global') as WidgetTimePreset
  if (p === 'follow_global') return globalRange

  const now = new Date()
  let start = new Date(now)
  if (p === '15m') start = new Date(now.getTime() - 15 * 60_000)
  else if (p === '1h') start = new Date(now.getTime() - 3600_000)
  else if (p === '6h') start = new Date(now.getTime() - 6 * 3600_000)
  else if (p === '24h') start = new Date(now.getTime() - 24 * 3600_000)
  else if (p === '7d') start = new Date(now.getTime() - 7 * 86400_000)
  else if (p === '30d') start = new Date(now.getTime() - 30 * 86400_000)
  else if (p === 'this_month') start = new Date(now.getFullYear(), now.getMonth(), 1, 0, 0, 0, 0)
  else if (p === 'this_year') start = new Date(now.getFullYear(), 0, 1, 0, 0, 0, 0)

  return {
    start: start.toISOString(),
    end: now.toISOString(),
  }
}

export function widgetTimePresetLabel(preset: string | undefined): string | null {
  if (!preset || preset === 'follow_global') return null
  const hit = WIDGET_TIME_PRESETS.find((x) => x.value === preset)
  return hit ? hit.label : preset
}
