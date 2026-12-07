import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import { zamijeni } from './demo/zamjene.mjs'

// DEMO instanca (`vite build --mode demo`, fly app radni-nalozi-demo): neutralan naziv i logo
// umjesto Bravela — zamjena teksta u izvornom kodu pri buildu. Živi build (mode production)
// je NEPROMIJENJEN. Ostatak (public/, ikone, provjera) radi demo/zavrsi.mjs.
function demoBrend() {
  return {
    name: 'demo-brend',
    enforce: 'pre',
    transform(code, id) {
      if (id.includes('node_modules') || !/\.(jsx?|mjs|css)$/.test(id.split('?')[0])) return null
      const novo = zamijeni(code)
      return novo === code ? null : { code: novo, map: null }
    },
    transformIndexHtml(html) {
      return zamijeni(html)
    },
  }
}

export default defineConfig(({ mode }) => {
  const demo = mode === 'demo'
  return {
    plugins: [
      ...(demo ? [demoBrend()] : []),
      react(),
      VitePWA({
        strategies: 'injectManifest',
        srcDir: 'src',
        filename: 'sw.js',
        registerType: 'autoUpdate',
        injectManifest: {
          globPatterns: ['**/*.{js,css,html,svg,png,ico,woff2}'],
        },
        manifest: {
          name: demo ? 'Radni nalozi' : 'Bravel Radni Nalozi',
          short_name: 'Nalozi',
          description: demo ? 'Radni nalozi servisa kamiona' : 'Radni nalozi servisa kamiona — Bravel',
          theme_color: '#0d47a1',
          background_color: '#0d47a1',
          display: 'standalone',
          orientation: 'portrait',
          start_url: '/',
          lang: 'hr',
          icons: [
            { src: 'icons/icon-192.png', sizes: '192x192', type: 'image/png' },
            { src: 'icons/icon-512.png', sizes: '512x512', type: 'image/png' },
            { src: 'icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
          ],
        },
        devOptions: { enabled: false },
      }),
    ],
    server: {
      port: 5173,
      proxy: {
        '/api': 'http://localhost:8000',
        '/uploads': 'http://localhost:8000',
      },
    },
  }
})
