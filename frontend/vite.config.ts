import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Dev: the FastAPI backend runs on :8000; Vite proxies /api to it.
// Prod: `npm run build` writes dist/, which the backend serves (Dockerfile copies it to app/static).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
    restoreMocks: true,
    // `npx vitest run --coverage`: line, branch and function coverage of the application code (not the tests, nor
    // the recorded API responses in fixtures.ts files that only tests import).
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.*', 'src/test/**', 'src/**/fixtures.ts', 'src/main.tsx', 'src/**/*.d.ts'],
      reporter: ['text-summary'],
      // Measured 88.81 % of lines on 10 Dec 2026; the gate sits 2 points below so a drop fails the run.
      thresholds: { lines: 86 },
    },
  },
})
