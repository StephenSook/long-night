import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { crosses, edges, frameLabels, howDiagram, links, parts } from '../src/how-diagram'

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
  const block = (name: string) => slm.split(`<SLM:component name="${name}">`)[1]?.split('</SLM:component>')[0] ?? ''
  expect(slm.match(/<SLM:repair>restart<\/SLM:repair>/g)).toHaveLength(4)
  for (const name of ['lnwatch', 'aged', 'ventd-rt', 'lnbridge']) {
    expect(block(name), name).toContain('<SLM:repair>restart</SLM:repair>')
  }
  expect(slm).not.toMatch(/<SLM:repair>none<\/SLM:repair>/)
  // The aged copy restarts after its planted failure (or WARP LOST), never after any other end.
  expect(read('config/bench/start-aged.sh')).toMatch(/^3\|86\)$/m)
})

it('draws every edge once in each layout, from the part that sends to the part that receives', () => {
  const [wide, tall] = svg.split('</svg>')
  const expected = edges.map(([id, from, to]) => `${id} ${from} ${to}`).sort()
  for (const layout of [wide, tall]) {
    const drawn = [...layout.matchAll(/data-edge="([a-z]+)" data-from="([a-z]+)" data-to="([a-z]+)"/g)]
      .map((match) => `${match[1]} ${match[2]} ${match[3]}`).sort()
    expect(drawn).toEqual(expected)
  }
  // The breath pages belong to the two copies of the test program, never to the watchdog.
  expect(edges.filter(([id]) => id === 'breath').map(([, from]) => from).sort()).toEqual(['aged', 'rt'])
  expect(edges.filter(([, from]) => from === 'watch')).toEqual([['beat', 'watch', 'bridge']])
})

it('names both breath pages and both start scripts where the edges say they come from', () => {
  expect(read('config/bench/start-rt.sh')).toMatch(/--breath-shm \/ln-breath-rt/)
  expect(read('config/bench/start-aged.sh')).toMatch(/--breath-shm \/ln-breath-aged/)
  expect(read('engine/lnbridge/main.cpp')).toMatch(/ln-breath-rt, \/ln-breath-aged/)
})

it('knows when a piece of an edge runs through a box', () => {
  const box = { x: 100, y: 100, w: 80, h: 40 }
  expect(crosses(box, [140, 60], [140, 200])).toBe(true)
  expect(crosses(box, [60, 120], [240, 120])).toBe(true)
  // Along a side, in the gap beside it, or stopping at its edge is not through it.
  expect(crosses(box, [190, 60], [190, 200])).toBe(false)
  expect(crosses(box, [180, 60], [180, 200])).toBe(false)
  expect(crosses(box, [140, 60], [140, 100])).toBe(false)
})
