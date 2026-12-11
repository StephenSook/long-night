import './styles/pages.css'
import { errorMessage, loadEvidence, sourceLabel, type Source } from './evidence'
import { byId, node } from './shared'

/** Say where the runs on this site came from, counted from the evidence manifest. */
async function showSources() {
  const status = byId('judge-source')
  try {
    const rows = await loadEvidence()
    const counts = new Map<Source, number>()
    for (const { entry } of rows) counts.set(entry.source, (counts.get(entry.source) ?? 0) + 1)
    const list = node('ul', '')
    for (const [source, count] of counts) {
      const item = node('li', '')
      const label = node('span', sourceLabel(source), 'pill source')
      label.dataset.source = source
      item.append(label, node('span', `${count} ${count === 1 ? 'log' : 'logs'} on this site`))
      list.append(item)
    }
    status.replaceChildren(list)
  } catch (error) {
    status.textContent = `Evidence list unavailable. ${errorMessage(error)}`
  }
}
void showSources()
