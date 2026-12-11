import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineConfig } from 'vite'

const here = import.meta.dirname
const fonts = ['@fontsource-variable/bricolage-grotesque', '@fontsource/ibm-plex-mono', '@fontsource-variable/inter']
const gsapNotice = ['gsap-core', 'CSSPlugin', 'ScrollTrigger', 'Observer'].map((file) => {
  const source = readFileSync(resolve(here, 'node_modules/gsap', file + '.js'), 'utf8')
  const notice = source.match(/\/\*![\s\S]+?\*\//)?.[0]
  if (!notice) throw new Error(`Missing GSAP notice in ${file}`)
  return notice
}).join('\n')

interface Piece {
  name: string
  sentence: string
  status: 'PLANNED' | 'WIRED'
}
const site: { repoUrl: string; codelabUrl: string } = JSON.parse(readFileSync(resolve(here, 'site.config.json'), 'utf8'))
const pieces: Piece[] = JSON.parse(readFileSync(resolve(here, 'src/qnx-map.json'), 'utf8'))
const escape = (text: string) => text.replace(/[&<>"]/g, (char) => `&#${char.charCodeAt(0)};`)

// Status words always travel with an icon, never colour alone.
const chips = { PLANNED: ['&#x25CB;', 'Planned'], WIRED: ['&#x2713;', 'Wired'] }
const qnxList = pieces.map(({ name, sentence, status }) => {
  if (!(status in chips)) throw new Error(`Unknown status for ${name}`)
  const [icon, word] = chips[status]
  return `<li><strong>${escape(name)}</strong><span class="chip" data-status="${status}"><span aria-hidden="true">${icon}</span> ${word}</span><p>${escape(sentence)}</p></li>`
}).join('\n')
const codelab = site.codelabUrl ? escape(site.codelabUrl) : ''
const codelabLink = codelab ?
  `<a class="button button-ink" href="${codelab}">Open the codelab</a>` :
  '<p class="todo">Codelab link: not published yet</p>'
const codelabFooter = codelab ? `<a href="${codelab}">Codelab</a>` : '<a href="/judge#codelab">Codelab (not published yet)</a>'

export default defineConfig({
  appType: 'mpa',
  plugins: [{
    // Fills the pages from site.config.json and src/qnx-map.json, so a link or a status is a one-file change.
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
      handler: (html) => html
        .replaceAll('__REPO_URL__', escape(site.repoUrl))
        .replace('<!--qnx-map-->', qnxList)
        .replaceAll('<!--codelab-link-->', codelabLink)
        .replaceAll('<!--codelab-footer-->', codelabFooter),
    },
  }, {
    name: 'asset-notices',
    apply: 'build',
    generateBundle() {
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
