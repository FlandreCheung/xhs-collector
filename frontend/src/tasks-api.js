const fieldMessages = {
  keyword: '请输入关键词（不能只填空格）',
  target_count: '采集篇数必须是 1–100 之间的整数',
  like_prob: '点赞概率应介于 0% 和 100% 之间',
  collect_prob: '收藏概率应介于 0% 和 100% 之间',
  filters: '筛选条件无效，请重新选择',
}

async function request(path, options) {
  let response
  try {
    response = await fetch(`/api/tasks${path}`, options)
  } catch {
    throw new Error('无法连接本机服务，请确认服务已启动后重试。')
  }
  const data = await response.json().catch(() => null)
  if (response.ok && data !== null) return data
  if (response.status === 422 && Array.isArray(data?.detail)) {
    const fields = data.detail.map(({ loc }) => fieldMessages[loc?.[1]]).filter(Boolean)
    const message = [...new Set(fields)].join('。') || '请检查任务参数后重试'
    throw new Error(`${message}。`)
  }
  if ([404, 409].includes(response.status) && typeof data?.detail === 'string') throw new Error(data.detail)
  throw new Error('本机服务未能完成请求，请稍后重试。')
}

export const listTasks = () => request('')
const create = (path, body) => request(path, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})
export const createTask = (body) => create('', body)
export const searchCandidates = (body) => create('/candidate-search', body)
export const cancelTask = (id) => request(`/${id}/cancel`, { method: 'POST' })
export const taskEvents = (id) => new EventSource(`/api/tasks/${id}/events`)
