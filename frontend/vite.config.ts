import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: { proxy: { '/api': 'http://127.0.0.1:8600' } },
  // 生产包本地自测：npm run build && npx vite preview（8602）
  preview: { port: 8602, proxy: { '/api': 'http://127.0.0.1:8600' } },
  build: {
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        // 三方库按「改动频率」拆开：业务代码改一次，vendor 的缓存仍然有效
        manualChunks(id) {
          if (!id.includes('node_modules')) return
          if (id.includes('echarts') || id.includes('zrender')) return 'vendor-echarts'
          if (id.includes('element-plus')) return 'vendor-element'
          if (id.includes('/vue/') || id.includes('@vue/')) return 'vendor-vue'
          return 'vendor'
        },
      },
    },
  },
})
