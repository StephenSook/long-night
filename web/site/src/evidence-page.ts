import { evidenceAnchor, evidencePath, errorMessage, formatDay, loadEvidence, passesWindow, preregRule, sourceLabel } from './evidence'
import { byId, node } from './shared'

const status = byId('evidence-status')
const list = byId('evidence-list')

async function showEvidence() {
  try {
    const rows = await loadEvidence()
    for (const { entry, run, error } of rows) {
      const card = node('article', '', 'evidence-card')
      card.id = evidenceAnchor(entry)
      card.tabIndex = -1
      const passed = run && passesWindow(run)
      const verdict = passed ? '✓ PASS' : run?.outcome === 'VOID' ? '× FAIL (VOID)' : '× FAIL'
      const top = node('div', '', 'evidence-top')
      top.append(node('h2', run?.scenario ?? entry.file), node('span', verdict, passed ? 'verdict pass' : 'verdict fail'))
      card.append(top, node('p', sourceLabel(entry.source), 'source mono'))
      if (error) card.append(node('p', error))
      if (run) {
        if (run.case !== 'none') card.append(node('p', 'PLANTED defect', 'flag mono'))
        const details = node('dl', '')
        const end = run.failure !== null ? `Failure at day ${formatDay(run.failure, 6)}` :
          run.last < 0n ? 'No events recorded' : `No failure through day ${formatDay(run.last)}`
        const observed = run.outcome === 'VOID' ? 'Run marked VOID' : end
        for (const [label, value] of [
          ['Run ID', run.id], ['Observed result', observed],
          ['Pre-registered rule', preregRule(run.case)], ['Recomputed SHA-256', run.digest],
        ]) {
          details.append(node('dt', label), node('dd', value, 'mono'))
        }
        card.append(details)
        if (!passed && run.outcome !== 'VOID') card.append(node('p', 'Outside the pre-registered rule.'))
      }
      const raw = node('a', 'Open raw log')
      raw.href = evidencePath + entry.file
      const command = node('pre', '')
      command.append(node('code', `python3 tools/verify_evidence.py web/site/public/evidence/${entry.file}`))
      card.append(raw, node('h3', 'Verify from the repository root'), command)
      list.append(card)
    }
    status.textContent = 'Each verdict applies to one log. Counted guest trials are a separate check.'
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
