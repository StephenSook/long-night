import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineConfig } from 'vite'
import { fillPage, robotsTxt, type Piece, type SiteConfig } from './src/site-content'

const here = import.meta.dirname
const fonts = ['@fontsource-variable/bricolage-grotesque', '@fontsource/ibm-plex-mono', '@fontsource-variable/inter']
const gsapNotice = ['gsap-core', 'CSSPlugin', 'ScrollTrigger', 'Observer'].map((file) => {
  const source = readFileSync(resolve(here, 'node_modules/gsap', file + '.js'), 'utf8')
  const notice = source.match(/\/\*![\s\S]+?\*\//)?.[0]
  if (!notice) throw new Error(`Missing GSAP notice in ${file}`)
  return notice
}).join('\n')

const site: SiteConfig = JSON.parse(readFileSync(resolve(here, 'site.config.json'), 'utf8'))
const pieces: Piece[] = JSON.parse(readFileSync(resolve(here, 'src/qnx-map.json'), 'utf8'))

export default defineConfig({
  appType: 'mpa',
  plugins: [{
    // Fill the pages from the site config and the generated QNX map.
    name: 'site-content',
    // The dev server restarts when either content file changes, so the pages never show stale text.
    configureServer(server) {
      const files = [resolve(here, 'site.config.json'), resolve(here, 'src/qnx-map.json')]
      server.watcher.add(files)
      server.watcher.on('change', (file) => {
        if (files.includes(file)) void server.restart()
      })
    },
    transformIndexHtml: {
      order: 'pre',
      // /index.html is the site root. Every other page is served at its clean address.
      handler: (html, context) => fillPage(html, site, pieces,
        context.path.replace(/\.html$/, '').replace(/\/index$/, '/')),
    },
  }, {
    name: 'asset-notices',
    apply: 'build',
    generateBundle() {
      // Until submission day robots.txt disallows every crawler. Flip "indexable" in site.config.json.
      this.emitFile({ type: 'asset', fileName: 'robots.txt', source: robotsTxt(site) })
      this.emitFile({ type: 'asset', fileName: 'licenses/gsap.txt', source: gsapNotice })
      for (const font of fonts) {
        this.emitFile({
          type: 'asset',
          fileName: `licenses/${font.replace('@', '').replace('/', '-')}.txt`,
          source: readFileSync(resolve(here, 'node_modules', font, 'LICENSE')),
        })
      }
    },
  }],
  build: {
    license: { fileName: 'licenses/javascript.md' },
    rolldownOptions: {
      input: {
        home: resolve(here, 'index.html'),
        evidence: resolve(here, 'evidence.html'),
        judge: resolve(here, 'judge.html'),
        panel: resolve(here, 'panel.html'),
      },
    },
  },
})
