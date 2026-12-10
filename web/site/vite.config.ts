import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineConfig } from 'vite'

const fonts = ['@fontsource/bricolage-grotesque', '@fontsource/ibm-plex-mono', '@fontsource-variable/inter']
const gsapNotice = ['gsap-core', 'CSSPlugin', 'ScrollTrigger', 'Observer'].map((file) => {
  const source = readFileSync(resolve(import.meta.dirname, 'node_modules/gsap', file + '.js'), 'utf8')
  const notice = source.match(/\/\*![\s\S]+?\*\//)?.[0]
  if (!notice) throw new Error(`Missing GSAP notice in ${file}`)
  return notice
}).join('\n')

export default defineConfig({
  appType: 'mpa',
  plugins: [{
    name: 'asset-notices',
    apply: 'build',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'licenses/gsap.txt', source: gsapNotice })
      for (const font of fonts) {
        this.emitFile({
          type: 'asset',
          fileName: `licenses/${font.split('/')[1]}.txt`,
          source: readFileSync(resolve(import.meta.dirname, 'node_modules', font, 'LICENSE')),
        })
      }
    },
  }],
  build: {
    license: { fileName: 'licenses/javascript.md' },
    rolldownOptions: {
      input: {
        home: resolve(import.meta.dirname, 'index.html'),
        evidence: resolve(import.meta.dirname, 'evidence.html'),
        judge: resolve(import.meta.dirname, 'judge.html'),
      },
    },
  },
})
