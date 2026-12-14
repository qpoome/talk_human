import { defineConfig } from 'vite';
import { resolve } from 'node:path';

const extensionRoot = resolve(__dirname, '../chrome-ext');
export default defineConfig(({mode}) => ({
  ...(mode === 'extension' && {
    root: extensionRoot,
    build: {
      rollupOptions: {
        input: {
          panel: resolve(extensionRoot, 'panel.html'),
          worker: resolve(extensionRoot, 'worker.js'),
        },
        output: {entryFileNames: '[name].js'},
      },
    },
  }),
  base: './',
  resolve: {
    alias: {
      '@shared': resolve(__dirname, '../shared'),
    },
  },
  server: {
    fs: {
      allow: [resolve(__dirname, '..')],
    },
  },
}));
