import { evidenceAnchor, formatDay, replayLabel } from '../evidence'
import { byId, node } from '../shared'
import type { Replay, View } from './player'
import { number, titles } from './words'

/** What the browser checked for this run, one line each. Only checks that ran are listed. */
export function receiptChecks({ entry, group, modelMatch }: Replay): string[] {
  const checks = ['Event hash recomputed in this browser']
  if (entry.source !== 'qnx-guest') return checks
  checks.push('Rebuilt log matches the SHA-256 on its receipt')
  const total = entry.place?.of ?? group?.runs
  if (group && group.hashes === 1 && group.runs > 1) {
    // The host model is named only when its log was loaded and holds this very hash.
    const match = `Same event hash on ${group.runs} of ${total} guest runs`
    checks.push(modelMatch ? `${match} and on the host model` : match)
  }
  if (group && total && group.runs < total) {
    const missing = total - group.runs
    checks.push(`${missing} guest ${missing === 1 ? 'run' : 'runs'} missing or rejected`)
  }
  return checks
}

/** The run receipt: a printed slip with the facts needed to find this run on the evidence page. */
export function receiptView(reduced: MediaQueryList): View & { refresh(): void } {
  const slip = byId('receipt-card')
  let seen = false
  let printed = false
  let shown: Replay | undefined

  function print() {
    if (reduced.matches) return
    slip.classList.remove('print')
    void slip.offsetWidth
    slip.classList.add('print')
  }
  new IntersectionObserver(([entry]) => {
    seen = entry.isIntersecting
    if (seen && !printed) {
      printed = true
      print()
    }
  }, { threshold: .25 }).observe(slip.parentElement ?? slip)

  function row(label: string, value: string, className = 'slip-row') {
    const wrap = node('div', '', className)
    wrap.append(node('dt', label), node('dd', value))
    return wrap
  }

  function draw(replay: Replay) {
    const { entry, run } = replay
    const source = node('p', replayLabel(entry.source), 'pill source')
    source.dataset.source = entry.source
    const facts = node('dl', '')
    facts.append(row('Run ID', run.id))
    if (entry.place) facts.append(row('Counted run', `${entry.place.run} of ${entry.place.of}`))
    facts.append(
      row('Scenario', run.scenario),
      row('Defect', `${titles[run.case]}${run.case === 'none' ? '' : ' (planted)'}`),
      row('Events', number.format(run.events.length)),
      row('Failure day', run.failure === null ? 'No failure recorded' : formatDay(run.failure, 6)),
      // A record of when the log was made. No duration is shown or kept.
      row('Recorded (UTC)', run.started.replace('T', ' ').replace(/(?:\.\d+)?(?:Z|\+00:00)$/, '')),
      row('Event hash (SHA-256)', run.digest, 'slip-hash'),
    )
    const checks = node('ul', '', 'slip-checks')
    for (const line of receiptChecks(replay)) {
      const item = node('li', '')
      const tick = node('span', line.endsWith('missing or rejected') ? '×' : '✓')
      tick.setAttribute('aria-hidden', 'true')
      item.append(tick, node('span', line))
      checks.append(item)
    }
    const link = node('a', 'Check this run', 'button button-lamp')
    link.href = `/evidence#${evidenceAnchor(entry)}`
    slip.replaceChildren(
      node('p', 'Long Night', 'slip-title'), node('p', 'Run receipt', 'slip-sub'), source, facts, checks, link,
    )
  }

  return {
    activate(replay: Replay, byUser: boolean) {
      shown = replay
      draw(replay)
      if (byUser && seen) print()
      else if (byUser) printed = false
    },
    /** Draw the same run again, for example once the host model has been compared. */
    refresh() {
      if (shown) draw(shown)
    },
    render() {},
  }
}
