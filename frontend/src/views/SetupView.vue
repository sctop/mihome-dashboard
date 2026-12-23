<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ShieldCheck, Lock } from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()

const password = ref('')
const confirmPassword = ref('')
const error = ref('')
const loading = ref(false)

async function submit() {
  error.value = ''
  if (password.value.length < 8) {
    error.value = '密码长度至少 8 位'
    return
  }
  if (password.value !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  loading.value = true
  try {
    await auth.setupPassword(password.value, confirmPassword.value)
    router.replace('/')
  } catch (e: any) {
    error.value = e.detail || e.message || '初始化失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="flex min-h-[100dvh] items-center justify-center bg-[var(--bg-canvas)] p-4 sm:p-6">
    <div class="w-full max-w-md obs-card p-5 sm:p-7 shadow-xl space-y-5 sm:space-y-6">
      <div class="flex items-center gap-3">
        <div class="flex h-11 w-11 items-center justify-center rounded-xl bg-brand/15 text-brand">
          <ShieldCheck class="h-6 w-6" />
        </div>
        <div>
          <h1 class="text-lg font-semibold">{{ $t('auth.setupTitle') }}</h1>
          <p class="text-xs text-slate-500">MiHome Dashboard · First-Run Setup</p>
        </div>
      </div>

      <p class="text-xs leading-relaxed text-slate-500 dark:text-slate-400">
        {{ $t('auth.setupDesc') }}
      </p>

      <form class="space-y-4" @submit.prevent="submit">
        <div>
          <label class="mb-1 block text-xs font-medium">{{ $t('auth.password') }}</label>
          <input
            v-model="password"
            type="password"
            autocomplete="new-password"
            placeholder="至少 8 位字符"
            class="obs-input"
            required
          />
        </div>
        <div>
          <label class="mb-1 block text-xs font-medium">{{ $t('auth.confirmPassword') }}</label>
          <input
            v-model="confirmPassword"
            type="password"
            autocomplete="new-password"
            placeholder="再次输入密码"
            class="obs-input"
            required
          />
        </div>

        <div v-if="error" class="rounded-lg bg-rose-500/10 px-3 py-2 text-xs text-rose-500">
          {{ error }}
        </div>

        <button type="submit" :disabled="loading" class="obs-btn-primary w-full !py-2.5 !text-sm">
          <Lock class="h-4 w-4" />
          {{ loading ? $t('app.loading') : $t('auth.setupSubmit') }}
        </button>
      </form>
    </div>
  </div>
</template>
