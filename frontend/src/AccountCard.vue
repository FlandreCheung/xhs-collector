<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { ElButton } from 'element-plus'

const labels = { logged_out: '未登录', logging_in: '登录中', logged_in: '已登录' }
const state = ref({ status: null, message: null })
const error = ref('')
const pending = ref(null)
const logoutFailed = ref(false)
const connectionError = '登录状态暂不可用，正在重连…'
let timer
let disposed = false
let actionVersion = 0

async function requestStatus(action = 'status') {
  const options = action === 'status' ? { cache: 'no-store' } : { method: 'POST' }
  const response = await fetch(`/api/auth/${action}`, options)
  const body = await response.json().catch(() => null)
  if (!response.ok || !Object.hasOwn(labels, body?.status)) {
    throw new Error(body?.detail || '无法读取小红书登录状态，请确认本机服务已启动。')
  }
  return body
}

async function poll() {
  const version = actionVersion
  try {
    const next = await requestStatus()
    if (version === actionVersion && !pending.value) {
      state.value = next
      if (state.value.status === 'logging_in' || error.value === connectionError) error.value = ''
    }
  } catch {
    if (version === actionVersion && !pending.value && !error.value) error.value = connectionError
  } finally {
    if (!disposed) timer = setTimeout(poll, 1500)
  }
}

async function changeLogin(action) {
  if (pending.value) return
  actionVersion++
  pending.value = action
  error.value = ''
  try {
    state.value = await requestStatus(action)
    logoutFailed.value = false
  } catch (cause) {
    if (action === 'logout') logoutFailed.value = true
    error.value = cause.message || '操作失败，请重试。'
  } finally {
    pending.value = null
  }
}

onMounted(poll)
onUnmounted(() => {
  disposed = true
  clearTimeout(timer)
})
</script>

<template>
  <section class="account" aria-label="小红书登录状态">
    <div class="account-row">
      <span class="account-icon" aria-hidden="true"></span>
      <div class="account-summary">
        <strong>小红书账号</strong>
        <div class="account-state" :data-auth-status="state.status" aria-live="polite">
          <span class="dot"></span>{{ labels[state.status] || '检查中' }}
        </div>
      </div>
      <div v-if="state.status === 'logged_in' || state.status === 'logged_out' || logoutFailed" class="account-actions">
        <ElButton v-if="state.status === 'logged_in'" type="primary" plain size="small"
          :loading="pending === 'open'" :disabled="Boolean(pending)" @click="changeLogin('open')">打开 Chrome</ElButton>
        <ElButton v-if="state.status === 'logged_in' || logoutFailed" size="small"
          :loading="pending === 'logout'" :disabled="Boolean(pending)" @click="changeLogin('logout')">退出</ElButton>
        <ElButton v-else type="primary" plain size="small"
          :loading="pending === 'login'" :disabled="Boolean(pending)" @click="changeLogin('login')">登录</ElButton>
      </div>
    </div>
    <p v-if="error || state.message" class="account-message" :class="{ error }" aria-live="polite">{{ error || state.message }}</p>
  </section>
</template>
