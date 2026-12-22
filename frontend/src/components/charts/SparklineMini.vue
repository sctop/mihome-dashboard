<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    values: number[]
    color?: string
    height?: number
  }>(),
  {
    color: '#FF6900',
    height: 28,
  },
)

const pathD = computed(() => {
  const vals = props.values
  if (!vals || vals.length < 2) return ''
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = max - min || 1
  const w = 100
  const h = props.height
  return vals
    .map((v, i) => {
      const x = (i / (vals.length - 1)) * w
      const y = h - 2 - ((v - min) / span) * (h - 4)
      return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})
</script>

<template>
  <svg
    :viewBox="`0 0 100 ${height}`"
    preserveAspectRatio="none"
    class="w-full overflow-visible"
    :style="{ height: `${height}px` }"
  >
    <path
      v-if="pathD"
      :d="pathD"
      fill="none"
      :stroke="color"
      stroke-width="1.8"
      stroke-linecap="round"
      stroke-linejoin="round"
      vector-effect="non-scaling-stroke"
    />
  </svg>
</template>
