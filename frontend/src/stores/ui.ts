import { defineStore } from 'pinia'
import { ref, watch } from 'vue'
import { i18n } from '@/i18n'

export type ThemeMode = 'light' | 'dark' | 'system'
export type DensityMode = 'compact' | 'comfortable'

export const useUiStore = defineStore('ui', () => {
  const theme = ref<ThemeMode>((localStorage.getItem('mihome_theme') as ThemeMode) || 'system')
  const isDark = ref(false)
  const density = ref<DensityMode>(
    (localStorage.getItem('mihome_density') as DensityMode) || 'comfortable',
  )
  const locale = ref<'zh-CN' | 'en-US'>(
    (localStorage.getItem('mihome_locale') as 'zh-CN' | 'en-US') || 'zh-CN',
  )
  const sidebarCollapsed = ref(localStorage.getItem('mihome_sidebar') === '1')
  const mobileMenuOpen = ref(false)
  const commandPaletteOpen = ref(false)
  const activeDrawerDeviceId = ref<string | null>(null)

  // Kiosk wall-mount mode
  const kioskMode = ref(false)
  const kioskAutoRotateSec = ref<number>(
    Number(localStorage.getItem('mihome_kiosk_rotate') || '0'),
  )

  function applyTheme() {
    const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
    const dark = theme.value === 'dark' || (theme.value === 'system' && prefersDark)
    isDark.value = dark
    document.documentElement.classList.toggle('dark', dark)
  }

  function applyDensity() {
    document.documentElement.setAttribute('data-density', density.value)
  }

  function setTheme(mode: ThemeMode) {
    theme.value = mode
    localStorage.setItem('mihome_theme', mode)
    applyTheme()
  }

  function toggleTheme() {
    setTheme(isDark.value ? 'light' : 'dark')
  }

  function toggleDensity() {
    density.value = density.value === 'compact' ? 'comfortable' : 'compact'
    localStorage.setItem('mihome_density', density.value)
    applyDensity()
  }

  function toggleLocale() {
    locale.value = locale.value === 'zh-CN' ? 'en-US' : 'zh-CN'
    localStorage.setItem('mihome_locale', locale.value)
    ;(i18n.global.locale as any).value = locale.value
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value
    localStorage.setItem('mihome_sidebar', sidebarCollapsed.value ? '1' : '0')
  }

  function openDeviceDrawer(deviceId: string) {
    activeDrawerDeviceId.value = deviceId
  }

  function closeDeviceDrawer() {
    activeDrawerDeviceId.value = null
  }

  async function enterKiosk(rotateSec?: number) {
    if (typeof rotateSec === 'number') {
      kioskAutoRotateSec.value = rotateSec
      localStorage.setItem('mihome_kiosk_rotate', String(rotateSec))
    }
    kioskMode.value = true
    try {
      if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
        await document.documentElement.requestFullscreen()
      }
    } catch {
      // Fullscreen may be blocked outside user gesture
    }
  }

  async function exitKiosk() {
    kioskMode.value = false
    try {
      if (document.fullscreenElement && document.exitFullscreen) {
        await document.exitFullscreen()
      }
    } catch {
      // Ignore
    }
  }

  function setKioskRotate(sec: number) {
    kioskAutoRotateSec.value = sec
    localStorage.setItem('mihome_kiosk_rotate', String(sec))
  }

  function init() {
    applyTheme()
    applyDensity()
    ;(i18n.global.locale as any).value = locale.value
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme)
  }

  watch(theme, applyTheme)
  watch(density, applyDensity)

  return {
    theme,
    isDark,
    density,
    locale,
    sidebarCollapsed,
    mobileMenuOpen,
    commandPaletteOpen,
    activeDrawerDeviceId,
    kioskMode,
    kioskAutoRotateSec,
    init,
    setTheme,
    toggleTheme,
    toggleDensity,
    toggleLocale,
    toggleSidebar,
    openDeviceDrawer,
    closeDeviceDrawer,
    enterKiosk,
    exitKiosk,
    setKioskRotate,
  }
})
