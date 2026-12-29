import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_BACKEND_URL')

  return {
    plugins: [react()],
    envPrefix: ['VITE_API_URL', 'VITE_ENABLE_ADVANCED_STUDIO'],
    server: {
      host: true,
      port: 5173,
      proxy: {
        '/api': {
          target: env.VITE_BACKEND_URL || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
  }
})