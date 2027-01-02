import test from 'node:test'
import assert from 'node:assert/strict'
import { clearHandedOffPapers, handedOffPapers, handOffPapers, loadPaperPdfs, pdfFileName } from '../src/utils/handoff.js'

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

test('picked papers load in the order picked, and failures are reported per paper', async () => {
  const papers = [{ document_id: 'a' }, { document_id: 'b' }, { document_id: 'c' }]
  const fetchPdf = async (paper) => {
    if (paper.document_id === 'b') throw new Error('No PDF for b')
    await new Promise((resolve) => setTimeout(resolve, paper.document_id === 'a' ? 10 : 0))
    return { name: `${paper.document_id}.pdf` }
  }
  const { files, failed } = await loadPaperPdfs(papers, fetchPdf, { concurrency: 2 })
  assert.deepEqual(files.map((file) => file.name), ['a.pdf', 'c.pdf'])
  assert.deepEqual(failed, [{ paper: papers[1], error: 'No PDF for b' }])
})

test('stopping the load stops it instead of reporting every paper as failed', async () => {
  const abort = () => { const error = new Error('stopped'); error.name = 'AbortError'; throw error }
  await assert.rejects(loadPaperPdfs([{ document_id: 'a' }], abort), { name: 'AbortError' })
})
