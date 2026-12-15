import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'path';

// ES modules served by /catalog-studio: a tiny entry (versioned by ?v= on the page), the Studio in a
// content-hashed main chunk, and hashed chunks for dialogs it loads on first use (speed PDR SD5). No
// catalog data is bundled: schema and records come over the authenticated API, so the main chunk stays
// small (PDR 7.7 budget: 380 KB since the tablet PDR, TD5).
export default defineConfig({
  plugins: [react()],
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  base: './',
  build: {
    outDir: resolve(import.meta.dirname, '../../illumenate_lighting/public/catalog_studio'),
    emptyOutDir: true,
    target: 'es2022',
    cssCodeSplit: false,
    modulePreload: false,
    rollupOptions: {
      input: resolve(import.meta.dirname, 'src/entry.js'),
      preserveEntrySignatures: 'allow-extension',
      output: {
        format: 'es',
        entryFileNames: 'catalog-studio.js',
        chunkFileNames: 'catalog-studio-[name]-[hash].js',
        assetFileNames: 'catalog-studio.[ext]',
        // Vite's dynamic-import helper gets a chunk of its own, so no chunk imports the unversioned entry.
        manualChunks: id => (id.includes('vite/preload-helper') ? 'loader' : undefined),
      },
    },
  },
});
