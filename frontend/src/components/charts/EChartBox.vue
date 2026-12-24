<script setup lang="ts">
import { ref } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import {
  LineChart,
  BarChart,
  PieChart,
  HeatmapChart,
  CustomChart,
} from 'echarts/charts'
import {
  TitleComponent,
  TooltipComponent,
  LegendComponent,
  GridComponent,
  DataZoomComponent,
  VisualMapComponent,
  MarkLineComponent,
  MarkPointComponent,
} from 'echarts/components'
import { useUiStore } from '@/stores/ui'

use([
  CanvasRenderer,
  LineChart,
  BarChart,
  PieChart,
  HeatmapChart,
  CustomChart,
  TitleComponent,
  TooltipComponent,
  LegendComponent,
  GridComponent,
  DataZoomComponent,
  VisualMapComponent,
  MarkLineComponent,
  MarkPointComponent,
])

withDefaults(
  defineProps<{
    option: Record<string, any>
    updateOptions?: Record<string, any>
    loading?: boolean
  }>(),
  {
    updateOptions: () => ({ notMerge: false, replaceMerge: ['series'] }),
    loading: false,
  },
)

const emit = defineEmits<{
  chartClick: [params: any]
  legendSelectChanged: [params: any]
}>()

const ui = useUiStore()
const chartRef = ref<InstanceType<typeof VChart> | null>(null)

function getPngDataUrl(): string | null {
  const vc = chartRef.value as any
  if (!vc) return null
  const opts = {
    type: 'png',
    pixelRatio: 2,
    backgroundColor: ui.isDark ? '#12161F' : '#FFFFFF',
  }
  if (typeof vc.getDataURL === 'function') {
    return vc.getDataURL(opts)
  }
  const inst = vc.chart?.value ?? vc.chart
  return inst?.getDataURL?.(opts) ?? null
}

function exportPng(filename = 'mihome-chart.png') {
  const dataUrl = getPngDataUrl()
  if (!dataUrl) return
  const a = document.createElement('a')
  a.href = dataUrl
  a.download = filename
  a.click()
}

defineExpose({ exportPng, getPngDataUrl })
</script>

<template>
  <div class="relative h-full w-full min-h-[140px]">
    <VChart
      ref="chartRef"
      :option="option"
      :update-options="updateOptions"
      :autoresize="true"
      class="h-full w-full"
      @click="(p: any) => emit('chartClick', p)"
      @legendselectchanged="(p: any) => emit('legendSelectChanged', p)"
    />
    <div
      v-if="loading"
      class="pointer-events-none absolute inset-0 flex items-center justify-center bg-white/40 dark:bg-slate-950/40 backdrop-blur-[1px] rounded-lg"
    >
      <div class="h-5 w-5 animate-spin rounded-full border-2 border-brand border-t-transparent" />
    </div>
  </div>
</template>
