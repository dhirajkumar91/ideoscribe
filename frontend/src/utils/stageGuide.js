// Plain-language guidance for each "Plan & build" step and each project
// dashboard: what the step is for, what to do right now, and whether the user
// can move on. Pure functions of the workspace data, so they are easy to test.
import { DEVELOPMENT_STAGES } from './gapDevelopment.js'

export const STAGE_TITLES = {
  hypothesis: 'What do you expect to find?',
  solution_design: 'Choose your approach',
  methodology: 'Plan how you will test it',
  architecture: 'Design the model',
  experiment_planning: 'Pick the data and computer',
  implementation: 'Generate and check the code',
  evaluation: 'Run experiments and read the results',
}

const WHY = {
  hypothesis: 'A hypothesis is the claim your research will test, for example “Model X lowers the error rate on dataset Y by 5%”. Everything after this step is built to test it.',
  solution_design: 'Decide the overall approach: build a new model from scratch, combine new parts with an existing model, or adapt a pre-trained model.',
  methodology: 'Your experiment plan: which data you use, how you split it, what you compare against (baselines) and how you measure success (metrics).',
  architecture: 'The model’s design: its layers and how they connect. The app checks that the design fits together before any code is written.',
  experiment_planning: 'Choose the dataset, split it into training, validation and test sets without overlap, and choose the computer that will run the experiments.',
  implementation: 'The app writes the model code from your design. You can read and edit it, then test-run it safely in a sandbox.',
  evaluation: 'Run the real experiments and look at the measured results. Test results are never used to tune the model, so they stay honest.',
}

const count = (list) => (Array.isArray(list) ? list.length : 0)

function stageState(stageKey, workspace) {
  const a = workspace?.artifacts || {}
  const statuses = workspace?.stage_statuses || {}
  const completed = statuses[stageKey] === 'completed'
  switch (stageKey) {
    case 'hypothesis': {
      const approved = (a.hypotheses || []).some((h) => h.status === 'approved')
      if (approved || completed) return { done: true, todo: 'You have an approved hypothesis. Continue to choose your approach.' }
      if (count(a.hypotheses)) return { done: false, todo: 'Read the drafts below and approve the one you want to test. You can discuss or edit any of them first.' }
      return { done: false, todo: 'Click “Generate hypotheses” and the AI will draft a few from your confirmed gap. You can also write your own.' }
    }
    case 'solution_design': {
      const approved = (a.solution_designs || []).some((s) => s.status === 'approved')
      if (approved || completed) return { done: true, todo: 'You have an approved approach. Continue to plan your experiments.' }
      if (count(a.solution_designs)) return { done: false, todo: 'Compare the candidate approaches and approve the one you want to use.' }
      return { done: false, todo: 'Pick an approach type, then click “Generate candidate solutions”, or create one yourself.' }
    }
    case 'methodology': {
      if (completed || workspace?.selected_methodology_id) return { done: true, todo: 'Your experiment plan is approved. Continue to design the model.' }
      if (count(a.methodologies)) return { done: false, todo: 'Review the draft section by section, fill in anything marked *, then approve it.' }
      return { done: false, todo: 'Click “Generate methodology” to get a full draft plan, then review it.' }
    }
    case 'architecture': {
      const approved = (a.model_designs || []).some((m) => m.review_status === 'approved')
      if (approved || completed) return { done: true, todo: 'You have an approved model design. Continue to pick your data and computer.' }
      if (count(a.model_designs)) return { done: false, todo: 'Inspect the candidate designs (the diagram shows how the layers connect) and approve one.' }
      return { done: false, todo: 'Choose a framework (for example PyTorch), then click “Generate candidate architectures”.' }
    }
    case 'experiment_planning': {
      if (completed) return { done: true, todo: 'Your experiment setup is ready. Continue to generate the code.' }
      if (!count(a.datasets)) return { done: false, todo: 'Upload your dataset (CSV, audio, images, ZIP and more). The app inspects it for you.' }
      if (!workspace?.selected_dataset_version_id || !workspace?.selected_dataset_split_id) return { done: false, todo: 'Select your dataset and create a training / validation / test split.' }
      if (!workspace?.selected_environment_id) return { done: false, todo: 'Detect your computer (or add a GPU machine) so the experiments have somewhere to run.' }
      return { done: true, todo: 'Your experiment setup is ready. Continue to generate the code.' }
    }
    case 'implementation': {
      const approved = (a.code_projects || []).some((c) => c.review_status === 'approved')
      if (approved || completed) return { done: true, todo: 'Your code is approved. Continue to run the experiments.' }
      if (count(a.code_projects)) return { done: false, todo: 'Read the generated code (you can edit it), optionally test-run it in the sandbox, then approve it.' }
      return { done: false, todo: 'Click “Generate code” to turn your approved model design into runnable code.' }
    }
    case 'evaluation': {
      if (completed || workspace?.status === 'completed') return { done: true, todo: 'Development is complete. You can now write your research paper.' }
      if (!count(a.experiments)) return { done: false, todo: 'Create an experiment. It uses everything you approved in the earlier steps.' }
      if (!count(a.evaluations)) return { done: false, todo: 'Run the experiment, then evaluate the run once it finishes.' }
      return { done: true, todo: 'You have measured results. Mark development complete when you are happy, then write your paper.' }
    }
    default:
      return { done: false, todo: '' }
  }
}

// Guidance for one development step. `accessMap` comes from stageAccessMap().
export function developmentStepGuide(stageKey, workspace, accessMap = {}) {
  const index = DEVELOPMENT_STAGES.findIndex((stage) => stage.key === stageKey)
  if (index < 0) return null
  const stage = DEVELOPMENT_STAGES[index]
  const access = accessMap[stageKey] || { accessible: true, blockedReason: '' }
  const next = DEVELOPMENT_STAGES[index + 1] || null
  const state = stageState(stageKey, workspace)
  const blocked = access.accessible === false
  return {
    key: stageKey,
    number: stage.order,
    total: DEVELOPMENT_STAGES.length,
    name: stage.shortLabel,
    title: STAGE_TITLES[stageKey],
    why: WHY[stageKey],
    todo: blocked ? plainBlockedReason(access.blockedReason) : state.todo,
    done: !blocked && state.done,
    blocked,
    next: next
      ? { key: next.key, number: next.order, title: STAGE_TITLES[next.key], accessible: accessMap[next.key]?.accessible !== false }
      : null,
  }
}

function plainBlockedReason(reason) {
  const text = String(reason || '')
  const match = text.match(/Stage (\d)/)
  if (!match) return text || 'Finish the earlier steps first.'
  const previous = DEVELOPMENT_STAGES.find((stage) => String(stage.order) === match[1])
  return `Finish step ${match[1]} (${previous ? STAGE_TITLES[previous.key].toLowerCase() : 'the previous step'}) first.`
}

// One-paragraph guidance for the project dashboards.
export function dashboardGuide(kind, data = {}) {
  if (kind === 'experiments') {
    if (!data.experiments) {
      return { title: 'All experiment runs', why: 'Part of step 7 of Plan & build. An experiment runs your approved model, code and data with fixed settings, so every result can be repeated.', todo: 'Start your first experiment from step 7 of Plan & build, or click “New” here. You need steps 1–6 done first.' }
    }
    return { title: 'All experiment runs', why: 'Part of step 7 of Plan & build. Every run is saved with its exact settings, so you can repeat and compare them.', todo: 'Open an experiment to start a run, watch its progress and see its measured metrics. Then open “Detailed results” to check them.' }
  }
  if (kind === 'evaluations') {
    if (!data.evaluations) {
      return { title: 'Detailed results', why: 'Part of step 7 of Plan & build. Measured results are compared with baselines and checked for statistical significance.', todo: 'Run an experiment first, from step 7 of Plan & build. Its results will appear here.' }
    }
    return { title: 'Detailed results', why: 'Compare your model with the baselines, see whether differences are significant and read the error analysis.', todo: 'Pick an evaluation to see its metrics, charts and statistics. When you are happy, go to “Write paper”.' }
  }
  if (kind === 'manuscripts') {
    if (!data.manuscripts) {
      return { title: 'Write your paper', why: 'The app writes a research paper from one of your confirmed gaps, reading the papers in this project first and citing every fact. It never invents results.', todo: 'Pick a confirmed gap below and click “Write paper”. You then edit and approve every section.' }
    }
    return { title: 'Write your paper', why: 'Each section can be written by the AI, edited by you and approved. Approved versions can be exported.', todo: 'Pick a manuscript, work through its sections, then use “Review & Export” to download it.' }
  }
  return null
}
