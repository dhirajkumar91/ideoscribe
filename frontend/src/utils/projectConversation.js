const SERVER_PAPER_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

export function buildProjectConversationPayload({
  title,
  scope = 'project',
  selectedPaperIds = [],
  papers = [],
  webSearchEnabled = false,
}) {
  if (scope !== 'project' && scope !== 'selected') {
    throw new Error('Choose project scope or selected-paper scope.')
  }

  let selectedServerIds = []
  if (scope === 'selected') {
    if (!selectedPaperIds.length) {
      throw new Error('Select at least one uploaded paper for selected-paper scope.')
    }

    const selected = selectedPaperIds.map((id) => papers.find((paper) => paper.id === id))
    if (selected.some((paper) => !paper)) {
      throw new Error('One or more selected papers are no longer available in this project.')
    }
    if (selected.some((paper) => paper.uploadStatus !== 'ready')) {
      throw new Error('Wait for every selected paper to finish uploading before starting this conversation.')
    }
    if (selected.some((paper) => !SERVER_PAPER_ID.test(paper.serverPaperId || ''))) {
      throw new Error('A selected paper is missing a valid server paper ID. Retry its upload.')
    }

    selectedServerIds = [...new Set(selected.map((paper) => paper.serverPaperId))]
    if (selectedServerIds.length !== selectedPaperIds.length) {
      throw new Error('Selected papers must be distinct.')
    }
  }

  return {
    title,
    web_search_enabled: Boolean(webSearchEnabled),
    scope,
    selected_paper_ids: selectedServerIds,
  }
}

export function restoreProjectConversationConfig(conversation, papers) {
  if (conversation?.scope === 'general') return { scope: 'general', selectedPaperIds: [], missingSelectedPaperIds: [] }
  const scope = conversation?.scope === 'selected' ? 'selected' : 'project'
  const savedIds = scope === 'selected' && Array.isArray(conversation?.selected_paper_ids)
    ? conversation.selected_paper_ids
    : []
  const paperByServerId = new Map(papers.map((paper) => [paper.serverPaperId, paper.id]))
  const selectedPaperIds = savedIds.map((serverId) => paperByServerId.get(serverId)).filter(Boolean)
  const missingSelectedPaperIds = savedIds.filter((serverId) => !paperByServerId.has(serverId))

  return { scope, selectedPaperIds, missingSelectedPaperIds }
}

export function projectConversationMatchesDraft(conversation, payload) {
  if (!conversation || conversation.scope !== payload.scope) return false
  const persistedIds = [...(conversation.selected_paper_ids || [])].sort()
  const draftIds = [...payload.selected_paper_ids].sort()
  return persistedIds.length === draftIds.length
    && persistedIds.every((id, index) => id === draftIds[index])
}

export function buildResearchChatPayload({ message, clientMessageId, webSearchEnabled = false }) {
  return {
    message,
    client_message_id: clientMessageId,
    web_search_enabled: Boolean(webSearchEnabled),
  }
}

export function restoreConversationWebSearch(conversation) {
  return Boolean(conversation?.web_search_enabled)
}

export function buildGeneralConversationPayload(title = 'General assistant', options = {}) {
  return {
    title,
    scope: 'general',
    selected_paper_ids: [],
    web_search_enabled: Boolean(options?.webSearchEnabled),
  }
}

export function filterPapersForScope(papers, scope, selectedPaperIds = []) {
  if (scope === 'general') return []
  if (scope === 'selected') {
    const selectedSet = new Set(selectedPaperIds)
    return (papers || []).filter((paper) => selectedSet.has(paper.id))
  }
  return papers || []
}

export function assessGapsForScope(gaps, scope, selectedPapers = [], report = null) {
  if (scope === 'general') return { gaps: [], attributionMissing: false }
  const allGaps = Array.isArray(gaps) ? gaps : []
  if (scope !== 'selected') return { gaps: allGaps, attributionMissing: false }
  if (!selectedPapers.length || !allGaps.length) return { gaps: [], attributionMissing: false }

  const selectedServerIds = new Set(selectedPapers.map((paper) => paper?.serverPaperId).filter(Boolean))
  const selectedLocalIds = new Set(selectedPapers.map((paper) => paper?.id).filter(Boolean))
  const selectedAnalysisIds = new Set(selectedPapers.map((paper) => paper?.analysisId).filter(Boolean))

  const isSelectedPaperId = (id) => Boolean(id) && (selectedServerIds.has(id) || selectedLocalIds.has(id))

  const selectedExactNames = new Set(
    selectedPapers
      .flatMap((paper) => [
        paper?.file?.name,
        paper?.filename,
        paper?.analysis?.paper_title,
      ])
      .filter((value) => typeof value === 'string' && value.trim())
      .map((value) => value.trim().toLowerCase()),
  )

  const reportPaperIds = Array.isArray(report?.source_paper_ids) ? report.source_paper_ids.filter(Boolean) : []
  const reportAnalysisIds = Array.isArray(report?.source_analysis_ids) ? report.source_analysis_ids.filter(Boolean) : []
  const reportBelongsStrictlyToSelected =
    (reportPaperIds.length > 0 && reportPaperIds.every((id) => isSelectedPaperId(id)))
    || (reportAnalysisIds.length > 0 && reportAnalysisIds.every((id) => selectedAnalysisIds.has(id)))

  let sawMissingAttribution = false
  const filtered = allGaps.filter((gap) => {
    if (!gap || typeof gap !== 'object') return false

    const gapPaperIds = [
      ...(Array.isArray(gap.supporting_paper_ids) ? gap.supporting_paper_ids : []),
      ...(Array.isArray(gap.paper_ids) ? gap.paper_ids : []),
      ...(Array.isArray(gap.source_paper_ids) ? gap.source_paper_ids : []),
    ].filter(Boolean)

    if (gapPaperIds.length > 0) {
      return gapPaperIds.every((id) => isSelectedPaperId(id))
    }

    const gapAnalysisIds = Array.isArray(gap.source_analysis_ids) ? gap.source_analysis_ids.filter(Boolean) : []
    if (gapAnalysisIds.length > 0) {
      return gapAnalysisIds.every((id) => selectedAnalysisIds.has(id))
    }

    const attributedNames = [
      ...(Array.isArray(gap.supporting_papers) ? gap.supporting_papers : []),
      ...(Array.isArray(gap.evidence) ? gap.evidence.map((entry) => entry?.paper) : []),
    ]
      .filter((value) => typeof value === 'string' && value.trim())
      .map((value) => value.trim().toLowerCase())

    if (attributedNames.length > 0) {
      return attributedNames.every((name) => selectedExactNames.has(name))
    }

    if (reportBelongsStrictlyToSelected) {
      return true
    }

    sawMissingAttribution = true
    return false
  })

  return {
    gaps: filtered,
    attributionMissing: sawMissingAttribution && filtered.length === 0,
  }
}

export function filterGapsForScope(gaps, scope, selectedPapers = [], report = null) {
  return assessGapsForScope(gaps, scope, selectedPapers, report).gaps
}

export function safeExternalUrl(value) {
  if (typeof value !== 'string') return ''
  try {
    const parsed = new URL(value.trim())
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') return parsed.toString()
    return ''
  } catch {
    return ''
  }
}

export function normalizeWebSources(sources) {
  if (!Array.isArray(sources)) return []
  const seen = new Set()
  const normalized = []
  for (const item of sources) {
    if (!item || typeof item !== 'object') continue
    const url = safeExternalUrl(item.url)
    if (!url || seen.has(url)) continue
    seen.add(url)
    let domain = typeof item.domain === 'string' ? item.domain.trim() : ''
    if (!domain) {
      try {
        domain = new URL(url).hostname.replace(/^www\./, '')
      } catch {
        domain = ''
      }
    }
    normalized.push({
      index: normalized.length + 1,
      title: String(item.title || domain || url).trim(),
      url,
      domain,
      snippet: typeof item.snippet === 'string' ? item.snippet.trim() : '',
    })
  }
  return normalized
}

export function parseMessageSegments(content) {
  const text = String(content || '')
  if (!text) return []
  const segments = []
  const tokenPattern = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>"')\]]+)/g
  let lastIndex = 0
  let match

  while ((match = tokenPattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ type: 'text', value: text.slice(lastIndex, match.index) })
    }
    if (match[1] && match[2]) {
      const safeUrl = safeExternalUrl(match[2])
      if (safeUrl) {
        segments.push({ type: 'link', label: match[1], url: safeUrl })
      } else {
        segments.push({ type: 'text', value: match[0] })
      }
    } else if (match[3]) {
      let rawUrl = match[3]
      let trailing = ''
      while (/[.,;:!?]$/.test(rawUrl)) {
        trailing = rawUrl.slice(-1) + trailing
        rawUrl = rawUrl.slice(0, -1)
      }
      const safeUrl = safeExternalUrl(rawUrl)
      if (safeUrl) {
        segments.push({ type: 'link', label: rawUrl, url: safeUrl })
        if (trailing) segments.push({ type: 'text', value: trailing })
      } else {
        segments.push({ type: 'text', value: match[0] })
      }
    }
    lastIndex = tokenPattern.lastIndex
  }

  if (lastIndex < text.length) {
    segments.push({ type: 'text', value: text.slice(lastIndex) })
  }
  return segments
}

export async function cancelExecutionServerFirst({
  conversationId,
  executionId,
  cancelExecution,
  abortController,
}) {
  let serverStatus = null
  if (conversationId && executionId && typeof cancelExecution === 'function') {
    try {
      const response = await cancelExecution(conversationId, executionId)
      serverStatus = response?.status || null
    } catch {
      // Execution may have already completed or disconnected; still abort stream cleanly.
    }
  }
  abortController?.abort()
  return serverStatus
}

export async function createProjectConversationOrThrow(createConversation, projectId, options) {
  try {
    return await createConversation(projectId, options)
  } catch (error) {
    throw new Error(error?.message || 'Could not create a project conversation.', { cause: error })
  }
}

export function createSSEParser(onEvent) {
  let pending = ''
  function dispatch(block) {
    const lines = block.split(/\r\n|\r|\n/)
    const event = lines.find((line) => line.startsWith('event:'))?.slice(6).trim()
    const data = lines.filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trim()).join('\n')
    if (event && data) onEvent(event, JSON.parse(data))
  }
  return {
    push(chunk, done = false) {
      pending += chunk
      let boundary
      const separator = /\r\n\r\n|\n\n|\r\r/
      while ((boundary = separator.exec(pending))) {
        dispatch(pending.slice(0, boundary.index))
        pending = pending.slice(boundary.index + boundary[0].length)
      }
      if (done && pending.trim()) dispatch(pending)
    },
  }
}
