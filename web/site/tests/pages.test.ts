import { readdirSync, readFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'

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
  // One per twin card, and one on the card for a run that reached its horizon.
  expect(panel.match(/<dt>Binary SHA-256 prefix<\/dt>/g)).toHaveLength(3)
})

it('keeps the uncalibrated forecast interval off the fault card', () => {
  // On the recorded bench both ends equal the fault day, so the row read as a prediction it is not.
  expect(read('panel.html')).not.toMatch(/Forecast interval|fault-forecast/)
  expect(read('src/panel.ts')).not.toContain("byId('fault-forecast")
})

it('says the Home player replays a QNX guest log by default and labels the host model when it is shown', () => {
  const clock = read('src/home/clock.ts')
  expect(clock).toContain("'qnx-guest': 'This replays a log recorded on the QNX 8.0 guest. The page sets the pace. The log sets the failure day.'")
  expect(clock).toContain("'reference-model': 'This replays the host reference model, not a QNX run. The page sets the pace.'")
  // One short line under the hero says what the replay is: recorded, QNX 8.0 in QEMU, planted faults.
  expect(read('index.html')).toContain('Recorded replay: QNX 8.0 in QEMU, planted faults. Prototype, not for real-world use. Not a medical device.')
  expect(read('index.html')).not.toMatch(/host-model replay/)
  expect(read('judge.html')).toContain('Press Play to see a QNX guest log reach the planted failure day.')
})

it('opens Home on a poster line, names who it is for, and opens the lede on the job', () => {
  const home = read('index.html')
  expect(home).toContain('<p class="pill pill-ink">For engineers who keep ventilators running</p>')
  expect(home).toMatch(/<h1 id="headline">See the day it <mark>breaks\.<\/mark><\/h1>/)
  expect(home).toContain('<p class="lede">Watch a ventilator-style program live months in a QNX guest, and you see the virtual day this test program breaks while a real-time copy keeps going.</p>')
  // The hero carries one disclaimer line, not three blocks.
  expect(home).not.toContain('hero-note')
  expect(home.match(/<p class="proto mono">/g)).toHaveLength(1)
  expect(home.match(/Long Night does not replace the real long soak test\./g)).toHaveLength(1)
})

it('shows the real coreMQTT bug as a record to read, with its test condition, beside the planted cards', () => {
  const card = read('index.html').match(/<article class="real-card"[\s\S]*?<\/article>/)?.[0] ?? ''
  expect(card).toContain('<p class="pill pill-ink">Not planted</p>')
  expect(card).toContain('issue #286')
  expect(card).toContain('My test connection accepts one byte per call, to force the partial write this bug needs.')
  expect(card).toContain('href="/evidence#set-coremqtt"')
  // It drives nothing on the page, so it has no button and no pick label.
  expect(card).not.toMatch(/<button|aria-pressed|[Pp]ick/)
  expect(read('evidence.html')).toContain('id="set-coremqtt"')
})

it('links the recall to its notice and says those ventilators were never tested', () => {
  const why = read('index.html').match(/<section class="why[\s\S]*?<\/section>/)?.[0] ?? ''
  expect(why).toContain('In 2023, a US recall covered 21,429 ventilators.')
  expect(why).toContain('I never tested those ventilators.')
  expect(why).toMatch(/href="https:\/\/www\.fda\.gov\/medical-devices\//)
})

it('says which waits count, when a run is VOID, and that a short wait can slip between scans, on the evidence page', () => {
  const evidence = read('evidence.html')
  expect(evidence).toContain('Supported clock reads and sleeps use Long Night. If warpd observes a real kernel timeout during a scan, it marks the run VOID. A short wait can end between scans.')
  expect(evidence).toContain('In the 15 counted ventd runs, warpd advances to the next virtual deadline after QNX reports an eligible wait for the single admitted thread. In the counted runs with several processes or threads, warpd first stops every member, then reads all their threads. Other runs with several members are development trials.')
  expect(evidence).toContain('The twin bench under SLM is a development run. It is not one of the counted runs.')
  // Home keeps the plain story. The engine words live one click away.
  expect(read('index.html')).not.toMatch(/warpd observes|marks the run VOID/)
  expect(read('index.html')).toContain('<a href="/evidence#limits">')
})

it('links the twin panel from every nav, and starts the judge tour on the guest logs and the twins', () => {
  for (const file of pages) expect(read(file)).toMatch(/<nav class="site-nav"[^>]*>[\s\S]*?<a href="\/panel"[^>]*>Twin panel<\/a>[\s\S]*?<\/nav>/)
  const stops = [...read('judge.html').matchAll(/<h2><a href="([^"]+)">/g)].map((match) => match[1])
  expect(stops.slice(0, 2)).toEqual(['/evidence#guest', '/panel'])
  expect(stops).toHaveLength(5)
})

it('marks the failure milestone with a cross, never a tick', () => {
  expect(read('src/home/clock.ts')).toContain("failed ? '× Failed here' : '✓ Reached'")
})

it('keeps the stack week numbers at full contrast and at least 12 px', () => {
  const css = read('src/styles/home.css')
  // A landing block appears at once: a fade-in put its number at 2.9:1 for a moment.
  expect(css).toMatch(/\.block\.pending \{ visibility: hidden;/)
  expect(css).not.toMatch(/\.block[^{]*\{[^}]*\bopacity\b/)
  expect(css).toContain('font: 600 .8rem/1 var(--mono);')
  expect(css).toContain('.block { border-width: 2px; font-size: .75rem; }')
})

it('ships no placeholder art', () => {
  const art = readdirSync(new URL('../public/art', import.meta.url))
  expect(art.filter((file) => /placeholder/i.test(file))).toEqual([])
})

it('shows the twin restart on Home only for a run that matches the recorded bench', () => {
  const twins = read('src/home/twins.ts')
  expect(twins).toContain('run.case === fault.defect && formatDay(run.failure, 6) === virtualDay(fault)')
  expect(twins).toContain("const guest = current?.entry.source === 'qnx-guest'")
  expect(twins).toContain('showsRestart(story)')
  expect(twins).toContain('Line shapes are illustrative.')
})

it('uses plain punctuation: no em dash, en dash or curly quote on any page or in any script', () => {
  for (const file of publicText) expect(read(file), file).not.toMatch(/[\u2013\u2014\u2018\u2019\u201c\u201d]/)
})

it('says what the browser check covers and points to the Python verifier', () => {
  const line = 'The browser recomputes the normalized event hash and checks the displayed day rule. Use the Python verifier for the full check.'
  expect(read('evidence.html')).toContain(line)
  expect(read('judge.html')).toContain(line)
  expect(read('src/evidence-page.ts')).toContain("'Normalized event SHA-256'")
})

it('gives each recorded bench on the panel a plain name', () => {
  const titles = [...read('benches.json').matchAll(/"title": "([^"]+)"/g)].map((match) => match[1])
  expect(titles).toHaveLength(3)
  for (const title of titles) expect(title).not.toMatch(/\bLN-T\d|\btake\b/i)
})

it('starts with the entire recorded restart summary hidden', () => {
  expect(read('panel.html')).toMatch(/<p class="panel-lede" id="lede-replay" hidden>SLM restarted/)
})

it('ships the panel with no guest date element or placeholder', () => {
  const panel = read('panel.html')
  expect(panel).not.toMatch(/guest-date|Guest date/)
})

it('explains the separate bench and the automatic model fallback', () => {
  const guide = read('src/judge-page.ts')
  expect(guide).toContain('The Twin panel replays a separate development bench.')
  expect(guide).toContain('Home switches to the model automatically if no guest replay passes.')
})

it('renders the terminal command even when the guest index returns 404', async () => {
  const command = { append: vi.fn() }
  const status = { dataset: {}, textContent: '' }
  vi.stubGlobal('fetch', async () => new Response(null, { status: 404 }))
  vi.stubGlobal('location', { hash: '' })
  vi.stubGlobal('document', {
    getElementById: (id: string) => id === 'counted-command' ? command : id === 'evidence-status' ? status : { dataset: {} },
    createElement: () => ({ setAttribute: vi.fn(), append: vi.fn(), addEventListener: vi.fn() }),
  })
  try {
    await import('../src/evidence-page')
    await vi.waitFor(() => expect(status.textContent).toContain('404'))
    expect(command.append).toHaveBeenCalledOnce()
  } finally {
    vi.unstubAllGlobals()
  }
})
