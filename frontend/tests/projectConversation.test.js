import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildProjectConversationPayload,
  buildResearchChatPayload,
  buildGeneralConversationPayload,
  createProjectConversationOrThrow,
  createSSEParser,
  projectConversationMatchesDraft,
  restoreProjectConversationConfig,
} from '../src/utils/projectConversation.js'

const paperA = { id: 'local-a', serverPaperId: '123e4567-e89b-42d3-a456-426614174000', uploadStatus: 'ready' }
const paperB = { id: 'local-b', serverPaperId: '123e4567-e89b-42d3-a456-426614174001', uploadStatus: 'ready' }

test('creates a general conversation without project or paper identifiers', () => {
  assert.deepEqual(buildGeneralConversationPayload('General assistant'), {
    title: 'General assistant', scope: 'general', selected_paper_ids: [], web_search_enabled: false,
  })
})

test('creates a project-scoped conversation without selected paper IDs', () => {
  assert.deepEqual(buildProjectConversationPayload({ title: 'Project research', scope: 'project', selectedPaperIds: ['local-a'], papers: [paperA] }), {
    title: 'Project research', web_search_enabled: false, scope: 'project', selected_paper_ids: [],
  })
})

test('creates a selected-paper conversation using server IDs', () => {
  assert.deepEqual(buildProjectConversationPayload({ title: 'Selected', scope: 'selected', selectedPaperIds: ['local-a', 'local-b'], papers: [paperA, paperB] }).selected_paper_ids, [paperA.serverPaperId, paperB.serverPaperId])
})

test('rejects selected scope without uploaded papers or valid server IDs', () => {
  assert.throws(() => buildProjectConversationPayload({ scope: 'selected' }), /at least one uploaded paper/)
  assert.throws(() => buildProjectConversationPayload({ scope: 'selected', selectedPaperIds: ['local-a'], papers: [{ ...paperA, uploadStatus: 'uploading' }] }), /finish uploading/)
  assert.throws(() => buildProjectConversationPayload({ scope: 'selected', selectedPaperIds: ['local-a'], papers: [{ ...paperA, serverPaperId: 'local-a' }] }), /valid server paper ID/)
})

test('chat payload contains only fields supported by ChatRequest', () => {
  assert.deepEqual(buildResearchChatPayload({ message: 'Question', clientMessageId: 'client-1' }), {
    message: 'Question', client_message_id: 'client-1', web_search_enabled: false,
  })
})

test('restores saved scope and selected server paper IDs', () => {
  assert.deepEqual(restoreProjectConversationConfig({ scope: 'selected', selected_paper_ids: [paperB.serverPaperId] }, [paperA, paperB]), {
    scope: 'selected', selectedPaperIds: ['local-b'], missingSelectedPaperIds: [],
  })
})

test('switching conversations replaces configuration and cannot carry previous selection', () => {
  const selected = restoreProjectConversationConfig({ scope: 'selected', selected_paper_ids: [paperA.serverPaperId] }, [paperA, paperB])
  const project = restoreProjectConversationConfig({ scope: 'project', selected_paper_ids: [] }, [paperA, paperB])
  assert.deepEqual(selected.selectedPaperIds, ['local-a'])
  assert.deepEqual(project, { scope: 'project', selectedPaperIds: [], missingSelectedPaperIds: [] })
  assert.equal(projectConversationMatchesDraft({ scope: 'project', selected_paper_ids: [] }, { scope: 'selected', selected_paper_ids: [paperA.serverPaperId] }), false)
})

test('reports unavailable papers from a saved conversation', () => {
  const restored = restoreProjectConversationConfig({ scope: 'selected', selected_paper_ids: [paperA.serverPaperId] }, [paperB])
  assert.deepEqual(restored, { scope: 'selected', selectedPaperIds: [], missingSelectedPaperIds: [paperA.serverPaperId] })
})

test('surfaces conversation creation failures with the server message', async () => {
  await assert.rejects(
    createProjectConversationOrThrow(async () => { throw new Error('Conversation service unavailable.') }, 'project-1', {}),
    /Conversation service unavailable\./,
  )
})

test('parses streamed SSE events across chunk boundaries and CRLF framing', () => {
  const received = []
  const parser = createSSEParser((event, data) => received.push({ event, data }))
  parser.push('event: message_delta\r')
  parser.push('\ndata: {"content":"Hi"}\r\n\r')
  parser.push('\nevent: message_complete\ndata: {"content":"Hi!"}\n\n', true)
  assert.deepEqual(received, [
    { event: 'message_delta', data: { content: 'Hi' } },
    { event: 'message_complete', data: { content: 'Hi!' } },
  ])
})
