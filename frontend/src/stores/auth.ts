import { defineStore } from 'pinia'
import { ref } from 'vue'
import { apiFetch } from '@/api/client'
import type { AuthStatus } from '@/types/api'

export const useAuthStore = defineStore('auth', () => {
  const setupCompleted = ref<boolean>(true)
  const authenticated = ref<boolean>(false)
  const demoMode = ref<boolean>(false)
  const loaded = ref<boolean>(false)

  async function checkStatus(): Promise<AuthStatus> {
    const res = await apiFetch<AuthStatus>('/auth/status')
    setupCompleted.value = res.setup_completed
    authenticated.value = res.authenticated
    demoMode.value = res.demo_mode
    loaded.value = true
    return res
  }

  async function setupPassword(password: string, confirmPassword: string) {
    await apiFetch('/auth/setup', {
      method: 'POST',
      body: JSON.stringify({ password, confirm_password: confirmPassword }),
    })
    setupCompleted.value = true
    authenticated.value = true
  }

  async function login(password: string) {
    await apiFetch('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    })
    authenticated.value = true
  }

  async function logout() {
    await apiFetch('/auth/logout', { method: 'POST' })
    authenticated.value = false
  }

  return {
    setupCompleted,
    authenticated,
    demoMode,
    loaded,
    checkStatus,
    setupPassword,
    login,
    logout,
  }
})
