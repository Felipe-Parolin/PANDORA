import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const proxy = {
  '/api': { target: process.env.PANDORA_API_TARGET || 'http://127.0.0.1:8000' },
}

export default defineConfig({
  plugins: [vue()],
  server: { port: 5173, proxy },
  preview: { proxy },
})
