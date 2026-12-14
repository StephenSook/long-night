import './styles/pages.css'
import { errorMessage, loadEvidence, loadGuestPack, passesWindow, sourceLabel, type Source } from './evidence'
import { byId, node } from './shared'

/** Runs the guest-log check on this page, so the first stop shows its own result. */
async function showSources() {
  const check = byId('judge-check')
  const status = byId('judge-source')
  const list = node('ul', '')
  function line(source: Source, text: string) {
    const item = node('li', '')
    const label = node('span', sourceLabel(source), 'pill source')
    label.dataset.source = source
    item.append(label, node('span', text))
    list.append(item)
  }
  try {
    const guest = await loadGuestPack()
    const passes = guest.filter((row) => row.run && passesWindow(row.run)).length
    const all = passes === guest.length
    check.textContent = `${all ? '✓' : '×'} ${passes} of ${guest.length} QNX guest logs pass in this browser.`
    check.dataset.result = all ? 'pass' : 'fail'
    line('qnx-guest', `${guest.length} counted logs. This guide and Evidence check all of them. ` +
      'Home starts with the guest logs for the two planted defects. The Twin panel replays a separate development bench.')
  } catch (error) {
    check.textContent = `× The QNX guest logs did not load. ${errorMessage(error)}`
    check.dataset.result = 'fail'
  }
  try {
    const model = await loadEvidence()
    line('reference-model', `${model.length} ${model.length === 1 ? 'log' : 'logs'}. Evidence compares these with guest logs. ` +
      'You can select the model on Home. Home switches to the model automatically if no guest replay passes.')
  } catch {
    // The model is the optional comparison. The guest line above stands without it.
  }
  if (list.children.length) status.replaceChildren(list)
  else status.textContent = 'Evidence list unavailable.'
}
void showSources()
