<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Lock } from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const password = ref('')
const error = ref('')
const loading = ref(false)

async function submit() {
  error.value = ''
  loading.value = true
  try {
    await auth.login(password.value)
    const redirect = (route.query.redirect as string) || '/'
    router.replace(redirect)
  } catch (e: any) {
    error.value = e.detail || e.message || '密码错误'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="flex min-h-[100dvh] items-center justify-center bg-[var(--bg-canvas)] p-4 sm:p-6">
    <div class="w-full max-w-md obs-card p-5 sm:p-7 shadow-xl space-y-5 sm:space-y-6">
      <div class="flex items-center gap-3">
        <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-brand text-white font-bold text-lg">
          M
        </div>
        <div>
          <h1 class="text-lg font-semibold">{{ $t('auth.loginTitle') }}</h1>
          <p class="text-xs text-slate-500">{{ $t('auth.loginDesc') }}</p>
        </div>
      </div>

      <form class="space-y-4" @submit.prevent="submit">
        <div>
          <label class="mb-1 block text-xs font-medium">{{ $t('auth.password') }}</label>
          <input
            v-model="password"
            type="password"
            autocomplete="current-password"
            placeholder="请输入管理员密码"
            class="obs-input"
            autofocus
            required
          />
        </div>

        <div v-if="error" class="rounded-lg bg-rose-500/10 px-3 py-2 text-xs text-rose-500">
          {{ error }}
        </div>

        <button type="submit" :disabled="loading" class="obs-btn-primary w-full !py-2.5 !text-sm">
          <Lock class="h-4 w-4" />
          {{ loading ? $t('app.loading') : $t('auth.loginSubmit') }}
        </button>
      </form>

      <p class="text-[11px] text-slate-400 font-mono leading-relaxed border-t border-[var(--border-subtle)] pt-3">
        {{ $t('auth.resetTip') }}
      </p>
    </div>
  </div>
</template>
