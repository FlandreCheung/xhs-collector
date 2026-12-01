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

test('开发服务器可打开首页并显示模拟模式、未登录和任务列表', async ({ page }) => {
  await expect(page).toHaveTitle('小红书笔记采集工具')
  const brandIcon = page.locator('.brand-icon')
  await expect(brandIcon).toBeVisible()
  await expect(brandIcon).toHaveJSProperty('naturalWidth', 200)
  await expect(page.getByRole('heading', { name: '笔记采集', exact: true })).toBeVisible()
  await expect(page.getByText('模拟模式')).toBeVisible()
  await expect(page.getByRole('region', { name: '小红书登录状态' })).toContainText('未登录')
  await expect(page.getByRole('region', { name: '任务列表' })).toContainText('暂无任务记录')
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
  await start(page).click()
  await expect(page.getByText('请输入关键词（不能只填空格）')).toBeVisible()
  await expect(json(page)).toHaveCount(0)
  await page.getByLabel('关键词').fill('   ')
  await expect(page.getByText('请输入关键词（不能只填空格）')).toBeVisible()
  await page.getByLabel('关键词').fill('露营')

  for (const invalid of ['0', '101', '2.5', '']) {
    await page.getByLabel('采集篇数').fill(invalid)
    await start(page).click()
    await expect(page.getByText('请输入 1–100 之间的整数')).toBeVisible()
    await expect(json(page)).toHaveCount(0)
  }
  await page.getByLabel('采集篇数').fill('100')
  await page.getByLabel('点赞概率').fill('101')
  await start(page).click()
  await expect(page.getByText('请输入 0–100 之间的百分数')).toBeVisible()
  await expect(json(page)).toHaveCount(0)
  await expect(page.getByRole('status')).toHaveText('等待开始')
})

test('JSON 与提交时的表单参数一致，模拟进度和日志走到完成', async ({ page }) => {
  await fillExample(page)
  await start(page).click()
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
  await expect(logs(page)).toContainText('模拟搜索已完成')
  await page.getByLabel('关键词').fill('城市徒步')
  await expect(json(page)).toContainText('露营')
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '100', { timeout: 7000 })
  await expect(page.getByRole('status')).toHaveText('模拟完成')
  await expect(logs(page)).toContainText('模拟采集完成。')
  await expect(start(page)).toBeEnabled()
})

test('取消后进度和日志停止，可重新开始', async ({ page }) => {
  await page.clock.install()
  await page.getByLabel('关键词').fill('露营')
  await start(page).click()
  await page.clock.runFor(900)
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '15')
  await page.getByRole('button', { name: '取消采集' }).click()
  await expect(page.getByRole('status')).toHaveText('已取消')
  await expect(logs(page)).toContainText('已取消模拟采集。')
  await page.clock.fastForward(10000)
  await expect(progress(page)).toHaveAttribute('aria-valuenow', '15')
  await expect(logs(page)).not.toContainText('模拟采集完成。')
  await start(page).click()
  await expect(page.getByRole('status')).toHaveText('模拟运行中')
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
  await expect(json(page)).toBeVisible()
  const layout = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    content: document.documentElement.scrollWidth,
    jsonWidth: document.querySelector('pre').clientWidth,
    jsonContent: document.querySelector('pre').scrollWidth,
  }))
  expect(layout.content).toBeLessThanOrEqual(layout.viewport)
  expect(layout.jsonContent).toBeLessThanOrEqual(layout.jsonWidth)
})
