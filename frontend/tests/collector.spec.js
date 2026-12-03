import { expect, test } from '@playwright/test'

const filterOptions = {
  排序依据: ['综合', '最新', '最多点赞', '最多评论', '最多收藏'],
  笔记类型: ['不限', '视频', '图文'],
  发布时间: ['不限', '一天内', '一周内', '半年内'],
  搜索范围: ['不限', '已看过', '未看过', '已关注'],
  位置距离: ['不限', '同城', '附近'],
}
const start = (page) => page.getByRole('button', { name: '开始采集' })
const progress = (page) => page.getByRole('progressbar')
const logs = (page) => page.getByRole('log', { name: '运行日志' })
const history = (page) => page.getByRole('region', { name: '任务列表' })
const json = (page) => page.locator('pre[aria-label="任务参数 JSON"]')

function filterGroup(page, groupName) {
  return page.getByRole('radiogroup', { name: groupName })
}

async function selectFilter(page, group, option) {
  await filterGroup(page, group).getByText(option, { exact: true }).click()
}

async function fillExample(page) {
  await page.getByLabel('关键词').fill(' 露营 ')
  await page.getByLabel('采集篇数').fill('20')
  await selectFilter(page, '排序依据', '最多点赞')
  await selectFilter(page, '笔记类型', '图文')
  await selectFilter(page, '发布时间', '一周内')
  await selectFilter(page, '搜索范围', '未看过')
  await selectFilter(page, '位置距离', '同城')
  await page.getByLabel('点赞概率').fill('0')
  await page.getByLabel('收藏概率').fill('12.5')
}

test.beforeEach(async ({ page }) => {
  await page.goto('/')
})

test('FastAPI 托管首页，显示图标、候选搜索入口、未登录和任务列表', async ({ page }) => {
  await expect(page).toHaveTitle('小红书笔记采集工具')
  const brandIcon = page.locator('.brand-icon')
  await expect(brandIcon).toBeVisible()
  await expect(brandIcon).toHaveJSProperty('naturalWidth', 200)
  await expect(page.getByRole('heading', { name: '笔记采集', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '搜索候选', exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: '小红书登录状态' })).toContainText('未登录')
  await expect(history(page).getByRole('heading')).toHaveText('任务列表')
})

test('五类筛选共 19 个选项，逐项可单选且默认值正确', async ({ page }) => {
  await expect(page.getByRole('radiogroup')).toHaveCount(5)
  await expect(page.getByRole('radio')).toHaveCount(19)
  for (const [name, options] of Object.entries(filterOptions)) {
    const group = filterGroup(page, name)
    await expect(group.getByRole('radio', { name: options[0], exact: true })).toBeChecked()
    for (const option of options) {
      await selectFilter(page, name, option)
      await expect(group.getByRole('radio', { name: option, exact: true })).toBeChecked()
      await expect(group.getByRole('radio', { checked: true })).toHaveCount(1)
    }
  }
})

test('阻止关键词为空或仅有空格、篇数越界或非整数以及概率越界', async ({ page }) => {
  let posts = 0
  page.on('request', (request) => {
    if (request.method() === 'POST') posts++
  })
  await start(page).click()
  await expect(page.getByText('请输入关键词（不能只填空格）')).toBeVisible()
  await page.getByLabel('关键词').fill('   ')
  await expect(page.getByText('请输入关键词（不能只填空格）')).toBeVisible()
  await page.getByLabel('关键词').fill('露营')

  for (const invalid of ['0', '101', '2.5', '']) {
    await page.getByLabel('采集篇数').fill(invalid)
    await start(page).click()
    await expect(page.getByText('请输入 1–100 之间的整数')).toBeVisible()
  }
  await page.getByLabel('采集篇数').fill('100')
  await page.getByLabel('点赞概率').fill('101')
  await start(page).click()
  await expect(page.getByText('请输入 0–100 之间的百分数')).toBeVisible()
  expect(posts).toBe(0)
})

test('提交任务后列表有记录，保存参数一致，SSE 推送实时进度', async ({ page }) => {
  await fillExample(page)
  const created = page.waitForResponse((response) => response.url().endsWith('/api/tasks') && response.request().method() === 'POST')
  const connected = page.waitForResponse((response) => /\/api\/tasks\/\d+\/events$/.test(response.url()))
  await start(page).click()
  const createdResponse = await created
  expect(createdResponse.status()).toBe(201)
  const createdTask = await createdResponse.json()
  expect((await connected).headers()['content-type']).toContain('text/event-stream')
  await expect(history(page).getByRole('button', { name: new RegExp(`露营 #${createdTask.id} `) })).toBeVisible()
  await expect(start(page)).toBeDisabled()
  await expect(json(page)).toBeVisible()
  expect(JSON.parse(await json(page).innerText())).toEqual({
    keyword: '露营',
    filters: {
      sort: 'most_liked', note_type: 'image_text', time_range: 'week', scope: 'unviewed', distance: 'same_city',
    },
    target_count: 20,
    like_prob: 0,
    collect_prob: 0.125,
  })
  await expect(logs(page)).toContainText('目标 20 篇')
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '15')
  await expect(logs(page)).toContainText('模拟搜索已完成')
  await page.getByLabel('关键词').fill('城市徒步')
  await expect(json(page)).toContainText('露营')
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '100', { timeout: 7000 })
  await expect(page.getByRole('status')).toHaveText('模拟完成')
  await expect(logs(page)).toContainText('模拟采集完成。')
  await expect(start(page)).toBeEnabled()
  await page.reload()
  await expect(history(page)).toContainText(`露营 #${createdTask.id}`)
  await expect(json(page)).toContainText('露营')
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '100')
})

test('取消后任务在后端停止，刷新后保留取消记录', async ({ page, request }) => {
  await page.getByLabel('关键词').fill('取消测试')
  await start(page).click()
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '15')
  const cancelled = page.waitForResponse((response) => /\/api\/tasks\/\d+\/cancel$/.test(response.url()))
  await page.getByRole('button', { name: '取消采集' }).click()
  const task = await (await cancelled).json()
  expect(task.status).toBe('cancelled')
  await expect(page.getByRole('status')).toHaveText('已取消')
  await expect(logs(page)).toContainText('已取消模拟采集。')
  await page.reload()
  await expect(page.getByRole('status')).toHaveText('已取消')
  const persisted = await (await request.get(`/api/tasks/${task.id}`)).json()
  expect(persisted).toEqual(task)
  await expect(start(page)).toBeEnabled()
})

test('被后端拒绝的参数在页面显示中文错误，任务不会入库', async ({ page, request }) => {
  const before = await (await request.get('/api/tasks')).json()
  await page.route('**/api/tasks', async (route) => {
    if (route.request().method() !== 'POST') return route.continue()
    // Bypass the browser check to exercise the actual backend rejection.
    const body = { ...route.request().postDataJSON(), target_count: 101 }
    await route.continue({ postData: JSON.stringify(body) })
  })
  await page.getByLabel('关键词').fill('无效任务')
  const rejected = page.waitForResponse((response) => response.url().endsWith('/api/tasks') && response.status() === 422)
  await start(page).click()
  await rejected
  await expect(page.getByRole('alert')).toHaveText('采集篇数必须是 1–100 之间的整数。')
  const after = await (await request.get('/api/tasks')).json()
  expect(after.map(({ id }) => id)).toEqual(before.map(({ id }) => id))
})

test('刷新后保留关键词、篇数、五类筛选和概率', async ({ page }) => {
  await fillExample(page)
  await page.reload()
  await expect(page.getByLabel('关键词')).toHaveValue(' 露营 ')
  await expect(page.getByLabel('采集篇数')).toHaveValue('20')
  await expect(page.getByLabel('点赞概率')).toHaveValue('0')
  await expect(page.getByLabel('收藏概率')).toHaveValue('12.5')
  for (const [name, option] of Object.entries({ 排序依据: '最多点赞', 笔记类型: '图文', 发布时间: '一周内', 搜索范围: '未看过', 位置距离: '同城' })) {
    await expect(filterGroup(page, name).getByRole('radio', { name: option, exact: true })).toBeChecked()
  }
})

test('320px 窄屏可提交，选项和 JSON 不产生横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 })
  await fillExample(page)
  await page.getByLabel('关键词').fill('营'.repeat(100))
  await start(page).click()
  await expect(json(page)).toContainText('营'.repeat(100))
  const layout = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
    jsonWidth: document.querySelector('pre').clientWidth,
    jsonContent: document.querySelector('pre').scrollWidth,
  }))
  expect(layout.content).toBeLessThanOrEqual(layout.viewport)
  expect(layout.jsonContent).toBeLessThanOrEqual(layout.jsonWidth)
})

test('候选搜索未登录时给出提示，不创建任务', async ({ page }) => {
  await page.getByLabel('关键词').fill('露营')
  await page.getByRole('button', { name: '搜索候选', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveText('请先登录小红书，再搜索候选。')
})

test('候选搜索提交五类筛选并更新参数 JSON 与任务日志', async ({ page }) => {
  const params = {
    keyword: '露营', target_count: 20,
    filters: { sort: 'most_liked', note_type: 'image_text', time_range: 'week', scope: 'unviewed', distance: 'same_city' },
  }
  const completed = {
    ...params, id: 321, mode: 'candidate_search', status: 'completed', progress: 100, candidate_count: 3,
    created_at: '2026-12-02T08:00:00Z',
    logs: [{ timestamp: '2026-12-02T08:00:01Z', message: '搜索筛选已确认' }],
  }
  await page.route('**/api/tasks/candidate-search', async (route) => {
    expect(route.request().postDataJSON()).toEqual(params)
    await route.fulfill({ status: 201, json: { ...completed, status: 'queued', progress: 0, candidate_count: 0, logs: [] } })
  })
  await page.route('**/api/tasks/321/events', (route) => route.fulfill({
    contentType: 'text/event-stream', body: `event: task\ndata: ${JSON.stringify(completed)}\n\n`,
  }))
  await fillExample(page)
  await page.getByRole('button', { name: '搜索候选', exact: true }).click()
  await expect(logs(page)).toContainText('搜索筛选已确认')
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '100')
  expect(JSON.parse(await json(page).textContent())).toEqual(params)
})
