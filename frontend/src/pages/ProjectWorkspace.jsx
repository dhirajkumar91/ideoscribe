import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import {
  Activity, AlertCircle, ArrowUp, BookOpen, ChevronDown,
  FolderOpen, Globe, LoaderCircle, Menu,
  Paperclip, Plus, Sparkles, Star,
} from 'lucide-react'
import ThemeToggle from '../components/ThemeToggle'
import WorkspaceMessageContent from '../components/WorkspaceMessageContent'
import WorkspaceRightPanel from '../components/WorkspaceRightPanel'
import {
  analyzeProjectGaps, analyzeProjectPaper, cancelResearchExecution, compareProjectPapers, deleteProjectPaper,
  createConversation, createGeneralConversation, getMessages, getResearchCapabilities, listConversations,
  listGeneralConversations, listProjectPapers, listProjectReports, saveResearchNote, streamResearchChat,
  syncProject, updateConversation, uploadProjectPaper,
} from '../services/researchWorkspaceService'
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

function mapSavedMessage(message) {
  return {
    role: message.role,
    content: message.content,
    id: message.id,
    sources: message.metadata?.sources || [],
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
  const [selectedPaperId, setSelectedPaperId] = useState(null)
  const [selectedPaperIds, setSelectedPaperIds] = useState([])
  const [activeTab, setActiveTab] = useState('documents')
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
  const [mobilePanelOpen, setMobilePanelOpen] = useState(false)
  const chatAbort = useRef(null)
  const conversationLoad = useRef(null)
  const chatSession = useRef(null)
  const forceNewConversation = useRef(Boolean(location.state?.forceNewConversation))
  const chatHistoryRef = useRef(null)
  const chatNearBottom = useRef(true)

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
  const visibleGaps = gapAssessment.gaps
  const gapAttributionMissing = gapAssessment.attributionMissing
  const selectedPaper = visiblePapers.find((paper) => paper.id === selectedPaperId) || visiblePapers[0] || null

  if (!isGeneralRoute && !project) {
    return (
      <div className="flex min-h-[70vh] items-center justify-center bg-slate-950 p-8 text-center text-white">
        <div>
          <FolderOpen size={34} className="mx-auto text-slate-500" />
          <h1 className="mt-4 text-xl font-semibold">Project not found</h1>
          <p className="mt-2 text-sm text-slate-400">This project may have been removed from this browser.</p>
          <Link to="/" className="mt-5 inline-flex rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold">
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
    if (paper.analysis) { setSelectedPaperId(paper.id); setActiveTab('analysis'); return }
    setAnalyzingPaperIds((ids) => [...ids, paper.id]); setError('')
    try {
      const response = await analyzeProjectPaper(projectId, paper.serverPaperId)
      setPapers((items) => items.map((item) => item.id === paper.id ? { ...item, analysis: response.analysis, analysisId: response.metadata?.analysis_id, analysisStatus: 'complete' } : item))
      setSelectedPaperId(paper.id); setReportKind('Paper Analysis'); setActiveTab('analysis')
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
        }
      } else {
        if (targetPapers.some((paper) => !paper.serverPaperId)) throw new Error('Wait for selected PDFs to finish uploading before comparing them.')
        const response = await compareProjectPapers(projectId, targetPapers.map((paper) => paper.serverPaperId))
        resultData = { report_id: response.metadata?.analysis_id, report: response.report }
        kind = 'Cross Paper Comparison'
      }
      setReport(resultData); setReportKind(kind); setActiveTab(action === 'gaps' ? 'gaps' : 'analysis')
      if (question) setChatMessages((items) => [...items, { role: 'user', content: question }, { role: 'assistant', content: `${kind} completed using ${targetPapers.length} project paper${targetPapers.length === 1 ? '' : 's'}. Open the Analysis Detail or Comparison tab to review the full report.` }])
    } catch (requestError) {
      setError(requestError.message || 'The project analysis could not be completed.')
      if (question) setChatMessages((items) => [...items, { role: 'user', content: question }, { role: 'assistant', content: requestError.message || 'The analysis could not be completed.' }])
    } finally { setLoading(false) }
  }

  async function sendQuestion(event) {
    event.preventDefault()
    const question = chatInput.trim()
    if (!question || loading) return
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
        setError('The research conversation is still being created. Try again shortly.')
        return
      }
      forceNewConversation.current = false
    } catch (conversationError) {
      setError(conversationError.message || 'Could not create a conversation with this paper selection.')
      return
    }
    setChatInput('')
    const messageKey = window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`
    setChatMessages((items) => [...items, { role: 'user', id: messageKey, content: question }, { role: 'assistant', id: `pending-${messageKey}`, content: '', status: 'Reviewing your research request.', sources: [] }])
    setLoading(true); setError(''); setStreamingStatus('Reviewing your research request.')
    const controller = new AbortController()
    const sessionToken = Symbol(chatConversationId)
    chatSession.current = { token: sessionToken, conversationId: chatConversationId, executionId: null, cancelledByUser: false, completed: false }
    chatAbort.current = controller
    try {
      await streamResearchChat(chatConversationId, buildResearchChatPayload({ message: question, clientMessageId: messageKey, webSearchEnabled: webSearch }), (event, data) => {
        if (chatSession.current?.token !== sessionToken) return
        if (event === 'message_start') { chatSession.current.executionId = data.execution_id; setExecutionId(data.execution_id) }
        if (event === 'agent_status') setStreamingStatus(data.status || 'Reviewing the research results.')
        if (event === 'tool_start') {
          setStreamingStatus(data.tool === 'web_search' ? 'Searching the web...' : `Running ${data.tool.replaceAll('_', ' ')}…`)
        }
        if (event === 'tool_result') {
          if (data.status === 'failed') {
            setStreamingStatus(data.error || `${data.tool.replaceAll('_', ' ')} failed`)
          } else {
            setStreamingStatus(data.status === 'no_results' ? 'No external sources found.' : `${data.tool.replaceAll('_', ' ')} complete`)
            if (Array.isArray(data.sources) && data.sources.length) {
              setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, sources: data.sources } : item))
            }
          }
        }
        if (event === 'message_delta') {
          setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, content: item.content + data.content, status: '' } : item))
        }
        if (event === 'message_complete') {
          chatSession.current.completed = true
          setExecutionId(null)
          setStreamingStatus('')
          setChatMessages((items) => items.map((item, index) => index === items.length - 1
            ? {
              ...item,
              content: data.content || item.content,
              status: data.status,
              sources: Array.isArray(data.sources) && data.sources.length ? data.sources : item.sources,
            }
            : item))
          if (!isGeneralScope && projectId) listProjectReports(projectId).then(({ items }) => {
            if (!items.length || chatSession.current?.token !== sessionToken) return
            const latest = items[0]
            setReport(latest.result)
            setReportKind(latest.report_type === 'comparison' ? 'Cross Paper Comparison' : latest.report_type === 'research_gap' ? 'Research Gaps' : 'Paper Analysis')
            if (latest.report_type === 'comparison') setActiveTab('analysis')
            else if (latest.report_type !== 'paper_analysis') setActiveTab('analysis')
          }).catch(() => {})
        }
        if (event === 'error') {
          setError(data.message || 'The research request could not be completed.')
          setStreamingStatus('Request failed')
          if (Array.isArray(data.sources) && data.sources.length) {
            setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, sources: data.sources } : item))
          }
        }
      }, controller.signal)
    } catch (requestError) {
      const session = chatSession.current
      if (session?.token !== sessionToken) return
      const wasCancelled = requestError.name === 'AbortError' || session.cancelledByUser
      if (!wasCancelled) setError(requestError.message || 'The research request could not be completed.')
      if (!session.completed) {
        setChatMessages((items) => items.map((item, index) => index === items.length - 1
          ? { ...item, status: wasCancelled ? 'Cancelled' : 'Request failed' }
          : item))
      }
    } finally {
      if (chatSession.current?.token === sessionToken) {
        chatAbort.current = null
        chatSession.current = null
        setLoading(false)
        setExecutionId(null)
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

  const composerPlaceholder = isGeneralScope
    ? (webSearch ? 'Ask anything or search the web…' : 'Ask anything…')
    : visiblePapers.length
      ? `Ask about ${scope === 'selected' ? 'selected papers' : project.name}… (e.g., Which gap should I prioritize?)`
      : (scope === 'selected' ? 'Select papers in Project scope to ask about them…' : 'Add project papers to ask your research assistant…')

  return <div className="project-workspace flex h-full min-h-0 w-full min-w-0 max-w-full flex-col overflow-hidden bg-[#0b1020] text-slate-200">
    <header className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-white/10 bg-[#101629] px-4 py-2">
      <div className="flex min-w-0 flex-wrap items-center gap-3">
        {openMobileMenu && (
          <button
            type="button"
            onClick={openMobileMenu}
            aria-label="Open navigation menu"
            className="rounded-lg p-1.5 text-slate-300 transition hover:bg-white/10 md:hidden"
          >
            <Menu size={20} />
          </button>
        )}
        <h1 className="truncate text-lg font-semibold tracking-tight text-white sm:text-xl">
          {isGeneralScope ? 'General Workspace' : (project?.name || 'Research Workspace')}
        </h1>
        {!isGeneralScope && project && (
          <span className="hidden items-center gap-2 rounded-full border border-slate-700 bg-slate-800/70 px-3 py-1 text-[11px] text-slate-300 sm:inline-flex">
            <span className="h-2 w-2 rounded-full bg-cyan-400" />
            Active Project <span className="text-slate-500">·</span> {visiblePapers.length} {scope === 'selected' ? 'Selected' : 'Papers'} <span className="text-slate-500">·</span> {visibleGaps.length} Gaps
          </span>
        )}
        {webSearch && (
          <span className="hidden items-center gap-1.5 rounded-full border border-violet-400/30 bg-violet-500/15 px-2.5 py-0.5 text-[11px] font-medium text-violet-300 sm:inline-flex">
            <Globe size={11} /> Web Search On
          </span>
        )}
        <select
          aria-label="Research conversation"
          value={conversationId || ''}
          onChange={(event) => switchConversation(event.target.value)}
          className="max-w-40 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1.5 text-xs text-slate-200"
        >
          <option value="" disabled>Conversation</option>
          {conversations.map((conversation) => (
            <option key={conversation.id} value={conversation.id}>{conversation.title}</option>
          ))}
        </select>
        <button
          type="button"
          onClick={startNewConversation}
          className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:border-cyan-300/40"
        >
          <Plus size={14} className="inline" /> New
        </button>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <ThemeToggle />
      </div>
    </header>

    <div className="relative grid min-h-0 min-w-0 flex-1 grid-cols-1 grid-rows-1 lg:grid-cols-[minmax(0,1fr)_350px] xl:grid-cols-[minmax(0,1fr)_390px]">
      <section className="flex min-h-0 min-w-0 flex-col border-b border-white/10 lg:border-b-0 lg:border-r lg:border-white/10">
        <div
          ref={chatHistoryRef}
          onScroll={(event) => {
            const node = event.currentTarget
            chatNearBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 100
            if (chatNearBottom.current) setShowJumpToLatest(false)
          }}
          className="relative flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-5"
        >
          <div className={`mx-auto flex w-full max-w-3xl flex-1 flex-col ${chatMessages.length === 0 && (isGeneralScope || !report) ? 'justify-center py-8' : 'justify-end py-6'}`}>
            {chatMessages.length === 0 && (isGeneralScope || !report) ? (
              <div className="mx-auto max-w-xl text-center">
                <div className="relative mx-auto flex h-20 w-20 items-center justify-center rounded-[26px] border border-cyan-300/20 bg-cyan-400/[0.07] text-cyan-300 shadow-[0_0_60px_rgba(34,211,238,0.09)]">
                  <Sparkles size={34} />
                  <span className="absolute -right-1 -top-1 rounded-full bg-cyan-300 p-1 text-slate-950"><Plus size={12} /></span>
                </div>
                <h2 className="mt-5 text-3xl font-semibold tracking-tight text-slate-200">
                  {isGeneralScope ? 'General Workspace' : 'Research Helper'}
                </h2>
                <p className="mt-3 text-sm leading-6 text-slate-500">
                  {isGeneralScope
                    ? 'Ask a question, explore an idea, or search external web sources. No project or documents are required.'
                    : scope === 'selected'
                      ? 'Ask about your selected papers, compare findings, or search external research.'
                      : 'Ask about your project papers, compare findings, or identify research gaps.'}
                </p>
                <p className="mt-10 flex items-center justify-center gap-2 text-xs text-slate-500">
                  <Activity size={14} className="text-cyan-400" />
                  {isGeneralScope
                    ? `Ready for a general conversation${webSearch ? ' · Web Search enabled' : ''}`
                    : `Workspace ready${visiblePapers.length ? ` · ${visiblePapers.length} ${scope === 'selected' ? 'selected ' : 'project '}paper${visiblePapers.length === 1 ? '' : 's'} loaded` : ' · Add papers to get started'}`}
                </p>
              </div>
            ) : (
              <div className="w-full space-y-7">
                {chatMessages.map((message, index) => (
                  <article
                    key={message.id || index}
                    className={`max-w-[90%] text-sm leading-7 ${message.role === 'user' ? 'ml-auto rounded-2xl rounded-br-sm bg-violet-500/15 px-4 py-3 text-slate-100' : 'text-slate-300'}`}
                  >
                    {message.role === 'assistant' && <Sparkles size={15} className="mb-2 text-violet-300" />}
                    <WorkspaceMessageContent content={message.content} sources={message.sources} />
                    {message.status && <p className="mt-2 text-xs text-violet-300">{message.status}</p>}
                  </article>
                ))}
                {streamingStatus && loading && <p className="text-xs text-violet-300">{streamingStatus}</p>}
                <div id="research-chat-end" />
                {!isGeneralScope && report && (
                  <div className="border-t border-white/10 py-4">
                    <p className="text-xs font-semibold uppercase tracking-wide text-violet-300">Latest report · {reportKind}</p>
                    <button
                      type="button"
                      onClick={() => setActiveTab(reportKind.includes('Gaps') ? 'gaps' : 'analysis')}
                      className="mt-2 inline-flex items-center gap-2 text-sm font-medium text-violet-300 hover:text-violet-200"
                    >
                      Open report <ArrowUp className="rotate-45" size={15} />
                    </button>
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
              className="sticky bottom-3 left-1/2 z-10 mx-auto rounded-full border border-white/10 bg-slate-800 px-3 py-2 text-xs text-white shadow-lg"
            >
              Jump to latest ↓
            </button>
          )}
        </div>

        <div className="border-t border-cyan-400/30 bg-[#101629] p-2 sm:px-3 sm:pb-3">
          <form onSubmit={sendQuestion} className="mx-auto max-w-4xl rounded-xl border border-white/10 bg-[#111a2b] p-2">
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
              className="w-full resize-none bg-transparent px-2 py-1.5 text-sm text-slate-100 outline-none placeholder:text-slate-500"
            />
            <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-700/70 pt-2">
              {!isGeneralScope && project && (
                <>
                  <button type="button" onClick={() => runAction('cross')} disabled={visiblePapers.length < 2 || loading} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 hover:border-cyan-300/40 hover:bg-white/5 disabled:opacity-40">
                    <ArrowUp className="rotate-45 text-cyan-300" size={14} />Compare Papers
                  </button>
                  <button type="button" onClick={() => fileInput.current?.click()} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 hover:border-cyan-300/40 hover:bg-white/5">
                    <Paperclip size={14} />Upload Paper
                  </button>
                  <button type="button" onClick={saveNote} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 hover:border-amber-300/40 hover:bg-white/5">
                    <Star size={14} className="text-amber-300" />{savedNote ? 'Note Saved' : 'Save Note'}
                  </button>
                </>
              )}
              <button type="button" onClick={() => setMobilePanelOpen(true)} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 lg:hidden">
                <BookOpen size={14} />Research panel
              </button>
              <span className="hidden h-6 w-px bg-slate-700 sm:block" />
              <label className="flex items-center gap-1.5 px-1 text-xs text-slate-400">
                Scope:
                <select
                  aria-label="Workspace scope"
                  value={scope}
                  onChange={(event) => changeScope(event.target.value)}
                  className="bg-transparent font-medium text-slate-200 outline-none"
                >
                  <option value="general" className="bg-slate-900">General</option>
                  <option value="project" className="bg-slate-900">Project</option>
                  <option value="selected" className="bg-slate-900">Selected papers</option>
                </select>
                <ChevronDown size={12} />
              </label>
              <button
                type="button"
                role="switch"
                aria-checked={webSearch}
                aria-label="Toggle Web Search"
                disabled={!webSearchAvailable || loading}
                onClick={toggleWebSearch}
                title={webSearchAvailable ? (webSearch ? 'Web Search enabled for this conversation' : 'Enable external Web Search') : 'Web search is not configured on this server'}
                className={`ml-auto inline-flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs transition ${
                  !webSearchAvailable
                    ? 'cursor-not-allowed text-slate-500'
                    : webSearch
                      ? 'text-violet-300 hover:bg-violet-500/10'
                      : 'text-slate-300 hover:bg-white/5'
                }`}
              >
                <Globe size={13} className={webSearch ? 'text-violet-300' : 'text-slate-400'} />
                <span>{webSearch ? 'Web Search On' : 'Web Search'}</span>
                <span className={`relative h-5 w-9 rounded-full transition-colors ${webSearch ? 'bg-violet-600' : 'bg-slate-600'}`}>
                  <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-transform ${webSearch ? 'left-4' : 'left-0.5'}`} />
                </span>
              </button>
              {loading && (
                <button type="button" onClick={cancelChat} className="rounded-lg border border-rose-400/30 px-2.5 py-2 text-xs text-rose-300">
                  Cancel
                </button>
              )}
              <button
                type="submit"
                disabled={!chatInput.trim() || loading}
                className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40"
              >
                {loading ? <LoaderCircle size={17} className="animate-spin" /> : <><Sparkles size={15} />Send</>}
              </button>
            </div>
          </form>
          {(conversationConfigWarning || hasConversationDraftChanges) && (
            <p role="status" className="mt-2 px-2 text-xs text-amber-300">
              {conversationConfigWarning || 'This scope and paper selection will be saved in a new conversation when you send a message. The current conversation is preserved.'}
            </p>
          )}
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" multiple className="hidden" onChange={(event) => { addPapers(event.target.files); event.target.value = '' }} />
          {error && <p role="alert" className="mt-2 flex items-center gap-2 px-2 text-xs text-rose-300"><AlertCircle size={14} />{error}</p>}
        </div>
      </section>

      <WorkspaceRightPanel
        scope={scope}
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        mobilePanelOpen={mobilePanelOpen}
        setMobilePanelOpen={setMobilePanelOpen}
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
        gapAttributionMissing={gapAttributionMissing}
        selectedGapIndex={selectedGapIndex}
        setSelectedGapIndex={setSelectedGapIndex}
        report={isGeneralScope ? null : report}
        reportKind={isGeneralScope ? '' : reportKind}
        loading={loading}
        runAction={runAction}
        onSwitchToProjectScope={() => changeScope('project')}
      />
    </div>
  </div>
}
