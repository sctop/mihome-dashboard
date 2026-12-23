<script setup lang="ts">
import { CheckCircle2, XCircle, AlertTriangle, Info, X } from 'lucide-vue-next'
import { useToastStore, type ToastType } from '@/stores/toast'

const toast = useToastStore()

function toneClasses(type: ToastType) {
  if (type === 'success') {
    return {
      border: 'border-emerald-500/35',
      iconColor: 'text-emerald-500',
      bar: 'bg-emerald-500',
    }
  }
  if (type === 'error') {
    return {
      border: 'border-rose-500/40',
      iconColor: 'text-rose-500',
      bar: 'bg-rose-500',
    }
  }
  if (type === 'warning') {
    return {
      border: 'border-amber-500/40',
      iconColor: 'text-amber-500',
      bar: 'bg-amber-500',
    }
  }
  return {
    border: 'border-sky-500/35',
    iconColor: 'text-sky-500',
    bar: 'bg-sky-500',
  }
}
</script>

<template>
  <Teleport to="body">
    <div
      class="pointer-events-none fixed bottom-[4.75rem] left-3 right-3 sm:left-auto sm:right-5 md:bottom-5 z-[90] flex sm:w-[calc(100vw-2.5rem)] max-w-sm flex-col gap-2 mx-auto sm:mx-0"
      role="region"
      aria-label="操作提示"
      aria-live="polite"
    >
      <TransitionGroup name="toast">
        <div
          v-for="item in toast.items"
          :key="item.id"
          class="pointer-events-auto relative flex items-start gap-2.5 overflow-hidden rounded-xl border bg-[var(--bg-surface)]/95 px-3.5 py-2.5 text-xs text-[var(--text-primary)] shadow-xl backdrop-blur-md"
          :class="toneClasses(item.type).border"
          @mouseenter="toast.pause(item.id)"
          @mouseleave="toast.resume(item.id)"
        >
          <span
            class="absolute left-0 top-0 bottom-0 w-1"
            :class="toneClasses(item.type).bar"
          />

          <CheckCircle2
            v-if="item.type === 'success'"
            class="mt-0.5 h-4 w-4 shrink-0"
            :class="toneClasses(item.type).iconColor"
          />
          <XCircle
            v-else-if="item.type === 'error'"
            class="mt-0.5 h-4 w-4 shrink-0"
            :class="toneClasses(item.type).iconColor"
          />
          <AlertTriangle
            v-else-if="item.type === 'warning'"
            class="mt-0.5 h-4 w-4 shrink-0"
            :class="toneClasses(item.type).iconColor"
          />
          <Info
            v-else
            class="mt-0.5 h-4 w-4 shrink-0"
            :class="toneClasses(item.type).iconColor"
          />

          <div class="min-w-0 flex-1 leading-relaxed">
            <div v-if="item.title" class="font-semibold">{{ item.title }}</div>
            <div class="break-words text-[var(--text-primary)]/90">{{ item.message }}</div>
          </div>

          <button
            type="button"
            class="rounded p-0.5 text-slate-400 transition-colors hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] shrink-0"
            aria-label="关闭提示"
            @click="toast.dismiss(item.id)"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-enter-active,
.toast-leave-active {
  transition: all 220ms cubic-bezier(0.16, 1, 0.3, 1);
}
.toast-enter-from {
  opacity: 0;
  transform: translateY(12px) scale(0.96);
}
.toast-leave-to {
  opacity: 0;
  transform: translateX(18px) scale(0.96);
}
.toast-move {
  transition: transform 200ms ease;
}
</style>
