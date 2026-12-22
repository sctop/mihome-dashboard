<script setup lang="ts">
import { onMounted } from 'vue'
import { useUiStore } from '@/stores/ui'
import ToastHost from '@/components/common/ToastHost.vue'

const ui = useUiStore()
onMounted(() => {
  ui.init()
})
</script>

<template>
  <RouterView />
  <ToastHost />
</template>
