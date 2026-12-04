import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

// 前端源码在 dashboard/web/, 产物在 dashboard/web/dist/ —— server.py 从那儿读。
// 开发时 `npm run dev` 起 Vite(热更新, 5174), /api 代理给另开的 `python dashboard/server.py`(8766)。

export default defineConfig({
  root: fileURLToPath(new URL('./dashboard/web', import.meta.url)),
  base: './',
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./dashboard/web/src', import.meta.url)),
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  server: {
    port: 5174,
    proxy: { '/api': 'http://localhost:8766' },
  },
  test: {
    include: ['src/**/*.test.ts'],
    environment: 'node',
  },
})
