import { expect, test } from '@playwright/test'

test('登录卡片轮询状态，支持扫码完成、关闭窗口与退出', async ({ page }) => {
  let status = 'logged_out'
  let message = null
  await page.route('**/api/auth/*', async (route) => {
    const action = new URL(route.request().url()).pathname.split('/').at(-1)
    if (action === 'login') {
      status = 'logging_in'
      message = '请在 Chrome 窗口使用小红书 App 扫码。'
    } else if (action === 'open') {
      status = 'logging_in'
      message = '正在检查上次保留的登录状态…'
    } else if (action === 'logout') {
      status = 'logged_out'
      message = null
    }
    await route.fulfill({ json: { status, message } })
  })
  await page.goto('/')
  const account = page.getByRole('region', { name: '小红书登录状态' })
  const login = account.getByRole('button', { name: '登录', exact: true })
  const open = account.getByRole('button', { name: '打开 Chrome', exact: true })
  const logout = account.getByRole('button', { name: '退出', exact: true })
  await expect(account.getByText('未登录', { exact: true })).toBeVisible()
  await expect(open).toHaveCount(0)
  await login.click()
  await expect(account.getByText('登录中', { exact: true })).toBeVisible()
  await expect(account.getByText(/使用小红书 App 扫码/)).toBeVisible()
  status = 'logged_out'
  message = '登录窗口已关闭。'
  await expect(account.getByText('登录窗口已关闭。')).toBeVisible()
  await login.click()
  await expect(account.getByText('登录中', { exact: true })).toBeVisible()
  status = 'logged_in'
  message = null
  await expect(account.getByText('已登录', { exact: true })).toBeVisible()
  await page.reload()
  await expect(account.getByText('已登录', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 320, height: 800 })
  await expect(open).toBeVisible()
  const openBox = await open.boundingBox()
  const logoutBox = await logout.boundingBox()
  expect(openBox.x + openBox.width).toBeLessThan(logoutBox.x)
  expect(logoutBox.x + logoutBox.width).toBeLessThanOrEqual(320)
  await open.click()
  await expect(account.getByText('正在检查上次保留的登录状态…')).toBeVisible()
  await expect(open).toHaveCount(0)
  status = 'logged_in'
  message = null
  await expect(open).toBeVisible()
  await logout.click()
  await expect(account.getByText('未登录', { exact: true })).toBeVisible()
  await expect(login).toBeEnabled()
  await expect(open).toHaveCount(0)
})
