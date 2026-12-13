import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useOutletContext, useParams } from 'react-router-dom'
import {
  Activity, AlertCircle, ArrowUp, BookOpen, ChevronDown,
  FileText, FolderOpen, LoaderCircle, PlayCircle, CheckCircle2,
  Paperclip, Plus, Sparkles, Star, Trash2,
} from 'lucide-react'
import {
  analyzeProjectGaps, analyzeProjectPaper, cancelResearchExecution, compareProjectPapers, deleteProjectPaper,
  createConversation, getMessages, listConversations, listProjectPapers, listProjectReports,
  saveResearchNote, streamResearchChat, syncProject, uploadProjectPaper,
} from '../services/researchWorkspaceService'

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

function titleFor(value) {
  return String(value || '').replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function ReportContent({ value }) {
  if (value == null) return <p className="text-sm text-slate-400">No analysis details yet.</p>
  if (typeof value !== 'object') return <p className="whitespace-pre-wrap text-sm leading-6 text-slate-300">{String(value)}</p>
  if (Array.isArray(value)) return <div className="space-y-2">{value.map((item, index) => <article key={index} className="rounded-lg border border-white/10 bg-white/[0.035] p-3"><ReportContent value={item} /></article>)}</div>
  return <div className="space-y-4">{Object.entries(value).map(([key, child]) => {
    if (child == null || child === '' || (Array.isArray(child) && !child.length)) return null
    return <section key={key}><h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-cyan-300">{titleFor(key)}</h4><ReportContent value={child} /></section>
  })}</div>
}

export default function ProjectWorkspace() {
  const { projectId } = useParams()
  const { projects } = useOutletContext()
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
  const [webSearch] = useState(false)
  const [scope, setScope] = useState('project')
  const [savedNote, setSavedNote] = useState(false)
  const [conversationId, setConversationId] = useState(null)
  const [conversations, setConversations] = useState([])
  const [streamingStatus, setStreamingStatus] = useState('')
  const [executionId, setExecutionId] = useState(null)
  const [analyzingPaperIds, setAnalyzingPaperIds] = useState([])
  const [showJumpToLatest, setShowJumpToLatest] = useState(false)
  const [mobilePanelOpen, setMobilePanelOpen] = useState(false)
  const chatAbort = useRef(null)
  const chatHistoryRef = useRef(null)
  const chatNearBottom = useRef(true)

  useEffect(() => {
    let active = true
    async function initializeWorkspace() {
      try {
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
        setPapers([...synchronizedPapers, ...serverOnlyPapers])
        if (!localPapers.length && serverOnlyPapers[0]) {
          setSelectedPaperId(serverOnlyPapers[0].id)
          setSelectedPaperIds([serverOnlyPapers[0].id])
        }
        const conversationPage = await listConversations(projectId)
        let activeConversation = conversationPage.items[0]
        if (!activeConversation) activeConversation = await createConversation(projectId, `${project.name} research`)
        const refreshed = await listConversations(projectId)
        if (!active) return
        setConversations(refreshed.items)
        setConversationId(activeConversation.id)
        const messagePage = await getMessages(activeConversation.id)
        if (active) setChatMessages(messagePage.items.map((message) => ({ role: message.role, content: message.content, id: message.id })))
      } catch (initializationError) {
        if (active) {
          const message = initializationError.message || 'Could not synchronize this project with the research server.'
          setPapers((items) => items.map((paper) => paper.serverPaperId ? paper : { ...paper, uploadStatus: 'failed', uploadError: message }))
          setError(message)
        }
      }
    }
    if (project) initializeWorkspace()
    return () => { active = false }
  }, [projectId, project])

  useEffect(() => {
    if (chatNearBottom.current) {
      const node = document.getElementById('research-chat-end')
      node?.scrollIntoView({ behavior: 'smooth', block: 'end' })
      setShowJumpToLatest(false)
    } else setShowJumpToLatest(true)
  }, [chatMessages])

  const selectedPaper = papers.find((paper) => paper.id === selectedPaperId)
  const gaps = useMemo(() => {
    const reportData = report?.report ?? report
    const possible = reportData?.potential_research_gaps ?? reportData?.research_gaps ?? reportData?.gaps
    return Array.isArray(possible) ? possible : []
  }, [report])

  if (!project) return <div className="flex min-h-[70vh] items-center justify-center bg-slate-950 p-8 text-center text-white"><div><FolderOpen size={34} className="mx-auto text-slate-500" /><h1 className="mt-4 text-xl font-semibold">Project not found</h1><p className="mt-2 text-sm text-slate-400">This project may have been removed from this browser.</p><Link to="/" className="mt-5 inline-flex rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold">Back to Knowledge Base Search</Link></div></div>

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
    if (!papers.length || loading) return
    if (action === 'cross' && papers.length < 2) {
      setError('Add at least two papers for cross-paper analysis.');
      return
    }
    const targetPapers = selectedPaperIds.length ? papers.filter((paper) => selectedPaperIds.includes(paper.id)) : papers
    setLoading(true); setError('')
    try {
      let resultData
      let kind
      if (action === 'paper') {
        const target = selectedPaper || papers[0]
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
      if (question) setChatMessages((items) => [...items, { role: 'user', content: question }, { role: 'assistant', content: `${kind} completed using ${papers.length} project paper${papers.length === 1 ? '' : 's'}. Open the Analysis Detail or Comparison tab to review the full report.` }])
    } catch (requestError) {
      setError(requestError.message || 'The project analysis could not be completed.')
      if (question) setChatMessages((items) => [...items, { role: 'user', content: question }, { role: 'assistant', content: requestError.message || 'The analysis could not be completed.' }])
    } finally { setLoading(false) }
  }

  async function sendQuestion(event) {
    event.preventDefault()
    const question = chatInput.trim()
    if (!question || loading) return
    if (scope === 'selected' && !selectedPaperIds.length) { setError('Select one or more papers in the Document List for this scope.'); return }
    setChatInput('')
    if (!conversationId) { setError('The research conversation is still being created. Try again shortly.'); return }
    const messageKey = window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`
    setChatMessages((items) => [...items, { role: 'user', id: messageKey, content: question }, { role: 'assistant', id: `pending-${messageKey}`, content: '', status: 'Reviewing your research request.' }])
    setLoading(true); setError(''); setStreamingStatus('Reviewing your research request.')
    const controller = new AbortController()
    chatAbort.current = controller
    try {
      await streamResearchChat(conversationId, {
        message: question,
        scope,
        selected_paper_ids: scope === 'selected' ? papers.filter((paper) => selectedPaperIds.includes(paper.id)).map((paper) => paper.serverPaperId).filter(Boolean) : [],
        web_search_enabled: webSearch,
        client_message_id: messageKey,
      }, (event, data) => {
        if (event === 'message_start') setExecutionId(data.execution_id)
        if (event === 'agent_status') setStreamingStatus(data.status || 'Reviewing the research results.')
        if (event === 'tool_start') setStreamingStatus(`Running ${data.tool.replaceAll('_', ' ')}…`)
        if (event === 'tool_result') setStreamingStatus(`${data.tool.replaceAll('_', ' ')} complete`)
        if (event === 'message_delta') {
          setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, content: item.content + data.content, status: '' } : item))
        }
        if (event === 'message_complete') {
          setExecutionId(null)
          setStreamingStatus('')
          setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, content: data.content || item.content, status: data.status } : item))
          listProjectReports(projectId).then(({ items }) => {
            if (!items.length) return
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
        }
      }, controller.signal)
    } catch (requestError) {
      if (requestError.name !== 'AbortError') setError(requestError.message || 'The research request could not be completed.')
      setChatMessages((items) => items.map((item, index) => index === items.length - 1 ? { ...item, status: 'Request failed' } : item))
    } finally {
      chatAbort.current = null
      setLoading(false)
      setExecutionId(null)
    }
  }

  async function startNewConversation() {
    try {
      const created = await createConversation(projectId, `${project.name} research`)
      const page = await listConversations(projectId)
      setConversations(page.items)
      setConversationId(created.id)
      setChatMessages([]); setReport(null); setReportKind('')
    } catch (conversationError) { setError(conversationError.message || 'Could not create a new conversation.') }
  }

  async function switchConversation(nextId) {
    setConversationId(nextId)
    try {
      const page = await getMessages(nextId)
      setChatMessages(page.items.map((message) => ({ role: message.role, content: message.content, id: message.id })))
    } catch (conversationError) { setError(conversationError.message || 'Could not load this conversation.') }
  }

  async function saveNote() {
    const lastAssistant = [...chatMessages].reverse().find((message) => message.role === 'assistant' && message.content)
    if (!lastAssistant) { setError('Ask a question or generate a report before saving a note.'); return }
    try {
      await saveResearchNote(projectId, lastAssistant.content, selectedPaper?.serverPaperId || null)
      setSavedNote(true); setError('')
    } catch (noteError) { setError(noteError.message || 'Could not save this research note.') }
  }

  function cancelChat() {
    if (chatAbort.current) chatAbort.current.abort()
    if (conversationId && executionId) cancelResearchExecution(conversationId, executionId).catch(() => {})
  }

  return <div className="project-workspace flex h-full min-h-0 w-full min-w-0 max-w-full flex-col overflow-hidden bg-[#0b1020] text-slate-200">
    <header className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 border-b border-white/10 bg-[#101629] px-4 py-2">
      <div className="flex min-w-0 items-center gap-3"><h1 className="truncate text-lg font-semibold tracking-tight text-white sm:text-xl">{project.name}</h1><span className="hidden items-center gap-2 rounded-full border border-slate-700 bg-slate-800/70 px-3 py-1 text-[11px] text-slate-300 sm:inline-flex"><span className="h-2 w-2 rounded-full bg-cyan-400" />Active Project <span className="text-slate-500">·</span> {papers.length} Papers <span className="text-slate-500">·</span> {gaps.length} Gaps</span><select aria-label="Research conversation" value={conversationId || ''} onChange={(event) => switchConversation(event.target.value)} className="max-w-36 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1.5 text-xs text-slate-200"><option value="" disabled>Conversation</option>{conversations.map((conversation) => <option key={conversation.id} value={conversation.id}>{conversation.title}</option>)}</select><button type="button" onClick={startNewConversation} className="rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:border-cyan-300/40"><Plus size={14} className="inline" /> New</button></div>
    </header>

    <div className="relative grid min-h-0 min-w-0 flex-1 grid-cols-1 grid-rows-1 lg:grid-cols-[minmax(0,1fr)_350px] xl:grid-cols-[minmax(0,1fr)_390px]">
      <section className="flex min-h-0 min-w-0 flex-col border-b border-white/10 lg:border-b-0 lg:border-r lg:border-white/10">
        <div ref={chatHistoryRef} onScroll={(event) => { const node = event.currentTarget; chatNearBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 100; if (chatNearBottom.current) setShowJumpToLatest(false) }} className="relative flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-5">
          <div className={`mx-auto flex w-full max-w-3xl flex-1 flex-col ${chatMessages.length === 0 && !report ? 'justify-center py-8' : 'justify-end py-6'}`}>
          {chatMessages.length === 0 && !report ? <div className="max-w-xl text-center"><div className="relative mx-auto flex h-20 w-20 items-center justify-center rounded-[26px] border border-cyan-300/20 bg-cyan-400/[0.07] text-cyan-300 shadow-[0_0_60px_rgba(34,211,238,0.09)]"><Sparkles size={34} /><span className="absolute -right-1 -top-1 rounded-full bg-cyan-300 p-1 text-slate-950"><Plus size={12} /></span></div><h2 className="mt-5 text-3xl font-semibold tracking-tight text-slate-200">Research Helper</h2><p className="mt-3 text-sm leading-6 text-slate-500">Ask about your project papers, compare findings, or identify research gaps.</p><p className="mt-10 flex items-center justify-center gap-2 text-xs text-slate-500"><Activity size={14} className="text-cyan-400" />Workspace ready{papers.length ? ` · ${papers.length} project papers loaded` : ' · Add papers to get started'}</p></div>
            : <div className="w-full space-y-7">{chatMessages.map((message, index) => <article key={message.id || index} className={`max-w-[90%] whitespace-pre-wrap text-sm leading-7 ${message.role === 'user' ? 'ml-auto rounded-2xl rounded-br-sm bg-violet-500/15 px-4 py-3 text-slate-100' : 'text-slate-300'}`}>{message.role === 'assistant' && <Sparkles size={15} className="mb-2 text-violet-300" />}{message.content}{message.status && <p className="mt-2 text-xs text-violet-300">{message.status}</p>}</article>)}{streamingStatus && loading && <p className="text-xs text-violet-300">{streamingStatus}</p>}<div id="research-chat-end" />{report && <div className="border-t border-white/10 py-4"><p className="text-xs font-semibold uppercase tracking-wide text-violet-300">Latest report · {reportKind}</p><button type="button" onClick={() => setActiveTab(reportKind.includes('Gaps') ? 'gaps' : 'analysis')} className="mt-2 inline-flex items-center gap-2 text-sm font-medium text-violet-300 hover:text-violet-200">Open report <ArrowUp className="rotate-45" size={15} /></button></div>}</div>}
          </div>
          {showJumpToLatest && <button type="button" onClick={() => { chatNearBottom.current = true; document.getElementById('research-chat-end')?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }} className="sticky bottom-3 left-1/2 z-10 mx-auto rounded-full border border-white/10 bg-slate-800 px-3 py-2 text-xs text-white shadow-lg">Jump to latest ↓</button>}
        </div>

        <div className="border-t border-cyan-400/30 bg-[#101629] p-2 sm:px-3 sm:pb-3">
          <form onSubmit={sendQuestion} className="mx-auto max-w-4xl rounded-xl border border-white/10 bg-[#111a2b] p-2">
            <textarea value={chatInput} onChange={(event) => setChatInput(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); sendQuestion(event) } }} rows={2} placeholder={papers.length ? `Ask about ${project.name}… (e.g., Which gap should I prioritize?)` : 'Add project papers to ask your research assistant…'} className="w-full resize-none bg-transparent px-2 py-1.5 text-sm text-slate-100 outline-none placeholder:text-slate-500" />
            <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-700/70 pt-2">
              <button type="button" onClick={() => runAction('cross')} disabled={papers.length < 2 || loading} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 hover:border-cyan-300/40 hover:bg-white/5 disabled:opacity-40"><ArrowUp className="rotate-45 text-cyan-300" size={14} />Compare Papers</button>
              <button type="button" onClick={() => fileInput.current?.click()} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 hover:border-cyan-300/40 hover:bg-white/5"><Paperclip size={14} />Upload Paper</button>
              <button type="button" onClick={saveNote} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 hover:border-amber-300/40 hover:bg-white/5"><Star size={14} className="text-amber-300" />{savedNote ? 'Note Saved' : 'Save Note'}</button>
              <button type="button" onClick={() => setMobilePanelOpen(true)} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-2.5 py-2 text-xs text-slate-300 lg:hidden"><BookOpen size={14} />Research panel</button>
              <span className="hidden h-6 w-px bg-slate-700 sm:block" />
              <label className="flex items-center gap-1.5 px-1 text-xs text-slate-400">Scope:<select value={scope} onChange={(event) => setScope(event.target.value)} className="bg-transparent font-medium text-slate-200 outline-none"><option value="project" className="bg-slate-900">Project</option><option value="selected" className="bg-slate-900">Selected papers</option></select><ChevronDown size={12} /></label>
              <button type="button" disabled title="Web search is not configured on this server" className="ml-auto inline-flex cursor-not-allowed items-center gap-2 px-2 py-1.5 text-xs text-slate-500">Web Search<span className="relative h-5 w-9 rounded-full bg-slate-600"><span className="absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white" /></span></button>
              {loading && <button type="button" onClick={cancelChat} className="rounded-lg border border-rose-400/30 px-2.5 py-2 text-xs text-rose-300">Cancel</button>}
              <button type="submit" disabled={!chatInput.trim() || loading} className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40">{loading ? <LoaderCircle size={17} className="animate-spin" /> : <><Sparkles size={15} />Send</>}</button>
            </div>
          </form>
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" multiple className="hidden" onChange={(event) => { addPapers(event.target.files); event.target.value = '' }} />
          {error && <p role="alert" className="mt-2 flex items-center gap-2 px-2 text-xs text-rose-300"><AlertCircle size={14} />{error}</p>}
        </div>
      </section>

      <aside className={`${mobilePanelOpen ? 'flex' : 'hidden'} absolute inset-x-0 bottom-0 top-0 z-20 min-h-0 min-w-0 flex-col border-t border-white/10 bg-[#0f1527] lg:static lg:flex lg:border-l lg:border-t-0`}>
        <div className="sticky top-0 z-10 flex h-12 shrink-0 border-b border-white/10 bg-[#0f1527]">
          {[["documents", "Documents"], ["analysis", "Analysis"], ["gaps", "Gaps"]].map(([id, label]) => <button type="button" key={id} onClick={() => { setActiveTab(id); setMobilePanelOpen(false) }} className={`relative flex-1 px-2 text-xs font-medium transition ${activeTab === id ? 'text-violet-300' : 'text-slate-400 hover:text-slate-200'}`}>{label}{activeTab === id && <span className="absolute inset-x-2 bottom-0 h-0.5 bg-violet-400" />}</button>)}
        </div>

        {activeTab === 'documents' ? <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3">
          <div className="flex items-center justify-between rounded-t-xl border border-slate-700 bg-slate-800/80 px-3 py-3 text-xs font-medium text-slate-300"><span className="flex items-center gap-2"><FileText size={14} />Paper <span className="text-cyan-300">↑</span></span><span>Status</span></div>
          <div className="rounded-b-xl border-x border-b border-slate-700">
            {papers.map((paper) => <div key={paper.id} className={`flex items-center gap-2 border-b border-white/[0.06] px-2 py-2.5 last:border-0 ${selectedPaperId === paper.id ? 'bg-violet-400/[0.08]' : 'hover:bg-white/[0.03]'}`}><input type="checkbox" checked={selectedPaperIds.includes(paper.id)} onChange={() => setSelectedPaperIds((ids) => ids.includes(paper.id) ? ids.filter((id) => id !== paper.id) : [...ids, paper.id])} aria-label={`Select ${paper.file.name} for chat scope`} /><button type="button" onClick={() => { setSelectedPaperId(paper.id); setActiveTab('analysis') }} className="min-w-0 flex-1 text-left"><span className="flex items-center gap-2 text-sm text-slate-200"><FileText size={15} className="shrink-0 text-slate-500" /><span className="truncate">{paper.file.name}</span></span><span className="mt-1 block truncate pl-[23px] text-[11px] text-slate-500">PDF · {(paper.file.size / 1024 / 1024).toFixed(1)} MB{paper.uploadedAt ? ' \u00b7 ' + new Date(paper.uploadedAt).toLocaleDateString() : ''}</span>{paper.uploadError && <span className="mt-1 block truncate pl-[23px] text-[11px] text-rose-300">{paper.uploadError}</span>}</button><span title={paper.analysis ? 'Analysis completed' : paper.analysisStatus === 'failed' ? 'Analysis failed' : paper.serverPaperId ? 'Analysis not started' : 'Upload in progress'} className={`shrink-0 text-[10px] ${paper.analysis ? 'text-emerald-300' : paper.analysisStatus === 'failed' ? 'text-rose-300' : 'text-slate-500'}`}>{paper.analysis ? 'Analyzed' : paper.analysisStatus === 'failed' ? 'Failed' : paper.uploadStatus === 'uploading' ? `${paper.uploadProgress || 0}%` : paper.serverPaperId ? 'Ready' : 'Queued'}</span><button type="button" onClick={() => analyzePaper(paper)} disabled={!paper.serverPaperId || analyzingPaperIds.includes(paper.id) || paper.uploadStatus === 'uploading'} title={paper.analysis ? 'Open existing analysis' : 'Analyze'} aria-label={paper.analysis ? `Open analysis for ${paper.file.name}` : `Analyze ${paper.file.name}`} className="rounded-full p-1.5 text-violet-300 transition hover:bg-violet-400/15 hover:text-violet-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400 disabled:opacity-40">{analyzingPaperIds.includes(paper.id) ? <LoaderCircle size={17} className="animate-spin" /> : paper.analysis ? <CheckCircle2 size={17} /> : <PlayCircle size={17} />}</button>{paper.uploadStatus === 'failed' && <button type="button" onClick={() => uploadPaper(paper)} title="Retry upload" className="rounded p-1 text-xs text-cyan-300">Retry</button>}<button type="button" onClick={() => removePaper(paper)} title="Remove from this project" aria-label={`Remove ${paper.file.name}`} className="rounded p-1 text-slate-500 hover:bg-rose-400/10 hover:text-rose-300"><Trash2 size={14} /></button></div>)}
            {!papers.length && <div className="px-4 py-10 text-center"><FileText size={22} className="mx-auto text-slate-600" /><p className="mt-3 text-sm text-slate-400">No project papers yet</p><p className="mt-1 text-xs text-slate-500">Upload PDFs to begin your project.</p></div>}
          </div>
          <button type="button" onClick={() => fileInput.current?.click()} className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-slate-700 py-3 text-xs font-medium text-slate-400 hover:border-cyan-400/50 hover:text-cyan-300"><Plus size={15} />Add papers to project</button>
          <section className="mt-3 rounded-xl border border-slate-700 bg-[#121a2d]/95 p-3">
            <div className="flex items-center justify-between"><div><h2 className="text-xs font-semibold text-slate-200">Gap Dashboard</h2><p className="mt-0.5 text-[10px] text-slate-500">{gaps.length} identified</p></div><button type="button" disabled={!papers.length || loading} onClick={() => runAction('gaps')} className="rounded-md px-2 py-1 text-[10px] font-medium text-violet-300 hover:bg-violet-400/10 disabled:opacity-40">{gaps.length ? 'Refresh' : 'Analyze gaps'}</button></div>
            {gaps.length ? <div className="mt-2 max-h-40 space-y-1.5 overflow-y-auto">{gaps.slice(0, 5).map((gap, index) => <button type="button" key={gap.gap_id || index} onClick={() => { setSelectedGapIndex(index); setActiveTab('gaps') }} className="w-full rounded-lg border border-white/[0.06] px-2.5 py-2 text-left hover:bg-white/[0.04]"><span className="block truncate text-[11px] font-medium text-slate-200">{gap.gap_title || gap.title || `Research gap ${index + 1}`}</span><span className="mt-0.5 line-clamp-2 block text-[10px] leading-4 text-slate-500">{gap.gap_description || gap.description || gap.why_it_matters || ''}</span>{gap.primary_dimension && <span className="mt-1 inline-block text-[9px] text-violet-300">{titleFor(gap.primary_dimension)}</span>}</button>)}</div> : <p className="mt-2 text-[11px] leading-4 text-slate-500">Analyze selected papers to see the gap summary here.</p>}
          </section>
        </div> : activeTab === 'analysis' ? <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
          <div className="mb-4"><label className="text-[11px] font-medium uppercase tracking-wide text-slate-500" htmlFor="analysis-paper">Paper report</label><select id="analysis-paper" value={selectedPaperId || ''} onChange={(event) => setSelectedPaperId(event.target.value)} className="mt-1 w-full rounded-lg border border-white/10 bg-slate-900 px-3 py-2 text-sm text-slate-200">{papers.map((paper) => <option key={paper.id} value={paper.id}>{paper.file.name} · {paper.analysis ? 'Analyzed' : paper.analysisStatus === 'failed' ? 'Failed' : 'Not analyzed'}</option>)}</select></div>
          {reportKind.includes('Comparison') && report ? <ReportContent value={report.report ?? report} /> : selectedPaper?.analysis ? <ReportContent value={selectedPaper.analysis} /> : selectedPaper ? <div className="rounded-xl border border-dashed border-white/10 p-5 text-center"><BookOpen size={22} className="mx-auto text-slate-600" /><p className="mt-3 text-sm text-slate-300">{selectedPaper.analysisStatus === 'failed' ? 'Analysis failed' : 'No saved analysis yet'}</p><button type="button" disabled={loading || !selectedPaper.serverPaperId || analyzingPaperIds.includes(selectedPaper.id)} onClick={() => analyzePaper(selectedPaper)} className="mt-3 rounded-lg bg-violet-500/15 px-3 py-2 text-xs font-semibold text-violet-300 hover:bg-violet-500/25 disabled:opacity-50">{analyzingPaperIds.includes(selectedPaper.id) ? 'Analyzing…' : 'Analyze paper'}</button></div> : <p className="text-sm text-slate-500">Upload a paper to read its analysis.</p>}
        </div> : <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
          <div className="mb-4 flex items-center justify-between"><div><p className="text-xs font-semibold uppercase tracking-wide text-violet-300">Research opportunities</p><h2 className="mt-1 text-base font-semibold text-white">Gap analysis</h2></div><span className="text-xs text-slate-400">{selectedPaperIds.length} selected</span></div>
          {gaps.length ? <><div className="mb-4 grid grid-cols-3 gap-2 text-center">{['high', 'medium', 'low'].map((level) => <div key={level} className="rounded-lg bg-white/[0.04] p-2"><p className="text-lg font-semibold text-slate-100">{gaps.filter((gap) => String(gap.confidence || '').toLowerCase() === level).length}</p><p className="text-[10px] capitalize text-slate-500">{level} confidence</p></div>)}</div><div className="mb-4 flex gap-1 overflow-x-auto">{gaps.map((gap, index) => <button type="button" key={gap.gap_id || index} onClick={() => setSelectedGapIndex(index)} className={`shrink-0 rounded-md px-2 py-1.5 text-[10px] ${selectedGapIndex === index ? 'bg-violet-500/15 text-violet-300' : 'text-slate-400 hover:bg-white/[0.05]'}`}>{gap.gap_id || `Gap ${index + 1}`}</button>)}</div>{gaps[selectedGapIndex] && <article className="space-y-3 border-b border-white/[0.08] pb-4"><div><h3 className="text-sm font-semibold text-slate-100">{gaps[selectedGapIndex].gap_title || gaps[selectedGapIndex].title || 'Research gap'}</h3><p className="mt-1 text-xs leading-5 text-slate-400">{gaps[selectedGapIndex].gap_description || gaps[selectedGapIndex].description || ''}</p></div>{gaps[selectedGapIndex].why_it_matters && <section><h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Why it matters</h4><p className="mt-1 text-xs leading-5 text-slate-300">{gaps[selectedGapIndex].why_it_matters}</p></section>}<div className="flex flex-wrap gap-2">{gaps[selectedGapIndex].primary_dimension && <span className="rounded-full bg-violet-400/10 px-2 py-1 text-[10px] text-violet-300">{titleFor(gaps[selectedGapIndex].primary_dimension)}</span>}{gaps[selectedGapIndex].gap_origin && <span className="rounded-full bg-white/[0.05] px-2 py-1 text-[10px] text-slate-400">{titleFor(gaps[selectedGapIndex].gap_origin)}</span>}{gaps[selectedGapIndex].confidence && <span className="rounded-full bg-white/[0.05] px-2 py-1 text-[10px] text-slate-400">{titleFor(gaps[selectedGapIndex].confidence)} confidence</span>}</div>{gaps[selectedGapIndex].supporting_papers?.length > 0 && <section><h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Supporting papers</h4><ul className="mt-1 list-inside list-disc space-y-1 text-xs text-slate-300">{gaps[selectedGapIndex].supporting_papers.map((paper, index) => <li key={index}>{paper}</li>)}</ul></section>}{gaps[selectedGapIndex].evidence?.length > 0 && <section><h4 className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Evidence</h4>{gaps[selectedGapIndex].evidence.map((evidence, index) => <blockquote key={index} className="mt-2 border-l-2 border-violet-400/50 pl-3 text-xs leading-5 text-slate-400"><p>{evidence.observation}</p><footer className="mt-1 text-[10px] text-slate-500">{evidence.paper}{evidence.page_or_section ? ` · ${evidence.page_or_section}` : ''}</footer></blockquote>)}</section>}</article>}{report?.report?.proposed_research_opportunities?.length > 0 && <section className="mt-4"><h3 className="text-xs font-semibold text-slate-200">Research opportunities</h3>{report.report.proposed_research_opportunities.map((opportunity, index) => <article key={index} className="border-b border-white/[0.07] py-3"><p className="text-xs font-medium text-slate-200">{opportunity.research_question}</p><p className="mt-1 text-xs leading-5 text-slate-400">{opportunity.proposed_approach}</p>{opportunity.expected_contribution && <p className="mt-1 text-[11px] text-slate-500">Expected contribution: {opportunity.expected_contribution}</p>}</article>)}</section>}{report?.report?.overall_conclusion && <p className="mt-4 text-xs leading-5 text-slate-400">{report.report.overall_conclusion}</p>}</> : <div className="py-10 text-center"><p className="text-sm text-slate-400">No gap report loaded</p><p className="mt-1 text-xs text-slate-500">Run the project gap analyzer using selected documents.</p><button type="button" disabled={!papers.length || loading} onClick={() => runAction('gaps')} className="mt-3 rounded-lg bg-violet-500/15 px-3 py-2 text-xs font-semibold text-violet-300 disabled:opacity-50">{loading ? 'Analyzing…' : 'Analyze research gaps'}</button></div>}
        </div>}
      </aside>
    </div>
  </div>
}
