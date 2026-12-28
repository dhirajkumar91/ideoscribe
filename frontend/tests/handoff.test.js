import test from 'node:test'
import assert from 'node:assert/strict'
import { clearHandedOffPapers, handedOffPapers, handOffPapers, pdfFileName } from '../src/utils/handoff.js'

test('a handoff reaches only the page it was meant for, until cleared', () => {
  const file = { name: 'a.pdf' }
  handOffPapers('gap', [file], 1_000)
  assert.deepEqual(handedOffPapers('project:p1', 1_500), [])
  // Reading twice (a state initializer may run twice) gives the same files.
  assert.deepEqual(handedOffPapers('gap', 1_500), [file])
  assert.deepEqual(handedOffPapers('gap', 1_500), [file])
  clearHandedOffPapers('project:p1')
  assert.deepEqual(handedOffPapers('gap', 1_500), [file])
  clearHandedOffPapers('gap')
  assert.deepEqual(handedOffPapers('gap', 1_500), [])
})

test('an old handoff is never picked up later', () => {
  handOffPapers('project:p1', [{ name: 'a.pdf' }], 1_000)
  assert.deepEqual(handedOffPapers('project:p1', 1_000 + 61_000), [])
  assert.deepEqual(handedOffPapers('project:p1', 1_000), [])
})

test('the handed-over file is named from the server, else the title', () => {
  assert.equal(pdfFileName(`attachment; filename="Caf.pdf"; filename*=UTF-8''Caf%C3%A9%20study.pdf`, {}), 'Café study.pdf')
  assert.equal(pdfFileName('attachment; filename="plain.pdf"', {}), 'plain.pdf')
  assert.equal(pdfFileName(null, { title: 'Deep: learning / for audio?' }), 'Deep learning  for audio.pdf')
  assert.equal(pdfFileName(null, {}), 'paper.pdf')
})
