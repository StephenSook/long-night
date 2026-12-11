import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { frameLabels, howDiagram, links, parts } from '../src/how-diagram'

const root = resolve(import.meta.dirname, '../../..')
const files = new Map<string, string>()
const read = (file: string) => {
  if (!files.has(file)) files.set(file, readFileSync(resolve(root, file), 'utf8'))
  return files.get(file) ?? ''
}
const svg = howDiagram()
const text = (value: string) => value.replace(/[&<>"]/g, (char) => `&#${char.charCodeAt(0)};`)

describe.each([...parts, ...links].map((item) => [item.id, item] as const))('diagram label %s', (_, item) => {
  it('names something the repository holds', () => {
    expect(item.proof.length).toBeGreaterThan(0)
    for (const { pattern, files: named } of item.proof) {
      const hits = named.filter((file) => new RegExp(pattern).test(read(file)))
      expect(hits, `${pattern} in ${named.join(', ')}`).not.toEqual([])
    }
  })
})

it('fails a label whose proof is not in the code', () => {
  expect(new RegExp('<SLM:repair>reboot</SLM:repair>').test(read('config/slm/longnight.xml'))).toBe(false)
})

it('draws every part and every link in both layouts', () => {
  const [wide, tall] = svg.split('</svg>')
  for (const layout of [wide, tall]) {
    for (const part of parts) expect(layout, part.title).toContain(`>${text(part.title)}</text>`)
    for (const link of links) expect(layout, link.label).toContain(`>${text(link.label)}</text>`)
    expect(layout).toContain(frameLabels.guest)
    expect(layout).toMatch(/role="img" aria-label="Diagram\. /)
  }
})

it('keeps every word of each part, whatever the wrapping', () => {
  const [wide, tall] = svg.split('</svg>')
  const words = (layout: string) => layout.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
  for (const layout of [wide, tall]) {
    for (const part of parts) expect(words(layout)).toContain(text(part.text))
  }
})

it('says only what the SLM file says about restarts', () => {
  const slm = read('config/slm/longnight.xml')
  expect(slm.match(/<SLM:repair>restart<\/SLM:repair>/g)).toHaveLength(1)
  expect(slm).toMatch(/<SLM:component name="warpd-aged">[\s\S]*?<SLM:repair>restart<\/SLM:repair>/)
  expect(slm).toMatch(/<SLM:component name="ventd-aged">\s*<SLM:depend>warpd-aged<\/SLM:depend>/)
})
