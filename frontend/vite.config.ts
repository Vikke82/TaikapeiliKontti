import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Kehityksessä /api välitetään backendille (oletus localhost:8080).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': process.env.TAIKAPEILI_API ?? 'http://localhost:8080' },
  },
  build: { outDir: 'dist', chunkSizeWarningLimit: 800 },
});
