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

function arrow(link: Link, points: [number, number][], labelAt: [number, number], size: number, anchor = 'start', head = 'how-head'): string {
  const { colour, dash } = strokes[link.kind]
  const path = points.map(([x, y], index) => `${index ? 'L' : 'M'}${x} ${y}`).join(' ')
  return `<g>
    <path d="${path}" fill="none" stroke="${colour}" stroke-width="4" stroke-linejoin="round"${dash ? ` stroke-dasharray="${dash}"` : ''} marker-end="url(#${head}-${link.kind})"/>
    <text x="${labelAt[0]}" y="${labelAt[1]}" class="how-d-label" font-size="${size}" text-anchor="${anchor}" fill="${colour === '#5b6478' ? '#0b0e1a' : colour}">${escape(link.label)}</text>
  </g>`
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

const link = (id: string) => {
  const found = links.find((candidate) => candidate.id === id)
  if (!found) throw new Error(`Unknown link ${id}`)
  return found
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
  const label = 15
  return `<svg class="how-diagram how-wide" viewBox="0 0 1200 700" role="img" aria-label="${escape(summary)}" focusable="false">
  <defs>${heads('how-head')}</defs>
  ${frame(frameLabels.guest, { x: 24, y: 32, w: 820, h: 654 }, 18)}
  ${frame(frameLabels.browser, { x: 872, y: 512, w: 316, h: 174 }, 16, true)}
  ${frame(frameLabels.host, { x: 872, y: 168, w: 316, h: 216 }, 16, true)}
  ${parts.map((item) => box(item, at[item.id], size)).join('\n  ')}
  ${arrow(link('restart'), [[180, 162], [180, 216]], [192, 198], label)}
  ${arrow(link('restart'), [[612, 162], [612, 216]], [624, 198], label)}
  ${arrow(link('park'), [[308, 262], [478, 262]], [396, 250], label, 'middle')}
  ${arrow(link('reply'), [[484, 322], [314, 322]], [396, 346], label, 'middle')}
  ${arrow(link('log'), [[740, 290], [792, 290], [792, 588], [746, 588]], [748, 279], label)}
  ${arrow(link('beat'), [[612, 510], [612, 560]], [624, 544], label)}
  ${arrow(link('breath'), [[180, 510], [180, 560]], [192, 544], label)}
  ${arrow(link('events'), [[740, 640], [886, 640]], [824, 628], label, 'middle')}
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
    rt: { x, y: 632, w: 276, h: 96 },
    watch: { x, y: 752, w: 276, h: 96 },
    bridge: { x, y: 908, w, h: 118 },
    panel: { x, y: 1146, w, h: 96 },
    verify: { x, y: 1322, w, h: 96 },
  }
  const label = 15
  const head = 'how-head-t'
  return `<svg class="how-diagram how-tall" viewBox="0 0 400 1450" role="img" aria-label="${escape(summary)}" focusable="false">
  <defs>${heads(head)}</defs>
  ${frame(frameLabels.guest, { x: 8, y: 30, w: 384, h: 1014 }, 17)}
  ${frame(frameLabels.browser, { x: 8, y: 1112, w: 384, h: 146 }, 15, true)}
  ${frame(frameLabels.host, { x: 8, y: 1288, w: 384, h: 146 }, 15, true)}
  ${parts.map((item) => box(item, at[item.id], size)).join('\n  ')}
  ${arrow(link('restart'), [[76, 190], [76, 240]], [90, 222], label, 'start', head)}
  ${arrow(link('park'), [[110, 364], [110, 452]], [124, 400], label, 'start', head)}
  ${arrow(link('reply'), [[322, 458], [322, 370]], [308, 432], label, 'end', head)}
  ${arrow(link('breath'), [[56, 848], [56, 902]], [70, 884], label, 'start', head)}
  ${arrow(link('beat'), [[212, 848], [212, 902]], [224, 884], label, 'start', head)}
  ${arrow(link('log'), [[338, 576], [338, 902]], [326, 612], label, 'end', head)}
  ${arrow(link('events'), [[290, 1026], [290, 1140]], [278, 1082], label, 'end', head)}
</svg>`
}

/** Both layouts. CSS shows the one that fits the screen and hides the other from every reader. */
export function howDiagram(): string {
  return `${wide()}\n${tall()}`
}
