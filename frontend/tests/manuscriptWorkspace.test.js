import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let viteServer
let ManuscriptList
let ManuscriptOutlinePanel
let ManuscriptSectionEditor
let EvidenceExplorer
let CitationManager
let ClaimValidationPanel
let ManuscriptVersionHistory
let ManuscriptDiffViewer
let ManuscriptValidationDashboard
let ManuscriptExportDialog

test.before(async () => {
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  ManuscriptList = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptList.jsx')).default
  ManuscriptOutlinePanel = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptOutlinePanel.jsx')).default
  ManuscriptSectionEditor = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptSectionEditor.jsx')).default
  EvidenceExplorer = (await viteServer.ssrLoadModule('/src/components/manuscript/EvidenceExplorer.jsx')).default
  CitationManager = (await viteServer.ssrLoadModule('/src/components/manuscript/CitationManager.jsx')).default
  ClaimValidationPanel = (await viteServer.ssrLoadModule('/src/components/manuscript/ClaimValidationPanel.jsx')).default
  ManuscriptVersionHistory = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptVersionHistory.jsx')).default
  ManuscriptDiffViewer = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptDiffViewer.jsx')).default
  ManuscriptValidationDashboard = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptValidationDashboard.jsx')).default
  ManuscriptExportDialog = (await viteServer.ssrLoadModule('/src/components/manuscript/ManuscriptExportDialog.jsx')).default
})

test.after(async () => {
  await viteServer?.close()
})

test('ManuscriptList and OutlinePanel render navigation and section badges cleanly', () => {
  const emptyList = renderToStaticMarkup(React.createElement(ManuscriptList, { manuscripts: [] }))
  assert.match(emptyList, /No papers in this project yet/)

  const outlineHtml = renderToStaticMarkup(
    React.createElement(ManuscriptOutlinePanel, {
      sections: [
        { section_id: 's1', section_type: 'results', heading: '8. Results', status: 'review_required', ai_generated: true, evidence_references: ['eval:1'] },
      ],
      selectedSectionId: 's1',
      onSelectSection: () => {},
      onGenerateOutline: () => {},
      onSaveOutline: () => {},
    })
  )
  assert.match(outlineHtml, /8\. Results/)
  assert.match(outlineHtml, /1 ev/)
})

test('ManuscriptSectionEditor highlights AI proposals separately from researcher edits and shows pending suggestions', () => {
  const html = renderToStaticMarkup(
    React.createElement(ManuscriptSectionEditor, {
      section: {
        section_id: 's1',
        heading: '8. Results',
        version: 2,
        ai_generated: false,
        content: 'Researcher text',
        pending_suggestion: 'AI proposed concise phrasing',
        evidence_references: ['eval:1'],
      },
      onGenerate: () => {},
      onRewrite: () => {},
      onSaveEdit: () => {},
      onSuggestionAction: () => {},
    })
  )
  assert.match(html, /Researcher-Authored/)
  assert.match(html, /Pending AI Suggestion/)
  assert.match(html, /Confirm replace researcher text/)
})

test('EvidenceExplorer, CitationManager, and ClaimValidationPanel display warnings and provenance honestly', () => {
  const evHtml = renderToStaticMarkup(
    React.createElement(EvidenceExplorer, {
      manuscript: { id: 'm1' },
      coverage: { verified_records: 2, unverified_records: 1, conflicting_records: 1, categories_missing: ['robustness'] },
      records: [{ evidence_id: 'eval:1', origin: 'execution_generated', verification_status: 'verified', content_summary: 'WER=0.125' }],
      staleness: { is_outdated: true, message: 'Project research evidence has changed' },
    })
  )
  assert.match(evHtml, /robustness/)
  assert.match(evHtml, /Project research evidence has changed/)

  const citeHtml = renderToStaticMarkup(
    React.createElement(CitationManager, {
      citations: [{ citation_key: 'smith2025', verification_status: 'incomplete_metadata', missing_fields: ['venue'], formatted_reference: 'Smith (2025)' }],
      validationReport: { unresolved_keys: ['missing2026'], uncited_keys: ['smith2025'], duplicates: [] },
    })
  )
  assert.match(citeHtml, /missing2026/)
  assert.match(citeHtml, /Missing: venue/)

  const claimHtml = renderToStaticMarkup(
    React.createElement(ClaimValidationPanel, {
      claims: [{ id: 'c1', claim_type: 'experimental_claim', validation_status: 'unsupported', claim_text: 'Claimed 0.01 WER', explanation: 'Numerical discrepancy' }],
    })
  )
  assert.match(claimHtml, /unsupported/)
  assert.match(claimHtml, /Numerical discrepancy/)
})

test('Versioning, approval gate, and export dialog enforce workflow safeguards', () => {
  const verHtml = renderToStaticMarkup(
    React.createElement(ManuscriptVersionHistory, {
      versions: [{ id: 'v1', version_number: 1, status_at_snapshot: 'approved', change_summary: 'Approved v1', content_checksum: 'abcdef123456' }],
      currentVersionId: 'v1',
      onRestore: () => {},
    })
  )
  assert.match(verHtml, /v1 — approved/)

  const diffHtml = renderToStaticMarkup(
    React.createElement(ManuscriptDiffViewer, {
      versions: [{ id: 'v1', version_number: 1 }],
      comparison: { evidence_changed: true, section_diffs: [{ section_type: 'results', heading: 'Results', change_type: 'modified', unified_diff: ['+WER=0.125'] }] },
    })
  )
  assert.match(diffHtml, /Results/)
  assert.match(diffHtml, /modified/)

  const gateHtml = renderToStaticMarkup(
    React.createElement(ManuscriptValidationDashboard, {
      manuscript: { status: 'review_required' },
      claims: [{ id: 'c1', validation_status: 'unsupported' }],
    })
  )
  assert.match(gateHtml, /Approval blocked until 1 unsupported/)

  const expHtml = renderToStaticMarkup(
    React.createElement(ManuscriptExportDialog, {
      manuscript: { status: 'approved' },
      supportedFormats: { markdown: true, latex: true, pdf: true, docx: false },
      exportsList: [{ id: 'e1', filename: 'manuscript_v1_1.pdf', export_status: 'completed', size_bytes: 1200, checksum: 'aabbccddeeff' }],
    })
  )
  assert.match(expHtml, /manuscript_v1_1\.pdf/)
  assert.match(expHtml, /Unsupported without python-docx/)
})
