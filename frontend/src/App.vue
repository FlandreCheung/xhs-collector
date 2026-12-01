<script setup>
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import { ElButton, ElProgress, ElRadioButton, ElRadioGroup } from 'element-plus'
import xiaohongshuIcon from './assets/xiaohongshu-app-icon.webp'
import { filterGroups, loadForm, saveForm, targetLimit, taskPayload, validateForm } from './task-form'

const form = reactive(loadForm())
const submitted = ref(false)
const errors = computed(() => submitted.value ? validateForm(form) : {})
const payload = ref(null)
const status = ref('idle')
const progress = ref(0)
const logs = ref([])
const statusLabels = { idle: '等待开始', running: '模拟运行中', completed: '模拟完成', cancelled: '已取消' }
const stages = [
  [15, '模拟搜索已完成，正在收集候选笔记。'],
  [35, '候选列表已准备，开始模拟逐篇采集。'],
  [60, '已处理部分候选，模拟采集继续。'],
  [85, '正在汇总模拟结果。'],
  [100, '模拟采集完成。'],
]
let timer

watch(form, saveForm, { flush: 'sync' })
onUnmounted(stopTimer)

function appendLog(message) {
  const timestamp = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  logs.value.push({ timestamp, message })
}

function stopTimer() {
  clearInterval(timer)
  timer = undefined
}

function startTask() {
  if (status.value === 'running') return
  submitted.value = true
  const firstError = Object.keys(errors.value)[0]
  if (firstError) {
    document.getElementById(firstError)?.focus()
    return
  }

  payload.value = taskPayload(form)
  status.value = 'running'
  progress.value = 0
  logs.value = []
  appendLog(`已创建模拟任务，目标 ${payload.value.target_count} 篇。`)

  let stage = 0
  timer = setInterval(() => {
    const [percent, message] = stages[stage++]
    progress.value = percent
    appendLog(message)
    if (stage === stages.length) {
      stopTimer()
      status.value = 'completed'
    }
  }, 800)
}

function cancelTask() {
  if (status.value !== 'running') return
  stopTimer()
  status.value = 'cancelled'
  appendLog('已取消模拟采集。')
}
</script>

<template>
  <header class="app-header">
    <div class="header-inner">
      <span class="brand">
        <img class="brand-icon" :src="xiaohongshuIcon" width="30" height="30" alt="" />
        小红书笔记采集工具
      </span>
      <span class="mode"><span class="dot"></span> 模拟模式</span>
    </div>
  </header>

  <main class="workspace">
    <div class="page-heading">
      <div>
        <h1>笔记采集</h1>
        <p>设置搜索条件，预览任务参数并试跑采集流程。</p>
      </div>
      <section class="account" aria-label="小红书登录状态">
        <span class="account-icon" aria-hidden="true"></span>
        <div><strong>小红书账号</strong><div class="account-state"><span class="dot"></span> 未登录</div></div>
      </section>
    </div>

    <div class="dashboard">
      <section class="card task-card" aria-labelledby="task-title">
        <div class="card-heading"><h2 id="task-title">新建任务</h2></div>
        <form class="task-form" novalidate @submit.prevent="startTask">
          <div class="input-grid">
            <div class="field">
              <label for="keyword">关键词 <span class="required" aria-hidden="true">*</span></label>
              <input id="keyword" v-model="form.keyword" placeholder="例如：露营" required
                :aria-invalid="Boolean(errors.keyword)" :aria-describedby="errors.keyword ? 'keyword-error' : undefined" />
              <span v-if="errors.keyword" id="keyword-error" class="error">{{ errors.keyword }}</span>
            </div>
            <div class="field">
              <label for="target_count">采集篇数 <span class="required" aria-hidden="true">*</span></label>
              <div class="with-unit">
                <input id="target_count" v-model.number="form.target_count" type="number" min="1" :max="targetLimit" required
                  :aria-invalid="Boolean(errors.target_count)" aria-describedby="target-count-hint" />
                <span class="unit">篇</span>
              </div>
              <span id="target-count-hint" :class="errors.target_count ? 'error' : 'field-hint'">{{ errors.target_count || `每次 1–${targetLimit} 篇` }}</span>
            </div>
          </div>

          <div class="form-section">
            <h3>搜索筛选</h3>
            <div v-for="group in filterGroups" :key="group.name" class="filter-row">
              <span class="filter-label">{{ group.label }}</span>
              <ElRadioGroup v-model="form.filters[group.name]" :aria-label="group.label" :name="group.name">
                <ElRadioButton v-for="(label, value) in group.options" :key="value" :value="value">{{ label }}</ElRadioButton>
              </ElRadioGroup>
            </div>
          </div>

          <div class="form-section">
            <h3>互动设置 <span class="field-hint">设为 0% 即关闭</span></h3>
            <div class="prob-grid">
              <div v-for="[key, label] in [['like_percent', '点赞概率'], ['collect_percent', '收藏概率']]" :key="key" class="field">
                <label :for="key">{{ label }}</label>
                <div class="with-unit">
                  <input :id="key" v-model.number="form[key]" type="number" min="0" max="100" step="any" required
                    :aria-invalid="Boolean(errors[key])" :aria-describedby="errors[key] ? `${key}-error` : undefined" />
                  <span class="unit">%</span>
                </div>
                <span v-if="errors[key]" :id="`${key}-error`" class="error">{{ errors[key] }}</span>
              </div>
            </div>
          </div>

          <div class="actions">
            <ElButton type="primary" native-type="submit" :disabled="status === 'running'">开始采集</ElButton>
          </div>
        </form>
      </section>

      <div class="monitor">
        <section class="card progress-card" aria-labelledby="progress-title">
          <div class="card-heading">
            <h2 id="progress-title">运行进度</h2>
            <span class="status" :data-status="status" role="status"><span class="dot"></span>{{ statusLabels[status] }}</span>
          </div>
          <div class="run-content">
            <div class="progress-caption"><span>任务进度</span><strong>{{ progress }}%</strong></div>
            <ElProgress :percentage="progress" :show-text="false" :stroke-width="7" aria-label="任务进度" />
            <div class="log-heading">
              <h3>运行日志</h3>
              <ElButton v-if="status === 'running'" size="small" @click="cancelTask">取消采集</ElButton>
            </div>
            <div class="log" role="log" aria-label="运行日志">
              <p v-if="!logs.length" class="log-placeholder">开始采集后，日志会显示在这里。</p>
              <ol v-else>
                <li v-for="({ timestamp, message }, index) in logs" :key="index"><time>{{ timestamp }}</time><span>{{ message }}</span></li>
              </ol>
            </div>
          </div>
        </section>

        <section class="card payload-card" aria-labelledby="payload-title">
          <div class="card-heading"><h2 id="payload-title">任务参数</h2><span class="format-tag">JSON</span></div>
          <div class="payload-content">
            <pre v-if="payload" aria-label="任务参数 JSON">{{ JSON.stringify(payload, null, 2) }}</pre>
            <p v-else class="payload-placeholder">提交任务后，这里会显示发送给后端的参数。</p>
          </div>
        </section>
      </div>
    </div>

    <section class="card history" aria-labelledby="history-title">
      <div class="card-heading"><h2 id="history-title">任务列表</h2></div>
      <p>暂无任务记录。接入后端后将在此显示。</p>
    </section>
  </main>
</template>
