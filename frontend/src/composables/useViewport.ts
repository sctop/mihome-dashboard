import { computed, ref } from 'vue'

const viewportWidth = ref(typeof window !== 'undefined' ? window.innerWidth : 1280)
const viewportHeight = ref(typeof window !== 'undefined' ? window.innerHeight : 800)

let listenerAttached = false

function attachListener() {
  if (listenerAttached || typeof window === 'undefined') return
  listenerAttached = true
  const onResize = () => {
    viewportWidth.value = window.innerWidth
    viewportHeight.value = window.innerHeight
  }
  window.addEventListener('resize', onResize, { passive: true })
  window.addEventListener('orientationchange', onResize, { passive: true })
}

export function useViewport() {
  attachListener()
  return {
    width: viewportWidth,
    height: viewportHeight,
    /** < 480px (small phones like 360px / 390px) */
    isNarrow: computed(() => viewportWidth.value < 480),
    /** < 640px (Tailwind sm breakpoint) */
    isCompact: computed(() => viewportWidth.value < 640),
    /** < 768px (Tailwind md breakpoint - mobile shell) */
    isMobile: computed(() => viewportWidth.value < 768),
    /** < 1024px (Tailwind lg breakpoint) */
    isTabletOrBelow: computed(() => viewportWidth.value < 1024),
  }
}
