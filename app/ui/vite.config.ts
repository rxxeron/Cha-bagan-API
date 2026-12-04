import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import tailwindcss from '@tailwindcss/vite';

const API_TARGET = process.env.VITE_API_TARGET || 'http://localhost:8000';

const proxyRoutes = [
  '/auth',
  '/admin',
  '/services',
  '/slo',
  '/observations',
  '/incidents',
  '/revisions',
  '/history',
  '/scenarios',
  '/config',
  '/agent',
  '/healthz',
  '/readyz',
  '/alerts',
  '/events',
  '/metrics',
  '/pipeline',
  '/calibration',
  '/api',
];

const proxy: Record<string, { target: string; changeOrigin: boolean; ws?: boolean }> = {};
for (const route of proxyRoutes) {
  proxy[route] = {
    target: API_TARGET,
    changeOrigin: true,
    ws: route === '/events',
  };
}

export default defineConfig({
  plugins: [tailwindcss(), svelte()],
  server: {
    port: 5173,
    proxy,
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
  },
});
