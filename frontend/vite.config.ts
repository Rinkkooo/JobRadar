import { defineConfig } from 'vite'

export default defineConfig({
  server: { host: '127.0.0.1', proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { rollupOptions: { output: { manualChunks(id) {
    if (id.includes('/node_modules/echarts/') || id.includes('/node_modules/zrender/')) return 'charts'
  } } }, chunkSizeWarningLimit: 650 },
})
