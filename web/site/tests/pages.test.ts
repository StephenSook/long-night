import { readdirSync, readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const pages = ['index.html', 'evidence.html', 'judge.html', 'panel.html']
const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), 'utf8')

// The QNX licence keeps run timings private: no per-wake cost, speed-up, "x faster",
// virtual days per real minute or real wall-clock run time on any public page.
const banned = [
  /\bper[- ]wake\b/i,
  /\bwake[_ ]cost\b/i,
  /\bspeed[- ]?ups?\b/i,
  /\d\s*(?:x|×)\s*(?:faster|quicker|real[- ]time)/i,
  /\bx faster\b/i,
  /\bfaster than real[- ]time\b/i,
  /\b(?:days?|weeks?|months?|years?) (?:of virtual time )?(?:per|each|every|in (?:a|one|\d+)) (?:real )?(?:second|minute|hour)s?\b/i,
  /\bwall[- ]?clock\b/i,
]
const publicText = [
  ...pages,
  ...readdirSync(new URL('../src', import.meta.url), { recursive: true, encoding: 'utf8' })
    .filter((file) => /\.(ts|json)$/.test(file))
    .map((file) => `src/${file}`),
]

it.each(publicText)('%s states no run timing', (file) => {
  const text = read(file)
  for (const pattern of banned) expect(text).not.toMatch(pattern)
})

it('catches a planted timing claim', () => {
  const planted = ['Runs 4,000x faster', '248 days in one minute', 'about 30 virtual days per real minute', 'per-wake cost 4 us']
  for (const line of planted) expect(banned.some((pattern) => pattern.test(line))).toBe(true)
})

describe.each(pages)('%s', (file) => {
  const html = read(file)

  it('names the program and says it is not a medical device', () => {
    expect(html).toContain('ventilator-style test program')
    expect(html.toLowerCase()).toContain('not a medical device')
  })

  it('says it is a prototype, not for real-world use', () => {
    expect(html).toContain('Prototype, not for real-world use')
  })
})
