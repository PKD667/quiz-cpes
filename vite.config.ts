import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// dev: the front end proxies /quiz to the backend (server/app.py on :8787)
export default defineConfig({
  plugins: [react()],
  build: { assetsInlineLimit: 0 }, // no data: URIs: the CSP only allows same-origin fonts and images
  server: { proxy: { '/quiz': 'http://127.0.0.1:8787' } },
})
