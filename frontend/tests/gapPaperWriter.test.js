import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { MemoryRouter } from 'react-router-dom'

let viteServer
let PaperGenerationPanel
let WritePaperDialog
let ManuscriptExportDialog
let PaperVisualsPanel
let WritePaperStart

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  PaperGenerationPanel = (await viteServer.ssrLoadModule('/src/components/manuscript/PaperGenerationPanel.jsx')).default
  WritePaperDialog = (await viteServer.ssrLoadModule('/src/components/manuscript/WritePaperDialog.jsx')).default
  ManuscriptExportDialog = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptExportDialog.jsx')).default
  PaperVisualsPanel = (await viteServer.ssrLoadModule('/src/components/manuscript/PaperVisualsPanel.jsx')).default
  WritePaperStart = (await viteServer.ssrLoadModule('/src/components/manuscript/WritePaperStart.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

const steps = [
  { id: 'search:0', label: 'Search the library', status: 'done', detail: '4 paper(s) found' },
  { id: 'select', label: 'Choose papers and register citations', status: 'failed', detail: 'Only 1 relevant paper' },
  { id: 'section:introduction', label: 'Write “1. Introduction”', status: 'pending', detail: '' },
]

test('generation panel shows progress, step details and a resume action when stopped', () => {
  const html = renderToStaticMarkup(
    React.createElement(PaperGenerationPanel, {
      manuscriptId: 'm1',
      state: { kind: 'gap_proposal', status: 'failed', steps, error: 'Choose papers failed: add papers via Discovery', log: [] },
    }),
  )
  assert.match(html, /1 of 3 steps/)
  assert.match(html, /4 paper\(s\) found/)
  assert.match(html, /add papers via Discovery/)
  assert.match(html, /Resume/)
  assert.doesNotMatch(html, /Pause/)
})

test('generation panel tells the researcher what to do when the draft is ready', () => {
  const html = renderToStaticMarkup(
    React.createElement(PaperGenerationPanel, {
      manuscriptId: 'm1',
      state: {
        kind: 'gap_proposal',
        status: 'completed',
        steps: steps.map((s) => ({ ...s, status: 'done' })),
        citation_summary: { cited: 12 },
      },
    }),
  )
  assert.match(html, /Draft ready/)
  assert.match(html, /citing 12 library papers/)
  assert.match(html, /Review &amp; Export/)
})

test('write paper dialog explains the proposal format and offers lengths', () => {
  const html = renderToStaticMarkup(
    React.createElement(WritePaperDialog, { open: true, gap: { id: 'g1', title: 'Phase invariance gap' } }),
  )
  assert.match(html, /Phase invariance gap/)
  assert.match(html, /research proposal/)
  assert.match(html, /no results are\s+invented/)
  for (const label of ['Short', 'Full', 'Long']) assert.match(html, new RegExp(label))
  assert.equal(renderToStaticMarkup(React.createElement(WritePaperDialog, { open: false, gap: null })), '')
})

test('export list offers a download for completed exports only', () => {
  const html = renderToStaticMarkup(
    React.createElement(ManuscriptExportDialog, {
      manuscript: { status: 'exported' },
      supportedFormats: { markdown: true, latex: true, pdf: true, docx: true },
      exportsList: [
        { id: 'e1', filename: 'paper.docx', export_status: 'completed', size_bytes: 9000, checksum: 'aa' },
        { id: 'e2', filename: '', export_format: 'pdf', export_status: 'unsupported', size_bytes: 0, checksum: '' },
      ],
      onDownload: () => {},
    }),
  )
  // One download button: for the completed export only.
  assert.equal((html.match(/<button[^>]*>\s*Download\s*<\/button>/g) || []).length, 1)
  assert.match(html, /<option value="docx" selected="">/)
})

test('visuals panel lists tables with reference numbers and flags unplaced items', () => {
  const html = renderToStaticMarkup(
    React.createElement(PaperVisualsPanel, {
      manuscriptId: 'm1',
      visuals: [
        { key: 'related', kind: 'table', number: 1, section_type: 'related_work', caption: 'Prior work.',
          columns: ['Study', 'Finding'], rows: [['Lee et al. [lee2021deep]', 'Stable cues']] },
        { key: 'threats', kind: 'table', number: 2, section_type: 'limitations', caption: 'Threats.',
          columns: ['Threat', 'Mitigation'], rows: [['Small data', 'Cross-corpus tests']] },
        { key: 'pipeline', kind: 'figure', number: 1, section_type: 'methodology', caption: 'Pipeline.', spec: {} },
      ],
      citations: [{ citation_key: 'lee2021deep', reference_number: 3 }],
      sections: [
        { section_type: 'related_work', heading: '2. Related Work', content: 'Text\n\n{{table:related}}' },
        { section_type: 'methodology', heading: '5. Proposed Approach', content: '{{figure:pipeline}}' },
      ],
    }),
  )
  assert.match(html, /Fig\. 1\./)
  assert.match(html, /Table 2\./)
  assert.match(html, /Lee et al\. \[3\]/)
  assert.ok(!html.includes('lee2021deep'))
  assert.equal((html.match(/not placed in the text/g) || []).length, 1)
  assert.ok(html.indexOf('Fig. 1.') < html.indexOf('Table 1.'))
})

test('visuals panel renders nothing for papers without visuals', () => {
  const html = renderToStaticMarkup(React.createElement(PaperVisualsPanel, { manuscriptId: 'm1', visuals: [] }))
  assert.equal(html, '')
})

test('write paper dialog asks for authors and affiliation', () => {
  const html = renderToStaticMarkup(
    React.createElement(WritePaperDialog, { gap: { id: 'g1', title: 'Gap' }, open: true, onClose() {} }),
  )
  assert.match(html, /Authors \(optional\)/)
  assert.match(html, /Affiliation \(optional\)/)
  assert.match(html, /figures \(architecture, gap map, work plan\)/)
})

test('a finished paper without figures offers to add them; one with figures does not', () => {
  const base = { kind: 'gap_proposal', status: 'completed', steps, log: [] }
  const without = renderToStaticMarkup(React.createElement(PaperGenerationPanel, { manuscriptId: 'm1', state: { ...base, visuals: [] } }))
  assert.match(without, /Add figures &amp; tables/)
  const withVisuals = renderToStaticMarkup(
    React.createElement(PaperGenerationPanel, { manuscriptId: 'm1', state: { ...base, visuals: [{ key: 'gapmap' }] } }),
  )
  assert.ok(!withVisuals.includes('Add figures'))
  assert.match(withVisuals, /1 figures and tables/)
})

test('export panel offers a draft download before approval', () => {
  const html = renderToStaticMarkup(
    React.createElement(ManuscriptExportDialog, {
      manuscript: { status: 'review_required', generation_state: { status: 'completed' } },
      supportedFormats: { markdown: true, latex: true, pdf: true, docx: true },
      onExport() {},
      onDownloadDraft() {},
    }),
  )
  assert.match(html, /Download draft/)
  assert.match(html, />PDF<\/button>/)
  assert.match(html, />DOCX<\/button>/)
  assert.match(html, /You can download a draft above at any time/)
  // Draft buttons are disabled while the paper is still being written.
  const writing = renderToStaticMarkup(
    React.createElement(ManuscriptExportDialog, {
      manuscript: { status: 'generating', generation_state: { status: 'running' } },
      supportedFormats: { pdf: true, docx: true },
      onExport() {},
      onDownloadDraft() {},
    }),
  )
  assert.equal((writing.match(/disabled=""[^>]*>(PDF|DOCX|Markdown)</g) || []).length, 3)
})

const confirmedGap = {
  id: 'g1', title: 'Phase invariance under severe dysarthria', status: 'verified',
  development_eligible: true, approved_snapshot_id: 's1', allowed_actions: ['proceed_to_development'],
}

function renderStart(props) {
  return renderToStaticMarkup(
    React.createElement(MemoryRouter, null, React.createElement(WritePaperStart, { projectId: 'p1', onWrite: () => {}, ...props })),
  )
}

test('the Write paper page offers each confirmed gap and counts the project papers it reads first', () => {
  const html = renderStart({ gaps: [confirmedGap, { id: 'g2', title: 'Unconfirmed gap', status: 'candidate' }], paperCount: 5 })
  assert.match(html, /the 5 papers in this project first/)
  assert.match(html, /Phase invariance under severe dysarthria/)
  assert.equal((html.match(/Write paper<\/button>/g) || []).length, 1) // only the confirmed gap
  assert.doesNotMatch(html, /Unconfirmed gap/)
})

test('without a confirmed gap the Write paper page says what to do first and links to step 1', () => {
  const unconfirmed = renderStart({ gaps: [{ id: 'g2', title: 'Open gap', status: 'candidate' }], paperCount: 3 })
  assert.match(unconfirmed, /None of this project’s 1 gap is confirmed yet/)
  assert.match(unconfirmed, /href="\/projects\/p1"/)
  assert.match(renderStart({ gaps: [], paperCount: 0 }), /Add papers to this project first/)
  assert.match(renderStart({ gaps: [], paperCount: 2 }), /no research gaps yet/)
})

test('the dialog says the project papers come first', () => {
  const html = renderToStaticMarkup(React.createElement(WritePaperDialog, { open: true, gap: confirmedGap, paperCount: 4 }))
  assert.match(html, /the 4 papers in this project come first/)
})

test('the progress panel names project PDFs the writer cannot read', () => {
  const html = renderToStaticMarkup(
    React.createElement(PaperGenerationPanel, {
      manuscriptId: 'm1',
      state: { kind: 'gap_proposal', status: 'completed', steps, log: [], project_papers: { document_ids: ['d1'], unindexed: ['my-notes.pdf'] } },
    }),
  )
  assert.match(html, /One PDF in this project was/)
  assert.match(html, /my-notes.pdf/)
})
