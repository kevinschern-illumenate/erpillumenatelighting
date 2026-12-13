import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'path';

// One IIFE bundle served by /catalog-studio. It carries no catalog data: schema and records come
// over the authenticated API, so the bundle stays small (PDR 7.7 budget: 380 KB since the tablet PDR, TD5).
export default defineConfig({
  plugins: [react()],
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  base: '/assets/illumenate_lighting/catalog_studio/',
  build: {
    outDir: resolve(import.meta.dirname, '../../illumenate_lighting/public/catalog_studio'),
    emptyOutDir: true,
    lib: {
      entry: resolve(import.meta.dirname, 'src/main.jsx'),
      name: 'IllCatalogStudio',
      formats: ['iife'],
      fileName: () => 'catalog-studio.js',
    },
    target: 'es2022',
    cssCodeSplit: false,
    rollupOptions: { output: { assetFileNames: 'catalog-studio.[ext]' } },
  },
});
