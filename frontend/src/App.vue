<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ElButton, ElProgress, ElRadioButton, ElRadioGroup } from 'element-plus'
import AccountCard from './AccountCard.vue'
import xiaohongshuIcon from './assets/xiaohongshu-app-icon.webp'
import { filterGroups, loadForm, saveForm, targetLimit, taskPayload, validateForm } from './task-form'
import * as api from './tasks-api'

const form = reactive(loadForm())
const submitted = ref(null)
const errors = computed(() => {
  if (!submitted.value) return {}
  const validation = validateForm(form)
  if (submitted.value === 'candidate_search') {
    delete validation.like_percent
    delete validation.collect_percent
  }
  return validation
})
const tasks = reactive(new Map())
const sortedTasks = computed(() => [...tasks.values()].sort((a, b) => b.id - a.id))
const streams = new Map()
const reconnecting = reactive(new Set())
const selectedId = ref(null)
const selectedTask = computed(() => tasks.get(selectedId.value))
const payload = computed(() => {
  if (!selectedTask.value) return null
  const { keyword, filters, target_count, like_prob, collect_prob, mode } = selectedTask.value
  if (mode === 'candidate_search') return { keyword, filters, target_count }
  return { keyword, filters, target_count, like_prob, collect_prob }
})
const statusLabels = { idle: '等待开始', queued: '排队中', running: '模拟运行中', completed: '模拟完成', failed: '模拟失败', cancelled: '已取消' }
const candidateLabels = { running: '搜索中', completed: '搜索完成', failed: '搜索失败' }
const taskStatusLabel = (task) => (task?.mode === 'candidate_search' && candidateLabels[task.status])
  || statusLabels[task?.status ?? 'idle']
const status = computed(() => selectedTask.value?.status ?? 'idle')
const progress = computed(() => selectedTask.value?.progress ?? 0)
const logs = computed(() => selectedTask.value?.logs ?? [])
const active = (task) => task && ['queued', 'running'].includes(task.status)
const submitting = ref(null)
const cancelling = ref(false)
const loadingHistory = ref(true)
const historyError = ref('')
const submitError = ref('')
const cancelError = ref('')
const timeFormat = new Intl.DateTimeFormat('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })

watch(form, saveForm, { flush: 'sync' })
onMounted(loadHistory)
onUnmounted(() => {
  for (const stream of streams.values()) stream.close()
  streams.clear()
})

function closeStream(id) {
  streams.get(id)?.close()
  streams.delete(id)
  reconnecting.delete(id)
}

function storeTask(task) {
  const current = tasks.get(task.id)
  if (current && current.logs.length > task.logs.length) return
  tasks.set(task.id, task)
  if (!active(task)) {
    closeStream(task.id)
    return
  }
  if (streams.has(task.id)) return
  const source = api.taskEvents(task.id)
  streams.set(task.id, source)
  source.addEventListener('task', (event) => {
    reconnecting.delete(task.id)
    storeTask(JSON.parse(event.data))
  })
  source.onerror = () => reconnecting.add(task.id)
}

async function loadHistory() {
  loadingHistory.value = true
  historyError.value = ''
  try {
    const history = await api.listTasks()
    for (const task of history) storeTask(task)
    if (selectedId.value === null && history.length) selectedId.value = history[0].id
  } catch (error) {
    historyError.value = error.message
  } finally {
    loadingHistory.value = false
  }
}

function selectTask(id) {
  selectedId.value = id
  cancelError.value = ''
}

async function startTask(mode = 'candidate_search') {
  if (submitting.value || active(selectedTask.value)) return
  submitError.value = ''
  submitted.value = mode
  const firstError = Object.keys(errors.value)[0]
  if (firstError) {
    document.getElementById(firstError)?.focus()
    return
  }
  submitting.value = mode
  try {
    const task = mode === 'candidate_search'
      ? await api.searchCandidates({ keyword: form.keyword.trim(), filters: { ...form.filters }, target_count: form.target_count })
      : await api.createTask(taskPayload(form))
    storeTask(task)
    selectTask(task.id)
  } catch (error) {
    submitError.value = error.message
  } finally {
    submitting.value = null
  }
}

async function cancelTask() {
  if (cancelling.value || !active(selectedTask.value)) return
  const id = selectedId.value
  cancelling.value = true
  cancelError.value = ''
  try {
    storeTask(await api.cancelTask(id))
  } catch (error) {
    if (selectedId.value === id) cancelError.value = error.message
  } finally {
    cancelling.value = false
  }
}
</script>

<template>
  <header class="app-header">
    <div class="header-inner">
      <span class="brand">
        <img class="brand-icon" :src="xiaohongshuIcon" width="30" height="30" alt="" />
        小红书笔记采集工具
      </span>
      <span class="mode"><span class="dot"></span> 候选搜索</span>
    </div>
  </header>

  <main class="workspace">
    <div class="page-heading">
      <div>
        <h1>笔记采集</h1>
        <p>按关键词搜索候选笔记，查看实际找到的数量。</p>
      </div>
      <AccountCard />
    </div>

    <div class="dashboard">
      <section class="card task-card" aria-labelledby="task-title">
        <div class="card-heading"><h2 id="task-title">新建任务</h2></div>
        <form class="task-form" novalidate @submit.prevent="startTask()">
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
            <ElButton type="primary" native-type="submit" :loading="submitting === 'candidate_search'"
              :disabled="Boolean(submitting) || active(selectedTask)">搜索候选</ElButton>
            <ElButton :loading="submitting === 'simulation'" :disabled="Boolean(submitting) || active(selectedTask)"
              @click="startTask('simulation')">开始采集</ElButton>
          </div>
          <p class="field-hint request-error">「搜索候选」会应用上方筛选条件。「开始采集」运行模拟任务。</p>
          <p v-if="submitError" class="error request-error" role="alert">{{ submitError }}</p>
        </form>
      </section>

      <div class="monitor">
        <section class="card progress-card" aria-labelledby="progress-title">
          <div class="card-heading">
            <h2 id="progress-title">运行进度</h2>
            <span class="status" :data-status="status" role="status"><span class="dot"></span>{{ taskStatusLabel(selectedTask) }}</span>
          </div>
          <div class="run-content">
            <p v-if="selectedTask?.mode === 'candidate_search'" class="candidate-count">候选笔记 {{ selectedTask.candidate_count }} / {{ selectedTask.target_count }} 条</p>
            <div class="progress-caption"><span>任务进度</span><strong>{{ progress }}%</strong></div>
            <ElProgress :percentage="progress" :show-text="false" :stroke-width="7" aria-label="任务进度" />
            <div class="log-heading">
              <h3>运行日志</h3>
              <ElButton v-if="active(selectedTask)" size="small" :loading="cancelling" @click="cancelTask">取消采集</ElButton>
            </div>
            <p v-if="reconnecting.has(selectedId)" class="field-hint request-error" aria-live="polite">进度连接已中断，正在重连…</p>
            <p v-if="cancelError" class="error request-error" role="alert">{{ cancelError }}</p>
            <div class="log" role="log" aria-label="运行日志">
              <p v-if="!logs.length" class="log-placeholder">开始采集后，日志会显示在这里。</p>
              <ol v-else>
                <li v-for="({ timestamp, message }, index) in logs" :key="index"><time :datetime="timestamp">{{ timeFormat.format(new Date(timestamp)) }}</time><span>{{ message }}</span></li>
              </ol>
            </div>
          </div>
        </section>

        <section class="card payload-card" aria-labelledby="payload-title">
          <div class="card-heading"><h2 id="payload-title">任务参数</h2><span class="format-tag">JSON</span></div>
          <div class="payload-content">
            <pre v-if="payload" aria-label="任务参数 JSON">{{ JSON.stringify(payload, null, 2) }}</pre>
            <p v-else class="payload-placeholder">提交或选择任务后，这里会显示保存的参数。</p>
          </div>
        </section>
      </div>
    </div>

    <section class="card history" aria-labelledby="history-title">
      <div class="card-heading"><h2 id="history-title">任务列表</h2></div>
      <p v-if="historyError" role="alert" class="error">{{ historyError }} <ElButton size="small" @click="loadHistory">重试</ElButton></p>
      <p v-else-if="loadingHistory">正在载入任务…</p>
      <p v-else-if="!sortedTasks.length">暂无任务记录。</p>
      <ul v-if="sortedTasks.length" class="history-list">
        <li v-for="task in sortedTasks" :key="task.id">
          <button type="button" class="history-task" :aria-pressed="task.id === selectedId" @click="selectTask(task.id)">
            <span class="task-name">{{ task.keyword }} <small>#{{ task.id }}</small></span>
            <span v-if="task.mode === 'candidate_search'" class="task-count">候选 {{ task.candidate_count }} / {{ task.target_count }} 条</span>
            <span v-else class="task-count">{{ task.target_count }} 篇 · {{ task.progress }}%</span>
            <span class="status" :data-status="task.status"><span class="dot"></span>{{ taskStatusLabel(task) }}</span>
          </button>
        </li>
      </ul>
    </section>
  </main>
</template>
