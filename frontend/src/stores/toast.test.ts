import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useToastStore } from './toast'
import { ApiError } from '@/api/client'

describe('toast store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.useFakeTimers()
  })

  it('pushes success/error toasts and extracts ApiError detail', () => {
    const toast = useToastStore()
    toast.success('配置已保存')
    toast.fromError(new ApiError(500, '数据库连接失败'), '更新失败')

    expect(toast.items).toHaveLength(2)
    expect(toast.items[0].type).toBe('success')
    expect(toast.items[0].message).toBe('配置已保存')
    expect(toast.items[1].type).toBe('error')
    expect(toast.items[1].message).toBe('更新失败：数据库连接失败')
  })

  it('caps stack size at 4 and auto-dismisses after duration', () => {
    const toast = useToastStore()
    for (let i = 1; i <= 6; i++) {
      toast.success(`msg-${i}`)
    }
    expect(toast.items).toHaveLength(4)
    expect(toast.items[0].message).toBe('msg-3')

    vi.advanceTimersByTime(3100)
    expect(toast.items).toHaveLength(0)
  })
})
