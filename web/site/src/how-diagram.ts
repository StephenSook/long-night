/**
 * The How it works diagram, drawn as inline SVG at build time.
 * One list of parts feeds two layouts: wide for a desk screen, tall for a phone.
 * Every label names something in the repository. `proof` says where:
 * tests/how-diagram.test.ts greps each pattern in the named files.
 */
export interface Proof {
  /** A regular expression source that must match in at least one of the files. */
  pattern: string
  files: string[]
}
interface Part {
  id: string
  title: string
  text: string
  fill: string
  proof: Proof[]
}
interface Link {
  id: string
  label: string
  kind: 'park' | 'reply' | 'read' | 'net' | 'restart'
  proof: Proof[]
}

const warpd = 'engine/warpd/main.cpp'
const slm = 'config/slm/longnight.xml'

export const parts: Part[] = [
  { id: 'slm', title: 'SLM', fill: 'ink',
    text: 'Restarts warpd-aged and, through its dependency, ventd-aged. The others have repair none.',
    proof: [
      { pattern: '<SLM:repair>restart</SLM:repair>', files: [slm] },
      { pattern: '<SLM:depend>warpd-aged</SLM:depend>', files: [slm] },
      { pattern: '<SLM:repair>none</SLM:repair>', files: [slm] },
    ] },
  { id: 'aged', title: 'ventd-aged', fill: 'dawn',
    text: 'The aged copy of the test program. It runs under libwarp.so (LD_PRELOAD).',
    proof: [
      { pattern: 'ventd-aged', files: [slm] },
      { pattern: 'setenv\\("LD_PRELOAD"', files: ['engine/warp-run/warp-run.c'] },
    ] },
  { id: 'warpd', title: 'warpd', fill: 'lamp',
    text: 'The /dev/warp resource manager. It holds each timed call and owns the virtual clock.',
    proof: [
      { pattern: '#define WARP_PATH "/dev/warp"', files: ['engine/include/warp_proto.h'] },
      { pattern: 'resmgr_attach\\(', files: [warpd] },
      { pattern: '_RESMGR_NOREPLY', files: [warpd] },
    ] },
  { id: 'rt', title: 'ventd-rt', fill: 'moon',
    text: 'The real-time copy. Same file, real clock.',
    proof: [
      { pattern: 'ventd-rt', files: [slm] },
      { pattern: '\\$B/bin/ventd', files: ['config/bench/start-rt.sh', 'config/bench/start-aged.sh'] },
    ] },
  { id: 'watch', title: 'lnwatch', fill: 'paper',
    text: 'The watchdog, on a private pulse timer.',
    proof: [
      { pattern: '_NTO_CHF_PRIVATE', files: ['engine/lnwatch/main.cpp'] },
      { pattern: 'SIGEV_PULSE_INIT', files: ['engine/lnwatch/main.cpp'] },
    ] },
  { id: 'bridge', title: 'lnbridge', fill: 'paper',
    text: 'Reads the breath pages, the run log and the watchdog beat. Streams /events over io-sock.',
    proof: [
      { pattern: 'shm_open\\(', files: ['engine/lnbridge/main.cpp'] },
      { pattern: 'aged\\.logs', files: ['engine/lnbridge/main.cpp'] },
      { pattern: 'lnwatch\\.beat', files: ['engine/lnbridge/main.cpp'] },
      { pattern: 'text/event-stream', files: ['engine/lnbridge/main.cpp'] },
    ] },
  { id: 'panel', title: 'Twin panel', fill: 'paper',
    text: 'Draws both copies side by side in a browser.',
    proof: [{ pattern: '<title>Twin panel \\| Long Night</title>', files: ['web/site/panel.html'] }] },
  { id: 'verify', title: 'verify_evidence.py', fill: 'paper',
    text: 'Recomputes each run log hash and checks the day rule.',
    proof: [{ pattern: 'def passes_window', files: ['tools/verify_evidence.py'] },
      { pattern: 'normalized_sha256 mismatch', files: ['tools/verify_evidence.py'] }] },
]

export const links: Link[] = [
  { id: 'park', label: 'park: devctl', kind: 'park',
    proof: [{ pattern: 'devctl\\(conn, DCMD_WARP_PARK', files: ['libwarp/warp_core.c'] }] },
  { id: 'reply', label: 'reply: MsgReply', kind: 'reply',
    proof: [{ pattern: 'MsgReply\\(rcvid', files: [warpd] }] },
  { id: 'restart', label: 'restart', kind: 'restart',
    proof: [{ pattern: '<SLM:repair>restart</SLM:repair>', files: [slm] }] },
  { id: 'log', label: 'run log', kind: 'read',
    proof: [{ pattern: '--log \\$B/\\$id\\.jsonl', files: ['config/bench/start-warpd.sh'] }] },
  { id: 'beat', label: 'beat', kind: 'read',
    proof: [{ pattern: '--beat \\$B/lnwatch\\.beat', files: ['config/bench/start-lnwatch.sh'] }] },
  { id: 'breath', label: 'breath pages', kind: 'read',
    proof: [{ pattern: '--breath-shm /ln-breath', files: ['config/bench/start-rt.sh', 'config/bench/start-aged.sh'] }] },
  { id: 'events', label: '/events', kind: 'net',
    proof: [{ pattern: 'path == "/events"', files: ['engine/lnbridge/main.cpp'] }] },
]

export const frameLabels = {
  guest: 'QNX 8.0 guest',
  browser: 'Your browser',
  host: 'Any computer, Python 3',
}

const colours: Record<string, string> = {
  ink: '#0b0e1a', dawn: '#ffd9a0', lamp: '#ffc247', moon: '#dfe7f5', paper: '#fffaf0',
}
const strokes: Record<Link['kind'], { colour: string; dash?: string }> = {
  park: { colour: '#c8231b' },
  reply: { colour: '#0b0e1a' },
  read: { colour: '#5b6478', dash: '3 7' },
  net: { colour: '#3b3f8f', dash: '12 8' },
  restart: { colour: '#157a61', dash: '10 7' },
}

const escape = (text: string) => text.replace(/[&<>"]/g, (char) => `&#${char.charCodeAt(0)};`)

/** Greedy wrap by an average glyph width. Wide enough margins keep every line inside its box. */
function wrap(text: string, width: number, size: number): string[] {
  const limit = Math.max(8, Math.floor(width / (size * .52)))
  const lines: string[] = []
  let line = ''
  for (const word of text.split(' ')) {
    if (line && (line + ' ' + word).length > limit) {
      lines.push(line)
      line = word
    } else {
      line = line ? `${line} ${word}` : word
    }
  }
  if (line) lines.push(line)
  return lines
}

interface Box { x: number; y: number; w: number; h: number }
type Layout = Record<string, Box>

function box(part: Part, at: Box, size: number): string {
  const dark = part.fill === 'ink'
  const text = dark ? '#f5ecd7' : '#0b0e1a'
  const pad = Math.round(size * .9)
  const titleSize = Math.round(size * 1.28)
  const lines = wrap(part.text, at.w - 2 * pad, size)
  const body = lines.map((line, index) =>
    `<tspan x="${at.x + pad}" dy="${index === 0 ? 0 : Math.round(size * 1.34)}">${escape(line)}</tspan>`).join('')
  return `<g>
    <rect x="${at.x + 6}" y="${at.y + 6}" width="${at.w}" height="${at.h}" rx="12" fill="#0b0e1a"/>
    <rect x="${at.x}" y="${at.y}" width="${at.w}" height="${at.h}" rx="12" fill="${colours[part.fill]}" stroke="#0b0e1a" stroke-width="3.5"/>
    <text x="${at.x + pad}" y="${at.y + pad + titleSize * .82}" class="how-d-title" font-size="${titleSize}" fill="${dark ? '#ffc247' : text}">${escape(part.title)}</text>
    <text y="${at.y + pad + titleSize + size * 1.25}" class="how-d-text" font-size="${size}" fill="${text}">${body}</text>
  </g>`
}

/** Where each edge starts and ends. A layout that draws an edge from the wrong box fails to build. */
export const edges: [link: string, from: string, to: string][] = [
  ['restart', 'slm', 'aged'], ['restart', 'slm', 'warpd'],
  ['park', 'aged', 'warpd'], ['reply', 'warpd', 'aged'],
  ['log', 'warpd', 'bridge'], ['beat', 'watch', 'bridge'],
  ['breath', 'rt', 'bridge'], ['breath', 'aged', 'bridge'],
  ['events', 'bridge', 'panel'],
]

function touches(at: Box, [x, y]: [number, number]): boolean {
  const slack = 9
  const inside = x >= at.x - slack && x <= at.x + at.w + slack && y >= at.y - slack && y <= at.y + at.h + slack
  const onSide = Math.min(Math.abs(x - at.x), Math.abs(x - at.x - at.w)) <= slack ||
    Math.min(Math.abs(y - at.y), Math.abs(y - at.y - at.h)) <= slack
  return inside && onSide
}

/** True when a straight, axis-aligned piece of an edge passes through the inside of a box. */
export function crosses(at: Box, [x1, y1]: [number, number], [x2, y2]: [number, number]): boolean {
  const left = Math.min(x1, x2)
  const right = Math.max(x1, x2)
  const top = Math.min(y1, y2)
  const bottom = Math.max(y1, y2)
  return left < at.x + at.w && right > at.x && top < at.y + at.h && bottom > at.y
}

/** Builds the edge drawer for one layout. Each edge must leave its own box and reach its own box. */
function edgesFor(at: Layout, size: number, head: string) {
  const drawn: string[] = []
  function edge(id: string, from: string, to: string, points: [number, number][], labelAt?: [number, number], anchor = 'start'): string {
    const found = links.find((candidate) => candidate.id === id)
    if (!found || !edges.some(([link, start, end]) => link === id && start === from && end === to)) {
      throw new Error(`Unknown edge ${id} from ${from} to ${to}`)
    }
    if (!touches(at[from], points[0]) || !touches(at[to], points[points.length - 1])) {
      throw new Error(`Edge ${id} does not run from ${from} to ${to}`)
    }
    for (const [name, other] of Object.entries(at)) {
      if (name === from || name === to) continue
      for (let index = 1; index < points.length; index++) {
        if (crosses(other, points[index - 1], points[index])) throw new Error(`Edge ${id} runs through ${name}`)
      }
    }
    drawn.push(`${id}:${from}:${to}`)
    const { colour, dash } = strokes[found.kind]
    const path = points.map(([x, y], index) => `${index ? 'L' : 'M'}${x} ${y}`).join(' ')
    const label = labelAt ? `\n    <text x="${labelAt[0]}" y="${labelAt[1]}" class="how-d-label" font-size="${size}" text-anchor="${anchor}" fill="${colour === '#5b6478' ? '#0b0e1a' : colour}">${escape(found.label)}</text>` : ''
    return `<g data-edge="${id}" data-from="${from}" data-to="${to}">
    <path d="${path}" fill="none" stroke="${colour}" stroke-width="4" stroke-linejoin="round"${dash ? ` stroke-dasharray="${dash}"` : ''} marker-end="url(#${head}-${found.kind})"/>${label}
  </g>`
  }
  /** Every edge in the list is drawn once. */
  function complete(): string {
    const missing = edges.filter(([id, from, to]) => drawn.filter((key) => key === `${id}:${from}:${to}`).length !== 1)
    if (missing.length) throw new Error(`Edges not drawn exactly once: ${missing.map((entry) => entry.join(' ')).join('; ')}`)
    return ''
  }
  return { edge, complete }
}

function heads(prefix: string): string {
  return Object.entries(strokes).map(([kind, { colour }]) =>
    `<marker id="${prefix}-${kind}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse"><path d="M0 0l10 5-10 5z" fill="${colour}"/></marker>`).join('')
}

function frame(label: string, at: Box, size: number, dashed = false): string {
  const width = label.length * size * .62 + 30
  return `<g>
    <rect x="${at.x}" y="${at.y}" width="${at.w}" height="${at.h}" rx="18" fill="${dashed ? 'none' : '#fbf3e0'}" stroke="#0b0e1a" stroke-width="3.5"${dashed ? ' stroke-dasharray="9 8"' : ''}/>
    <rect x="${at.x + 22}" y="${at.y - size * .95}" width="${width}" height="${size * 1.9}" rx="8" fill="${dashed ? '#f5ecd7' : '#ffc247'}" stroke="#0b0e1a" stroke-width="3"/>
    <text x="${at.x + 36}" y="${at.y + size * .36}" class="how-d-title" font-size="${size}" fill="#0b0e1a">${escape(label)}</text>
  </g>`
}

const summary = 'Diagram. Inside the QNX 8.0 guest, the aged copy of the test program parks each timed call on warpd, ' +
  'the /dev/warp resource manager, with a devctl. warpd answers with MsgReply and owns the virtual clock. ' +
  'SLM restarts warpd and the aged copy after the planted failure. The real-time copy runs the same file on the real clock. ' +
  'A watchdog and a bridge report both copies to the twin panel in your browser. verify_evidence.py rechecks each run log.'

function wide(): string {
  const size = 17
  const at: Layout = {
    slm: { x: 52, y: 76, w: 764, h: 86 },
    aged: { x: 52, y: 222, w: 256, h: 138 },
    warpd: { x: 484, y: 222, w: 256, h: 138 },
    rt: { x: 52, y: 414, w: 256, h: 96 },
    watch: { x: 484, y: 414, w: 256, h: 96 },
    bridge: { x: 52, y: 566, w: 688, h: 96 },
    panel: { x: 892, y: 566, w: 284, h: 96 },
    verify: { x: 892, y: 222, w: 284, h: 138 },
  }
  const { edge, complete } = edgesFor(at, 15, 'how-head')
  return `<svg class="how-diagram how-wide" viewBox="0 0 1200 700" role="img" aria-label="${escape(summary)}" focusable="false">
  <defs>${heads('how-head')}</defs>
  ${frame(frameLabels.guest, { x: 24, y: 32, w: 820, h: 654 }, 18)}
  ${frame(frameLabels.browser, { x: 872, y: 512, w: 316, h: 174 }, 16, true)}
  ${frame(frameLabels.host, { x: 872, y: 168, w: 316, h: 216 }, 16, true)}
  ${parts.map((item) => box(item, at[item.id], size)).join('\n  ')}
  ${edge('restart', 'slm', 'aged', [[180, 162], [180, 216]], [192, 198])}
  ${edge('restart', 'slm', 'warpd', [[612, 162], [612, 216]], [624, 198])}
  ${edge('park', 'aged', 'warpd', [[308, 262], [478, 262]], [396, 250], 'middle')}
  ${edge('reply', 'warpd', 'aged', [[484, 322], [314, 322]], [396, 346], 'middle')}
  ${edge('log', 'warpd', 'bridge', [[740, 290], [792, 290], [792, 588], [746, 588]], [748, 279])}
  ${edge('beat', 'watch', 'bridge', [[612, 510], [612, 560]], [624, 544])}
  ${edge('breath', 'rt', 'bridge', [[180, 510], [180, 560]], [192, 544])}
  ${edge('breath', 'aged', 'bridge', [[52, 300], [38, 300], [38, 624], [46, 624]])}
  ${edge('events', 'bridge', 'panel', [[740, 640], [886, 640]], [824, 628], 'middle')}${complete()}
</svg>`
}

function tall(): string {
  const size = 17
  const x = 22
  const w = 356
  const at: Layout = {
    slm: { x, y: 72, w, h: 118 },
    aged: { x, y: 246, w, h: 118 },
    warpd: { x, y: 458, w, h: 118 },
    rt: { x, y: 640, w: 172, h: 150 },
    watch: { x: 206, y: 640, w: 172, h: 150 },
    bridge: { x, y: 852, w, h: 118 },
    panel: { x, y: 1090, w, h: 96 },
    verify: { x, y: 1266, w, h: 96 },
  }
  const head = 'how-head-t'
  const { edge, complete } = edgesFor(at, 15, head)
  return `<svg class="how-diagram how-tall" viewBox="0 0 400 1394" role="img" aria-label="${escape(summary)}" focusable="false">
  <defs>${heads(head)}</defs>
  ${frame(frameLabels.guest, { x: 6, y: 30, w: 388, h: 958 }, 17)}
  ${frame(frameLabels.browser, { x: 6, y: 1056, w: 388, h: 146 }, 15, true)}
  ${frame(frameLabels.host, { x: 6, y: 1232, w: 388, h: 146 }, 15, true)}
  ${parts.map((item) => box(item, at[item.id], size)).join('\n  ')}
  ${edge('restart', 'slm', 'aged', [[76, 190], [76, 240]], [90, 222])}
  ${edge('restart', 'slm', 'warpd', [[378, 150], [387, 150], [387, 517], [384, 517]])}
  ${edge('park', 'aged', 'warpd', [[110, 364], [110, 452]], [124, 400])}
  ${edge('reply', 'warpd', 'aged', [[322, 458], [322, 370]], [308, 432], 'end')}
  ${edge('log', 'warpd', 'bridge', [[200, 576], [200, 846]], [212, 612])}
  ${edge('breath', 'rt', 'bridge', [[132, 790], [132, 846]], [122, 828], 'end')}
  ${edge('beat', 'watch', 'bridge', [[292, 790], [292, 846]], [304, 828])}
  ${edge('breath', 'aged', 'bridge', [[22, 305], [13, 305], [13, 911], [16, 911]])}
  ${edge('events', 'bridge', 'panel', [[290, 970], [290, 1084]], [278, 1030], 'end')}${complete()}
</svg>`
}

/** Both layouts. CSS shows the one that fits the screen and hides the other from every reader. */
export function howDiagram(): string {
  return `${wide()}\n${tall()}`
}
