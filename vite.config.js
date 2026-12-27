import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],
  server: {
    watch: {
      ignored: [
        '**/backend/**',
        '**/dist/**',
        '**/tests/**',
        '**/__pycache__/**',
        '**/.pytest_cache/**',
        '**/*.db',
        '**/*.db-wal',
        '**/*.db-shm',
      ],
    },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
    },
  },
})

