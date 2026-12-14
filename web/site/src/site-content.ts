/** Fills the page templates at build time from site.config.json and the generated QNX map. */
import { howDiagram } from './how-diagram'

export interface SiteConfig {
  repoUrl: string
  /** The public address of the site, with no trailing slash. Link previews need absolute addresses. */
  siteUrl: string
  codelabUrl: string
  /** False keeps search engines out: a noindex tag on every page and a robots.txt that disallows all. */
  indexable: boolean
}
export interface Piece {
  name: string
  sentence: string
  status: 'PLANNED' | 'WIRED' | 'CUT'
}

export const escapeHtml = (text: string) => text.replace(/[&<>"]/g, (char) => `&#${char.charCodeAt(0)};`)

// Status words always travel with an icon, never colour alone.
const chips: Record<Piece['status'], [string, string]> = {
  PLANNED: ['&#x25CB;', 'Planned'],
  WIRED: ['&#x2713;', 'Wired'],
  CUT: ['&#x2715;', 'Cut'],
}

// What each status means, said only for the statuses the map uses (docs/QNX-MAP.md, Status words).
const meanings: [Piece['status'], string][] = [
  ['WIRED', 'Wired means a committed log shows it ran.'],
  ['PLANNED', 'Planned means it is not built yet.'],
  ['CUT', 'Cut means it was dropped, and the card says why.'],
]

/** The legend above the QNX map: one sentence per status present, none for a status no row uses. */
export function qnxLegend(pieces: Piece[]): string {
  const used = new Set(pieces.map((piece) => piece.status))
  return `<p class="qnx-legend">${meanings.filter(([status]) => used.has(status)).map(([, text]) => text).join(' ')}</p>`
}

/** Escapes text and draws `backtick` spans as code, so a command reads as a command. */
export function withCode(text: string): string {
  return text.split('`').map((span, index) => index % 2 ? `<code>${escapeHtml(span)}</code>` : escapeHtml(span)).join('')
}

/** Sentences, split only outside code spans and only before a capital letter or a code span. */
export function sentences(text: string): string[] {
  const found: string[] = []
  let current = ''
  for (const [index, span] of text.split('`').entries()) {
    if (index % 2) {
      current += `\`${span}\``
      continue
    }
    const pieces = span.split(/(?<=[.!?])\s+(?=[A-Z]|$)/)
    for (const [at, piece] of pieces.entries()) {
      current += piece
      if (at < pieces.length - 1) {
        found.push(current.trim())
        current = ''
      }
    }
  }
  if (current.trim()) found.push(current.trim())
  return found
}

/**
 * One card per QNX piece. The card shows the first sentence (two if the first is a
 * single word such as "Planned."). The rest opens under "More".
 */
export function qnxList(pieces: Piece[]): string {
  return pieces.map(({ name, sentence, status }) => {
    if (!Object.hasOwn(chips, status)) throw new Error(`Unknown status for ${name}`)
    const [icon, word] = chips[status]
    const all = sentences(sentence)
    const lead = all[0].length < 24 && all.length > 1 ? 2 : 1
    const stop = (line: string) => /[.!?]$/.test(line) ? line : `${line}.`
    const first = all.slice(0, lead).map(stop).join(' ')
    const rest = all.slice(lead).map(stop).join(' ')
    const more = rest ? `<details><summary>More</summary><p>${withCode(rest)}</p></details>` : ''
    return `<li data-status="${status}"><strong>${withCode(name)}</strong><span class="chip" data-status="${status}"><span aria-hidden="true">${icon}</span> ${word}</span><p>${withCode(first)}</p>${more}</li>`
  }).join('\n')
}

/** Open Graph and Twitter card tags, built from the page's own title and description. */
export function socialTags(html: string, site: SiteConfig, path: string): string {
  const title = /<title>([^<]+)<\/title>/.exec(html)?.[1]
  const description = /<meta name="description" content="([^"]+)">/.exec(html)?.[1]
  if (!title || !description) throw new Error(`${path} needs a title and a description for its link preview`)
  if (!/^https:\/\/[^\s"'<>/]+$/.test(site.siteUrl)) throw new Error('siteUrl must be an https origin with no trailing slash')
  const image = `${site.siteUrl}/art/og.png`
  const alt = 'Long Night. See the day it breaks. A QNX guest log replay shows a planted defect on virtual day 170.67. The recorded twin bench shows the aged copy restarted with a new PID. The breath line shapes are illustrative.'
  const tags = [
    ['property', 'og:type', 'website'], ['property', 'og:site_name', 'Long Night'],
    ['property', 'og:title', title], ['property', 'og:description', description],
    ['property', 'og:url', site.siteUrl + path], ['property', 'og:image', image],
    ['property', 'og:image:width', '1200'], ['property', 'og:image:height', '630'],
    ['property', 'og:image:alt', alt],
    ['name', 'twitter:card', 'summary_large_image'], ['name', 'twitter:title', title],
    ['name', 'twitter:description', description], ['name', 'twitter:image', image],
    ['name', 'twitter:image:alt', alt],
  ]
  return tags.map(([kind, key, value]) => `  <meta ${kind}="${key}" content="${escapeHtml(value)}">`).join('\n') +
    `\n  <link rel="canonical" href="${site.siteUrl + path}">\n`
}

function requireSwitch(site: SiteConfig) {
  if (typeof site.indexable !== 'boolean') throw new Error('site.config.json needs "indexable": true or false')
}

export function robotsTxt(site: SiteConfig): string {
  requireSwitch(site)
  return `User-agent: *\n${site.indexable ? 'Allow' : 'Disallow'}: /\n`
}

/**
 * Codelab blocks sit between <!--codelab:start--> and <!--codelab:end-->. Until the
 * codelab link is published they are left out, so no page points at something unfinished.
 */
export function fillPage(html: string, site: SiteConfig, pieces: Piece[], path = '/'): string {
  requireSwitch(site)
  if (site.codelabUrl && !/^https:\/\/[^\s"'<>]+$/.test(site.codelabUrl)) {
    throw new Error('codelabUrl must be an https URL or empty')
  }
  const codelab = escapeHtml(site.codelabUrl)
  const filled = html
    .replaceAll('__REPO_URL__', escapeHtml(site.repoUrl))
    .replace('<!--qnx-legend-->', qnxLegend(pieces))
    .replace('<!--qnx-map-->', qnxList(pieces))
    .replace('<!--how-diagram-->', howDiagram())
    .replace('</head>', `${socialTags(html, site, path)}${site.indexable ? '' : '  <meta name="robots" content="noindex, nofollow">\n'}</head>`)
  if (!codelab) {
    return filled.replace(/<!--codelab:start-->[\s\S]*?<!--codelab:end-->\n?/g, '').replaceAll('<!--codelab-footer-->', '')
  }
  return filled
    .replace(/<!--codelab:(?:start|end)-->\n?/g, '')
    .replaceAll('<!--codelab-link-->', `<a class="button button-ink" href="${codelab}">Open the codelab</a>`)
    .replaceAll('<!--codelab-footer-->', `<a href="${codelab}">Codelab</a>`)
}
