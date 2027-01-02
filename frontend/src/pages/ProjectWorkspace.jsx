import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import {
  Activity, AlertCircle, ArrowUp,
  Check, FolderOpen, Globe, LoaderCircle, Menu,
  MessageSquare, Paperclip, Plus, Sparkles,
} from 'lucide-react'
import ThemeToggle from '../components/ThemeToggle'
import TokenUsageIndicator from '../components/TokenUsageIndicator'
import ResearchSubNav from '../components/ui/ResearchSubNav'
import MoreMenu from '../components/ui/MoreMenu'
import GapActions from '../components/journey/GapActions'
import NextSteps from '../components/journey/NextSteps'
import { gapStatusLabel, gettingStartedChecklist, suggestNextSteps } from '../utils/researchJourney'
import WorkspaceMessageContent from '../components/WorkspaceMessageContent'
import WritePaperDialog from '../components/manuscript/WritePaperDialog'
import { clearHandedOffPapers, handedOffPapers } from '../utils/handoff'
import ProjectViews, { ProjectViewTabs } from '../components/project/ProjectViews'
import {
  GapDecisionModal, GapEditModal, GapFinalizeModal,
  GapSplitModal, GapVerifyModal, RelatedGapModal,
} from '../components/GapInvestigationModals'
import {
  analyzeProjectGaps, analyzeProjectPaper, approveGapProposal, cancelResearchExecution, compareProjectPapers,
  createConversation, createGeneralConversation, deleteProjectPaper,
  discardGap, editGapDirectly, finalizeGap, getGapDetail, getMessages, getResearchCapabilities,
  investigateGap, listConversations, listGeneralConversations, listProjectGaps, listProjectPapers,
  listProjectReports, proposeGapEdit, proposeGapSplit, proposeRelatedGap, reopenGap,
  restoreGap, saveResearchNote, streamResearchChat, syncProject, syncProjectGaps,
  updateConversation, uploadProjectPaper, verifyGapInteractive,
} from '../services/researchWorkspaceService'
import { startGapDevelopment } from '../services/gapDevelopmentService'
import { notifyTokenUsageUpdated } from '../services/usageService'
import {
  assessGapsForScope,
  buildProjectConversationPayload,
  buildResearchChatPayload,
  cancelExecutionServerFirst,
  createProjectConversationOrThrow,
  filterPapersForScope,
  projectConversationMatchesDraft,
  restoreConversationWebSearch,
  restoreProjectConversationConfig,
} from '../utils/projectConversation'

const PROJECT_GAP_CONFIG = {
  gap_discovery: { enabled: true, dimensions: ['architectural', 'algorithmic', 'methodological', 'dataset', 'evaluation', 'scalability', 'security', 'explainability', 'application', 'theoretical', 'integration', 'reproducibility'], selection_mode: 'all' },
  multi_dimensional_investigation: { enabled: true, strategy: 'automatic', combinations: [] },
  minimum_gap_target: 4,
}

function openProjectDb() {
  return new Promise((resolve, reject) => {
    const request = window.indexedDB.open('topicdoc-project-library', 1)
    request.onupgradeneeded = () => {
      const db = request.result
      if (!db.objectStoreNames.contains('papers')) {
        const store = db.createObjectStore('papers', { keyPath: 'id' })
        store.createIndex('projectId', 'projectId', { unique: false })
      }
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

async function savePaperFile(projectId, file, serverPaperId = null) {
  const db = await openProjectDb()
  const record = { id: `${projectId}:${file.name}:${file.lastModified}:${file.size}`, projectId, name: file.name, type: file.type, lastModified: file.lastModified, blob: file, serverPaperId }
  await new Promise((resolve, reject) => {
    const request = db.transaction('papers', 'readwrite').objectStore('papers').put(record)
    request.onsuccess = resolve
    request.onerror = () => reject(request.error)
  })
  db.close()
  return { id: record.id, file }
}

async function readProjectPapers(projectId) {
  const db = await openProjectDb()
  const rows = await new Promise((resolve, reject) => {
    const request = db.transaction('papers', 'readonly').objectStore('papers').index('projectId').getAll(projectId)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
  db.close()
  return rows.map((row) => ({ id: row.id, serverPaperId: row.serverPaperId || null, file: new File([row.blob], row.name, { type: row.type || 'application/pdf', lastModified: row.lastModified }), analysis: null }))
}

function removeSavedPaper(id) {
  return openProjectDb().then((db) => new Promise((resolve, reject) => {
    const request = db.transaction('papers', 'readwrite').objectStore('papers').delete(id)
    request.onsuccess = () => { db.close(); resolve() }
    request.onerror = () => { db.close(); reject(request.error) }
  }))
}

// Which supervisor and model answered, shown only as a tooltip.
function answeredBy(rawMetadata) {
  const metadata = rawMetadata || {}
  const model = metadata.selected_provider && metadata.selected_model
    ? `${metadata.selected_provider} · ${metadata.selected_model}`
    : metadata.selected_provider
  return [metadata.selected_supervisor, metadata.selected_specialist, model].filter(Boolean).join(' / ') || undefined
}

function mapSavedMessage(message) {
  return {
    role: message.role,
    content: message.content,
    id: message.id,
    sources: message.metadata?.sources || [],
    metadata: message.metadata || {},
  }
}

export default function ProjectWorkspace() {
  const { projectId, conversationId: routeConversationId } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const { projects, setOpenChatTitle, openMobileMenu } = useOutletContext()
  const isGeneralRoute = !projectId
  const project = projects.find((item) => item.id === projectId)
  const fileInput = useRef(null)
  const uploadingIds = useRef(new Set())
  const [papers, setPapers] = useState([])
  // The project whose saved papers have finished loading (papers from the
  // research chat's "Add to project" are added only after that, so they are
  // checked against the project's own papers).
  const [papersReadyFor, setPapersReadyFor] = useState(null)
  const [selectedPaperId, setSelectedPaperId] = useState(null)
  const [selectedPaperIds, setSelectedPaperIds] = useState([])
  // Which project page fills the centre: the chat, or the papers, gaps or summaries.
  const [activeTab, setActiveTab] = useState('chat')
  const [selectedGapIndex, setSelectedGapIndex] = useState(0)
  const [chatInput, setChatInput] = useState('')
  const [chatMessages, setChatMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [report, setReport] = useState(null)
  const [reportKind, setReportKind] = useState('')
  const [webSearch, setWebSearch] = useState(false)
  const [webSearchAvailable, setWebSearchAvailable] = useState(true)
  const [scope, setScope] = useState(isGeneralRoute ? 'general' : 'project')
  const [savedNote, setSavedNote] = useState(false)
  const [projectConversationId, setProjectConversationId] = useState(null)
  const [projectConversations, setProjectConversations] = useState([])
  const [generalConversationId, setGeneralConversationId] = useState(null)
  const [generalConversations, setGeneralConversations] = useState([])
  const [conversationConfigWarning, setConversationConfigWarning] = useState('')
  const [streamingStatus, setStreamingStatus] = useState('')
  const [executionId, setExecutionId] = useState(null)
  const [analyzingPaperIds, setAnalyzingPaperIds] = useState([])
  const [showJumpToLatest, setShowJumpToLatest] = useState(false)
  const [persistedGaps, setPersistedGaps] = useState([])
  const [activeGapDetail, setActiveGapDetail] = useState(null)
  const [inspectedGapDetail, setInspectedGapDetail] = useState(null)
  const [gapBusy, setGapBusy] = useState(false)
  const [gapBannerNotice, setGapBannerNotice] = useState('')
  const [gapModal, setGapModal] = useState({ type: null, gap: null })
  const chatAbort = useRef(null)
  const conversationLoad = useRef(null)
  const chatSession = useRef(null)
  const sendingRef = useRef(false)
  const forceNewConversation = useRef(Boolean(location.state?.forceNewConversation))
  const chatHistoryRef = useRef(null)
  const chatNearBottom = useRef(true)
  const [activeRoute, setActiveRoute] = useState(null)

  const isGeneralScope = scope === 'general'
  const conversations = isGeneralScope ? generalConversations : projectConversations
  const conversationId = isGeneralScope ? generalConversationId : projectConversationId

  useEffect(() => {
    let active = true
    getResearchCapabilities()
      .then((caps) => {
        if (active && typeof caps?.web_search_enabled === 'boolean') {
          setWebSearchAvailable(caps.web_search_enabled)
        }
      })
      .catch(() => {})
    return () => { active = false }
  }, [])

  useEffect(() => {
    let active = true
    async function initializeWorkspace() {
      try {
        if (location.state?.forceNewConversation) forceNewConversation.current = true
        setChatMessages([])
        setProjectConversations([])
        setProjectConversationId(null)
        setGeneralConversations([])
        setGeneralConversationId(null)
        setReport(null)
        setReportKind('')
        setError('')

        const generalPage = await listGeneralConversations().catch(() => ({ items: [] }))
        if (!active) return

        if (isGeneralRoute) {
          let activeConversation = generalPage.items.find((item) => item.id === routeConversationId) || generalPage.items[0]
          if (!activeConversation) activeConversation = await createGeneralConversation('General assistant')
          if (!active) return
          const generalList = generalPage.items.some((item) => item.id === activeConversation.id)
            ? generalPage.items
            : [activeConversation, ...generalPage.items]
          setPapers([])
          setGeneralConversations(generalList)
          setGeneralConversationId(activeConversation.id)
          setScope('general')
          setSelectedPaperIds([])
          setWebSearch(restoreConversationWebSearch(activeConversation))
          setConversationConfigWarning('')
          navigate(`/assistant/${activeConversation.id}`, { replace: true, state: null })
          const messagePage = await getMessages(activeConversation.id)
          if (active) setChatMessages(messagePage.items.map(mapSavedMessage))
          return
        }

        const localPapers = await readProjectPapers(projectId)
        if (!active) return
        setPapers(localPapers.map((paper) => ({ ...paper, uploadStatus: paper.serverPaperId ? 'ready' : 'queued', uploadProgress: paper.serverPaperId ? 100 : 0, uploadError: '' })))
        if (localPapers[0]) {
          setSelectedPaperId(localPapers[0].id)
          setSelectedPaperIds([localPapers[0].id])
        }
        await syncProject(project)
        const serverPage = await listProjectPapers(projectId)
        const serverByExternal = new Map(serverPage.items.map((paper) => [paper.external_id, paper]))
        const synchronized = await Promise.all(localPapers.map(async (paper) => {
          try {
            let serverPaper = serverByExternal.get(paper.id)
            if (!serverPaper) serverPaper = await uploadProjectPaper(projectId, paper.file, paper.id)
            await savePaperFile(projectId, paper.file, serverPaper.id)
            return { ...paper, serverPaperId: serverPaper.id, analysis: paper.analysis, uploadStatus: 'ready', uploadProgress: 100, uploadError: '' }
          } catch (uploadError) {
            return { ...paper, uploadStatus: 'failed', uploadError: uploadError.message || 'Upload failed. Retry this PDF.' }
          }
        }))
        if (!active) return
        const [reportPage, gapPage] = await Promise.all([
          listProjectReports(projectId, 'paper_analysis').catch(() => ({ items: [] })),
          listProjectReports(projectId, 'research_gap').catch(() => ({ items: [] })),
        ])
        const savedReports = new Map(reportPage.items.map((item) => [item.result?.metadata?.analysis_id, item.result?.analysis]))
        const latestGap = gapPage.items[0]?.result
        if (latestGap) { setReport(latestGap); setReportKind('Research Gaps') }

        const gapListRes = await listProjectGaps(projectId, { include_discarded: true }).catch(() => ({ items: [] }))
        let serverGaps = gapListRes.items || []
        if (!serverGaps.length && latestGap) {
          const latestReportData = latestGap?.report ?? latestGap
          const rawGaps = latestReportData?.potential_research_gaps ?? latestReportData?.research_gaps ?? []
          if (Array.isArray(rawGaps) && rawGaps.length) {
            const syncRes = await syncProjectGaps(projectId, rawGaps.map((g, idx) => ({
              external_gap_key: g.gap_id || `GAP-${idx + 1}`,
              source_gap_report_id: latestGap?.metadata?.analysis_id || latestGap?.report_id || null,
              title: g.gap_title || g.title || `Research gap ${idx + 1}`,
              description: g.gap_description || g.description || g.why_it_matters || '',
              research_question: g.research_question || '',
              primary_dimension: g.primary_dimension || 'general',
              gap_origin: g.gap_origin || 'discovered',
              confidence: g.confidence || 'medium',
              why_it_matters: g.why_it_matters || '',
              originating_papers: g.supporting_papers || [],
              source_paper_ids: latestGap?.source_paper_ids || [],
              evidence_summary: g.evidence || [],
            }))).catch(() => ({ items: [] }))
            serverGaps = syncRes.items || []
          }
        }
        if (!active) return
        setPersistedGaps(serverGaps)
        const synchronizedPapers = synchronized.map((paper) => {
          const serverPaper = serverPage.items.find((item) => item.id === paper.serverPaperId)
          return { ...paper, analysis: serverPaper?.analysis_id ? savedReports.get(serverPaper.analysis_id) || null : null, analysisId: serverPaper?.analysis_id || null, uploadedAt: serverPaper?.created_at || null }
        })
        const knownServerIds = new Set(synchronizedPapers.map((paper) => paper.serverPaperId).filter(Boolean))
        const serverOnlyPapers = serverPage.items.filter((paper) => !knownServerIds.has(paper.id)).map((paper) => ({
          id: paper.external_id || paper.id,
          serverPaperId: paper.id,
          file: { name: paper.filename, size: paper.file_size, type: 'application/pdf' },
          analysis: paper.analysis_id ? savedReports.get(paper.analysis_id) || null : null,
          analysisId: paper.analysis_id || null,
          uploadedAt: paper.created_at || null,
          uploadStatus: 'ready', uploadProgress: 100, uploadError: '',
        }))
        const allPapers = [...synchronizedPapers, ...serverOnlyPapers]
        setPapers(allPapers)
        setPapersReadyFor(projectId)
        if (!localPapers.length && serverOnlyPapers[0]) {
          setSelectedPaperId(serverOnlyPapers[0].id)
          setSelectedPaperIds([serverOnlyPapers[0].id])
        }

        const conversationPage = await listConversations(projectId)
        let activeProjectConversation = conversationPage.items[0]
        if (!activeProjectConversation) {
          activeProjectConversation = await createProjectConversationOrThrow(createConversation, projectId, { title: `${project.name} research`, scope: 'project', papers: synchronizedPapers })
        }
        const refreshed = await listConversations(projectId)
        if (!active) return
        setProjectConversations(refreshed.items)
        setProjectConversationId(activeProjectConversation.id)
        setGeneralConversations(generalPage.items || [])
        setGeneralConversationId(generalPage.items?.[0]?.id || null)

        const config = restoreProjectConversationConfig(activeProjectConversation, allPapers)
        const initialScope = location.state?.scopeDraft || config.scope
        setScope(initialScope)
        setSelectedPaperIds(config.selectedPaperIds)

        if (initialScope === 'general') {
          let activeGeneral = generalPage.items?.[0]
          if (!activeGeneral) activeGeneral = await createGeneralConversation('General assistant')
          if (!active) return
          setGeneralConversations(generalPage.items.some((item) => item.id === activeGeneral.id) ? generalPage.items : [activeGeneral, ...generalPage.items])
          setGeneralConversationId(activeGeneral.id)
          setWebSearch(restoreConversationWebSearch(activeGeneral))
          setConversationConfigWarning('')
          const messagePage = await getMessages(activeGeneral.id)
          if (active) setChatMessages(messagePage.items.map(mapSavedMessage))
        } else {
          setWebSearch(restoreConversationWebSearch(activeProjectConversation))
          setConversationConfigWarning(config.missingSelectedPaperIds.length ? 'Some papers saved to this conversation are no longer available in this project.' : '')
          if (activeProjectConversation.research_gap_id) {
            const detail = await getGapDetail(activeProjectConversation.research_gap_id).catch(() => null)
            if (active && detail) setActiveGapDetail(detail)
          } else {
            setActiveGapDetail(null)
          }
          const messagePage = await getMessages(activeProjectConversation.id)
          if (active) setChatMessages(messagePage.items.map(mapSavedMessage))
        }
      } catch (initializationError) {
        if (active) {
          const message = initializationError.message || 'Could not synchronize this project with the research server.'
          setPapers((items) => items.map((paper) => paper.serverPaperId ? paper : { ...paper, uploadStatus: 'failed', uploadError: message }))
          setError(message)
        }
      }
    }
    if (isGeneralRoute || project) initializeWorkspace()
    return () => { active = false }
  }, [projectId, project, isGeneralRoute, routeConversationId, location.state?.scopeDraft, location.state?.forceNewConversation, navigate])

  useEffect(() => () => {
    chatAbort.current?.abort()
    const session = chatSession.current
    if (session?.executionId) cancelResearchExecution(session.conversationId, session.executionId).catch(() => {})
  }, [])

  useEffect(() => {
    if (chatNearBottom.current) {
      const node = document.getElementById('research-chat-end')
      node?.scrollIntoView({ behavior: 'smooth', block: 'end' })
      setShowJumpToLatest(false)
    } else setShowJumpToLatest(true)
  }, [chatMessages])

  const activeConversation = conversations.find((item) => item.id === conversationId)

  useEffect(() => {
    if (isGeneralScope && activeConversation) {
      setOpenChatTitle?.({ id: activeConversation.id, title: activeConversation.title })
    }
  }, [isGeneralScope, activeConversation, setOpenChatTitle])

  // Papers handed over from the research chat ("Add to project" on a paper card).
  useEffect(() => {
    if (!projectId || papersReadyFor !== projectId) return
    const target = `project:${projectId}`
    const handed = handedOffPapers(target)
    clearHandedOffPapers(target)
    if (handed.length) void addPapers(handed)
    // addPapers reads the papers loaded in this same render; run once per load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [papersReadyFor, projectId])

  const hasConversationDraftChanges = (() => {
    try {
      if (forceNewConversation.current) return true
      if (isGeneralScope) return Boolean(activeConversation && activeConversation.scope !== 'general')
      return Boolean(
        activeConversation && !projectConversationMatchesDraft(
          activeConversation,
          buildProjectConversationPayload({ title: activeConversation.title, scope, selectedPaperIds, papers, webSearchEnabled: webSearch }),
        ),
      )
    } catch { return true }
  })()

  const allGaps = useMemo(() => {
    const reportData = report?.report ?? report
    const possible = reportData?.potential_research_gaps ?? reportData?.research_gaps ?? reportData?.gaps
    return Array.isArray(possible) ? possible : []
  }, [report])

  const visiblePapers = useMemo(
    () => filterPapersForScope(papers, scope, selectedPaperIds),
    [papers, scope, selectedPaperIds],
  )
  const gapAssessment = useMemo(
    () => assessGapsForScope(allGaps, scope, visiblePapers, report),
    [allGaps, scope, visiblePapers, report],
  )
  const { visibleGaps, discardedGaps } = useMemo(() => {
    if (isGeneralScope) return { visibleGaps: [], discardedGaps: [] }
    if (!persistedGaps.length) {
      return { visibleGaps: gapAssessment.gaps, discardedGaps: [] }
    }
    const allowedServerIds = new Set(visiblePapers.map((p) => p.serverPaperId).filter(Boolean))
    const allowedNames = new Set(visiblePapers.map((p) => String(p.file?.name || '').toLowerCase()).filter(Boolean))
    const matchesScope = (gap) => {
      if (scope !== 'selected') return true
      const gapPaperIds = Array.isArray(gap.source_paper_ids) ? gap.source_paper_ids : []
      if (gapPaperIds.length > 0) return gapPaperIds.some((id) => allowedServerIds.has(id))
      const names = (gap.originating_papers || []).map((n) => String(n).toLowerCase())
      return names.some((n) => allowedNames.has(n))
    }
    const scoped = persistedGaps.filter(matchesScope)
    return {
      visibleGaps: scoped.filter((g) => !g.is_discarded && g.status !== 'discarded'),
      discardedGaps: scoped.filter((g) => g.is_discarded || g.status === 'discarded'),
    }
  }, [isGeneralScope, persistedGaps, gapAssessment.gaps, visiblePapers, scope])

  const gapAttributionMissing = !persistedGaps.length && gapAssessment.attributionMissing
  const selectedPaper = visiblePapers.find((paper) => paper.id === selectedPaperId) || visiblePapers[0] || null
  const activeGap = useMemo(() => {
    if (isGeneralScope) return null
    if (activeGapDetail && activeConversation?.research_gap_id === activeGapDetail.id) return activeGapDetail
    if (activeConversation?.research_gap_id) {
      return persistedGaps.find((g) => g.id === activeConversation.research_gap_id) || activeGapDetail
    }
    return null
  }, [isGeneralScope, activeGapDetail, activeConversation, persistedGaps])

  if (!isGeneralRoute && !project) {
    return (
      <div className="research-shell ws-shell flex min-h-[70vh] items-center justify-center p-8 text-center">
        <div>
          <FolderOpen size={34} className="mx-auto ws-subtle-text" />
          <h1 className="mt-4 text-xl font-semibold ws-title">Project not found</h1>
          <p className="mt-2 text-sm ws-muted">This project may have been removed from this browser.</p>
          <Link to="/" className="ws-btn-primary mt-5 inline-flex px-4 py-2 text-sm">
            Back to Knowledge Base Search
          </Link>
        </div>
      </div>
    )
  }

  async function loadConversationMessages(nextId, fallbackWebSearch = false) {
    const token = Symbol(nextId)
    conversationLoad.current = token
    setChatMessages([])
    setError('')
    try {
      const page = await getMessages(nextId)
      if (conversationLoad.current === token) {
        setChatMessages(page.items.map(mapSavedMessage))
      }
    } catch (conversationError) {
      if (conversationLoad.current === token) {
        setError(conversationError.message || 'Could not load this conversation.')
        setWebSearch(fallbackWebSearch)
      }
    }
  }

  async function changeScope(nextScope) {
    if (nextScope === scope) return
    stopChatForNavigation()
    if (nextScope !== 'general' && isGeneralRoute) {
      if (!projects.length) {
        setError('Create a project before starting a project-scoped conversation.')
        return
      }
      navigate(`/projects/${projects[0].id}`, { state: { scopeDraft: nextScope, forceNewConversation: true } })
      return
    }

    setScope(nextScope)
    setError('')

    if (nextScope === 'general') {
      setConversationConfigWarning('')
      let target = generalConversations.find((item) => item.id === generalConversationId) || generalConversations[0]
      if (!target) {
        try {
          const list = await listGeneralConversations()
          if (list.items.length) {
            target = list.items[0]
            setGeneralConversations(list.items)
          } else {
            target = await createGeneralConversation('General assistant', { webSearchEnabled: false })
            setGeneralConversations([target])
          }
          setGeneralConversationId(target.id)
        } catch (err) {
          setError(err.message || 'Could not load general conversations.')
          return
        }
      }
      setWebSearch(restoreConversationWebSearch(target))
      await loadConversationMessages(target.id, restoreConversationWebSearch(target))
      return
    }

    if (scope === 'general') {
      const target = projectConversations.find((item) => item.id === projectConversationId) || projectConversations[0]
      if (target) {
        setProjectConversationId(target.id)
        const config = restoreProjectConversationConfig(target, papers)
        if (nextScope === 'project' && config.scope === 'project') {
          setSelectedPaperIds(config.selectedPaperIds)
          setWebSearch(restoreConversationWebSearch(target))
          await loadConversationMessages(target.id, restoreConversationWebSearch(target))
        } else if (nextScope === 'selected' && config.scope === 'selected') {
          setSelectedPaperIds(config.selectedPaperIds)
          setWebSearch(restoreConversationWebSearch(target))
          await loadConversationMessages(target.id, restoreConversationWebSearch(target))
        } else {
          forceNewConversation.current = true
          setChatMessages([])
          setWebSearch(false)
        }
      } else {
        forceNewConversation.current = true
        setChatMessages([])
        setWebSearch(false)
      }
    }
  }

  async function toggleWebSearch() {
    if (!webSearchAvailable || loading) return
    const nextValue = !webSearch
    setWebSearch(nextValue)
    setError('')

    if (conversationId && !hasConversationDraftChanges) {
      try {
        const updated = await updateConversation(conversationId, { web_search_enabled: nextValue })
        const updateList = (items) =>
          items.map((item) => (item.id === conversationId ? { ...item, web_search_enabled: Boolean(updated.web_search_enabled) } : item))
        if (isGeneralScope) setGeneralConversations(updateList)
        else setProjectConversations(updateList)
      } catch (err) {
        setWebSearch(!nextValue)
        setError(err.message || 'Could not update Web Search preference.')
      }
    }
  }

  function togglePaperSelection(paperId) {
    setSelectedPaperIds((ids) => (ids.includes(paperId) ? ids.filter((id) => id !== paperId) : [...ids, paperId]))
  }

  async function addPapers(fileList) {
    const added = Array.from(fileList || []).filter((file) => file.name.toLowerCase().endsWith('.pdf') && file.size <= 50 * 1024 * 1024)
    if (!added.length) { setError('Choose a PDF file under 50 MB.'); return }
    const retryPapers = added.map((file) => papers.find((paper) => paper.file.name === file.name && paper.file.size === file.size && paper.uploadStatus === 'failed')).filter(Boolean)
    const newPapers = added.filter((file) => !papers.some((paper) => paper.file.name === file.name && paper.file.size === file.size)).map((file) => ({ id: `${projectId}:${file.name}:${file.lastModified}:${file.size}`, file, analysis: null, serverPaperId: null, uploadStatus: 'queued', uploadProgress: 0, uploadError: '' }))
    setPapers((items) => [...items, ...newPapers])
    if (!selectedPaperId && newPapers[0]) setSelectedPaperId(newPapers[0].id)
    setError('')
    await Promise.all([...newPapers, ...retryPapers].map(uploadPaper))
  }

  async function uploadPaper(paper) {
    if (uploadingIds.current.has(paper.id)) return false
    uploadingIds.current.add(paper.id)
    setError('')
    setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, uploadStatus: 'uploading', uploadProgress: 0, uploadError: '' } : item))
    try {
      await syncProject(project)
      await savePaperFile(projectId, paper.file, paper.serverPaperId || null)
      const remote = await uploadProjectPaper(projectId, paper.file, paper.id, (uploadProgress) => {
        setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, uploadProgress } : item))
      })
      if (!remote?.id) throw new Error('Upload completed without a paper ID. Retry the upload.')
      await savePaperFile(projectId, paper.file, remote.id)
      const serverPage = await listProjectPapers(projectId)
      const confirmed = serverPage.items.find((item) => item.id === remote.id)
      if (!confirmed) throw new Error('The server did not confirm this PDF in the project. Retry the upload.')
      setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, serverPaperId: confirmed.id, uploadStatus: 'ready', uploadProgress: 100, uploadError: '' } : item))
      return true
    } catch (uploadError) {
      const message = uploadError.message || 'Could not upload this PDF. Your browser copy remains saved.'
      setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, uploadStatus: 'failed', uploadError: message } : item))
      setError(message)
      return false
    } finally {
      uploadingIds.current.delete(paper.id)
    }
  }

  async function removePaper(paper) {
    try {
      if (paper.serverPaperId) await deleteProjectPaper(projectId, paper.serverPaperId)
      await removeSavedPaper(paper.id)
      setPapers((items) => items.filter((item) => item.id !== paper.id))
      setSelectedPaperIds((ids) => ids.filter((id) => id !== paper.id))
      if (selectedPaperId === paper.id) setSelectedPaperId(null)
      setError('')
    } catch (removeError) {
      setError(removeError.message || 'Could not remove this paper from the project.')
    }
  }

  async function analyzePaper(paper) {
    if (!paper.serverPaperId || analyzingPaperIds.includes(paper.id)) return
    if (paper.analysis) { setSelectedPaperId(paper.id); setActiveTab('summaries'); return }
    setAnalyzingPaperIds((ids) => [...ids, paper.id]); setError('')
    try {
      const response = await analyzeProjectPaper(projectId, paper.serverPaperId)
      setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, analysis: response.analysis, analysisId: response.metadata?.analysis_id, analysisStatus: 'complete' } : item))
      // Show the new summary if the user started it from the papers list; never pull them out of the chat.
      setSelectedPaperId(paper.id); setReportKind('Paper Analysis'); setActiveTab((view) => (view === 'papers' ? 'summaries' : view))
    } catch (analysisError) {
      setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, analysisStatus: 'failed' } : item))
      setError(analysisError.message || 'Paper analysis failed.')
    } finally { setAnalyzingPaperIds((ids) => ids.filter((id) => id !== paper.id)) }
  }

  async function runAction(action, question = '') {
    if (!visiblePapers.length || loading || isGeneralScope) return
    if (action === 'cross' && visiblePapers.length < 2) {
      setError('Add at least two papers for cross-paper analysis.')
      return
    }
    const targetPapers = selectedPaperIds.length ? papers.filter((paper) => selectedPaperIds.includes(paper.id)) : visiblePapers
    setLoading(true); setError('')
    // Show the request in the chat at once, so a long analysis is not silent.
    if (question) setChatMessages((items) => [...items, { role: 'user', content: question }, { role: 'assistant', content: '', status: 'Working on it… this can take a minute or two.', pending: true }])
    const settle = (content) => setChatMessages((items) => items.map((item) => item.pending ? { role: 'assistant', content } : item))
    try {
      let resultData
      let kind
      if (action === 'paper') {
        const target = selectedPaper || visiblePapers[0]
        if (!target.serverPaperId) throw new Error('Wait for this PDF to finish uploading before analyzing it.')
        const response = await analyzeProjectPaper(projectId, target.serverPaperId)
        resultData = { report_id: response.metadata?.analysis_id, report: response.analysis }
        setPapers((items) => items.map((paper) => paper.id === target.id ? { ...paper, analysis: response.analysis } : paper))
        kind = 'Paper Analysis'
      } else if (action === 'gaps') {
        if (targetPapers.some((paper) => !paper.serverPaperId)) throw new Error('Wait for selected PDFs to finish uploading before analyzing them.')
        const response = await analyzeProjectGaps(projectId, targetPapers.map((paper) => paper.serverPaperId), PROJECT_GAP_CONFIG)
        if (response.status === 'partial_success') {
          setError(response.error?.message || 'Paper analysis is saved. Retry gap discovery to continue.')
          resultData = response.paper_analysis
          kind = 'Paper Analysis · gap discovery can be retried'
        } else {
          resultData = response.gap_analysis || { report_id: response.gap_report_id, report: response.gap_analysis?.report }
          kind = 'Research Gaps'
          if (Array.isArray(response.persisted_gaps) && response.persisted_gaps.length) {
            setPersistedGaps(response.persisted_gaps)
          } else {
            listProjectGaps(projectId, { include_discarded: true }).then((r) => setPersistedGaps(r.items || [])).catch(() => {})
          }
        }
      } else {
        if (targetPapers.some((paper) => !paper.serverPaperId)) throw new Error('Wait for selected PDFs to finish uploading before comparing them.')
        const response = await compareProjectPapers(projectId, targetPapers.map((paper) => paper.serverPaperId))
        resultData = { report_id: response.metadata?.analysis_id, report: response.report }
        kind = 'Cross Paper Comparison'
      }
      setReport(resultData); setReportKind(kind)
      if (question) settle(kind === 'Research Gaps'
        ? `Done. I looked for research gaps across ${targetPapers.length} paper${targetPapers.length === 1 ? '' : 's'}. Open the Gaps tab above to see them and pick one, or ask me which to start with.`
        : `Done: ${kind} for ${targetPapers.length} paper${targetPapers.length === 1 ? '' : 's'}. Open the Summaries tab above to read it.`)
    } catch (requestError) {
      setError(requestError.message || 'The project analysis could not be completed.')
      if (question) settle(requestError.message || 'The analysis could not be completed.')
    } finally { setLoading(false) }
  }

  async function refreshProjectGapsAndDetail(targetGapId = null) {
    if (!projectId) return
    const listRes = await listProjectGaps(projectId, { include_discarded: true }).catch(() => ({ items: [] }))
    if (Array.isArray(listRes.items)) setPersistedGaps(listRes.items)
    if (targetGapId) {
      const detail = await getGapDetail(targetGapId).catch(() => null)
      if (detail) {
        if (activeGapDetail?.id === detail.id) setActiveGapDetail(detail)
        setInspectedGapDetail(detail)
      }
    }
  }

  async function handleInvestigateGap(gap) {
    if (!gap?.id || gapBusy) return
    stopChatForNavigation()
    setGapBusy(true)
    setError('')
    setGapBannerNotice('')
    try {
      const res = await investigateGap(gap.id, { web_search_enabled: webSearch })
      const conv = res.conversation
      const gapDetail = res.gap
      setScope('project')
      setActiveGapDetail(gapDetail)
      setInspectedGapDetail(gapDetail)
      setProjectConversations((items) => [conv, ...items.filter((item) => item.id !== conv.id)])
      setProjectConversationId(conv.id)
      setWebSearch(restoreConversationWebSearch(conv))
      setConversationConfigWarning('')
      await loadConversationMessages(conv.id, restoreConversationWebSearch(conv))
      await refreshProjectGapsAndDetail(gap.id)
      setActiveTab('chat')
      setGapBannerNotice(`Now working on “${gapDetail.title}”. Follow the suggested steps below each answer.`)
    } catch (err) {
      setError(err.message || 'Could not start gap investigation.')
    } finally {
      setGapBusy(false)
    }
  }

  async function returnToProjectChat() {
    stopChatForNavigation()
    setActiveGapDetail(null)
    setGapBannerNotice('')
    const nonGapConv = projectConversations.find((c) => !c.research_gap_id)
    if (nonGapConv) {
      await switchConversation(nonGapConv.id)
      return
    }
    try {
      const created = await createProjectConversationOrThrow(createConversation, projectId, {
        title: `${project.name} research`,
        scope: 'project',
        selectedPaperIds: [],
        papers,
        webSearchEnabled: webSearch,
      })
      const page = await listConversations(projectId)
      setProjectConversations(page.items)
      setProjectConversationId(created.id)
      setChatMessages([])
    } catch (err) {
      setError(err.message || 'Could not return to project chat.')
    }
  }

  async function handleGapAction(action, gap) {
    if (action === 'create_related') {
      setGapModal({ type: 'related', gap: gap || activeGap || null })
      return
    }
    if (!gap?.id) return
    if (action === 'write_paper') {
      // A paper is written from the gap's locked (approved) version, like development.
      if (!gap.development_eligible || !gap.approved_snapshot_id) {
        const detail = await getGapDetail(gap.id).catch(() => gap)
        setInspectedGapDetail(detail)
        setGapBannerNotice(
          gap.development_eligibility_reason ||
            'Confirm this gap first: a paper is written from its locked version.',
        )
        setGapModal({ type: 'finalize', gap: detail || gap })
        return
      }
      setGapModal({ type: 'write_paper', gap })
      return
    }
    if (['verify', 'edit', 'split', 'discard', 'finalize'].includes(action)) {
      if (action === 'finalize') {
        const detail = await getGapDetail(gap.id).catch(() => gap)
        setInspectedGapDetail(detail)
      }
      setGapModal({ type: action, gap })
      return
    }
    setGapBusy(true)
    setError('')
    try {
      if (action === 'reopen') {
        await reopenGap(gap.id, { reason: 'Reopened investigation from Gap Dashboard' })
        setGapBannerNotice('Gap reopened. You can keep refining it.')
      } else if (action === 'restore') {
        await restoreGap(gap.id, { reason: 'Restored from discarded gaps' })
        setGapBannerNotice('Gap restored.')
      } else if (action === 'develop') {
        if (!gap.development_eligible || !gap.approved_snapshot_id) {
          const detail = await getGapDetail(gap.id).catch(() => gap)
          setInspectedGapDetail(detail)
          setGapBannerNotice(
            gap.development_eligibility_reason ||
              'This gap is confirmed but its locked version is missing. Finish confirming it to continue.',
          )
          setGapModal({ type: 'finalize', gap: detail || gap })
          return
        }
        const started = await startGapDevelopment(gap.id)
        const targetWsId = started?.workspace?.id
        if (targetWsId) {
          navigate(`/projects/${encodeURIComponent(projectId)}/development/${encodeURIComponent(targetWsId)}`)
          return
        }
      }
      await refreshProjectGapsAndDetail(gap.id)
    } catch (err) {
      setError(err.message || `Could not perform '${action}' on gap.`)
    } finally {
      setGapBusy(false)
    }
  }

  async function sendDirectPrompt(promptText) {
    if (!promptText || loading) return
    setChatInput(promptText)
    await sendQuestion({ preventDefault: () => {} }, promptText)
  }

  async function sendQuestion(event, overrideText = null) {
    event.preventDefault()
    const question = (overrideText ?? chatInput).trim()
    if (!question || loading || sendingRef.current) return
    sendingRef.current = true
    let conversation = conversations.find((item) => item.id === conversationId)
    let chatConversationId = conversationId
    let creationPayload
    try {
      if (isGeneralScope) {
        if (forceNewConversation.current || !conversation || conversation.scope !== 'general') {
          conversation = await createGeneralConversation('General assistant', { webSearchEnabled: webSearch })
          setGeneralConversations((items) => [conversation, ...items.filter((item) => item.id !== conversation.id)])
          setGeneralConversationId(conversation.id)
          chatConversationId = conversation.id
          if (isGeneralRoute) navigate(`/assistant/${conversation.id}`, { replace: true, state: null })
          setChatMessages([])
        }
      } else {
        creationPayload = buildProjectConversationPayload({ title: `${project.name} research`, scope, selectedPaperIds, papers, webSearchEnabled: webSearch })
        if (forceNewConversation.current || !projectConversationMatchesDraft(conversation, creationPayload)) {
          conversation = await createProjectConversationOrThrow(createConversation, projectId, { title: creationPayload.title, scope, selectedPaperIds, papers, webSearchEnabled: webSearch })
        }
      }
      if (conversation && chatConversationId !== conversation.id) {
        chatConversationId = conversation.id
        if (isGeneralScope) {
          setGeneralConversations((items) => [conversation, ...items.filter((item) => item.id !== conversation.id)])
          setGeneralConversationId(conversation.id)
          if (isGeneralRoute) navigate(`/assistant/${conversation.id}`, { replace: true, state: null })
        } else {
          setProjectConversations((items) => [conversation, ...items.filter((item) => item.id !== conversation.id)])
          setProjectConversationId(conversation.id)
        }
        setChatMessages([]); setConversationConfigWarning('')
      }
      if (!chatConversationId) {
        sendingRef.current = false
        setError('The research conversation is still being created. Try again shortly.')
        return
      }
      forceNewConversation.current = false
    } catch (conversationError) {
      sendingRef.current = false
      setError(conversationError.message || 'Could not create a conversation with this paper selection.')
      return
    }
    const nowMs = () => (typeof performance !== 'undefined' && typeof performance.now === 'function' ? performance.now() : Date.now())
    const sendClickedAt = nowMs()
    setChatInput('')
    const messageKey = window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`
    setChatMessages((items) => [...items, { role: 'user', id: messageKey, content: question }, { role: 'assistant', id: `pending-${messageKey}`, content: '', status: '', sources: [] }])
    setLoading(true); setError(''); setStreamingStatus(''); setActiveRoute(null)
    const controller = new AbortController()
    const sessionToken = Symbol(chatConversationId)
    chatSession.current = {
      token: sessionToken,
      conversationId: chatConversationId,
      executionId: null,
      cancelledByUser: false,
      completed: false,
      route: null,
      timing: {
        sendClickedAt,
        requestInitiatedMs: null,
        firstSseEventMs: null,
        firstVisibleTokenMs: null,
        completedMs: null,
      },
    }
    chatAbort.current = controller
    try {
      chatSession.current.timing.requestInitiatedMs = Math.round((nowMs() - sendClickedAt) * 100) / 100
      await streamResearchChat(chatConversationId, buildResearchChatPayload({ message: question, clientMessageId: messageKey, webSearchEnabled: webSearch }), (streamEvent, data) => {
        if (chatSession.current?.token !== sessionToken) return
        if (chatSession.current.timing.firstSseEventMs === null) {
          chatSession.current.timing.firstSseEventMs = Math.round((nowMs() - sendClickedAt) * 100) / 100
        }
        const nextRoute = data?.route || chatSession.current.route
        if (nextRoute && chatSession.current.route !== nextRoute) {
          chatSession.current.route = nextRoute
          setActiveRoute(nextRoute)
        }
        if (streamEvent === 'message_start') {
          chatSession.current.executionId = data.execution_id
          setExecutionId(data.execution_id)
          if (nextRoute === 'direct_llm') setStreamingStatus('Typing…')
          else if (nextRoute === 'instant') setStreamingStatus('')
        }
        const isOrdinaryChat = nextRoute === 'instant' || nextRoute === 'direct_llm'
        if (streamEvent === 'agent_status' || streamEvent === 'status' || streamEvent === 'progress') {
          const label = data.message || data.stage || data.status || ''
          setStreamingStatus(nextRoute === 'instant' ? '' : (nextRoute === 'direct_llm' ? 'Typing…' : (label || 'Reviewing the research results.')))
          if (data.selected_provider || data.selected_supervisor) {
            setChatMessages((items) => items.map((item, index) => index === items.length - 1
              ? {
                ...item,
                metadata: {
                  ...(item.metadata || {}),
                  ...(data.selected_supervisor ? { selected_supervisor: data.selected_supervisor } : {}),
                  ...(data.selected_specialist ? { selected_specialist: data.selected_specialist } : {}),
                  ...(data.selected_provider ? { selected_provider: data.selected_provider } : {}),
                  ...(data.selected_model ? { selected_model: data.selected_model } : {}),
                  ...(data.routing_reason ? { routing_reason: data.routing_reason } : {}),
                },
              }
              : item))
          }
        }
        if (streamEvent === 'tool_start') {
          setStreamingStatus(data.tool === 'web_search' ? 'Searching the web...' : `Running ${data.tool.replaceAll('_', ' ')}…`)
        }
        if (streamEvent === 'tool_result') {
          if (data.status === 'failed') {
            setStreamingStatus(data.error || `${data.tool.replaceAll('_', ' ')} failed`)
          } else {
            setStreamingStatus(data.status === 'no_results' ? 'No external sources found.' : `${data.tool.replaceAll('_', ' ')} complete`)
            if (Array.isArray(data.sources) && data.sources.length) {
              setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, sources: data.sources } : item))
            }
          }
        }
        if (streamEvent === 'citation') {
          const nextSources = Array.isArray(data.sources) ? data.sources : (data.url ? [data] : [])
          if (nextSources.length) {
            setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, sources: nextSources } : item))
          }
        }
        if (streamEvent === 'message_delta' || streamEvent === 'token') {
          if (chatSession.current.timing.firstVisibleTokenMs === null && data.content) {
            chatSession.current.timing.firstVisibleTokenMs = Math.round((nowMs() - sendClickedAt) * 100) / 100
          }
          if (isOrdinaryChat) setStreamingStatus('')
          setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, content: item.content + (data.content || ''), status: '' } : item))
        }
        if (streamEvent === 'message_complete' || streamEvent === 'completed') {
          chatSession.current.completed = true
          chatSession.current.timing.completedMs = Math.round((nowMs() - sendClickedAt) * 100) / 100
          const clientMetrics = {
            requestInitiatedMs: chatSession.current.timing.requestInitiatedMs,
            firstSseEventMs: chatSession.current.timing.firstSseEventMs,
            firstVisibleTokenMs: chatSession.current.timing.firstVisibleTokenMs ?? chatSession.current.timing.completedMs,
            completedMs: chatSession.current.timing.completedMs,
          }
          setExecutionId(null)
          setStreamingStatus('')
          notifyTokenUsageUpdated(!isGeneralScope ? projectId : null)
          setChatMessages((items) => items.map((item, index) => index === items.length - 1
            ? {
              ...item,
              content: data.content || item.content,
              status: data.status || 'completed',
              sources: Array.isArray(data.sources) && data.sources.length ? data.sources : item.sources,
              metadata: {
                ...(item.metadata || {}),
                ...(nextRoute ? { route: nextRoute } : {}),
                ...(data.selected_supervisor ? { selected_supervisor: data.selected_supervisor } : {}),
                ...(data.selected_specialist ? { selected_specialist: data.selected_specialist } : {}),
                ...(data.selected_provider ? { selected_provider: data.selected_provider } : {}),
                ...(data.selected_model ? { selected_model: data.selected_model } : {}),
                ...(data.routing_reason ? { routing_reason: data.routing_reason } : {}),
                ...(data.fallback_attempts != null ? { fallback_attempts: data.fallback_attempts } : {}),
                clientMetrics,
              },
            }
            : item))
          if (!isGeneralScope && projectId && !isOrdinaryChat) listProjectReports(projectId).then(({ items }) => {
            if (!items.length || chatSession.current?.token !== sessionToken) return
            const latest = items[0]
            setReport(latest.result)
            setReportKind(latest.report_type === 'comparison' ? 'Cross Paper Comparison' : latest.report_type === 'research_gap' ? 'Research Gaps' : 'Paper Analysis')
          }).catch(() => {})
        }
        if (streamEvent === 'error') {
          chatSession.current.failed = true
          notifyTokenUsageUpdated(!isGeneralScope ? projectId : null)
          const detail = data.correlation_id ? ` (ref: ${data.correlation_id.slice(0, 8)})` : ''
          setError(`${data.message || 'The research request could not be completed.'}${detail}`)
          setStreamingStatus(data.retryable ? 'Failed · retryable' : 'Failed')
          setChatMessages((items) => items.map((item, index) => index === items.length - 1
            ? {
              ...item,
              status: data.retryable ? `Failed (${data.error_category || 'retryable'})` : `Failed (${data.error_category || 'error'})`,
              sources: Array.isArray(data.sources) && data.sources.length ? data.sources : item.sources,
              metadata: {
                ...(item.metadata || {}),
                ...(data.selected_supervisor ? { selected_supervisor: data.selected_supervisor } : {}),
                ...(data.selected_provider ? { selected_provider: data.selected_provider } : {}),
                ...(data.selected_model ? { selected_model: data.selected_model } : {}),
              },
            }
            : item))
        }
      }, controller.signal)
    } catch (requestError) {
      const session = chatSession.current
      if (session?.token !== sessionToken) return
      const wasCancelled = requestError.name === 'AbortError' || session.cancelledByUser
      if (!wasCancelled) setError(requestError.message || 'The research request could not be completed.')
      if (!session.completed && !session.failed) {
        setChatMessages((items) => items.map((item, index) => index === items.length - 1
          ? { ...item, status: wasCancelled ? 'Cancelled' : 'Request failed' }
          : item))
      }
    } finally {
      sendingRef.current = false
      if (chatSession.current?.token === sessionToken) {
        chatAbort.current = null
        chatSession.current = null
        setLoading(false)
        setExecutionId(null)
        setActiveRoute(null)
      }
    }
  }

  async function startNewConversation() {
    try {
      stopChatForNavigation()
      forceNewConversation.current = false
      if (isGeneralScope) {
        const created = await createGeneralConversation('General assistant', { webSearchEnabled: webSearch })
        const page = await listGeneralConversations()
        setGeneralConversations(page.items)
        setGeneralConversationId(created.id)
        setWebSearch(restoreConversationWebSearch(created))
        setChatMessages([]); setConversationConfigWarning(''); setError('')
        if (isGeneralRoute) navigate(`/assistant/${created.id}`, { replace: true, state: null })
      } else {
        const created = await createProjectConversationOrThrow(createConversation, projectId, { title: `${project.name} research`, scope, selectedPaperIds, papers, webSearchEnabled: webSearch })
        const page = await listConversations(projectId)
        setProjectConversations(page.items)
        setProjectConversationId(created.id)
        setWebSearch(restoreConversationWebSearch(created))
        setChatMessages([]); setConversationConfigWarning(''); setError('')
      }
    } catch (conversationError) { setError(conversationError.message || 'Could not create a new conversation.') }
  }

  async function switchConversation(nextId) {
    const conversation = conversations.find((item) => item.id === nextId)
    if (!conversation) return
    stopChatForNavigation()
    if (isGeneralScope) {
      setGeneralConversationId(nextId)
      setWebSearch(restoreConversationWebSearch(conversation))
      setConversationConfigWarning('')
      if (isGeneralRoute) navigate(`/assistant/${nextId}`, { replace: true, state: null })
    } else {
      setProjectConversationId(nextId)
      const config = restoreProjectConversationConfig(conversation, papers)
      setScope(config.scope)
      setSelectedPaperIds(config.selectedPaperIds)
      setWebSearch(restoreConversationWebSearch(conversation))
      setConversationConfigWarning(config.missingSelectedPaperIds.length ? 'Some papers saved to this conversation are no longer available in this project.' : '')
      if (conversation.research_gap_id) {
        getGapDetail(conversation.research_gap_id).then((d) => setActiveGapDetail(d)).catch(() => {})
      } else {
        setActiveGapDetail(null)
      }
    }
    await loadConversationMessages(nextId, restoreConversationWebSearch(conversation))
  }

  async function saveNote() {
    const lastAssistant = [...chatMessages].reverse().find((message) => message.role === 'assistant' && message.content)
    if (!lastAssistant) { setError('Ask a question or generate a report before saving a note.'); return }
    try {
      await saveResearchNote(projectId, lastAssistant.content, selectedPaper?.serverPaperId || null)
      setSavedNote(true); setError('')
    } catch (noteError) { setError(noteError.message || 'Could not save this research note.') }
  }

  async function cancelChat() {
    const session = chatSession.current
    const activeExecutionId = session?.executionId || executionId
    if (session) session.cancelledByUser = true
    const serverStatus = await cancelExecutionServerFirst({
      conversationId: session?.conversationId,
      executionId: activeExecutionId,
      cancelExecution: cancelResearchExecution,
      abortController: chatAbort.current,
    })
    if (serverStatus && session && !session.completed) {
      const nextStatus = serverStatus === 'cancellation_requested' ? 'cancelled' : serverStatus
      setChatMessages((items) => items.map((item, index) => index === items.length - 1
        ? { ...item, status: nextStatus }
        : item))
    }
  }

  function stopChatForNavigation() {
    const session = chatSession.current
    const abortController = chatAbort.current
    const activeExecutionId = session?.executionId || executionId
    chatSession.current = null
    chatAbort.current = null
    setLoading(false); setStreamingStatus(''); setExecutionId(null)
    void cancelExecutionServerFirst({
      conversationId: session?.conversationId,
      executionId: activeExecutionId,
      cancelExecution: cancelResearchExecution,
      abortController,
    })
  }

  const nextSteps = suggestNextSteps({
    scope,
    paperCount: visiblePapers.length,
    gaps: visibleGaps,
    activeGap,
  })
  const checklist = gettingStartedChecklist({ paperCount: visiblePapers.length, gaps: visibleGaps })

  function pickNextStep(step) {
    if (step.type === 'prompt') sendDirectPrompt(step.prompt)
    else if (step.type === 'gap') {
      if (step.action === 'work_on_gap') handleInvestigateGap(step.gap)
      else handleGapAction(step.action, step.gap)
    } else if (step.type === 'upload') fileInput.current?.click()
    else if (step.type === 'find_gaps') runAction('gaps', step.label)
    else if (step.type === 'compare') runAction('cross', step.label)
    else if (step.type === 'open_gaps') setActiveTab('gaps')
  }

  // A chat without a project has no papers or gaps to show, so it has only the chat view.
  const showProjectViews = !isGeneralRoute && Boolean(projectId)
  const centreView = showProjectViews ? activeTab : 'chat'

  const lastAssistantIndex = chatMessages.reduce((last, message, index) => (message.role === 'assistant' ? index : last), -1)

  const composerPlaceholder = isGeneralScope
    ? (webSearch ? 'Ask anything or search the web…' : 'Ask anything…')
    : visiblePapers.length
      ? `Ask about ${scope === 'selected' ? 'selected papers' : project.name}… (e.g., Which gap should I prioritize?)`
      : (scope === 'selected' ? 'Select papers in Project scope to ask about them…' : 'Add project papers to ask your research assistant…')

  return <div className="project-workspace research-shell ws-shell flex h-full min-h-0 w-full min-w-0 max-w-full flex-col overflow-hidden">
    <header className="ws-header flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 px-4 py-2">
      <div className="flex min-w-0 flex-wrap items-center gap-2.5">
        {openMobileMenu && (
          <button
            type="button"
            onClick={openMobileMenu}
            aria-label="Open navigation menu"
            className="ws-btn-ghost p-1.5 md:hidden"
          >
            <Menu size={18} />
          </button>
        )}
        <h1 className="truncate text-base font-semibold tracking-tight ws-title sm:text-lg">
          {isGeneralScope ? 'General chat' : (project?.name || 'Research project')}
        </h1>
        {!isGeneralScope && project && (
          <span className="hidden text-xs ws-subtle-text sm:inline">
            {visiblePapers.length} paper{visiblePapers.length === 1 ? '' : 's'} · {visibleGaps.length} gap{visibleGaps.length === 1 ? '' : 's'}
          </span>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <select
          aria-label="Research conversation"
          title="Switch between your saved chats"
          value={conversationId || ''}
          onChange={(event) => switchConversation(event.target.value)}
          className="ws-select !min-h-8 max-w-44 !py-1 text-xs"
        >
          <option value="" disabled>Your chats</option>
          {conversations.map((conversation) => (
            <option key={conversation.id} value={conversation.id}>{conversation.title}</option>
          ))}
        </select>
        <button
          type="button"
          onClick={startNewConversation}
          className="ws-btn-secondary inline-flex !min-h-8 items-center gap-1 px-2.5 text-xs font-medium"
        >
          <Plus size={13} /> New chat
        </button>
        <TokenUsageIndicator projectId={!isGeneralScope ? projectId : null} scope={isGeneralScope ? 'general' : 'project'} />
        <ThemeToggle />
      </div>
      {!isGeneralScope && projectId && (
        <div className="w-full">
          <ResearchSubNav projectId={projectId} activeKey="workspace" />
        </div>
      )}
    </header>

    {showProjectViews && (
      <ProjectViewTabs view={centreView} setView={setActiveTab} paperCount={visiblePapers.length} gapCount={visibleGaps.length} />
    )}

    <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
      {gapBannerNotice && (
        <div className="ws-alert-success mx-4 mt-2 flex shrink-0 items-center justify-between gap-2 text-xs">
          <span>{gapBannerNotice}</span>
          <button type="button" onClick={() => setGapBannerNotice('')} className="ws-btn-ghost !min-h-5 px-1.5 text-[10px]">
            Dismiss
          </button>
        </div>
      )}
      {centreView !== 'chat' && error && (
        <p role="alert" className="ws-alert-error mx-4 mt-2 flex shrink-0 items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs"><AlertCircle size={14} />{error}</p>
      )}
      {/* The chat stays mounted while another view is open, so its scroll position and draft survive. */}
      <section className={`${centreView === 'chat' ? 'flex' : 'hidden'} min-h-0 min-w-0 flex-1 flex-col`}>
        {!isGeneralScope && activeGap && (
          <div
            data-testid="active-gap-banner"
            className="ws-panel flex shrink-0 flex-wrap items-center justify-between gap-2 border-b ws-border-subtle px-4 py-2 text-xs"
          >
            <div className="flex min-w-0 items-center gap-2">
              <span className="ws-badge-accent shrink-0 px-2 py-0.5 text-[10px] font-semibold">
                <MessageSquare size={10} className="mr-1 inline" />
                Working on gap
              </span>
              <span className="truncate font-semibold ws-title" title={activeGap.title}>
                {activeGap.title}
              </span>
              <span className="ws-badge shrink-0 px-1.5 py-0.5 text-[10px]" title={`Version ${activeGap.current_version_number || 1}`}>
                {gapStatusLabel(activeGap.status)}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1">
              <GapActions gap={activeGap} inChat busy={gapBusy} onAction={handleGapAction} />
              <button type="button" onClick={returnToProjectChat} className="ws-btn-ghost !min-h-7 px-2 text-[11px]">
                ← Back to project chat
              </button>
            </div>
          </div>
        )}
        <div
          ref={chatHistoryRef}
          onScroll={(event) => {
            const node = event.currentTarget
            chatNearBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 100
            if (chatNearBottom.current) setShowJumpToLatest(false)
          }}
          className="ws-scrollbar relative flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-5"
        >
          <div className={`mx-auto flex w-full max-w-3xl flex-1 flex-col ${chatMessages.length === 0 && (isGeneralScope || !report) ? 'justify-center py-8' : 'justify-end py-6'}`}>
            {chatMessages.length === 0 && !isGeneralScope && !report ? (
              <div data-testid="getting-started" className="mx-auto w-full max-w-xl">
                <h2 className="text-2xl font-semibold tracking-tight ws-title">Let’s start your research</h2>
                <p className="mt-2 text-sm leading-6 ws-muted">
                  Ask me anything about your papers, or follow these steps. I’ll suggest what to do next after every answer.
                </p>
                <ol className="mt-5 space-y-2">
                  {checklist.map((item, index) => (
                    <li key={item.key} className="ws-card-inset flex items-center gap-3 px-3 py-2.5 text-sm">
                      <span
                        className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
                        style={item.done
                          ? { backgroundColor: 'var(--ws-success)', color: '#fff' }
                          : { border: '1px solid var(--ws-border)', color: 'var(--ws-text-secondary)' }}
                      >
                        {item.done ? <Check size={13} /> : index + 1}
                      </span>
                      <span className={item.done ? 'ws-muted line-through' : 'ws-title'}>{item.label}</span>
                    </li>
                  ))}
                </ol>
                <p className="mt-3 text-xs ws-subtle-text">
                  After that: plan and build your method, run experiments, review results and write your paper. The numbered steps at the top take you there.
                </p>
                <NextSteps steps={nextSteps} onPick={pickNextStep} disabled={loading || gapBusy} title="Start here" />
              </div>
            ) : chatMessages.length === 0 && (isGeneralScope || !report) ? (
              <div className="mx-auto max-w-xl text-center">
                <div className="ws-badge-accent relative mx-auto flex h-16 w-16 items-center justify-center rounded-2xl">
                  <Sparkles size={28} />
                  <span
                    className="absolute -right-1 -top-1 rounded-full p-1 text-white"
                    style={{ backgroundColor: 'var(--ws-accent)' }}
                  >
                    <Plus size={11} />
                  </span>
                </div>
                <h2 className="mt-5 text-2xl font-semibold tracking-tight ws-title">
                  {isGeneralScope ? 'General Workspace' : 'Research Assistant'}
                </h2>
                <p className="mt-2.5 text-sm leading-6 ws-muted">
                  {isGeneralScope
                    ? 'Ask a question, explore an idea, or search external web sources. No project or documents are required.'
                    : scope === 'selected'
                      ? 'Ask about your selected papers, compare findings, or search external research.'
                      : 'Ask about your project papers, compare findings, or identify research gaps.'}
                </p>
                <p className="mt-8 flex items-center justify-center gap-2 text-xs ws-subtle-text">
                  <Activity size={14} style={{ color: 'var(--ws-accent)' }} />
                  {isGeneralScope
                    ? `Ready for a general conversation${webSearch ? ' · Web Search enabled' : ''}`
                    : `Workspace ready${visiblePapers.length ? ` · ${visiblePapers.length} ${scope === 'selected' ? 'selected ' : 'project '}paper${visiblePapers.length === 1 ? '' : 's'} loaded` : ' · Add papers to get started'}`}
                </p>
              </div>
            ) : (
              <div className="w-full space-y-6">
                {chatMessages.map((message, index) => (
                  <article
                    key={message.id || index}
                    className={`max-w-[90%] text-sm leading-7 ${
                      message.role === 'user'
                        ? 'ws-card ml-auto rounded-2xl rounded-br-sm px-4 py-3 ws-title'
                        : 'ws-title'
                    }`}
                  >
                    {message.role === 'assistant' && (
                      <div className="mb-2 flex flex-wrap items-center gap-2">
                        {/* Which model answered is kept as a tooltip: useful to us, noise to a new user. */}
                        <span title={answeredBy(message.metadata)}>
                          <Sparkles size={15} style={{ color: 'var(--ws-accent)' }} aria-hidden="true" />
                        </span>
                      </div>
                    )}
                    <WorkspaceMessageContent content={message.content} sources={message.sources} />
                    {index === lastAssistantIndex && !loading && !message.pending && (
                      <NextSteps steps={nextSteps} onPick={pickNextStep} disabled={gapBusy} />
                    )}
                    {message.status && <p className="mt-2 text-xs" style={{ color: 'var(--ws-accent)' }}>{message.status}</p>}
                  </article>
                ))}
                {streamingStatus && loading && activeRoute !== 'instant' && (
                  <p className="flex items-center gap-1.5 text-xs" style={{ color: activeRoute === 'direct_llm' ? 'var(--ws-text-muted)' : 'var(--ws-accent)' }}>
                    {activeRoute !== 'direct_llm' && <LoaderCircle size={12} className="animate-spin" />}
                    <span>{streamingStatus}</span>
                  </p>
                )}
                <div id="research-chat-end" />
                {!isGeneralScope && report && (
                  <div className="border-t ws-border-subtle py-4">
                    <p className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--ws-accent)' }}>Latest result · {reportKind}</p>
                    <button
                      type="button"
                      onClick={() => setActiveTab(reportKind.includes('Gaps') ? 'gaps' : 'summaries')}
                      className="mt-2 inline-flex items-center gap-2 text-sm font-medium hover:underline"
                      style={{ color: 'var(--ws-accent)' }}
                    >
                      {reportKind.includes('Gaps') ? 'See the gaps' : 'Read the summary'} <ArrowUp className="rotate-45" size={15} />
                    </button>
                    {lastAssistantIndex === -1 && !loading && (
                      <NextSteps steps={nextSteps} onPick={pickNextStep} disabled={gapBusy} />
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
          {showJumpToLatest && (
            <button
              type="button"
              onClick={() => {
                chatNearBottom.current = true
                document.getElementById('research-chat-end')?.scrollIntoView({ behavior: 'smooth', block: 'end' })
              }}
              className="ws-btn-secondary sticky bottom-3 left-1/2 z-10 mx-auto rounded-full px-3 py-1.5 text-xs shadow-lg"
            >
              Jump to latest ↓
            </button>
          )}
        </div>

        <div className="ws-panel border-t ws-border-subtle px-3 py-2.5 sm:px-4">
          <form onSubmit={sendQuestion} className="ws-card mx-auto max-w-4xl p-2.5">
            <textarea
              value={chatInput}
              onChange={(event) => setChatInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  sendQuestion(event)
                }
              }}
              rows={2}
              placeholder={composerPlaceholder}
              className="w-full resize-none bg-transparent px-2 py-1 text-sm ws-title outline-none placeholder:text-[var(--ws-text-muted)]"
            />
            <div className="mt-1 flex flex-wrap items-center gap-1.5 border-t ws-border-subtle pt-2">
              {!isGeneralScope && project && (
                <button type="button" onClick={() => fileInput.current?.click()} title="Add a PDF paper to this project" className="ws-btn-ghost inline-flex items-center gap-1.5 px-2.5 text-xs">
                  <Paperclip size={13} />Add paper
                </button>
              )}
              <label className="flex items-center gap-1.5 px-1 text-xs ws-muted" title="Choose what the assistant should use to answer">
                <span>Ask about</span>
                <select
                  aria-label="Workspace scope"
                  value={scope}
                  onChange={(event) => changeScope(event.target.value)}
                  className="ws-select !min-h-7 !px-2 !py-0.5 text-xs"
                >
                  <option value="project">All my papers</option>
                  <option value="selected">Only ticked papers</option>
                  <option value="general">Anything (no papers)</option>
                </select>
              </label>
              {!isGeneralScope && project && (
                <MoreMenu
                  label=""
                  align="left"
                  items={[
                    {
                      key: 'compare',
                      label: 'Compare my papers',
                      hint: visiblePapers.length < 2 ? 'Add at least two papers first.' : 'Side-by-side comparison of methods and findings.',
                      disabled: visiblePapers.length < 2 || loading,
                      onClick: () => runAction('cross', 'Compare my papers'),
                    },
                    {
                      key: 'note',
                      label: savedNote ? 'Note saved' : 'Save last answer as a note',
                      hint: 'Keep the latest answer in this project’s notes.',
                      onClick: saveNote,
                    },
                  ]}
                />
              )}
              <button
                type="button"
                role="switch"
                aria-checked={webSearch}
                aria-label="Toggle Web Search"
                disabled={!webSearchAvailable || loading}
                onClick={toggleWebSearch}
                title={webSearchAvailable ? (webSearch ? 'Web Search enabled for this conversation' : 'Enable external Web Search') : 'Web search is not configured on this server'}
                className={`ws-btn-ghost ml-auto inline-flex items-center gap-2 px-2.5 text-xs ${
                  !webSearchAvailable ? 'cursor-not-allowed opacity-50' : ''
                }`}
                style={webSearch ? { color: 'var(--ws-accent)', borderColor: 'var(--ws-accent-border)' } : undefined}
              >
                <Globe size={13} style={{ color: webSearch ? 'var(--ws-accent)' : 'var(--ws-text-secondary)' }} />
                <span>{webSearch ? 'Web search on' : 'Search the web'}</span>
                <span
                  className="relative h-4 w-8 rounded-full transition-colors"
                  style={{ backgroundColor: webSearch ? 'var(--ws-accent)' : 'var(--ws-border)' }}
                >
                  <span className={`absolute top-0.5 h-3 w-3 rounded-full bg-white transition-transform ${webSearch ? 'left-4' : 'left-0.5'}`} />
                </span>
              </button>
              {loading && (
                <button type="button" onClick={cancelChat} className="ws-alert-error rounded-lg px-2.5 py-1.5 text-xs font-medium">
                  Cancel
                </button>
              )}
              <button
                type="submit"
                disabled={!chatInput.trim() || loading}
                className="ws-btn-primary inline-flex !min-h-9 items-center justify-center gap-1.5 px-4 text-xs"
              >
                {loading ? <LoaderCircle size={15} className="animate-spin" /> : <><Sparkles size={14} />Send</>}
              </button>
            </div>
          </form>
          {(conversationConfigWarning || hasConversationDraftChanges) && (
            <p role="status" className="ws-alert-warning mt-2 px-2.5 py-1.5 rounded-lg text-xs">
              {conversationConfigWarning || 'This scope and paper selection will be saved in a new conversation when you send a message. The current conversation is preserved.'}
            </p>
          )}
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" multiple className="hidden" onChange={(event) => { addPapers(event.target.files); event.target.value = '' }} />
          {error && <p role="alert" className="ws-alert-error mt-2 flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs"><AlertCircle size={14} />{error}</p>}
        </div>
      </section>

      {centreView !== 'chat' && (
      <ProjectViews
        view={centreView}
        setView={setActiveTab}
        scope={scope}
        papers={visiblePapers}
        allProjectPapersCount={papers.length}
        selectedPaperId={selectedPaper?.id || null}
        setSelectedPaperId={setSelectedPaperId}
        selectedPaperIds={selectedPaperIds}
        togglePaperSelection={togglePaperSelection}
        analyzingPaperIds={analyzingPaperIds}
        analyzePaper={analyzePaper}
        uploadPaper={uploadPaper}
        removePaper={removePaper}
        onAddPapersClick={() => fileInput.current?.click()}
        gaps={visibleGaps}
        discardedGaps={discardedGaps}
        activeGapId={activeGap?.id || null}
        gapDetail={inspectedGapDetail || activeGapDetail}
        gapBusy={gapBusy}
        gapAttributionMissing={gapAttributionMissing}
        selectedGapIndex={selectedGapIndex}
        setSelectedGapIndex={(idx) => {
          setSelectedGapIndex(idx)
          const pool = [...visibleGaps, ...discardedGaps]
          const chosen = pool[idx]
          if (chosen?.id) {
            getGapDetail(chosen.id).then((d) => setInspectedGapDetail(d)).catch(() => {})
          }
        }}
        report={isGeneralScope ? null : report}
        reportKind={isGeneralScope ? '' : reportKind}
        loading={loading}
        runAction={runAction}
        onSwitchToProjectScope={() => changeScope('project')}
        onInvestigateGap={handleInvestigateGap}
        onGapAction={handleGapAction}
      />
      )}
    </div>

    {gapModal.type === 'verify' && (
      <GapVerifyModal
        gap={gapModal.gap}
        busy={gapBusy}
        onClose={() => setGapModal({ type: null, gap: null })}
        onRun={async (payload) => {
          setGapBusy(true); setError('')
          try {
            const res = await verifyGapInteractive(gapModal.gap.id, { ...payload, conversation_id: conversationId })
            setGapBannerNotice(`Check finished: ${String(res.verification_report?.verification_status || 'complete').replaceAll('_', ' ')}. Read the result in the chat, then confirm the gap if you are happy with it.`)
            await refreshProjectGapsAndDetail(gapModal.gap.id)
            if (conversationId) await loadConversationMessages(conversationId, webSearch)
            setGapModal({ type: null, gap: null })
          } catch (err) {
            setError(err.message || 'Verification failed.')
          } finally { setGapBusy(false) }
        }}
      />
    )}

    {gapModal.type === 'edit' && (
      <GapEditModal
        gap={gapModal.gap}
        busy={gapBusy}
        onClose={() => setGapModal({ type: null, gap: null })}
        onProposeLLM={async ({ instruction, rationale }) => {
          setGapBusy(true); setError('')
          try {
            return await proposeGapEdit(gapModal.gap.id, { use_llm: true, instruction, rationale, conversation_id: conversationId })
          } catch (err) {
            setError(err.message || 'Could not draft LLM edit proposal.')
            return null
          } finally { setGapBusy(false) }
        }}
        onConfirmEdit={async (payload) => {
          setGapBusy(true); setError('')
          try {
            if (payload.proposal_id) {
              await editGapDirectly(gapModal.gap.id, {
                title: payload.title,
                description: payload.description,
                research_question: payload.research_question,
                primary_dimension: payload.primary_dimension,
                change_reason: payload.change_reason,
              })
            } else {
              await editGapDirectly(gapModal.gap.id, payload)
            }
            setGapBannerNotice('Saved. The earlier wording stays in the gap’s history.')
            await refreshProjectGapsAndDetail(gapModal.gap.id)
            setGapModal({ type: null, gap: null })
          } catch (err) {
            setError(err.message || 'Could not save gap edit.')
          } finally { setGapBusy(false) }
        }}
      />
    )}

    {gapModal.type === 'split' && (
      <GapSplitModal
        gap={gapModal.gap}
        busy={gapBusy}
        onClose={() => setGapModal({ type: null, gap: null })}
        onProposeSplit={async (payload) => {
          setGapBusy(true); setError('')
          try {
            return await proposeGapSplit(gapModal.gap.id, { ...payload, conversation_id: conversationId })
          } catch (err) {
            setError(err.message || 'Could not draft split proposal.')
            return null
          } finally { setGapBusy(false) }
        }}
        onApproveSplit={async ({ proposal_id, children, rationale }) => {
          setGapBusy(true); setError('')
          try {
            let pid = proposal_id
            if (!pid) {
              const prop = await proposeGapSplit(gapModal.gap.id, { children, rationale, use_llm: false, conversation_id: conversationId })
              pid = prop.id
            }
            await approveGapProposal(pid)
            setGapBannerNotice(`Split into ${children.length} smaller gaps. You’ll find them in the gap list.`)
            await refreshProjectGapsAndDetail(gapModal.gap.id)
            setGapModal({ type: null, gap: null })
          } catch (err) {
            setError(err.message || 'Could not split gap.')
          } finally { setGapBusy(false) }
        }}
      />
    )}

    {gapModal.type === 'related' && (
      <RelatedGapModal
        gap={gapModal.gap}
        busy={gapBusy}
        onClose={() => setGapModal({ type: null, gap: null })}
        onCreateRelated={async (payload) => {
          setGapBusy(true); setError('')
          try {
            const prop = await proposeRelatedGap(projectId, gapModal.gap?.id || null, { ...payload, use_llm: false, conversation_id: conversationId })
            await approveGapProposal(prop.id)
            setGapBannerNotice(`Added the related gap "${payload.title}" to your gap list.`)
            await refreshProjectGapsAndDetail(gapModal.gap?.id || null)
            setGapModal({ type: null, gap: null })
          } catch (err) {
            setError(err.message || 'Could not create related gap.')
          } finally { setGapBusy(false) }
        }}
      />
    )}

    {gapModal.type === 'discard' && (
      <GapDecisionModal
        mode="discard"
        gap={gapModal.gap}
        busy={gapBusy}
        onClose={() => setGapModal({ type: null, gap: null })}
        onConfirm={async (payload) => {
          setGapBusy(true); setError('')
          try {
            await discardGap(gapModal.gap.id, payload)
            setGapBannerNotice('Gap discarded. You can bring it back from the Discarded filter.')
            await refreshProjectGapsAndDetail(gapModal.gap.id)
            setGapModal({ type: null, gap: null })
          } catch (err) {
            setError(err.message || 'Could not discard gap.')
          } finally { setGapBusy(false) }
        }}
      />
    )}

    {gapModal.type === 'finalize' && (
      <GapFinalizeModal
        gap={gapModal.gap}
        detail={inspectedGapDetail || activeGapDetail}
        busy={gapBusy}
        approvedResult={gapModal.approvedResult || null}
        onClose={() => setGapModal({ type: null, gap: null })}
        onFinalize={async (payload) => {
          setGapBusy(true); setError('')
          try {
            const finalized = await finalizeGap(gapModal.gap.id, payload)
            setGapBannerNotice('Gap confirmed and locked. You can now start building on it.')
            await refreshProjectGapsAndDetail(gapModal.gap.id)
            setGapModal({ type: 'finalize', gap: finalized || gapModal.gap, approvedResult: finalized || true })
          } catch (err) {
            setError(err.message || 'Could not approve gap as verified.')
          } finally { setGapBusy(false) }
        }}
        onProceedToDevelopment={async () => {
          if (!gapModal.gap?.id) return
          setGapBusy(true); setError('')
          try {
            const started = await startGapDevelopment(gapModal.gap.id)
            setGapModal({ type: null, gap: null })
            if (started?.workspace?.id) {
              navigate(`/projects/${encodeURIComponent(projectId)}/development/${encodeURIComponent(started.workspace.id)}`)
            }
          } catch (err) {
            setError(err.message || 'Could not open research development workspace.')
          } finally { setGapBusy(false) }
        }}
      />
    )}
    <WritePaperDialog
      open={gapModal.type === 'write_paper'}
      gap={gapModal.gap}
      paperCount={papers.filter((paper) => paper.serverPaperId).length}
      onClose={() => setGapModal({ type: null, gap: null })}
      onCreated={(manuscript) => {
        setGapModal({ type: null, gap: null })
        navigate(`/projects/${encodeURIComponent(projectId)}/manuscripts?m=${encodeURIComponent(manuscript.id)}`)
      }}
    />
  </div>
}
