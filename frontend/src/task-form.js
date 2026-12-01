export const filterGroups = [
  { name: 'sort', label: '排序依据', options: { general: '综合', latest: '最新', most_liked: '最多点赞', most_commented: '最多评论', most_collected: '最多收藏' } },
  { name: 'note_type', label: '笔记类型', options: { all: '不限', video: '视频', image_text: '图文' } },
  { name: 'time_range', label: '发布时间', options: { all: '不限', day: '一天内', week: '一周内', half_year: '半年内' } },
  { name: 'scope', label: '搜索范围', options: { all: '不限', viewed: '已看过', unviewed: '未看过', followed: '已关注' } },
  { name: 'distance', label: '位置距离', options: { all: '不限', same_city: '同城', nearby: '附近' } },
]

export const targetLimit = 100
const storageKey = 'xhs-collector:task-form:v1'
const defaultNumbers = { target_count: 30, like_percent: 5, collect_percent: 5 }

export function loadForm() {
  let saved
  try {
    saved = JSON.parse(localStorage.getItem(storageKey))
  } catch {
    // Storage may be disabled or contain invalid JSON.
  }

  const filters = Object.fromEntries(filterGroups.map(({ name, options }) => {
    const value = saved?.filters?.[name]
    return [name, Object.hasOwn(options, value) ? value : Object.keys(options)[0]]
  }))
  const numbers = Object.fromEntries(Object.entries(defaultNumbers).map(([name, fallback]) => {
    const value = saved?.[name]
    return [name, value === '' || Number.isFinite(value) ? value : fallback]
  }))

  return {
    keyword: typeof saved?.keyword === 'string' ? saved.keyword : '',
    filters,
    ...numbers,
  }
}

export function saveForm(form) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(form))
  } catch {
    // The current form remains usable when storage isn't available.
  }
}

export function validateForm(form) {
  const errors = {}
  if (!form.keyword.trim()) errors.keyword = '请输入关键词（不能只填空格）'
  if (!Number.isInteger(form.target_count) || form.target_count < 1 || form.target_count > targetLimit) {
    errors.target_count = `请输入 1–${targetLimit} 之间的整数`
  }
  for (const field of ['like_percent', 'collect_percent']) {
    const value = form[field]
    if (!Number.isFinite(value) || value < 0 || value > 100) {
      errors[field] = '请输入 0–100 之间的百分数'
    }
  }
  return errors
}

export function taskPayload(form) {
  return {
    keyword: form.keyword.trim(),
    filters: { ...form.filters },
    target_count: form.target_count,
    like_prob: form.like_percent / 100,
    collect_prob: form.collect_percent / 100,
  }
}
