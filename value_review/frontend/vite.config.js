import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// KaTeX names each font in three formats; every browser the tool runs in reads the first, woff2.
const woff2Only = { name: 'katex-woff2', enforce: 'pre', transform: (code, id) => (/katex[^?]*\.css/.test(id) ? code.replace(/,url\([^)]*\.(?:woff|ttf)\) format\("(?:woff|truetype)"\)/g, '') : null) };

// The build goes to ../web and is served by the Python service; `npm run dev` proxies the API (port 8766).
export default defineConfig({
  base: './',
  plugins: [woff2Only, react()],
  build: { outDir: '../web', emptyOutDir: true, sourcemap: false },
  server: { port: 5174, proxy: { '/api': 'http://127.0.0.1:8766' } },
});
