import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'

import {
  applyChatStreamEvent,
  buildResearchChatPayload,
  cancelExecutionServerFirst,
} from '../src/utils/projectConversation.js'

test('incremental token streaming renders tokens cleanly and suppresses unnecessary progress on simple chat', () => {
  let state = {
    route: null,
    streamingStatus: '',
    executionId: null,
    error: '',
    completed: false,
    failed: false,
    messages: [{ role: 'assistant', id: 'a1', content: '', status: '', sources: [] }],
  }

  state = applyChatStreamEvent(state, 'message_start', { execution_id: 'exec-1', route: 'direct_llm' })
  assert.equal(state.route, 'direct_llm')
  assert.equal(state.streamingStatus, 'Typing…')

  state = applyChatStreamEvent(state, 'agent_status', { status: 'Responding', route: 'direct_llm' })
  assert.equal(state.streamingStatus, 'Typing…')

  state = applyChatStreamEvent(state, 'token', { content: 'CNN ', route: 'direct_llm' })
  state = applyChatStreamEvent(state, 'message_delta', { content: 'stands for Convolutional Neural Network.', route: 'direct_llm' })
  assert.equal(state.messages[0].content, 'CNN stands for Convolutional Neural Network.')
  assert.equal(state.streamingStatus, '')

  state = applyChatStreamEvent(state, 'message_complete', { status: 'completed', route: 'direct_llm' })
  assert.equal(state.completed, true)
  assert.equal(state.messages[0].metadata.route, 'direct_llm')
})

test('research tasks display meaningful workflow progress, citations, and completion', () => {
  let state = {
    route: null,
    streamingStatus: '',
    executionId: null,
    error: '',
    completed: false,
    failed: false,
    messages: [{ role: 'assistant', id: 'a2', content: '', status: '', sources: [] }],
  }

  state = applyChatStreamEvent(state, 'message_start', { execution_id: 'exec-2', route: 'research' })
  state = applyChatStreamEvent(state, 'progress', { stage: 'paper_retrieval', message: 'Searching relevant papers', route: 'research' })
  assert.equal(state.streamingStatus, 'Searching relevant papers')

  state = applyChatStreamEvent(state, 'citation', {
    sources: [{ index: 1, title: 'ASR Study', url: 'https://example.org/asr', domain: 'example.org', snippet: 'WER 12%' }],
    route: 'research',
  })
  assert.equal(state.messages[0].sources.length, 1)

  state = applyChatStreamEvent(state, 'completed', { content: 'Verified finding [1].', status: 'completed', route: 'research' })
  assert.equal(state.completed, true)
  assert.equal(state.streamingStatus, '')
  assert.equal(state.messages[0].content, 'Verified finding [1].')
})

test('SSE error events propagate clear retryable status and correlation reference', () => {
  let state = {
    route: 'research',
    streamingStatus: 'Thinking',
    executionId: 'exec-err',
    error: '',
    completed: false,
    failed: false,
    messages: [{ role: 'assistant', id: 'a3', content: 'Partial', status: '', sources: [] }],
  }

  state = applyChatStreamEvent(state, 'error', {
    message: 'AI provider rate limit reached.',
    error_category: 'rate_limited',
    retryable: true,
    correlation_id: '12345678-abcd',
  })

  assert.equal(state.failed, true)
  assert.match(state.error, /AI provider rate limit reached/)
  assert.match(state.error, /ref: 12345678/)
  assert.equal(state.streamingStatus, 'Failed · retryable')
  assert.equal(state.messages[0].content, 'Partial')
})

test('buildResearchChatPayload preserves base fields and passes optional uiAction when explicitly given', () => {
  assert.deepEqual(
    buildResearchChatPayload({ message: 'Hi', clientMessageId: 'c1' }),
    { message: 'Hi', client_message_id: 'c1', web_search_enabled: false },
  )
  assert.deepEqual(
    buildResearchChatPayload({ message: 'Run', clientMessageId: 'c2', uiAction: 'run_experiment', selectedCodeProjectId: 'cp-1' }),
    { message: 'Run', client_message_id: 'c2', web_search_enabled: false, ui_action: 'run_experiment', selected_code_project_id: 'cp-1' },
  )
})

test('ProjectWorkspace guards against duplicate submission and supports server-first cancellation', async () => {
  const workspaceSource = await fs.readFile(path.resolve(import.meta.dirname, '../src/pages/ProjectWorkspace.jsx'), 'utf8')
  assert.match(workspaceSource, /sendingRef\.current/)
  assert.match(workspaceSource, /cancelExecutionServerFirst/)

  let aborted = false
  const status = await cancelExecutionServerFirst({
    conversationId: 'conv-1',
    executionId: 'exec-1',
    cancelExecution: async () => ({ status: 'cancellation_requested' }),
    abortController: { abort: () => { aborted = true } },
  })
  assert.equal(status, 'cancellation_requested')
  assert.equal(aborted, true)
})
