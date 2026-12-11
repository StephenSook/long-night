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
  /\bas fast as (?:it|they|possible|the \w+) can\b/i,
  /\btimes faster\b|\baccelerated by\b/i,
  /\b(?:days|weeks|months|years) in (?:minutes|seconds|an hour)\b/i,
  // No real duration beside the clock either, even a reading time a judge could set against a virtual day.
  /\b(?:about|around|in|under) (?:\d+|one|two|three|a) (?:real )?(?:seconds?|minutes?|hours?)\b/i,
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

// Claims wider than the code and evidence support (fact sheet, never-say list).
const overclaims = [
  /\b(?:each|every|all) (?:clock reads? and (?:each|every|all) )?timed waits?\b/i,
  /\b(?:finds|catches) (?:every|all)\b/i,
  /\bproves? the program (?:is )?correct\b/i,
  /\b(?:works on|for) (?:any|every) program\b/i,
  /\b(?:safety-)?certified\b|\bFDA[- ]cleared\b|\bIEC 62304\b|\bISO 26262\b/i,
  /\d+(?:\.\d+)?% accura/i,
  /\bwould have (?:found|prevented|caught)\b/i,
  /\bReplay the recorded run\b/,
  /\btheir machine would break\b/i,
  /\bonly when every thread is waiting\b/i,
  /\blisted clock reads and timed waits\b/i,
  /\bthe same check\b/i,
  /\bThe SHA-256 matches\b/,
  /\bThe pre-registered rule holds\b/,
  /\bsame hash\b[^.]*\bin your terminal\b/i,
  /\bwatch their software live months\b/i,
  /\byour (?:program|software)\b/i,
]

it.each(publicText)('%s makes no claim wider than the evidence', (file) => {
  const text = read(file)
  for (const pattern of overclaims) expect(text).not.toMatch(pattern)
})

it('catches a planted overclaim', () => {
  const planted = ['Each clock read and each timed wait goes to Long Night.', 'It finds every bug.', '93.5% accurate', 'It would have prevented the recall.',
    'Engineers can watch their software live months in a QNX guest.', 'Your program asks for the time.']
  for (const line of planted) expect(overclaims.some((pattern) => pattern.test(line))).toBe(true)
})

it('catches a planted timing claim', () => {
  const planted = ['Runs 4,000x faster', '248 days in one minute', 'about 30 virtual days per real minute', 'per-wake cost 4 us',
    'the aged copy runs as fast as it can', 'months in minutes']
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

it('calls the panel binary hash what the protocol sends: a 12-character prefix', () => {
  const panel = read('panel.html')
  expect(panel).not.toMatch(/<dt>Binary SHA-256<\/dt>/)
  expect(panel.match(/<dt>Binary SHA-256 prefix<\/dt>/g)).toHaveLength(2)
})

it('labels an uncalibrated forecast as uncalibrated', () => {
  expect(read('panel.html')).toContain('<dt>Forecast interval (uncalibrated)</dt>')
})

it('says the Home player is a host-model replay and the judge guide watches the model clock', () => {
  expect(read('index.html')).toContain('Watch a host-model replay of the test program. The separate QNX guest logs record the observed failure day.')
  expect(read('index.html')).toContain('The demonstration uses planted faults in a ventilator-style test program.')
  expect(read('judge.html')).toContain('Press Play to see the model clock reach the planted failure day.')
})

it('says which waits count, when a run is VOID, and that a short wait can slip between scans', () => {
  const home = read('index.html')
  expect(home).toContain('Supported clock reads and sleeps use Long Night. If warpd observes a real kernel timeout during a scan, it marks the run VOID. A short wait can end between scans.')
  expect(home).toContain('In counted runs, warpd advances to the next virtual deadline after QNX reports an eligible wait for the single admitted thread. Runs with several members are development trials.')
})

it('says what the browser check covers and points to the Python verifier', () => {
  const line = 'The browser recomputes the normalized event hash and checks the displayed day rule. Use the Python verifier for the full check.'
  expect(read('evidence.html')).toContain(line)
  expect(read('judge.html')).toContain(line)
  expect(read('src/evidence-page.ts')).toContain("'Normalized event SHA-256'")
})

it('ships the panel with no guest date element or placeholder', () => {
  const panel = read('panel.html')
  expect(panel).not.toMatch(/guest-date|Guest date/)
})
