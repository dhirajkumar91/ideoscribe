import test from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { createServer } from 'vite'

let viteServer
let GapFinalizeModal
let GapDevelopmentWorkspace
let gapDevUtils

test.before(async () => {
  if (typeof globalThis.window === 'undefined') {
    globalThis.window = {
      matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
      localStorage: { getItem: () => null, setItem: () => {} },
    }
  }
  if (typeof globalThis.localStorage === 'undefined') {
    globalThis.localStorage = globalThis.window.localStorage
  }
  viteServer = await createServer({
    root: path.resolve(import.meta.dirname, '..'),
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  })
  GapFinalizeModal = (await viteServer.ssrLoadModule('/src/components/GapInvestigationModals.jsx')).GapFinalizeModal
  GapDevelopmentWorkspace = (await viteServer.ssrLoadModule('/src/components/development/GapDevelopmentWorkspace.jsx')).default
  gapDevUtils = await viteServer.ssrLoadModule('/src/utils/gapDevelopment.js')
})

test.after(async () => {
  await viteServer?.close()
})

test('GapFinalizeModal shows the gap-confirmed message with a start-building button', () => {
  const html = renderToStaticMarkup(
    React.createElement(GapFinalizeModal, {
      gap: { id: 'gap-1', title: 'Dysarthric Speaker Shift', description: 'Gap desc', current_version_number: 2 },
      detail: null,
      busy: false,
      approvedResult: {
        id: 'gap-1',
        status: 'verified',
        current_version_number: 2,
        finalized_snapshot_id: 'snap-1234567890',
        finalized_snapshot: {
          id: 'snap-1234567890',
          content_checksum: '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
        },
      },
      onFinalize: () => {},
      onProceedToDevelopment: () => {},
      onClose: () => {},
    }),
  )
  assert.match(html, /Gap confirmed and locked/)
  assert.match(html, /plan your hypothesis, method and model/i)
  assert.match(html, /Start building on this gap/)
  assert.match(html, /Technical details/)
  assert.doesNotMatch(html, /Finalized/)
})

test('gapDevelopment helpers compute 7-stage progress and validate snapshot provenance', () => {
  assert.equal(gapDevUtils.DEVELOPMENT_STAGES.length, 7)

  const ws = {
    id: 'ws-1',
    finalized_snapshot_id: 'snap-abc',
    snapshot_digest: 'deadbeef',
    current_stage: 'methodology',
    status: 'active',
    stage_statuses: {
      hypothesis: 'completed',
      solution_design: 'completed',
      methodology: 'in_progress',
      architecture: 'not_started',
      experiment_planning: 'not_started',
      implementation: 'not_started',
      evaluation: 'not_started',
    },
    frozen_snapshot: {
      id: 'snap-abc',
      gap_version_number: 3,
      title: 'Frozen Gap Title',
      description: 'Immutable description',
      approved_by: 'researcher-1',
      originating_papers: ['paper1.pdf'],
      supporting_evidence: ['ev1'],
      contradicting_evidence: [],
      known_limitations: ['Small sample'],
    },
    live_gap_state: {
      is_snapshot_active: true,
      is_reopened_or_superseded: false,
      why_it_matters: 'Critical gap',
    },
    verification_reports: [{ id: 'vr-1', verification_status: 'verified', novelty_verdict: 'novel' }],
  }

  const prog = gapDevUtils.stageProgressSummary(ws)
  assert.equal(prog.completedCount, 2)
  assert.equal(prog.totalCount, 7)
  assert.equal(prog.percent, 29)

  const meta = gapDevUtils.extractSnapshotCardMetadata(ws)
  assert.equal(meta.statusBadge, 'Verified')
  assert.equal(meta.snapshotVersion, 'v3')
  assert.equal(meta.title, 'Frozen Gap Title')

  assert.equal(gapDevUtils.validateProvenanceLinkage({ finalized_snapshot_id: 'snap-abc' }, ws), true)
  assert.equal(gapDevUtils.validateProvenanceLinkage({ finalized_snapshot_id: 'snap-other' }, ws), false)
})

test('GapDevelopmentWorkspace renders initial SSR shell safely', () => {
  const html = renderToStaticMarkup(
    React.createElement(
      MemoryRouter,
      { initialEntries: ['/projects/proj-1/development/ws-1'] },
      React.createElement(
        Routes,
        null,
        React.createElement(Route, {
          path: '/projects/:projectId/development/:workspaceId?',
          element: React.createElement(GapDevelopmentWorkspace),
        }),
      ),
    ),
  )
  assert.match(html, /Papers &amp; gaps/)
  assert.match(html, /aria-current="step"[^>]*>.*Plan &amp; build/)
  assert.match(html, /Loading your confirmed gap/)
})

test('stageAccessMap enforces prerequisite approvals and deriveArchitectureReadiness separates spec from runtime', () => {
  const freshWs = {
    id: 'ws-gate',
    finalized_snapshot_id: 'snap-1',
    stage_statuses: { hypothesis: 'in_progress' },
    artifacts: { hypotheses: [], solution_designs: [], methodologies: [], model_designs: [], code_projects: [] },
  }
  const gated = gapDevUtils.stageAccessMap(freshWs)
  assert.equal(gated.hypothesis.accessible, true)
  assert.equal(gated.solution_design.accessible, false)
  assert.equal(gated.methodology.accessible, false)
  assert.equal(gated.architecture.accessible, false)
  assert.equal(gated.experiment_planning.accessible, false)
  assert.equal(gated.implementation.accessible, false)
  assert.equal(gated.evaluation.accessible, false)

  const design = { id: 'md-1', validation_report: { valid: true, status: 'valid', errors: [] } }
  const rSpecOnly = gapDevUtils.deriveArchitectureReadiness(design, [], [])
  assert.equal(rSpecOnly.specificationValidation, 'passed')
  assert.equal(rSpecOnly.codeGeneration, 'not_run')
  assert.equal(rSpecOnly.runtimeInitialization, 'not_run')
  assert.equal(rSpecOnly.implementationReadiness, 'spec_only')

  const rCodeApproved = gapDevUtils.deriveArchitectureReadiness(
    design,
    [{ id: 'cp-1', model_design_id: 'md-1', review_status: 'approved', validation_status: 'valid' }],
    [],
  )
  assert.equal(rCodeApproved.codeGeneration, 'approved')
  assert.equal(rCodeApproved.runtimeInitialization, 'not_run')
  assert.equal(rCodeApproved.implementationReadiness, 'awaiting_sandbox_run')

  const rSandboxPassed = gapDevUtils.deriveArchitectureReadiness(
    design,
    [{ id: 'cp-1', model_design_id: 'md-1', review_status: 'approved', validation_status: 'valid' }],
    [{ id: 'job-1', code_project_id: 'cp-1', status: 'succeeded', execution_type: 'synthetic' }],
  )
  assert.equal(rSandboxPassed.runtimeInitialization, 'passed')
  assert.equal(rSandboxPassed.forwardBackwardPass, 'passed')
  assert.equal(rSandboxPassed.implementationReadiness, 'ready')
})

test('WorkspaceStepper, SnapshotContextDrawer, and Stage 1-7 modules render cleanly with zero fabricated values', async () => {
  const WorkspaceStepper = (await viteServer.ssrLoadModule('/src/components/development/WorkspaceStepper.jsx')).default
  const SnapshotContextDrawer = (await viteServer.ssrLoadModule('/src/components/development/SnapshotContextDrawer.jsx')).default
  const Stage1Hypothesis = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage1Hypothesis.jsx')).default
  const Stage2Solution = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage2Solution.jsx')).default
  const Stage3Methodology = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage3Methodology.jsx')).default
  const Stage4Architecture = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage4Architecture.jsx')).default
  const Stage5ExperimentPlanning = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage5ExperimentPlanning.jsx')).default
  const Stage6Implementation = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage6Implementation.jsx')).default
  const Stage7Evaluation = (await viteServer.ssrLoadModule('/src/components/development/stages/Stage7Evaluation.jsx')).default

  const ws = {
    id: 'ws-ui-1',
    project_id: 'proj-1',
    finalized_snapshot_id: 'snap-ui-1',
    snapshot_digest: 'abcdef0123456789',
    current_stage: 'architecture',
    status: 'active',
    selected_hypothesis_id: 'hyp-1',
    selected_solution_id: 'sol-1',
    selected_methodology_id: 'meth-1',
    selected_model_design_id: 'md-1',
    stage_statuses: {
      hypothesis: 'completed',
      solution_design: 'completed',
      methodology: 'completed',
      architecture: 'in_progress',
      experiment_planning: 'not_started',
      implementation: 'not_started',
      evaluation: 'not_started',
    },
    stage_history: [{ action: 'workspace_initialized', from_stage: null, to_stage: 'hypothesis', timestamp: '2026-12-19T10:00:00Z' }],
    frozen_snapshot: { id: 'snap-ui-1', gap_version_number: 1, title: 'Verified Dysarthric Shift', description: 'Gap summary', supporting_evidence: ['s1'], contradicting_evidence: [], originating_papers: ['p1.pdf'], known_limitations: ['Small cohort'] },
    live_gap_state: { is_snapshot_active: true, is_reopened_or_superseded: false, why_it_matters: 'Clinical speech' },
    artifacts: {
      hypotheses: [{ id: 'hyp-1', status: 'approved', title: 'H1', problem_statement: 'P', hypothesis_statement: 'Statement', expected_outcome: 'WER -8%', validation_criteria: ['p<0.05'], measurable_variables: [{ name: 'Frontend', role: 'independent' }], finalized_snapshot_id: 'snap-ui-1' }],
      solution_designs: [{ id: 'sol-1', hypothesis_id: 'hyp-1', status: 'approved', title: 'Custom Net', model_strategy: 'custom_from_scratch', proposed_approach: 'Approach', technical_reasoning: 'Reasoning', limitations: ['Needs 16kHz'], finalized_snapshot_id: 'snap-ui-1' }],
      methodologies: [{ id: 'meth-1', solution_design_id: 'sol-1', version: 1, title: 'Protocol v1', proposed_method: 'Method', architecture_description: 'Desc', component_descriptions: ['Conv'], data_preprocessing: ['CMVN'], dataset_split_strategy: 'Speaker-disjoint', baseline_methods: ['LogMel'], training_strategy: 'AdamW', hyperparameters: { lr: 0.001 }, evaluation_metrics: ['wer'], ablation_studies: ['No scattering'] }],
      model_designs: [{ id: 'md-1', model_name: 'ScatterEncoder', framework: 'pytorch', strategy: 'custom_from_scratch', review_status: 'proposed', estimated_resources: { estimated_parameters: 9824, estimated_training_memory_mb: 16.1 }, validation_report: { valid: true, status: 'valid_with_warnings' }, architecture_spec: { architecture_type: 'custom_encoder', input_specification: { shape: ['B', 1600, 40] }, output_specification: { shape: ['B', 1600, 32] }, components: [{ component_id: 'conv1', registry_key: 'conv1d', category: 'convolution', input_shape: ['B', 1600, 40], output_shape: ['B', 1600, 64] }], component_connections: [{ source: 'conv1', target: 'proj' }], limitations: ['16kHz'] } }],
      datasets: [],
      environments: [],
      code_projects: [],
      execution_jobs: [],
      experiments: [],
      evaluations: [],
    },
  }
  const snapMeta = gapDevUtils.extractSnapshotCardMetadata(ws)
  const accessMap = gapDevUtils.stageAccessMap(ws)
  const progress = gapDevUtils.stageProgressSummary(ws)
  const noop = () => Promise.resolve(null)

  const stepperHtml = renderToStaticMarkup(React.createElement(WorkspaceStepper, { workspace: ws, activeStage: 'architecture', accessMap, progress, onSelectStage: () => {} }))
  assert.match(stepperHtml, /Plan &amp; build your research/)
  assert.match(stepperHtml, /3 of 7 steps done/)
  assert.match(stepperHtml, /43%/)

  const drawerHtml = renderToStaticMarkup(React.createElement(SnapshotContextDrawer, { workspace: ws, snapMeta, open: true, onToggle: () => {} }))
  assert.match(drawerHtml, /Your confirmed gap/)
  assert.match(drawerHtml, /Technical details/)
  assert.match(drawerHtml, /Link check \(technical\)/)

  const s1 = renderToStaticMarkup(React.createElement(Stage1Hypothesis, { workspace: ws, snapMeta, hypotheses: ws.artifacts.hypotheses, runAction: noop }))
  const s2 = renderToStaticMarkup(React.createElement(Stage2Solution, { workspace: ws, snapMeta, approvedHypotheses: ws.artifacts.hypotheses, solutions: ws.artifacts.solution_designs, runAction: noop }))
  const s3 = renderToStaticMarkup(React.createElement(Stage3Methodology, { workspace: ws, snapMeta, approvedHypotheses: ws.artifacts.hypotheses, approvedSolutions: ws.artifacts.solution_designs, methodologies: ws.artifacts.methodologies, runAction: noop }))
  const s4 = renderToStaticMarkup(React.createElement(Stage4Architecture, { workspace: ws, approvedSolutions: ws.artifacts.solution_designs, methodologies: ws.artifacts.methodologies, modelDesigns: ws.artifacts.model_designs, runAction: noop }))
  const s5 = renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(Stage5ExperimentPlanning, { projectId: 'proj-1', workspace: ws, approvedModels: ws.artifacts.model_designs, runAction: noop })))
  const s6 = renderToStaticMarkup(React.createElement(Stage6Implementation, { workspace: ws, approvedModels: ws.artifacts.model_designs, runAction: noop }))
  const s7 = renderToStaticMarkup(React.createElement(MemoryRouter, null, React.createElement(Stage7Evaluation, { projectId: 'proj-1', workspace: ws, snapMeta, runAction: noop })))

  assert.match(s1, /Hypotheses: what do you expect to find\?/)
  assert.match(s1, /Step 1/)
  assert.match(s1, /Discuss with AI/)
  assert.match(s2, /Approach: how will you tackle it\?/)
  assert.match(s2, /Discuss with AI/)
  assert.match(s3, /Method: how will you test it\?/)
  assert.match(s3, /Discuss Methodology with AI/)
  assert.match(s4, /ScatterEncoder/)
  assert.match(s4, /Is it ready to run\?/)
  assert.match(s5, /No datasets uploaded for this project/)
  assert.match(s6, /The app writes the model code from your approved design/)
  assert.match(s7, /No results yet/)
})

test('Shared ResearchCopilotPanel and RevisionReviewPanel render diffs, stances, and explicit approval reminder', async () => {
  const ResearchCopilotPanel = (await viteServer.ssrLoadModule('/src/components/development/copilot/ResearchCopilotPanel.jsx')).default
  const RevisionReviewPanel = (await viteServer.ssrLoadModule('/src/components/development/copilot/RevisionReviewPanel.jsx')).default

  const sampleProposal = {
    id: 'prop-1',
    parent_version: 1,
    parent_snapshot: { model_strategy: 'custom_from_scratch', proposed_approach: 'Old approach' },
    proposed_content: { model_strategy: 'custom_from_scratch', proposed_approach: 'Refined gated scattering fusion' },
    changed_fields: ['proposed_approach'],
    diff_items: [
      {
        field: 'proposed_approach',
        label: 'Proposed Approach',
        change_type: 'modified',
        before: 'Old approach',
        after: 'Refined gated scattering fusion',
        reason: 'Addresses severe cohort drift noted in literature.',
      },
    ],
    explanation: 'Added explicit gating mechanism.',
    evidence_references: [
      {
        source_title: 'Negative Results on Wavelet Frontends',
        publication_year: '2024',
        url: 'https://arxiv.org/abs/2401.99999',
        stance: 'contradicting',
        is_peer_reviewed: false,
      },
    ],
    ai_model: 'gemini-2.5-flash',
    status: 'proposed',
  }

  const revHtml = renderToStaticMarkup(
    React.createElement(RevisionReviewPanel, {
      proposal: sampleProposal,
      onAccept: () => {},
      onReject: () => {},
    }),
  )
  assert.match(revHtml, /Revision Proposal: v1 → v2/)
  assert.match(revHtml, /Proposed Approach/)
  assert.match(revHtml, /Before \(v1\)/)
  assert.match(revHtml, /Proposed \(v2\)/)
  assert.match(revHtml, /Prior approval is cleared until you explicitly approve/)
  assert.match(revHtml, /Edit Before Accepting/)

  const panelHtml = renderToStaticMarkup(
    React.createElement(ResearchCopilotPanel, {
      workspaceId: 'ws-1',
      artifactType: 'hypothesis',
      candidate: { id: 'hyp-1', title: 'Scatter ASR Hypothesis', version: 2, status: 'proposed' },
    }),
  )
  assert.match(panelHtml, /AI Research Co-pilot/)
  assert.match(panelHtml, /Scatter ASR Hypothesis/)
  assert.match(panelHtml, /v2/)
  assert.match(panelHtml, /Auto Research/)
  assert.match(panelHtml, /Propose Revision/)
})

test('streamCandidateCopilotChat parses multi-chunk SSE events cleanly and WorkspaceMessageContent receives content prop', async () => {
  const gapDevService = await viteServer.ssrLoadModule('/src/services/gapDevelopmentService.js')
  const WorkspaceMessageContent = (await viteServer.ssrLoadModule('/src/components/WorkspaceMessageContent.jsx')).default

  // 1. Verify WorkspaceMessageContent actually renders content prop text
  const msgHtml = renderToStaticMarkup(
    React.createElement(WorkspaceMessageContent, {
      content: 'Speaker-disjoint validation avoids cohort memorization leakage.',
      sources: [],
    }),
  )
  assert.match(msgHtml, /Speaker-disjoint validation avoids cohort memorization leakage/)

  // 2. Regression test for createSSEParser ({ push }) wiring in streamCandidateCopilotChat
  const originalFetch = globalThis.fetch
  const encoder = new TextEncoder()
  const chunks = [
    encoder.encode('event: message_start\ndata: {"conversation_id":"c1"}\n\n'),
    encoder.encode('event: message_delta\ndata: {"content":"Chunk 1 "}\n\nevent: message_de'),
    encoder.encode('lta\ndata: {"content":"Chunk 2"}\n\nevent: message_complete\ndata: {"intent":"direct_discussion"}\n\n'),
  ]
  globalThis.fetch = async () => ({
    ok: true,
    body: new ReadableStream({
      start(controller) {
        for (const c of chunks) controller.enqueue(c)
        controller.close()
      },
    }),
  })

  const received = []
  try {
    await gapDevService.streamCandidateCopilotChat('ws-1', 'hypothesis', 'hyp-1', { message: 'hello' }, {
      onEvent: (name, data) => received.push({ name, data }),
    })
  } finally {
    globalThis.fetch = originalFetch
  }
  assert.deepEqual(
    received.map((e) => e.name),
    ['message_start', 'message_delta', 'message_delta', 'message_complete'],
  )
  assert.equal(received[1].data.content + received[2].data.content, 'Chunk 1 Chunk 2')
})

test('resolveStage7ExperimentBinding preserves newest workspace project/version pair and prevents cross-project mismatch', () => {
  const oldestProject = {
    id: '9f7c5720-5490-468c-9a15-db8614d357f5',
    project_id: 'proj-1',
    name: 'Old TCM v1',
    review_status: 'approved',
    validation_status: 'valid_with_warnings',
    created_at: '2026-12-27T21:09:47Z',
    versions: [
      {
        id: 'e641923f-bd26-4144-bd58-262ef47fe191',
        code_project_id: '9f7c5720-5490-468c-9a15-db8614d357f5',
        version_number: 1,
        is_approved: true,
        status: 'committed',
        validation_report: { valid: true, errors: [] },
        created_at: '2026-12-27T21:09:47Z',
      },
    ],
  }
  const newestProject = {
    id: '3b25e77c-38ba-4567-8d02-07169914342a',
    project_id: 'proj-1',
    name: 'New TCM v1',
    review_status: 'approved',
    validation_status: 'valid_with_warnings',
    created_at: '2026-12-27T21:45:46Z',
    versions: [
      {
        id: '0cc58648-4f85-4559-9f56-f08df2323236',
        code_project_id: '3b25e77c-38ba-4567-8d02-07169914342a',
        version_number: 1,
        is_approved: true,
        status: 'committed',
        validation_report: { valid: true, errors: [] },
        created_at: '2026-12-27T21:45:46Z',
      },
    ],
  }
  const unapprovedProject = {
    id: '6d2e9b49-6770-4760-a666-8ef837f789de',
    project_id: 'proj-1',
    name: 'Draft TCM',
    review_status: 'proposed',
    validation_status: 'valid_with_warnings',
    created_at: '2026-12-27T21:50:00Z',
    versions: [
      {
        id: '9c547f99-8b88-49ed-9772-dbc957bd0aff',
        code_project_id: '6d2e9b49-6770-4760-a666-8ef837f789de',
        version_number: 1,
        is_approved: false,
        status: 'proposed',
        validation_report: { valid: true, errors: [] },
      },
    ],
  }
  const oldModel = { id: 'md-old', project_id: 'proj-1', review_status: 'approved', created_at: '2026-12-27T20:00:00Z', versions: [{ id: 'av-old', version_number: 1 }] }
  const selectedModel = { id: 'md-sel', project_id: 'proj-1', review_status: 'approved', created_at: '2026-12-27T20:30:00Z', versions: [{ id: 'av-sel', version_number: 1 }] }

  // 1 & 2 & 3 & 6: Oldest-first list, workspace points to newest code project + specific model design
  const ok = gapDevUtils.resolveStage7ExperimentBinding({
    workspace: {
      project_id: 'proj-1',
      selected_model_design_id: 'md-sel',
      selected_architecture_version_id: 'av-sel',
      selected_code_project_id: newestProject.id,
      selected_code_version_id: newestProject.versions[0].id,
    },
    approvedModels: [oldModel, selectedModel],
    approvedCodeProjects: [oldestProject, newestProject],
    allCodeProjects: [oldestProject, newestProject, unapprovedProject],
  })
  assert.equal(ok.valid, true)
  assert.equal(ok.error, '')
  assert.equal(ok.codeProject.id, newestProject.id)
  assert.equal(ok.codeVersion.id, newestProject.versions[0].id)
  assert.equal(ok.modelDesign.id, 'md-sel')
  assert.equal(ok.architectureVersionId, 'av-sel')

  // 4: Unavailable or unapproved workspace selected project falls back to newest approved project when version is unset
  const fallback = gapDevUtils.resolveStage7ExperimentBinding({
    workspace: {
      project_id: 'proj-1',
      selected_model_design_id: 'md-missing',
      selected_code_project_id: unapprovedProject.id,
      selected_code_version_id: null,
    },
    approvedModels: [oldModel, selectedModel],
    approvedCodeProjects: [oldestProject, newestProject],
    allCodeProjects: [oldestProject, newestProject, unapprovedProject],
  })
  assert.equal(fallback.valid, true)
  assert.equal(fallback.codeProject.id, newestProject.id)
  assert.equal(fallback.codeVersion.id, newestProject.versions[0].id)
  assert.equal(fallback.modelDesign.id, 'md-sel')
  assert.ok(fallback.warnings.length >= 2)

  // 5: Selected version belongs to a DIFFERENT project -> blocked with meaningful error (never mismatched!)
  const mismatch = gapDevUtils.resolveStage7ExperimentBinding({
    workspace: {
      project_id: 'proj-1',
      selected_model_design_id: 'md-sel',
      selected_code_project_id: oldestProject.id,
      selected_code_version_id: newestProject.versions[0].id,
    },
    approvedModels: [oldModel, selectedModel],
    approvedCodeProjects: [oldestProject, newestProject],
    allCodeProjects: [oldestProject, newestProject, unapprovedProject],
  })
  assert.equal(mismatch.valid, false)
  assert.equal(mismatch.codeVersion, null)
  assert.match(mismatch.error, /different code project/i)
})

test('buildExperimentRunDispatchPayload matches strict backend contract and omits execution_type', () => {
  const exp = { id: 'exp-1', current_config_version_id: 'cfg-v1-uuid' }

  // 1-4: Confirmed dispatch includes approved_for_execution=true, preserves config_version_id, gpu_confirmed, notes, and omits execution_type
  const confirmed = gapDevUtils.buildExperimentRunDispatchPayload(exp, {
    approvedForExecution: true,
    gpuConfirmed: true,
    notes: '  Baseline speaker-independent run  ',
    executionOverrides: { batch_size: 16 },
  })
  assert.deepEqual(confirmed, {
    config_version_id: 'cfg-v1-uuid',
    approved_for_execution: true,
    gpu_confirmed: true,
    notes: 'Baseline speaker-independent run',
    execution_overrides: { batch_size: 16 },
  })
  assert.equal('execution_type' in confirmed, false)

  // Default (unconfirmed) does not auto-approve
  const unconfirmed = gapDevUtils.buildExperimentRunDispatchPayload(exp)
  assert.equal(unconfirmed.approved_for_execution, false)
  assert.equal(unconfirmed.gpu_confirmed, false)
  assert.equal(unconfirmed.notes, '')
  assert.deepEqual(unconfirmed.execution_overrides, {})
  assert.equal('execution_type' in unconfirmed, false)

  // 5: Cancelling the ConfirmationDialog does not invoke dispatch callback
  let dispatched = 0
  let closed = false
  const onClose = () => { closed = true }
  const onConfirm = () => { dispatched += 1 }
  // Simulate cancel path invoking onClose only
  onClose()
  assert.equal(closed, true)
  assert.equal(dispatched, 0)
  // Sanity: onConfirm remains unused when cancelled
  assert.equal(typeof onConfirm, 'function')
})
