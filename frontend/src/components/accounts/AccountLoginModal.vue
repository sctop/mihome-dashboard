<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { X, ShieldCheck, QrCode, KeyRound, Sparkles, ExternalLink, RefreshCw } from 'lucide-vue-next'
import { apiFetch } from '@/api/client'

const props = withDefaults(
  defineProps<{
    open: boolean
    preferCalibrationOnly?: boolean
  }>(),
  { preferCalibrationOnly: false },
)
const emit = defineEmits<{ close: []; success: [] }>()

type LoginTab = 'oauth2' | 'qr' | 'password' | 'demo'
const tab = ref<LoginTab>('oauth2')
const busy = ref(false)
const error = ref('')
const infoMsg = ref('')

// 1. OAuth2 State
const oauth = reactive({
  label: '小米官方 OAuth 账号',
  region: 'cn',
  client_id: '2882303761520251711',
  redirect_uri: 'http://homeassistant.local:8123',
  device_id: '',
  authorize_url: '',
  callback_input: '',
  mqtt_enabled: true,
  showAdvanced: false,
})

// 2. QR State
const qr = reactive({
  label: '小米扫码账号',
  calibration_only: false,
  session_id: '',
  image: '',
  status: '',
  expires_in: 0,
})
let qrPollTimer: number | null = null
let qrPollActive = false

// 3. Password / Captcha / 2FA State
const pwd = reactive({
  label: '小米账号',
  calibration_only: false,
  username: '',
  password: '',
  session_id: '',
  step: 'credentials' as 'credentials' | 'captcha' | 'verify',
  captcha_image: '',
  capt_code: '',
  verify_options: [] as Array<{ channel: string; address: string }>,
  channel: 'phone',
  ticket: '',
  code_sent: false,
})

function clearQrPolling() {
  qrPollActive = false
  if (qrPollTimer) {
    window.clearTimeout(qrPollTimer)
    qrPollTimer = null
  }
}

watch(
  () => props.open,
  (isOpen) => {
    error.value = ''
    infoMsg.value = ''
    if (isOpen) {
      qr.calibration_only = props.preferCalibrationOnly
      pwd.calibration_only = props.preferCalibrationOnly
      qr.image = ''
      qr.session_id = ''
      qr.status = ''
      pwd.step = 'credentials'
    } else {
      clearQrPolling()
    }
  },
)

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape' && props.open) emit('close')
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => {
  clearQrPolling()
  window.removeEventListener('keydown', onKeydown)
})

// --- Engine A: Official OAuth2 ---
async function generateOAuthUrl() {
  error.value = ''
  busy.value = true
  try {
    const res = await apiFetch<{ authorize_url: string; device_id: string }>('/accounts/oauth/start', {
      method: 'POST',
      body: JSON.stringify({ client_id: oauth.client_id, redirect_uri: oauth.redirect_uri }),
    })
    oauth.authorize_url = res.authorize_url
    oauth.device_id = res.device_id || ''
    window.open(res.authorize_url, '_blank')
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

async function completeOAuth() {
  error.value = ''
  busy.value = true
  try {
    await apiFetch('/accounts/oauth/complete', {
      method: 'POST',
      body: JSON.stringify({
        callback_input: oauth.callback_input,
        label: oauth.label,
        region: oauth.region,
        client_id: oauth.client_id,
        redirect_uri: oauth.redirect_uri,
        device_id: oauth.device_id || null,
        mqtt_enabled: oauth.mqtt_enabled,
      }),
    })
    emit('success')
    emit('close')
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

// --- Engine B1: QR Login (strict sequential polling — never overlaps!) ---
async function pollQrOnce(sessionId: string) {
  if (!qrPollActive || qr.session_id !== sessionId) return
  try {
    const st = await apiFetch<any>(`/accounts/qr/${sessionId}/status`)
    if (!qrPollActive || qr.session_id !== sessionId) return
    qr.status = st.status
    if (st.status === 'completed') {
      clearQrPolling()
      emit('success')
      emit('close')
      return
    }
    if (st.status === 'expired' || st.status === 'failed') {
      clearQrPolling()
      error.value = st.error || '二维码已过期，请刷新重试'
      return
    }
  } catch (e: any) {
    if (!qrPollActive) return
    if (e?.status && e.status >= 400 && e.status < 500) {
      clearQrPolling()
      error.value = e.detail || '扫码会话已失效，请重新生成二维码'
      return
    }
  }
  if (qrPollActive) {
    qrPollTimer = window.setTimeout(() => pollQrOnce(sessionId), 2000)
  }
}

async function startQr() {
  clearQrPolling()
  error.value = ''
  busy.value = true
  try {
    const res = await apiFetch<any>('/accounts/qr/start', {
      method: 'POST',
      body: JSON.stringify({
        label: qr.label,
        calibration_only: qr.calibration_only,
      }),
    })
    qr.session_id = res.session_id
    qr.image = res.qr_image_base64
    qr.status = res.status
    qr.expires_in = res.expires_in

    qrPollActive = true
    qrPollTimer = window.setTimeout(() => pollQrOnce(res.session_id), 2000)
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

// --- Engine B2: Password + Captcha + 2FA ---
async function submitPassword() {
  error.value = ''
  busy.value = true
  try {
    const res = await apiFetch<any>('/accounts/password/start', {
      method: 'POST',
      body: JSON.stringify({
        username: pwd.username,
        password: pwd.password,
        label: pwd.label,
        calibration_only: pwd.calibration_only,
      }),
    })
    handlePasswordResponse(res)
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

async function submitCaptcha() {
  error.value = ''
  busy.value = true
  try {
    const res = await apiFetch<any>('/accounts/password/captcha', {
      method: 'POST',
      body: JSON.stringify({ session_id: pwd.session_id, capt_code: pwd.capt_code }),
    })
    handlePasswordResponse(res)
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

async function send2faCode() {
  error.value = ''
  busy.value = true
  try {
    await apiFetch('/accounts/password/2fa/send', {
      method: 'POST',
      body: JSON.stringify({ session_id: pwd.session_id, channel: pwd.channel }),
    })
    pwd.code_sent = true
    infoMsg.value = '验证码已发送，请查收短信或邮件'
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

async function verify2faCode() {
  error.value = ''
  busy.value = true
  try {
    const res = await apiFetch<any>('/accounts/password/2fa/verify', {
      method: 'POST',
      body: JSON.stringify({ session_id: pwd.session_id, ticket: pwd.ticket, channel: pwd.channel }),
    })
    handlePasswordResponse(res)
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}

function handlePasswordResponse(res: any) {
  pwd.session_id = res.session_id
  if (res.status === 'completed') {
    emit('success')
    emit('close')
  } else if (res.status === 'captcha_required') {
    pwd.step = 'captcha'
    pwd.captcha_image = res.captcha_image_base64 || ''
    pwd.capt_code = ''
    error.value = res.error || '请输入图形验证码'
  } else if (res.status === 'verify_required') {
    pwd.step = 'verify'
    pwd.verify_options = res.verify_options || []
    pwd.channel = pwd.verify_options[0]?.channel || 'phone'
    infoMsg.value = res.error || '需要完成二次验证'
  } else {
    error.value = res.error || '登录失败，请检查账号密码或改用 OAuth2 / 扫码登录'
  }
}

async function addDemo() {
  error.value = ''
  busy.value = true
  try {
    await apiFetch('/accounts/demo', { method: 'POST' })
    emit('success')
    emit('close')
  } catch (e: any) {
    error.value = e.detail || e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-xs p-2 sm:p-4"
      @click.self="emit('close')"
    >
      <div class="w-full max-w-xl obs-card shadow-2xl overflow-hidden text-xs flex flex-col max-h-[92dvh]">
        <div class="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-4 sm:px-5 py-3 sm:py-3.5 shrink-0">
          <h3 class="text-sm font-semibold truncate">绑定小米账号（自动检测中国区 / 国际区）</h3>
          <button class="obs-btn !p-1.5 sm:!p-1 shrink-0" @click="emit('close')">
            <X class="h-4 w-4" />
          </button>
        </div>

        <!-- Auth Mode Tabs -->
        <div class="grid grid-cols-4 border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-center shrink-0">
          <button
            class="flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 px-1 py-2 sm:py-2.5 text-[11px] sm:text-xs font-medium whitespace-nowrap border-b-2 transition-colors"
            :class="tab === 'oauth2' ? 'border-brand text-brand bg-[var(--bg-surface)]' : 'border-transparent text-slate-500'"
            @click="tab = 'oauth2'; clearQrPolling()"
          >
            <ShieldCheck class="h-3.5 w-3.5 shrink-0" />
            <span class="hidden sm:inline">官方 OAuth2</span>
            <span class="sm:hidden">OAuth2</span>
          </button>
          <button
            class="flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 px-1 py-2 sm:py-2.5 text-[11px] sm:text-xs font-medium whitespace-nowrap border-b-2 transition-colors"
            :class="tab === 'qr' ? 'border-brand text-brand bg-[var(--bg-surface)]' : 'border-transparent text-slate-500'"
            @click="tab = 'qr'"
          >
            <QrCode class="h-3.5 w-3.5 shrink-0" />
            <span class="hidden sm:inline">扫码登录</span>
            <span class="sm:hidden">扫码</span>
          </button>
          <button
            class="flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 px-1 py-2 sm:py-2.5 text-[11px] sm:text-xs font-medium whitespace-nowrap border-b-2 transition-colors"
            :class="tab === 'password' ? 'border-brand text-brand bg-[var(--bg-surface)]' : 'border-transparent text-slate-500'"
            @click="tab = 'password'; clearQrPolling()"
          >
            <KeyRound class="h-3.5 w-3.5 shrink-0" />
            <span class="hidden sm:inline">密码/验证码</span>
            <span class="sm:hidden">密码登录</span>
          </button>
          <button
            class="flex flex-col sm:flex-row items-center justify-center gap-1 sm:gap-1.5 px-1 py-2 sm:py-2.5 text-[11px] sm:text-xs font-medium whitespace-nowrap border-b-2 transition-colors"
            :class="tab === 'demo' ? 'border-brand text-brand bg-[var(--bg-surface)]' : 'border-transparent text-slate-500'"
            @click="tab = 'demo'; clearQrPolling()"
          >
            <Sparkles class="h-3.5 w-3.5 shrink-0" />
            <span class="hidden sm:inline">演示模拟</span>
            <span class="sm:hidden">演示</span>
          </button>
        </div>

        <div class="flex-1 overflow-y-auto p-4 sm:p-5 pb-safe space-y-4">
          <div v-if="error" class="rounded-lg bg-rose-500/10 px-3 py-2 text-rose-500">{{ error }}</div>
          <div v-if="infoMsg" class="rounded-lg bg-sky-500/10 px-3 py-2 text-sky-500">{{ infoMsg }}</div>

          <!-- TAB 1: Official ha_xiaomi_home OAuth2 -->
          <div v-if="tab === 'oauth2'" class="space-y-3">
            <div class="rounded-lg bg-emerald-500/10 border border-emerald-500/20 p-3 text-emerald-700 dark:text-emerald-300 leading-relaxed">
              <b>推荐首选：</b>复用小米官方 Home Assistant (`ha_xiaomi_home`) OAuth2 授权体系与云端 MQTT 实时推送，风控风险最低，授权后系统会自动探测中国区与国际区全部家庭设备。
            </div>

            <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label class="mb-1 block font-medium">账号备注名</label>
                <input v-model="oauth.label" class="obs-input !text-xs" />
              </div>
              <div>
                <label class="mb-1 block font-medium">初始授权节点</label>
                <select v-model="oauth.region" class="obs-input !text-xs">
                  <option value="cn">中国大陆 (cn)</option>
                  <option value="sg">新加坡 / 亚太 (sg)</option>
                  <option value="de">欧洲 (de)</option>
                  <option value="us">美国 (us)</option>
                  <option value="ru">俄罗斯 (ru)</option>
                  <option value="i2">印度 (i2)</option>
                </select>
              </div>
            </div>

            <div class="rounded-lg border border-[var(--border-subtle)] p-3 space-y-2">
              <div class="font-medium">步骤 1：前往小米官方授权页登录</div>
              <button class="obs-btn w-full justify-center" :disabled="busy" @click="generateOAuthUrl">
                <ExternalLink class="h-3.5 w-3.5 text-brand" />
                打开小米官方 OAuth2 登录授权页
              </button>
              <p class="text-[11px] text-slate-400">
                在弹出页面完成登录确认后，浏览器会跳转到类似 <code>http://homeassistant.local:8123/?code=...</code> 的地址（即使页面显示无法访问，直接复制地址栏完整 URL 即可）。注意：小米授权码<b>单次有效且约 60 秒内过期</b>，失败后需重新打开授权页获取新链接。
              </p>
            </div>

            <div>
              <label class="mb-1 block font-medium">步骤 2：粘贴回调完整 URL 或授权码 (code)</label>
              <input
                v-model="oauth.callback_input"
                placeholder="http://homeassistant.local:8123/?code=XXXX&state=YYYY"
                class="obs-input !text-xs font-mono"
              />
            </div>

            <div class="flex flex-wrap items-center justify-between gap-2">
              <label class="inline-flex items-center gap-1.5 cursor-pointer">
                <input v-model="oauth.mqtt_enabled" type="checkbox" class="accent-brand shrink-0" />
                <span>启用官方云端 MQTT 实时属性变化推送</span>
              </label>
              <button class="text-slate-400 hover:text-brand whitespace-nowrap" @click="oauth.showAdvanced = !oauth.showAdvanced">
                {{ oauth.showAdvanced ? '隐藏高级参数' : '自定义 OAuth 参数' }}
              </button>
            </div>

            <div v-if="oauth.showAdvanced" class="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
              <input v-model="oauth.client_id" placeholder="client_id" class="obs-input !text-xs font-mono" />
              <input v-model="oauth.redirect_uri" placeholder="redirect_uri" class="obs-input !text-xs font-mono" />
            </div>

            <button
              class="obs-btn-primary w-full !py-2"
              :disabled="busy || !oauth.callback_input.trim()"
              @click="completeOAuth"
            >
              {{ busy ? '正在换取 Token 并扫描区域设备...' : '完成 OAuth2 绑定并同步设备' }}
            </button>
          </div>

          <!-- TAB 2: QR Code Login -->
          <div v-else-if="tab === 'qr'" class="space-y-4 text-center">
            <div class="text-left space-y-2.5">
              <div>
                <label class="mb-1 block font-medium">账号备注名</label>
                <input v-model="qr.label" class="obs-input !text-xs" />
              </div>
              <label class="flex items-start gap-2 rounded-lg border border-sky-500/30 bg-sky-500/5 p-2.5 cursor-pointer">
                <input v-model="qr.calibration_only" type="checkbox" class="accent-brand mt-0.5" :disabled="Boolean(qr.image)" />
                <span class="text-[11px] leading-relaxed">
                  <b>仅用于电费校准</b>（推荐：已通过官方 OAuth2 接入时勾选。不参与 5s 数据采集、不在看板产生重复设备，仅在电费校准页可见）
                </span>
              </label>
            </div>

            <div v-if="qr.image" class="flex flex-col items-center space-y-2 py-2">
              <img :src="qr.image" alt="Xiaomi QR" class="h-48 w-48 rounded-xl border border-[var(--border-subtle)] bg-white p-2" />
              <div class="text-xs font-medium text-brand">
                <template v-if="qr.status === 'syncing'">登录成功！正在保存并同步账号，请稍候...</template>
                <template v-else-if="qr.status === 'scanned'">已扫码，请在手机米家/小米账号中点击确认</template>
                <template v-else>请使用米家 App 或小米手机“设置 → 小米账号”扫码</template>
              </div>
              <button class="obs-btn" :disabled="qr.status === 'syncing'" @click="startQr">
                <RefreshCw class="h-3.5 w-3.5" /> 刷新二维码
              </button>
            </div>
            <div v-else class="py-6">
              <button class="obs-btn-primary !px-6 !py-2.5" :disabled="busy" @click="startQr">
                <QrCode class="h-4 w-4" />
                {{ busy ? '正在获取小米登录二维码...' : '生成小米扫码登录二维码' }}
              </button>
            </div>
          </div>

          <!-- TAB 3: Password + Captcha + 2FA -->
          <div v-else-if="tab === 'password'" class="space-y-3">
            <template v-if="pwd.step === 'credentials'">
              <div>
                <label class="mb-1 block font-medium">账号备注名</label>
                <input v-model="pwd.label" class="obs-input !text-xs" />
              </div>
              <div>
                <label class="mb-1 block font-medium">小米账号（手机号 / 邮箱 / Mi ID）</label>
                <input v-model="pwd.username" class="obs-input !text-xs" placeholder="请输入账号" />
              </div>
              <div>
                <label class="mb-1 block font-medium">登录密码</label>
                <input v-model="pwd.password" type="password" class="obs-input !text-xs" placeholder="仅用于本次登录换取加密 Token，不落盘明文密码" />
              </div>
              <label class="flex items-start gap-2 rounded-lg border border-sky-500/30 bg-sky-500/5 p-2.5 cursor-pointer">
                <input v-model="pwd.calibration_only" type="checkbox" class="accent-brand mt-0.5" />
                <span class="text-[11px] leading-relaxed">
                  <b>仅用于电费校准</b>（不参与 5s 数据采集、不展示重复设备，仅在电费校准页可见）
                </span>
              </label>
              <button
                class="obs-btn-primary w-full !py-2"
                :disabled="busy || !pwd.username || !pwd.password"
                @click="submitPassword"
              >
                {{ busy ? '正在连接小米认证服务...' : '登录并自动检测区域' }}
              </button>
            </template>

            <template v-else-if="pwd.step === 'captcha'">
              <div class="flex flex-col items-center gap-3">
                <img v-if="pwd.captcha_image" :src="pwd.captcha_image" class="h-14 rounded border bg-white" />
                <input v-model="pwd.capt_code" placeholder="输入图中验证码" class="obs-input max-w-xs text-center font-mono" />
                <button class="obs-btn-primary" :disabled="busy || !pwd.capt_code" @click="submitCaptcha">
                  提交图形验证码
                </button>
              </div>
            </template>

            <template v-else-if="pwd.step === 'verify'">
              <div class="space-y-3">
                <div class="font-medium">请选择安全验证方式：</div>
                <div class="flex flex-wrap gap-2">
                  <button
                    v-for="opt in pwd.verify_options"
                    :key="opt.channel"
                    class="obs-btn flex-1 justify-center"
                    :class="pwd.channel === opt.channel ? '!border-brand text-brand' : ''"
                    @click="pwd.channel = opt.channel"
                  >
                    {{ opt.channel === 'phone' ? '短信验证' : '邮箱验证' }} ({{ opt.address }})
                  </button>
                </div>
                <button class="obs-btn w-full justify-center" :disabled="busy" @click="send2faCode">
                  {{ pwd.code_sent ? '重新发送验证码' : '发送 6 位验证码' }}
                </button>
                <input v-model="pwd.ticket" placeholder="输入收到的短信/邮箱验证码" class="obs-input font-mono text-center" />
                <button class="obs-btn-primary w-full !py-2" :disabled="busy || !pwd.ticket" @click="verify2faCode">
                  提交验证码完成登录
                </button>
              </div>
            </template>
          </div>

          <!-- TAB 4: Demo Simulator -->
          <div v-else class="space-y-3 text-center py-4">
            <p class="text-slate-400 leading-relaxed">
              一键注入包含中国区 + 新加坡国际区 2 个家庭、9 台智能设备（机柜插座、空调伴侣、空净、温湿度/CO2、门窗/人体传感器）及 24 小时历史遥测的模拟账号，每 5 秒持续生成真实波动数据。
            </p>
            <button class="obs-btn-primary !px-6 !py-2.5" :disabled="busy" @click="addDemo">
              <Sparkles class="h-4 w-4" />
              {{ busy ? '正在初始化演示数据...' : '添加多区域演示账号' }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
</template>
