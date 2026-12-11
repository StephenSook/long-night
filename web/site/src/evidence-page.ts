import './styles/pages.css'
import { evidenceAnchor, evidencePath, errorMessage, formatDay, loadEvidence, passesWindow, preregRule, sourceLabel } from './evidence'
import { byId, node } from './shared'

const status = byId('evidence-status')
const list = byId('evidence-list')

function commandBlock(file: string) {
  const text = `python3 tools/verify_evidence.py web/site/public/evidence/${file}`
  const block = node('div', '', 'command')
  const pre = node('pre', '')
  // A scrolling block needs a keyboard path.
  pre.tabIndex = 0
  pre.setAttribute('aria-label', 'Verify command')
  pre.append(node('code', text))
  const row = node('div', '', 'command-row')
  const said = node('span', '', 'copied')
  said.setAttribute('role', 'status')
  if (navigator.clipboard) {
    const copy = node('button', 'Copy command', 'button button-small')
    copy.type = 'button'
    copy.addEventListener('click', () => {
      navigator.clipboard.writeText(text).then(
        () => { said.textContent = '✓ Copied' },
        () => { said.textContent = 'Copy failed. Select the text instead.' },
      )
    })
    row.append(copy)
  }
  row.append(said)
  block.append(node('h3', 'Verify from the repository root'), pre, row)
  return block
}

async function showEvidence() {
  try {
    const rows = await loadEvidence()
    let passes = 0
    for (const { entry, run, error } of rows) {
      const card = node('article', '', 'evidence-card')
      card.id = evidenceAnchor(entry)
      card.tabIndex = -1
      const passed = Boolean(run && passesWindow(run))
      if (passed) passes++
      const verdict = passed ? '✓ PASS' : run?.outcome === 'VOID' ? '× FAIL (VOID)' : '× FAIL'
      const top = node('div', '', 'evidence-top')
      top.append(node('h2', run?.scenario ?? entry.file), node('span', verdict, passed ? 'verdict pass' : 'verdict fail'))
      const tags = node('div', '', 'evidence-tags')
      const source = node('p', sourceLabel(entry.source), 'pill source')
      source.dataset.source = entry.source
      tags.append(source)
      if (run && run.case !== 'none') tags.append(node('p', 'Planted defect', 'pill pill-ink'))
      card.append(top, tags)
      if (error) card.append(node('p', error, 'evidence-note'))
      if (run) {
        const details = node('dl', '', 'evidence-facts')
        const end = run.failure !== null ? `Failure at day ${formatDay(run.failure, 6)}` :
          run.last < 0n ? 'No events recorded' : `No failure through day ${formatDay(run.last)}`
        const observed = run.outcome === 'VOID' ? 'Run marked VOID' : end
        for (const [label, value] of [
          ['Run ID', run.id], ['Observed result', observed],
          ['Day rule (pre-registered)', preregRule(run.case)], ['Normalized event SHA-256', run.digest],
        ]) {
          const row = node('div', '')
          row.append(node('dt', label), node('dd', value, 'mono'))
          details.append(row)
        }
        card.append(details)
        if (!passed && run.outcome !== 'VOID') card.append(node('p', 'Outside the pre-registered rule.', 'evidence-note'))
      }
      const raw = node('a', 'Open raw log', 'button button-small')
      raw.href = evidencePath + entry.file
      card.append(raw, commandBlock(entry.file))
      list.append(card)
    }
    const fails = rows.length - passes
    status.textContent = `${rows.length} ${rows.length === 1 ? 'log' : 'logs'} checked in this browser: ${passes} PASS, ${fails} FAIL.`
    if (location.hash) {
      const target = document.getElementById(location.hash.slice(1))
      target?.focus({ preventScroll: true })
      target?.scrollIntoView()
    }
  } catch (error) {
    status.textContent = `Evidence unavailable. ${errorMessage(error)}`
  }
}
void showEvidence()
