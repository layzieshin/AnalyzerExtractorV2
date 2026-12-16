import {defineConfig} from '@playwright/test'
export default defineConfig({
  testDir:'tests', workers:1, timeout:150000, expect:{timeout:30000},
  use:{launchOptions:{args:['--allow-file-access-from-files'],executablePath:process.env.ARE_QA_BROWSER}}
})
