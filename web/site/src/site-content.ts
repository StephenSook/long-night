/** Fills the page templates at build time from site.config.json and the generated QNX map. */
export interface SiteConfig {
  repoUrl: string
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

export function qnxList(pieces: Piece[]): string {
  return pieces.map(({ name, sentence, status }) => {
    if (!Object.hasOwn(chips, status)) throw new Error(`Unknown status for ${name}`)
    const [icon, word] = chips[status]
    return `<li><strong>${escapeHtml(name)}</strong><span class="chip" data-status="${status}"><span aria-hidden="true">${icon}</span> ${word}</span><p>${escapeHtml(sentence)}</p></li>`
  }).join('\n')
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
export function fillPage(html: string, site: SiteConfig, pieces: Piece[]): string {
  requireSwitch(site)
  if (site.codelabUrl && !/^https:\/\/[^\s"'<>]+$/.test(site.codelabUrl)) {
    throw new Error('codelabUrl must be an https URL or empty')
  }
  const codelab = escapeHtml(site.codelabUrl)
  const filled = html
    .replaceAll('__REPO_URL__', escapeHtml(site.repoUrl))
    .replace('<!--qnx-map-->', qnxList(pieces))
    .replace('</head>', site.indexable ? '</head>' : '  <meta name="robots" content="noindex, nofollow">\n</head>')
  if (!codelab) {
    return filled.replace(/<!--codelab:start-->[\s\S]*?<!--codelab:end-->\n?/g, '').replaceAll('<!--codelab-footer-->', '')
  }
  return filled
    .replace(/<!--codelab:(?:start|end)-->\n?/g, '')
    .replaceAll('<!--codelab-link-->', `<a class="button button-ink" href="${codelab}">Open the codelab</a>`)
    .replaceAll('<!--codelab-footer-->', `<a href="${codelab}">Codelab</a>`)
}
