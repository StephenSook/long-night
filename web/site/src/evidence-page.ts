import './styles/pages.css'
import { evidenceAnchor, evidencePath, errorMessage, formatDay, guestCases, loadEvidence, loadGuestPack, passesWindow,
  preregRule, sourceLabel, type Loaded, type Run, type RunCase } from './evidence'
import { byId, node } from './shared'

const status = byId('evidence-status')
const list = byId('evidence-list')
const repo = byId('guest').dataset.repo ?? ''
const titles: Record<RunCase, string> = { table: 'Alarm table', wrap: 'Signed counter', none: 'Clean control' }
const countedCommand = 'python3 -I tools/verify_evidence.py --counted --runs evidence/counted-3/runs.json evidence/counted-3/*/*.jsonl'

function commandBlock(text: string, heading: string) {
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
  block.append(node('h3', heading), pre, row)
  return block
}

function observed(run: Run): string {
  if (run.outcome === 'VOID') return 'Run marked VOID'
  if (run.failure !== null) return `Failure at day ${formatDay(run.failure, 6)}`
  return run.last < 0n ? 'No events recorded' : `No failure through day ${formatDay(run.last)}`
}

function fact(label: string, value: string, id?: string) {
  const row = node('div', '')
  const term = node('dd', value, 'mono')
  if (id) term.id = id
  row.append(node('dt', label), term)
  return row
}

function tags(source: Loaded['entry']['source'], kind: RunCase | undefined) {
  const wrap = node('div', '', 'evidence-tags')
  const label = node('p', sourceLabel(source), 'pill source')
  label.dataset.source = source
  wrap.append(label)
  if (kind) wrap.append(node('p', kind === 'none' ? 'Clean control (both defects off)' : 'Planted defect', 'pill pill-ink'))
  return wrap
}

/** Opens the rebuilt log as plain text in a new tab. Its bytes already matched the receipt. */
function openLog(row: Loaded) {
  const button = node('button', 'Open log', 'button button-small')
  button.type = 'button'
  button.addEventListener('click', () => {
    if (!row.text) return
    const url = URL.createObjectURL(new Blob([row.text()], { type: 'text/plain;charset=utf-8' }))
    window.open(url, '_blank', 'noopener')
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  })
  return button
}

/** One card per case: the shared result once, then its five runs. */
function guestCard(kind: RunCase, rows: Loaded[]) {
  const card = node('article', '', 'evidence-card')
  card.id = `case-${kind}`
  const good = rows.filter((row) => row.run && passesWindow(row.run))
  const all = good.length === rows.length
  const top = node('div', '', 'evidence-top')
  top.append(node('h3', titles[kind], 'evidence-title'),
    node('span', `${all ? '✓' : '×'} ${good.length} of ${rows.length} PASS`, all ? 'verdict pass' : 'verdict fail'))
  card.append(top, tags('qnx-guest', kind))

  const first = good[0]?.run
  if (first) {
    const digests = new Set(good.map((row) => row.run?.digest))
    const days = new Set(good.map((row) => row.run ? observed(row.run) : ''))
    const facts = node('dl', '', 'evidence-facts')
    facts.append(
      fact('Observed result', days.size === 1 ? observed(first) : 'The runs differ. See each log.'),
      fact('Day rule (pre-registered)', preregRule(kind)),
      fact('Normalized event SHA-256', digests.size === 1 ? first.digest : 'The runs differ. See each log.'),
      fact('Across the runs', digests.size === 1 ? `One event hash on ${good.length} of ${rows.length} runs` :
        `${digests.size} different event hashes`),
      fact('Host model', kind === 'none' ? 'Not compared. The model has no clean control log on this site.' : 'Loading the model log.',
        `model-${kind}`),
    )
    card.append(facts)
  }

  const runs = node('ol', '', 'run-list')
  for (const row of rows) {
    const item = node('li', '', 'run-row')
    item.id = evidenceAnchor(row.entry)
    item.tabIndex = -1
    const passed = Boolean(row.run && passesWindow(row.run))
    const name = node('span', row.run?.id ?? row.entry.file, 'mono run-id')
    const verdict = node('span', passed ? '✓ PASS' : row.run?.outcome === 'VOID' ? '× FAIL (VOID)' : '× FAIL',
      passed ? 'run-verdict pass' : 'run-verdict fail')
    item.append(node('span', `Run ${row.entry.place?.run ?? ''}`, 'run-number'), name, verdict)
    if (row.error) item.append(node('span', row.error, 'run-error-note'))
    if (row.run && !passed && row.run.outcome !== 'VOID') item.append(node('span', 'Outside the pre-registered rule.', 'run-error-note'))
    const links = node('span', '', 'run-links')
    if (row.text) links.append(openLog(row))
    if (repo) {
      const source = node('a', 'In the repository')
      source.href = `${repo}/blob/main/${row.entry.repo}`
      source.setAttribute('aria-label', `Run ${row.entry.place?.run ?? ''} log in the repository`)
      links.append(source)
    }
    item.append(links)
    runs.append(item)
  }
  card.append(runs)
  return card
}

function modelCard({ entry, run, error }: Loaded) {
  const card = node('article', '', 'evidence-card')
  card.id = evidenceAnchor(entry)
  card.tabIndex = -1
  const passed = Boolean(run && passesWindow(run))
  const verdict = passed ? '✓ PASS' : run?.outcome === 'VOID' ? '× FAIL (VOID)' : '× FAIL'
  const top = node('div', '', 'evidence-top')
  top.append(node('h3', run ? titles[run.case] : entry.file, 'evidence-title'),
    node('span', verdict, passed ? 'verdict pass' : 'verdict fail'))
  card.append(top, tags(entry.source, run && run.case !== 'none' ? run.case : undefined))
  if (error) card.append(node('p', error, 'evidence-note'))
  if (run) {
    const details = node('dl', '', 'evidence-facts')
    details.append(fact('Run ID', run.id), fact('Observed result', observed(run)),
      fact('Day rule (pre-registered)', preregRule(run.case)), fact('Normalized event SHA-256', run.digest))
    card.append(details)
    if (!passed && run.outcome !== 'VOID') card.append(node('p', 'Outside the pre-registered rule.', 'evidence-note'))
  }
  const raw = node('a', 'Open raw log', 'button button-small')
  raw.href = evidencePath + entry.file
  card.append(raw, commandBlock(`python3 -I tools/verify_evidence.py ${entry.repo}`, 'Verify from the repository root'))
  return card
}

function focusHash() {
  if (!location.hash) return
  const target = document.getElementById(location.hash.slice(1))
  if (!target) return
  const fold = target.closest('details') ?? target.querySelector('details')
  if (fold) fold.open = true
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'center' })
}

/** Says, per case, how the host model log compares. Nothing is claimed until both logs are loaded. */
function compare(guest: Loaded[], model: Loaded[]) {
  for (const kind of guestCases) {
    const slot = document.getElementById(`model-${kind}`)
    if (!slot || kind === 'none') continue
    const ours = guest.find((row) => row.run?.case === kind && passesWindow(row.run))?.run
    const theirs = model.find((row) => row.run?.case === kind)?.run
    if (!ours || !theirs) {
      slot.textContent = 'Not compared. The model log did not load.'
    } else if (!passesWindow(theirs)) {
      slot.textContent = 'Not compared. The model failed its day rule.'
    } else if (ours.digest === theirs.digest) {
      slot.textContent = '✓ The host model log holds this same event hash'
    } else if (kind === 'wrap' && ours.failure !== null && theirs.failure !== null) {
      slot.textContent = `No shared hash. The guest program checks its counter each time it wakes, one virtual minute apart, ` +
        `so it logs the wrap at day ${formatDay(ours.failure, 6)}. The model stops on the exact tick, day ${formatDay(theirs.failure, 6)}. ` +
        'Both days are inside the pre-registered rule.'
    } else {
      slot.textContent = 'No shared hash. The model log holds different events.'
    }
  }
}

async function showEvidence() {
  byId('counted-command').append(commandBlock(countedCommand, 'The full check, from the repository root. It also checks each receipt.'))
  let guest: Loaded[] = []
  try {
    guest = await loadGuestPack()
    for (const kind of guestCases) {
      const rows = guest.filter((row) => row.entry.repo.includes(`/${kind}/`))
      if (rows.length) list.append(guestCard(kind, rows))
    }
    const passes = guest.filter((row) => row.run && passesWindow(row.run)).length
    status.textContent = `${guest.length} QNX guest logs rebuilt and checked in this browser: ${passes} PASS, ${guest.length - passes} FAIL.`
    status.dataset.result = passes === guest.length ? 'pass' : 'fail'
  } catch (error) {
    status.textContent = `QNX guest logs unavailable. ${errorMessage(error)}`
    status.dataset.result = 'fail'
  }
  focusHash()

  const modelStatus = byId('model-status')
  try {
    const model = await loadEvidence()
    for (const row of model) byId('model-list').append(modelCard(row))
    const passes = model.filter((row) => row.run && passesWindow(row.run)).length
    modelStatus.textContent = `${model.length} model ${model.length === 1 ? 'log' : 'logs'} checked in this browser: ${passes} PASS, ${model.length - passes} FAIL.`
    compare(guest, model)
  } catch (error) {
    modelStatus.textContent = `Model logs unavailable. ${errorMessage(error)}`
    compare(guest, [])
  }
  if (location.hash.startsWith('#log-model')) focusHash()
}
void showEvidence()
