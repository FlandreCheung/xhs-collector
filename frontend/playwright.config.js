import { defineConfig } from '@playwright/test'

const port = 4173
const baseURL = `http://127.0.0.1:${port}`
const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'

export default defineConfig({
  testDir: './tests',
  use: { baseURL, channel: process.env.XHS_TEST_BROWSER || undefined },
  webServer: {
    cwd: '..',
    command: `"${python}" -m backend.tests.serve_frontend ${port}`,
    url: `${baseURL}/api/health`,
  },
})
