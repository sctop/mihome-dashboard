import { defineStore } from 'pinia'
import { ref } from 'vue'

export type ToastType = 'success' | 'error' | 'info' | 'warning'

export interface ToastItem {
  id: number
  type: ToastType
  title?: string
  message: string
  duration: number
}

const MAX_TOASTS = 4

export const useToastStore = defineStore('toast', () => {
  const items = ref<ToastItem[]>([])
  let nextId = 1
  const timers = new Map<number, ReturnType<typeof setTimeout>>()

  function clearTimer(id: number) {
    const t = timers.get(id)
    if (t !== undefined) {
      globalThis.clearTimeout(t)
      timers.delete(id)
    }
  }

  function scheduleDismiss(id: number, duration: number) {
    if (duration <= 0) return
    clearTimer(id)
    const t = globalThis.setTimeout(() => {
      dismiss(id)
    }, duration)
    timers.set(id, t)
  }

  function push(
    type: ToastType,
    message: string,
    options?: { title?: string; duration?: number },
  ): number {
    const id = nextId++
    const duration =
      options?.duration ?? (type === 'error' ? 5000 : type === 'warning' ? 4200 : 3000)

    items.value.push({
      id,
      type,
      title: options?.title,
      message,
      duration,
    })

    // Cap visible toast stack to avoid flooding on rapid clicks
    while (items.value.length > MAX_TOASTS) {
      const oldest = items.value.shift()
      if (oldest) clearTimer(oldest.id)
    }

    scheduleDismiss(id, duration)
    return id
  }

  function dismiss(id: number) {
    clearTimer(id)
    items.value = items.value.filter((x) => x.id !== id)
  }

  function pause(id: number) {
    clearTimer(id)
  }

  function resume(id: number) {
    const item = items.value.find((x) => x.id === id)
    if (item && item.duration > 0) {
      scheduleDismiss(id, Math.min(item.duration, 2200))
    }
  }

  function success(message: string, title?: string) {
    return push('success', message, { title })
  }

  function error(message: string, title?: string) {
    return push('error', message, { title })
  }

  function warning(message: string, title?: string) {
    return push('warning', message, { title })
  }

  function info(message: string, title?: string) {
    return push('info', message, { title })
  }

  function fromError(err: any, prefix = '操作失败') {
    const detail = err?.detail || err?.message || '未知错误'
    const msg = prefix ? `${prefix}：${detail}` : String(detail)
    return error(msg)
  }

  return {
    items,
    push,
    dismiss,
    pause,
    resume,
    success,
    error,
    warning,
    info,
    fromError,
  }
})
