import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const pages = ['index.html', 'evidence.html', 'judge.html', 'panel.html']
const read = (file: string) => readFileSync(new URL(`../${file}`, import.meta.url), 'utf8')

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
