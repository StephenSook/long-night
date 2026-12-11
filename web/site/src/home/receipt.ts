import { evidenceAnchor, formatDay, sourceLabel } from '../evidence'
import { byId, node } from '../shared'
import type { Replay, View } from './player'
import { number, titles } from './words'

/** The run receipt: a printed slip with the facts needed to find this run on the evidence page. */
export function receiptView(reduced: MediaQueryList): View {
  const slip = byId('receipt-card')
  let seen = false
  let printed = false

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

  return {
    activate({ entry, run }: Replay, byUser: boolean) {
      const source = node('p', sourceLabel(entry.source), 'pill source')
      source.dataset.source = entry.source
      const facts = node('dl', '')
      facts.append(
        row('Run ID', run.id),
        row('Scenario', run.scenario),
        row('Defect', `${titles[run.case]}${run.case === 'none' ? '' : ' (planted)'}`),
        row('Events', number.format(run.events.length)),
        row('Failure day', run.failure === null ? 'No failure recorded' : formatDay(run.failure, 6)),
        row('Event hash (SHA-256)', run.digest, 'slip-hash'),
      )
      const check = node('p', '', 'slip-check')
      check.append(node('span', '✓'), node('span', 'Hash recomputed in this browser'))
      const link = node('a', 'Check this run', 'button button-lamp')
      link.href = `/evidence#${evidenceAnchor(entry)}`
      slip.replaceChildren(
        node('p', 'Long Night', 'slip-title'), node('p', 'Run receipt', 'slip-sub'), source, facts, check, link,
      )
      if (byUser && seen) print()
      else if (byUser) printed = false
    },
    render() {},
  }
}
