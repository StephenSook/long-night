import { describe, expect, it } from 'vitest'
import type { Replay } from '../src/home/player'
import { receiptChecks } from '../src/home/receipt'

describe('receipt checks', () => {
  const guest = { entry: { source: 'qnx-guest' }, group: { runs: 5, hashes: 1 } } as Replay
  it('names the host model only after its log matched', () => {
    expect(receiptChecks(guest)).toEqual(['Event hash recomputed in this browser',
      'Rebuilt log matches the SHA-256 on its receipt', 'Same event hash on 5 of 5 guest runs'])
    expect(receiptChecks({ ...guest, modelMatch: true }).at(-1)).toBe('Same event hash on 5 of 5 guest runs and on the host model')
    expect(receiptChecks({ ...guest, modelMatch: false }).at(-1)).toBe('Same event hash on 5 of 5 guest runs')
  })

  it('claims no shared hash when the runs differ, and nothing about the guest for a model run', () => {
    expect(receiptChecks({ ...guest, group: { runs: 5, hashes: 2 }, modelMatch: true })).toHaveLength(2)
    expect(receiptChecks({ entry: { source: 'reference-model' } } as Replay)).toEqual(['Event hash recomputed in this browser'])
  })
})
