import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { fillPage, qnxList, robotsTxt, type Piece, type SiteConfig } from '../src/site-content'

const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), 'utf8')
const pages = ['index.html', 'evidence.html', 'judge.html', 'panel.html']
const pieces: Piece[] = JSON.parse(read('src/qnx-map.json'))
const repo = 'https://github.com/example/long-night'
const site = (codelabUrl = '', indexable = false): SiteConfig => ({ repoUrl: repo, codelabUrl, indexable })

describe.each(pages)('%s', (file) => {
  it('leaves no template marker behind', () => {
    for (const config of [site(), site('https://codelab.example/long-night')]) {
      const html = fillPage(read(file), config, pieces)
      expect(html).not.toMatch(/__REPO_URL__|<!--(?:qnx-map|codelab[^>]*)-->/)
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
  expect(html.match(/<li><strong>/g)).toHaveLength(pieces.length)
  const list = qnxList([{ name: 'A <b>', sentence: 'x & y', status: 'WIRED' }])
  expect(list).toContain('A &#60;b&#62;')
  expect(list).toContain('x &#38; y')
  expect(list).toContain('&#x2713;</span> Wired')
  expect(() => qnxList([{ name: 'A', sentence: 'B', status: 'DONE' as Piece['status'] }])).toThrow(/Unknown status/)
})

it('writes a robots.txt that blocks every crawler until the site is indexable', () => {
  expect(robotsTxt(site())).toBe('User-agent: *\nDisallow: /\n')
  expect(robotsTxt(site('', true))).toBe('User-agent: *\nAllow: /\n')
})

it('refuses a config without a true or false indexable switch', () => {
  const missing = { repoUrl: repo, codelabUrl: '' } as SiteConfig
  expect(() => fillPage(read('index.html'), missing, pieces)).toThrow(/indexable/)
  expect(() => robotsTxt(missing)).toThrow(/indexable/)
})

it('ships the site closed to search engines until submission day', () => {
  const config: SiteConfig = JSON.parse(read('site.config.json'))
  expect(config.indexable).toBe(false)
})
