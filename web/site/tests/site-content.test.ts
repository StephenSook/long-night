import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { fillPage, qnxList, robotsTxt, sentences, socialTags, withCode, type Piece, type SiteConfig } from '../src/site-content'

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), 'utf8')
const pages = ['index.html', 'evidence.html', 'judge.html', 'panel.html']
const pieces: Piece[] = JSON.parse(read('src/qnx-map.json'))
const repo = 'https://github.com/example/long-night'
const site = (codelabUrl = '', indexable = false): SiteConfig =>
  ({ repoUrl: repo, siteUrl: 'https://long-night.example', codelabUrl, indexable })

describe.each(pages)('%s', (file) => {
  it('leaves no template marker behind', () => {
    for (const config of [site(), site('https://codelab.example/long-night')]) {
      const html = fillPage(read(file), config, pieces)
      expect(html).not.toMatch(/__REPO_URL__|<!--(?:qnx-map|how-diagram|codelab[^>]*)-->/)
    }
  })

  it('asks search engines to stay away until the site is switched to indexable', () => {
    const robots = /<meta name="robots" content="noindex, nofollow">/g
    expect(fillPage(read(file), site(), pieces).match(robots)).toHaveLength(1)
    expect(fillPage(read(file), site('', true), pieces)).not.toMatch(/name="robots"/)
  })

  it('says nothing about a codelab until its link is published', () => {
    const html = fillPage(read(file), site(), pieces)
    expect(html).not.toMatch(/codelab/i)
  })
})

it('links the codelab from Home, the judge guide and the footers once it is published', () => {
  const url = 'https://codelab.example/long-night?step=1&lang=en'
  const href = `href="${url.replace('&', '&#38;')}"`
  const count = (file: string) => fillPage(read(file), site(url), pieces).split(href).length - 1
  expect(count('index.html')).toBe(2)
  expect(count('judge.html')).toBe(1)
  expect(count('evidence.html')).toBe(1)
})

it('names the codelab by its real topic, SLM, once it is published', () => {
  const html = fillPage(read('index.html'), site('https://codelab.example/long-night'), pieces)
  expect(html).toContain('Keep a QNX 8.0 service alive with SLM, and check it recovered.')
  expect(html).not.toMatch(/prove it recovered/i)
  expect(html).not.toMatch(/virtual clock on QNX/i)
})

it('refuses a codelab link that is not https', () => {
  expect(() => fillPage(read('index.html'), site('javascript:alert(1)'), pieces)).toThrow(/https/)
})

it('draws the QNX map on the evidence page only, with a word beside every status icon', () => {
  expect(fillPage(read('index.html'), site(), pieces)).not.toContain('qnx-list')
  const html = fillPage(read('evidence.html'), site(), pieces)
  expect(html.match(/<li data-status="[A-Z]+"><strong>/g)).toHaveLength(pieces.length)
  const list = qnxList([{ name: 'A <b>', sentence: 'x & y', status: 'WIRED' }])
  expect(list).toContain('A &#60;b&#62;')
  expect(list).toContain('x &#38; y')
  expect(list).toContain('&#x2713;</span> Wired')
  expect(() => qnxList([{ name: 'A', sentence: 'B', status: 'DONE' as Piece['status'] }])).toThrow(/Unknown status/)
})

it('explains only the statuses the QNX map uses', () => {
  const legend = (statuses: Piece['status'][]) => {
    const html = fillPage(read('evidence.html'), site(), statuses.map((status, at) => ({ name: `P${at}`, sentence: 'A sentence.', status })))
    return html.match(/<p class="qnx-legend">([^<]*)<\/p>/)?.[1]
  }
  expect(legend(['WIRED', 'WIRED'])).toBe('Wired means a committed log shows it ran.')
  expect(legend(['WIRED', 'PLANNED'])).toBe('Wired means a committed log shows it ran. Planned means it is not built yet.')
  expect(legend(['CUT', 'WIRED'])).toBe('Wired means a committed log shows it ran. Cut means it was dropped, and the card says why.')
  // The committed map has no Planned row, so the page says nothing about Planned.
  expect(fillPage(read('evidence.html'), site(), pieces)).not.toMatch(/Planned means/)
  expect(fillPage(read('evidence.html'), site(), pieces)).not.toContain('<!--qnx-legend-->')
})

it('writes a robots.txt that blocks every crawler until the site is indexable', () => {
  expect(robotsTxt(site())).toBe('User-agent: *\nDisallow: /\n')
  expect(robotsTxt(site('', true))).toBe('User-agent: *\nAllow: /\n')
})

it('refuses a config without a true or false indexable switch', () => {
  const missing = { repoUrl: repo, siteUrl: 'https://long-night.example', codelabUrl: '' } as SiteConfig
  expect(() => fillPage(read('index.html'), missing, pieces)).toThrow(/indexable/)
  expect(() => robotsTxt(missing)).toThrow(/indexable/)
})

it('ships the site closed to search engines until submission day', () => {
  const config: SiteConfig = JSON.parse(read('site.config.json'))
  expect(config.indexable).toBe(false)
})

describe.each(pages)('%s link preview', (file) => {
  const path = file === 'index.html' ? '/' : `/${file.replace('.html', '')}`
  const html = fillPage(read(file), site(), pieces, path)

  it('carries Open Graph and Twitter card tags with absolute addresses', () => {
    expect(html).toContain(`<meta property="og:url" content="https://long-night.example${path}">`)
    expect(html).toContain('<meta property="og:image" content="https://long-night.example/art/og.png">')
    expect(html).toContain('<meta property="og:image:width" content="1200">')
    expect(html).toContain('<meta property="og:image:height" content="630">')
    expect(html).toContain('<meta name="twitter:card" content="summary_large_image">')
    expect(html).toContain('<meta name="twitter:image" content="https://long-night.example/art/og.png">')
    expect(html.match(/property="og:title"/g)).toHaveLength(1)
  })

  it('labels the planted defect in both image descriptions', () => {
    expect(html).toMatch(/property="og:image:alt" content="[^"]*planted defect/i)
    expect(html).toMatch(/name="twitter:image:alt" content="[^"]*planted defect/i)
  })

  it('uses the page title and description, which say prototype and not a medical device', () => {
    const title = /<title>([^<]+)<\/title>/.exec(html)?.[1] ?? ''
    expect(html).toContain(`<meta property="og:title" content="${title}">`)
    expect(/property="og:description" content="([^"]+)"/.exec(html)?.[1]).toMatch(/Prototype, not for real-world use\..*[Nn]ot a medical device\./)
  })
})

it('labels the planted defect on the preview and checks the aged state before capture', () => {
  const capture = read('e2e/og.e2e.ts')
  expect(capture).toContain('Replay of a QNX guest log · Planted defect')
  expect(capture.split('const clock =')[0]).toContain("locator('#twin-aged-chip')).toHaveAttribute('data-state', 'ALIVE')")
})

it('ships the link preview image at the size the tags state', () => {
  const png = readFileSync(new URL('../public/art/og.png', import.meta.url))
  expect(png.subarray(1, 4).toString('latin1')).toBe('PNG')
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1200, 630])
})

it('refuses a site address that is not a bare https origin', () => {
  const bad = { ...site(), siteUrl: 'http://long-night.example/' }
  expect(() => socialTags(read('index.html'), bad, '/')).toThrow(/siteUrl/)
})

it('draws backtick spans as code and escapes the rest', () => {
  expect(withCode('On this guest `on -R` and <SLM> refused')).toBe('On this guest <code>on -R</code> and &#60;SLM&#62; refused')
})

it('splits sentences outside code spans only', () => {
  expect(sentences('Planned. Send events to `slog2. Info`. Then stop')).toEqual(['Planned.', 'Send events to `slog2. Info`.', 'Then stop'])
  expect(sentences('Clocks v1: the 0x3 mask (QNX 8 accepts one) stays')).toHaveLength(1)
})

it('shows one or two sentences on a QNX card and folds the rest under More', () => {
  const [short] = [qnxList([{ name: 'A', sentence: 'The first sentence is long enough. Second. Third', status: 'WIRED' }])]
  expect(short).toContain('<p>The first sentence is long enough.</p><details><summary>More</summary><p>Second. Third.</p></details>')
  const planned = qnxList([{ name: 'B', sentence: 'Planned. Send events to `slog2`. Later text', status: 'PLANNED' }])
  expect(planned).toContain('<li data-status="PLANNED">')
  expect(planned).toContain('<p>Planned. Send events to <code>slog2</code>.</p><details>')
  expect(qnxList([{ name: 'C', sentence: 'Only one', status: 'WIRED' }])).not.toContain('<details>')
})

it('keeps the on -R command as code on the evidence page', () => {
  const html = fillPage(read('evidence.html'), site(), pieces, '/evidence')
  expect(html).toContain('<code>on -R</code>')
  expect(html).not.toMatch(/guest on -R and SLM/)
})

it('draws the how-it-works diagram into Home at build time, in a wide and a tall layout', () => {
  const html = fillPage(read('index.html'), site(), pieces)
  expect(html.match(/<svg class="how-diagram/g)).toHaveLength(2)
  expect(html).toContain('class="how-diagram how-wide"')
  expect(html).toContain('class="how-diagram how-tall"')
})
