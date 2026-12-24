import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  getDocuments,
  startSingleProcessing,
  startBatchProcessing,
  getProcessingStatus,
} from "../services/documentService";
import {
  ArrowUpRight,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Clock,
  Compass,
  Cpu,
  Database,
  ExternalLink,
  FileText,
  HardDrive,
  Image as ImageIcon,
  Layers,
  Link2,
  LoaderCircle,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Users,
  X,
} from "lucide-react";
import { doiHref, doiText, sourceLabel } from "../utils/papers";
import { keepPending, toggleDocument, togglePage } from "../utils/documentSelection";

const PAGE_SIZES = [10, 25, 50, 100]; // 100 is the API's maximum.
const DEFAULT_PAGE_SIZE = 25;
const PAGE_SIZE_KEY = "topicdoc-documents-page-size";
const SEARCH_DEBOUNCE_MS = 300;
const BATCH_SIZES = [1, 2, 3, 5, 10];
// Used until the server reports its own limit (max_batch_size).
const DEFAULT_MAX_SELECTION = 10;

function readPageSize() {
  try {
    const value = Number(window.localStorage.getItem(PAGE_SIZE_KEY));
    return PAGE_SIZES.includes(value) ? value : DEFAULT_PAGE_SIZE;
  } catch {
    return DEFAULT_PAGE_SIZE;
  }
}

// Identifies one page request, to tell whether the rows on screen are current.
const queryKey = ({ page, pageSize, search, status }) =>
  JSON.stringify([page, pageSize, search, status]);

// One place for how each processing status looks.
const STATUS_META = {
  completed: {
    label: "Indexed",
    Icon: CircleCheck,
    badge: "border-emerald-200 bg-emerald-50 text-emerald-700",
    dot: "bg-emerald-500",
  },
  pending: {
    label: "Pending",
    Icon: Clock,
    badge: "border-amber-200 bg-amber-50 text-amber-700",
    dot: "bg-amber-400",
  },
  processing: {
    label: "Processing",
    Icon: LoaderCircle,
    badge: "border-indigo-200 bg-indigo-50 text-indigo-700",
    dot: "bg-indigo-500",
  },
  failed: {
    label: "Failed",
    Icon: CircleAlert,
    badge: "border-red-200 bg-red-50 text-red-700",
    dot: "bg-red-500",
  },
};

function formatFileSize(bytes) {
  if (!bytes) return "0 B";

  const units = ["B", "KB", "MB", "GB"];
  let size = bytes;
  let unitIndex = 0;

  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex++;
  }

  return `${size.toFixed(size >= 10 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

function formatDate(date) {
  if (!date) return "—";

  return new Date(date).toLocaleDateString("en-US", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function formatDateTime(date) {
  if (!date) return "—";

  return new Date(date).toLocaleString("en-US", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function publicationYear(date) {
  const match = /^(\d{4})/.exec(String(date || ""));
  return match ? match[1] : null;
}

function authorLine(authors) {
  if (!authors?.length) return null;
  return authors.length > 2 ? `${authors[0]} et al.` : authors.join(" & ");
}

function Documents() {
  // The current page of rows, and the totals that came with it.
  const [documents, setDocuments] = useState([]);
  const [total, setTotal] = useState(0);
  const [statusCounts, setStatusCounts] = useState(null);
  const [library, setLibrary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // Query: searching and filtering happen on the server, across every page.
  const [searchQuery, setSearchQuery] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(readPageSize);
  const [loadedKey, setLoadedKey] = useState(null);
  const [selectedDocument, setSelectedDocument] = useState(null);
  const [processingStatus, setProcessingStatus] = useState(null);
  const [batchLimit, setBatchLimit] = useState(3);
  // Pending documents picked for the next batch; kept across pages and filters.
  const [selectedIds, setSelectedIds] = useState([]);
  const [processingAction, setProcessingAction] = useState(false);
  const [processingDocumentId, setProcessingDocumentId] = useState(null);
  const [actionError, setActionError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const wasProcessingRef = useRef(false);
  const pollingRef = useRef(false);
  const messageTimeoutRef = useRef(null);
  const searchInputRef = useRef(null);
  const librarySectionRef = useRef(null);
  // The latest query, read by loadDocuments so background refreshes (while
  // processing) reload the page the user is looking at.
  const queryRef = useRef({ page: 1, pageSize, search: "", status: "all" });
  // Only the newest request may update the table.
  const requestIdRef = useRef(0);

  const showTemporaryMessage = useCallback((message) => {
    setActionMessage(message);

    if (messageTimeoutRef.current) {
      clearTimeout(messageTimeoutRef.current);
    }

    messageTimeoutRef.current = setTimeout(() => {
      setActionMessage("");
      messageTimeoutRef.current = null;
    }, 4000);
  }, []);

  // Loads the page described by queryRef. `silent` is for background refreshes
  // while processing: they never show loading or replace the table with an error.
  const loadDocuments = useCallback(async (silent = false) => {
    const query = queryRef.current;
    const requestId = ++requestIdRef.current;

    try {
      // Do not set state before the first await. This keeps the loading
      // effect compatible with React's set-state-in-effect rule.
      const data = await getDocuments({
        limit: query.pageSize,
        offset: (query.page - 1) * query.pageSize,
        search: query.search,
        status: query.status,
      });

      if (requestId !== requestIdRef.current) return;

      const updatedDocuments = data.documents || [];
      const matching = data.total ?? updatedDocuments.length;

      // The page no longer exists (e.g. its rows moved to another status
      // while filtering): go to the last page, which triggers a new load.
      const lastPage = Math.max(1, Math.ceil(matching / query.pageSize));
      if (query.page > lastPage) {
        setPage(lastPage);
        return;
      }

      setDocuments(updatedDocuments);
      setSelectedIds((current) => keepPending(current, updatedDocuments));
      setTotal(matching);
      setStatusCounts(data.status_counts || null);
      setLibrary(data.library || null);
      setLoadedKey(queryKey(query));
      setSelectedDocument((currentDocument) => {
        if (!currentDocument) return currentDocument;

        return (
          updatedDocuments.find(
            (document) => document.document_id === currentDocument.document_id,
          ) || currentDocument
        );
      });

      if (!silent) setError("");
    } catch (err) {
      if (requestId !== requestIdRef.current) return;

      if (!silent) {
        setError(err.message || "Failed to load documents.");
        setLoadedKey(queryKey(query));
      }
    } finally {
      if (!silent && requestId === requestIdRef.current) setLoading(false);
    }
  }, []);

  // A visible reload (Refresh / Try again): show loading, then fetch.
  const reloadDocuments = () => {
    setLoading(true);
    void loadDocuments();
  };

  // Keep queryRef in step with the query state, then load that page whenever
  // it changes (also the initial load).
  useEffect(() => {
    queryRef.current = { page, pageSize, search: debouncedSearch, status: statusFilter };
    void loadDocuments();
  }, [page, pageSize, debouncedSearch, statusFilter, loadDocuments]);

  // Search runs on the server, so wait for a pause in typing.
  useEffect(() => {
    const value = searchQuery.trim();
    const timeoutId = setTimeout(() => {
      // A new search starts again from the first page.
      if (queryRef.current.search !== value) {
        setDebouncedSearch(value);
        setPage(1);
      }
    }, SEARCH_DEBOUNCE_MS);

    return () => clearTimeout(timeoutId);
  }, [searchQuery]);

  useEffect(() => {
    try {
      window.localStorage.setItem(PAGE_SIZE_KEY, String(pageSize));
    } catch {
      // The choice still applies for this visit.
    }
  }, [pageSize]);

  const changeStatusFilter = (status) => {
    setStatusFilter(status);
    setPage(1);
  };

  const changePageSize = (size) => {
    // Keep the first row on screen in view: open the page that contains it.
    setPage((current) => Math.floor(((current - 1) * pageSize) / size) + 1);
    setPageSize(size);
  };

  const goToPage = (nextPage) => {
    setPage(nextPage);

    // Scroll only the content area, back to the top of the Library section.
    // (scrollIntoView would also scroll the layout itself, moving the sidebar.)
    const section = librarySectionRef.current;
    const scroller = section?.closest("main");
    if (section && scroller) {
      scroller.scrollTo({
        top:
          section.getBoundingClientRect().top -
          scroller.getBoundingClientRect().top +
          scroller.scrollTop -
          16,
        behavior: "smooth",
      });
    }
  };

  const clearSearch = () => {
    setSearchQuery("");
    setDebouncedSearch("");
    setPage(1);
  };

  // Check processing status once on page load. Continue polling only while a
  // processing job is active; the recursive timeout avoids overlapping requests.
  const isProcessingActive = processingStatus?.is_running;

  useEffect(() => {
    // `undefined` means the initial status has not been checked yet.
    // When status is idle, do not start another request or interval.
    if (isProcessingActive === false) {
      return undefined;
    }

    let cancelled = false;
    let timeoutId = null;

    async function refreshProcessingStatus() {
      // A previous request may still be resolving during an effect transition.
      if (pollingRef.current) {
        if (!cancelled) {
          timeoutId = setTimeout(refreshProcessingStatus, 250);
        }
        return;
      }

      pollingRef.current = true;
      let shouldContinuePolling = false;

      try {
        const status = await getProcessingStatus();
        if (cancelled) return;

        setProcessingStatus(status);

        // Refresh the document table when stale documents are recovered.
        if (status.recovered_documents > 0) {
          showTemporaryMessage(
            `${status.recovered_documents} stale document(s) recovered and moved to pending.`,
          );
          await loadDocuments(true);
        }

        if (status.is_running) {
          wasProcessingRef.current = true;
          shouldContinuePolling = true;

          // Refresh document rows and statistics while processing is active.
          await loadDocuments(true);
        } else if (wasProcessingRef.current) {
          // The job has transitioned from running to finished.
          wasProcessingRef.current = false;
          await loadDocuments(true);

          const completed = status.completed || 0;
          const failed = status.failed || 0;
          const notStarted = Math.max(0, (status.total || 0) - (status.processed || 0));
          showTemporaryMessage(
            notStarted > 0
              ? `Processing stopped early: ${completed} completed, ${failed} failed, ${notStarted} not started and still pending. The embedding quota may have run out.`
              : failed === 0
              ? `Processing completed successfully (${completed} document${completed === 1 ? "" : "s"}).`
              : `Processing finished: ${completed} completed, ${failed} failed.`,
          );
        }
      } catch (err) {
        if (!cancelled) {
          console.error("Failed to fetch processing status:", err);
          // Retry after a short delay if the UI still believes processing is active.
          shouldContinuePolling = isProcessingActive === true;
        }
      } finally {
        pollingRef.current = false;
      }

      if (!cancelled && shouldContinuePolling) {
        timeoutId = setTimeout(refreshProcessingStatus, 2000);
      }
    }

    void refreshProcessingStatus();

    return () => {
      cancelled = true;
      if (timeoutId !== null) {
        clearTimeout(timeoutId);
      }
    };
  }, [isProcessingActive, loadDocuments, showTemporaryMessage]);

  // Clear the temporary-message timer only when the page unmounts.
  useEffect(() => {
    return () => {
      if (messageTimeoutRef.current) {
        clearTimeout(messageTimeoutRef.current);
      }
    };
  }, []);

  // Escape closes the details dialog; Ctrl/Cmd + K focuses the search field.
  useEffect(() => {
    function handleKeyDown(event) {
      if (event.key === "Escape") {
        setSelectedDocument(null);
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      }
    }

    window.addEventListener("keydown", handleKeyDown);

    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  async function handleSingleProcessing(document) {
    try {
      setProcessingDocumentId(document.document_id);
      setActionError("");
      setActionMessage("");

      const result = await startSingleProcessing(document.document_id);
      // The backend marks the job as running before returning this response.
      // Set the ref immediately so even very short jobs get a completion message.
      wasProcessingRef.current = true;
      setProcessingStatus((current) => ({
        ...(current || {}),
        is_running: true,
        mode: "single",
        total: 1,
        processed: 0,
        completed: 0,
        failed: 0,
      }));
      setActionMessage(result.message || "Document processing started.");
      await loadDocuments(true);
    } catch (err) {
      setActionError(err.message || "Unable to start document processing.");
    } finally {
      setProcessingDocumentId(null);
    }
  }

  // Processes the given documents, or the oldest pending ones without a list.
  async function handleBatchProcessing(documentIds = null) {
    try {
      setProcessingAction(true);
      setActionError("");
      setActionMessage("");

      const result = await startBatchProcessing(
        documentIds ? { documentIds } : { limit: batchLimit },
      );
      if (documentIds) setSelectedIds([]);

      if (result.total > 0) {
        wasProcessingRef.current = true;
        setProcessingStatus((current) => ({
          ...(current || {}),
          is_running: true,
          mode: "batch",
          total: result.total,
          processed: 0,
          completed: 0,
          failed: 0,
        }));
        setActionMessage(
          `Batch processing started for ${result.total} document(s).${
            result.skipped ? ` ${result.skipped} skipped: no longer pending.` : ""
          }`,
        );
      } else {
        showTemporaryMessage("No pending documents are available for processing.");
      }

      await loadDocuments(true);
    } catch (err) {
      setActionError(err.message || "Unable to start batch processing.");
    } finally {
      setProcessingAction(false);
    }
  }

  // Whole-library totals from the server (the stat cards and processing panel).
  const stats = useMemo(
    () => ({
      total: library?.total ?? 0,
      completed: library?.completed ?? 0,
      pending: library?.pending ?? 0,
      processing: library?.processing ?? 0,
      failed: library?.failed ?? 0,
      totalSize: library?.total_size ?? 0,
      totalChunks: library?.total_chunks ?? 0,
    }),
    [library],
  );

  // Matches for the current search, per status (the filter tabs). Without a
  // search these equal the library totals.
  const tabCounts = statusCounts || {
    all: stats.total,
    completed: stats.completed,
    pending: stats.pending,
    processing: stats.processing,
    failed: stats.failed,
  };

  const isRunning = Boolean(processingStatus?.is_running);
  const maxSelection = processingStatus?.max_batch_size ?? DEFAULT_MAX_SELECTION;
  const selectionLocked = isRunning || processingAction;
  const selectionFull = selectedIds.length >= maxSelection;
  const pagePendingIds = documents
    .filter((document) => document.processing_status === "pending")
    .map((document) => document.document_id);
  const pageSelectedCount = pagePendingIds.filter((id) => selectedIds.includes(id)).length;
  const hasFilters = statusFilter !== "all" || debouncedSearch !== "";
  // The rows on screen belong to an older query while a new page loads.
  const currentKey = queryKey({ page, pageSize, search: debouncedSearch, status: statusFilter });
  const fetching = !loading && loadedKey !== currentKey;
  const searchPending = searchQuery.trim() !== debouncedSearch;
  const clearFilters = () => {
    clearSearch();
    setStatusFilter("all");
  };

  const filterTabs = [
    { id: "all", label: "All", count: tabCounts.all },
    { id: "completed", label: "Indexed", count: tabCounts.completed },
    { id: "pending", label: "Pending", count: tabCounts.pending },
    // Only shown while something is processing (or it is the active filter).
    ...(tabCounts.processing > 0 || statusFilter === "processing"
      ? [{ id: "processing", label: "Processing", count: tabCounts.processing }]
      : []),
    { id: "failed", label: "Failed", count: tabCounts.failed },
  ];

  const indexedPercent = stats.total ? Math.round((stats.completed / stats.total) * 100) : 0;

  return (
    <div className="mx-auto max-w-6xl pb-12">
      {/* Page header */}
      <header className="mb-7 flex flex-col gap-5 md:flex-row md:items-end md:justify-between">
        <div className="min-w-0">
          <h1 className="text-3xl font-bold tracking-tight text-slate-900">Documents</h1>
          <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-slate-500">
            Every paper registered in your knowledge base, and its progress from download to
            searchable index.
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={reloadDocuments}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw size={16} className={loading ? "animate-spin" : ""} />
            Refresh
          </button>
          <Link
            to="/admin/discovery"
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm shadow-indigo-600/20 transition hover:bg-indigo-700"
          >
            <Compass size={16} />
            Discover papers
          </Link>
        </div>
      </header>

      {/* Statistics: each card filters the table */}
      <div className="mb-6 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="All documents"
          value={stats.total}
          detail={`${formatFileSize(stats.totalSize)} · ${stats.totalChunks.toLocaleString()} chunks`}
          Icon={Database}
          tone="slate"
          active={statusFilter === "all"}
          onClick={() => changeStatusFilter("all")}
          loading={loading}
        />
        <StatCard
          label="Indexed"
          value={stats.completed}
          detail={stats.total ? `${indexedPercent}% of the library is searchable` : "Nothing indexed yet"}
          Icon={CircleCheck}
          tone="emerald"
          active={statusFilter === "completed"}
          onClick={() => changeStatusFilter("completed")}
          loading={loading}
        />
        <StatCard
          label="Pending"
          value={stats.pending}
          detail={
            stats.processing
              ? `${stats.processing} processing now`
              : stats.pending
              ? "Waiting to be processed"
              : "Nothing waiting"
          }
          Icon={Clock}
          tone="amber"
          active={statusFilter === "pending"}
          onClick={() => changeStatusFilter("pending")}
          loading={loading}
        />
        <StatCard
          label="Failed"
          value={stats.failed}
          detail={stats.failed ? "Need a retry" : "No failures"}
          Icon={CircleAlert}
          tone="red"
          active={statusFilter === "failed"}
          onClick={() => changeStatusFilter("failed")}
          loading={loading}
        />
      </div>

      {/* Processing */}
      <section className="mb-8 rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-4 p-5 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <Cpu size={19} />
            </div>
            <div className="min-w-0">
              <h2 className="text-base font-semibold text-slate-900">Processing</h2>
              <p className="mt-0.5 text-sm text-slate-500">
                {isRunning
                  ? "Documents are being split into chunks and embedded for search."
                  : stats.pending > 0
                  ? `${stats.pending} document${stats.pending === 1 ? " is" : "s are"} waiting to be chunked and embedded for search. Select up to ${maxSelection} in the library below, or process the oldest first.`
                  : "Every registered document has been processed."}
              </p>
            </div>
          </div>

          {/* Kept on one line on wide screens, however long the text beside it */}
          <div className="flex flex-wrap items-center gap-3 lg:shrink-0 lg:flex-nowrap">
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium text-slate-500">Batch size</span>
              <div role="radiogroup" aria-label="Batch size" className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
                {BATCH_SIZES.filter((size) => size <= maxSelection).map((size) => (
                  <button
                    key={size}
                    type="button"
                    role="radio"
                    aria-checked={batchLimit === size}
                    onClick={() => setBatchLimit(size)}
                    disabled={isRunning || processingAction}
                    className={`min-w-8 rounded-md px-2 py-1 text-xs font-semibold tabular-nums transition disabled:cursor-not-allowed ${
                      batchLimit === size
                        ? "bg-indigo-600 text-white shadow-sm"
                        : "text-slate-500 hover:bg-white hover:text-slate-800"
                    }`}
                  >
                    {size}
                  </button>
                ))}
              </div>
            </div>
            <button
              type="button"
              onClick={() => handleBatchProcessing()}
              disabled={isRunning || processingAction || stats.pending === 0}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-600/40 disabled:shadow-none"
            >
              {processingAction ? <LoaderCircle size={16} className="animate-spin" /> : <Play size={16} />}
              {stats.pending > 0
                ? `Process ${Math.min(batchLimit, stats.pending)} oldest`
                : "Nothing to process"}
            </button>
          </div>
        </div>

        {isRunning && <ProcessingProgress status={processingStatus} />}

        {(actionMessage || actionError) && (
          <div className="space-y-2 border-t border-slate-100 px-5 py-3">
            {actionMessage && (
              <div role="status" className="flex items-center gap-2 text-sm text-emerald-700">
                <CircleCheck size={16} className="shrink-0" />
                <span>{actionMessage}</span>
              </div>
            )}
            {actionError && (
              <div role="alert" className="flex items-center gap-2 text-sm text-red-700">
                <CircleAlert size={16} className="shrink-0" />
                <span className="min-w-0 flex-1">{actionError}</span>
                <button
                  type="button"
                  onClick={() => setActionError("")}
                  aria-label="Dismiss"
                  className="rounded-md p-1 opacity-70 transition hover:opacity-100"
                >
                  <X size={14} />
                </button>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Library */}
      <section aria-label="Registered documents" ref={librarySectionRef}>
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Library</h2>
          <p className="mt-0.5 text-sm text-slate-500">
            {loading
              ? "Loading documents…"
              : hasFilters
              ? `${total.toLocaleString()} matching document${total === 1 ? "" : "s"} of ${stats.total.toLocaleString()} · newest first`
              : `${stats.total.toLocaleString()} document${stats.total === 1 ? "" : "s"} · newest first`}
          </p>
        </div>

        {/* Toolbar: solid page-coloured backing so rows never show through.
            Sticky elements stop at the scroll container's padding edge, and AdminLayout's
            <main> has p-4 / sm:p-6 / lg:p-8: the negative top (and matching padding)
            pulls the backing up over that padding strip. */}
        <div className="sticky -top-4 z-20 -mx-2 mb-2 bg-slate-50 px-2 pt-4 pb-3 sm:-top-6 sm:pt-6 lg:-top-8 lg:pt-8">
          <div className="flex flex-col gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2.5 shadow-sm lg:flex-row lg:items-center lg:justify-between">
            <div role="tablist" aria-label="Filter by status" className="inline-flex flex-wrap self-start rounded-lg bg-slate-100 p-0.5">
              {filterTabs.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={statusFilter === tab.id}
                  onClick={() => changeStatusFilter(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-semibold transition ${
                    statusFilter === tab.id
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  {tab.id !== "all" && (
                    <span className={`h-1.5 w-1.5 rounded-full ${STATUS_META[tab.id].dot}`} aria-hidden="true" />
                  )}
                  {tab.label}
                  <span className={`rounded px-1 tabular-nums ${statusFilter === tab.id ? "bg-slate-100 text-slate-600" : "text-slate-400"}`}>
                    {tab.count}
                  </span>
                </button>
              ))}
            </div>

            <div className="group flex h-9 w-full items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 transition focus-within:border-indigo-400 focus-within:bg-white focus-within:ring-4 focus-within:ring-indigo-100 lg:w-80">
              {searchPending || (fetching && debouncedSearch) ? (
                <LoaderCircle size={15} className="shrink-0 animate-spin text-indigo-500" aria-label="Searching" />
              ) : (
                <Search size={15} className="shrink-0 text-slate-400 group-focus-within:text-indigo-500" />
              )}
              <input
                ref={searchInputRef}
                type="text"
                placeholder="Search all documents: title, author, DOI…"
                aria-label="Search all documents"
                maxLength={200}
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
                className="w-full bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400"
              />
              {searchQuery ? (
                <button
                  type="button"
                  onClick={clearSearch}
                  aria-label="Clear search"
                  className="rounded p-0.5 text-slate-400 transition hover:bg-slate-200 hover:text-slate-600"
                >
                  <X size={14} />
                </button>
              ) : (
                <kbd className="hidden shrink-0 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 font-sans text-[10px] font-medium text-slate-400 sm:inline">
                  Ctrl K
                </kbd>
              )}
            </div>
          </div>

          {selectedIds.length > 0 && (
            <div className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2.5">
              <p role="status" className="text-sm text-indigo-900">
                <span className="font-semibold tabular-nums">
                  {selectedIds.length} of {maxSelection}
                </span>{" "}
                selected
                {selectionFull && <span className="text-indigo-700"> · Batch limit reached</span>}
              </p>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedIds([])}
                  disabled={processingAction}
                  className="rounded-lg px-3 py-1.5 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:opacity-50"
                >
                  Clear
                </button>
                <button
                  type="button"
                  onClick={() => handleBatchProcessing(selectedIds)}
                  disabled={selectionLocked}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {processingAction ? <LoaderCircle size={14} className="animate-spin" /> : <Play size={14} />}
                  Process selected
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          {loading ? (
            <TableSkeleton />
          ) : error ? (
            <div className="flex min-h-64 flex-col items-center justify-center gap-3 px-6 py-12 text-center">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-red-50 text-red-600">
                <CircleAlert size={22} />
              </div>
              <div>
                <p className="font-semibold text-slate-900">Couldn’t load documents</p>
                <p className="mt-1 text-sm text-slate-500">{error}</p>
              </div>
              <button
                type="button"
                onClick={reloadDocuments}
                className="mt-1 inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
              >
                <RefreshCw size={15} />
                Try again
              </button>
            </div>
          ) : stats.total === 0 ? (
            <div className="flex min-h-64 flex-col items-center justify-center gap-3 px-6 py-12 text-center">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                <FileText size={22} />
              </div>
              <div>
                <p className="font-semibold text-slate-900">No documents yet</p>
                <p className="mt-1 max-w-sm text-sm text-slate-500">
                  Find papers in Research Discovery and add them to your library. They will appear here.
                </p>
              </div>
              <Link
                to="/admin/discovery"
                className="mt-1 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700"
              >
                <Compass size={15} />
                Discover papers
              </Link>
            </div>
          ) : documents.length === 0 ? (
            <div className="flex min-h-48 flex-col items-center justify-center gap-2 px-6 py-10 text-center">
              <Search size={22} className="text-slate-300" />
              <p className="font-semibold text-slate-900">No documents match</p>
              <p className="text-sm text-slate-500">
                Try a different search term or status.{" "}
                <button type="button" onClick={clearFilters} className="font-semibold text-indigo-600 hover:underline">
                  Clear filters
                </button>
              </p>
            </div>
          ) : (
            <>
            <div
              className={`overflow-x-auto transition-opacity ${fetching ? "opacity-60" : ""}`}
              aria-busy={fetching}
            >
              <table className="w-full min-w-[820px] text-left">
                <thead className="border-b border-slate-200 bg-slate-50">
                  <tr className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    <th scope="col" className="w-10 py-3 pl-5">
                      <SelectionCheckbox
                        label={`Select pending documents on this page (up to ${maxSelection} in total)`}
                        checked={pageSelectedCount > 0 && pageSelectedCount === pagePendingIds.length}
                        indeterminate={pageSelectedCount > 0 && pageSelectedCount < pagePendingIds.length}
                        disabled={
                          selectionLocked ||
                          pagePendingIds.length === 0 ||
                          (selectionFull && pageSelectedCount === 0)
                        }
                        onChange={() =>
                          setSelectedIds((current) => togglePage(current, pagePendingIds, maxSelection))
                        }
                      />
                    </th>
                    <th scope="col" className="px-4 py-3">Document</th>
                    <th scope="col" className="px-4 py-3">Source</th>
                    <th scope="col" className="px-4 py-3">Status</th>
                    <th scope="col" className="px-4 py-3">Index</th>
                    <th scope="col" className="px-4 py-3">Added</th>
                    <th scope="col" className="px-5 py-3 text-right">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>

                <tbody className="divide-y divide-slate-100">
                  {documents.map((document) => (
                    <DocumentRow
                      key={document.document_id}
                      document={document}
                      selected={selectedIds.includes(document.document_id)}
                      selectionFull={selectionFull}
                      selectionLocked={selectionLocked}
                      maxSelection={maxSelection}
                      onToggleSelected={() =>
                        setSelectedIds((current) =>
                          toggleDocument(current, document.document_id, maxSelection),
                        )
                      }
                      onOpen={() => setSelectedDocument(document)}
                      onProcess={() => handleSingleProcessing(document)}
                      processDisabled={isRunning || processingDocumentId === document.document_id}
                      starting={processingDocumentId === document.document_id}
                    />
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              pageSize={pageSize}
              total={total}
              fetching={fetching}
              onPageChange={goToPage}
              onPageSizeChange={changePageSize}
            />
            </>
          )}
        </div>
      </section>

      {/* Document details */}
      {selectedDocument && (
        <DocumentDetailsModal
          document={selectedDocument}
          onClose={() => setSelectedDocument(null)}
          onProcess={() => handleSingleProcessing(selectedDocument)}
          processDisabled={isRunning || processingDocumentId === selectedDocument.document_id}
          starting={processingDocumentId === selectedDocument.document_id}
        />
      )}
    </div>
  );
}

/* -------------------------------------------------------------------------- */

const STAT_TONES = {
  slate: { icon: "bg-slate-100 text-slate-600", ring: "border-slate-400 ring-slate-400" },
  emerald: { icon: "bg-emerald-50 text-emerald-600", ring: "border-emerald-500 ring-emerald-500" },
  amber: { icon: "bg-amber-50 text-amber-600", ring: "border-amber-500 ring-amber-500" },
  red: { icon: "bg-red-50 text-red-600", ring: "border-red-500 ring-red-500" },
};

function StatCard({ label, value, detail, Icon, tone, active, onClick, loading }) {
  const styles = STAT_TONES[tone];
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`group rounded-2xl border bg-white p-4 text-left shadow-sm transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 ${
        active ? `ring-1 ${styles.ring}` : "border-slate-200 hover:border-slate-300 hover:shadow-md"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-medium text-slate-500">{label}</p>
        <div className={`flex h-8 w-8 items-center justify-center rounded-lg ${styles.icon}`}>
          <Icon size={17} />
        </div>
      </div>
      {loading ? (
        <div className="mt-2 h-8 w-14 animate-pulse rounded-md bg-slate-100" />
      ) : (
        <p className="mt-1 text-3xl font-bold tabular-nums tracking-tight text-slate-900">{value}</p>
      )}
      <p className="mt-1 truncate text-xs text-slate-500">{loading ? " " : detail}</p>
    </button>
  );
}

function StatusBadge({ status }) {
  const meta = STATUS_META[status] || STATUS_META.pending;
  const { Icon } = meta;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${meta.badge}`}>
      <Icon size={12} className={status === "processing" ? "animate-spin" : ""} />
      {meta.label}
    </span>
  );
}

function ProcessButton({ status, onClick, disabled, starting, size = "sm" }) {
  if (status !== "pending" && status !== "failed") return null;
  const retry = status === "failed";
  const Icon = starting ? LoaderCircle : retry ? RotateCcw : Play;
  const sizing = size === "md" ? "px-4 py-2.5 text-sm" : "px-2.5 py-1.5 text-xs";
  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation();
        onClick();
      }}
      disabled={disabled}
      className={`inline-flex items-center gap-1.5 rounded-lg border font-semibold transition disabled:cursor-not-allowed disabled:opacity-50 ${sizing} ${
        retry
          ? "border-red-200 bg-red-50 text-red-700 hover:bg-red-100"
          : "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100"
      }`}
    >
      <Icon size={14} className={starting ? "animate-spin" : ""} />
      {retry ? "Retry" : "Process"}
    </button>
  );
}

function SelectionCheckbox({ label, title, checked, indeterminate = false, disabled, onChange }) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      title={title || label}
      checked={checked}
      disabled={disabled}
      onChange={onChange}
      ref={(element) => {
        if (element) element.indeterminate = indeterminate;
      }}
      className="h-4 w-4 cursor-pointer rounded border-slate-300 accent-indigo-600 disabled:cursor-not-allowed disabled:opacity-40"
    />
  );
}

function DocumentRow({
  document,
  selected,
  selectionFull,
  selectionLocked,
  maxSelection,
  onToggleSelected,
  onOpen,
  onProcess,
  processDisabled,
  starting,
}) {
  const status = document.processing_status;
  const title = document.title || document.original_filename;
  const authors = authorLine(document.authors);
  const year = publicationYear(document.published_date);

  return (
    <tr
      onClick={onOpen}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen();
        }
      }}
      tabIndex={0}
      aria-label={`View details for ${title}`}
      className="group cursor-pointer align-top transition-colors hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-indigo-500"
    >
      {/* Clicks around the checkbox must not open the details. */}
      <td className="cursor-default py-4 pl-5" onClick={(event) => event.stopPropagation()}>
        {status === "pending" && (
          <div className="flex h-10 items-center">
            <SelectionCheckbox
              label={`Select ${title}`}
              title={
                selectionFull && !selected
                  ? `Up to ${maxSelection} documents can be processed at once`
                  : "Select for processing"
              }
              checked={selected}
              disabled={selectionLocked || (selectionFull && !selected)}
              onChange={onToggleSelected}
            />
          </div>
        )}
      </td>

      <td className="px-4 py-4">
        <div className="flex items-start gap-3">
          <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
            <FileText size={17} />
          </div>
          <div className="min-w-0">
            <p className="line-clamp-2 max-w-xl text-sm font-semibold leading-snug text-slate-900 group-hover:text-indigo-700">
              {title}
            </p>
            {(authors || year) && (
              <p className="mt-1 truncate text-xs text-slate-500">
                {[authors, year].filter(Boolean).join(" · ")}
              </p>
            )}
            {status === "failed" && document.processing_error && (
              <p className="mt-1.5 flex max-w-xl items-start gap-1.5 text-xs text-red-600">
                <CircleAlert size={13} className="mt-px shrink-0" />
                <span className="line-clamp-2">{document.processing_error}</span>
              </p>
            )}
          </div>
        </div>
      </td>

      <td className="px-4 py-4">
        <span className="inline-block whitespace-nowrap rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
          {sourceLabel(document.source_name)}
        </span>
      </td>

      <td className="px-4 py-4">
        <StatusBadge status={status} />
        {status === "completed" && document.processed_at && (
          <p className="mt-1 whitespace-nowrap text-[11px] text-slate-400">{formatDate(document.processed_at)}</p>
        )}
      </td>

      <td className="px-4 py-4 text-sm">
        <p className="whitespace-nowrap font-medium tabular-nums text-slate-700">
          {status === "completed" ? `${(document.chunk_count ?? 0).toLocaleString()} chunks` : "—"}
        </p>
        <p className="mt-0.5 whitespace-nowrap text-xs tabular-nums text-slate-400">
          {formatFileSize(document.file_size)}
          {status === "completed" && Number.isFinite(document.figure_count) && (
            <> · {document.figure_count.toLocaleString()} figure{document.figure_count === 1 ? "" : "s"}</>
          )}
        </p>
      </td>

      <td className="whitespace-nowrap px-4 py-4 text-sm text-slate-500">{formatDate(document.created_at)}</td>

      <td className="px-5 py-4">
        <div className="flex items-center justify-end gap-2">
          {status === "processing" ? (
            <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-xs font-medium text-indigo-600">
              <LoaderCircle size={14} className="animate-spin" />
              Working…
            </span>
          ) : (
            <ProcessButton status={status} onClick={onProcess} disabled={processDisabled} starting={starting} />
          )}
          <ChevronRight size={16} className="shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-slate-500" aria-hidden="true" />
        </div>
      </td>
    </tr>
  );
}

// Live progress of the current processing job, from /processing/status.
function ProcessingProgress({ status }) {
  // progress_percent is calculated by the backend from actual pipeline
  // stages and completed embedding attempts.
  const percent = Math.min(100, Math.max(0, Number(status.progress_percent) || 0));
  const total = status.total || 0;
  const processed = status.processed || 0;

  return (
    <div className="border-t border-slate-100 px-5 py-4" role="status" aria-live="polite">
      <div className="flex items-center gap-3">
        <LoaderCircle size={18} className="shrink-0 animate-spin text-indigo-600" />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <p className="truncate text-sm font-semibold text-slate-900">
              {status.mode === "batch" ? "Processing batch" : "Processing document"}
              {status.current_stage && (
                <span className="font-normal text-slate-500"> · {status.current_stage}</span>
              )}
            </p>
            <p className="shrink-0 text-xs tabular-nums text-slate-500">
              <span className="font-semibold text-slate-800">{processed}</span> / {total} · {percent.toFixed(1)}%
            </p>
          </div>
          <div
            role="progressbar"
            aria-label="Document processing progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100"
          >
            <div
              className="h-full rounded-full bg-indigo-600 transition-[width] duration-500 ease-out"
              style={{ width: `${percent}%` }}
            />
          </div>
        </div>
      </div>

      <div className="mt-3 space-y-1.5 pl-[30px] text-xs text-slate-500">
        {status.current_document?.title && (
          <p className="truncate" title={status.current_document.title}>
            <span className="font-medium text-slate-600">Now:</span> {status.current_document.title}
          </p>
        )}
        {status.current_details && <p className="text-slate-400">{status.current_details}</p>}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-emerald-500" /> {status.completed || 0} completed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-red-500" /> {status.failed || 0} failed
          </span>
          <span>{Math.max(0, total - processed)} remaining</span>
          {(status.total_chunks || 0) > 0 && (
            <span className="tabular-nums">
              Embeddings {status.completed_chunks || 0}/{status.total_chunks}
              <span className="text-slate-400">
                {" "}
                ({status.successful_chunks || 0} ok · {status.failed_chunks || 0} failed)
              </span>
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

// Page numbers to show: always the first and last page, the current page and
// its neighbours, with "…" for the gaps (e.g. 1 … 4 5 6 … 40).
function pageItems(current, last) {
  if (last <= 7) return Array.from({ length: last }, (_, index) => index + 1);

  const pages = new Set([1, last, current - 1, current, current + 1]);
  if (current <= 4) [2, 3, 4, 5].forEach((p) => pages.add(p));
  if (current >= last - 3) [last - 4, last - 3, last - 2, last - 1].forEach((p) => pages.add(p));

  const sorted = [...pages].filter((p) => p >= 1 && p <= last).sort((a, b) => a - b);
  const items = [];
  sorted.forEach((p, index) => {
    if (index > 0 && p - sorted[index - 1] > 1) items.push(`gap-${p}`);
    items.push(p);
  });
  return items;
}

function Pagination({ page, pageSize, total, fetching, onPageChange, onPageSizeChange }) {
  const lastPage = Math.max(1, Math.ceil(total / pageSize));
  const first = total ? (page - 1) * pageSize + 1 : 0;
  const last = Math.min(page * pageSize, total);
  const navButton =
    "inline-flex h-8 min-w-8 items-center justify-center rounded-lg px-2 text-xs font-semibold tabular-nums transition disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <div className="flex flex-col gap-3 border-t border-slate-200 bg-slate-50 px-5 py-3 md:flex-row md:items-center md:justify-between">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-slate-500">
        <span className="tabular-nums">
          Showing <span className="font-semibold text-slate-800">{first.toLocaleString()}–{last.toLocaleString()}</span> of{" "}
          <span className="font-semibold text-slate-800">{total.toLocaleString()}</span>
        </span>
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium">Rows per page</span>
          <div role="radiogroup" aria-label="Rows per page" className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
            {PAGE_SIZES.map((size) => (
              <button
                key={size}
                type="button"
                role="radio"
                aria-checked={pageSize === size}
                onClick={() => onPageSizeChange(size)}
                className={`min-w-8 rounded-md px-2 py-1 text-xs font-semibold tabular-nums transition ${
                  pageSize === size
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                }`}
              >
                {size}
              </button>
            ))}
          </div>
        </div>
        {fetching && <LoaderCircle size={15} className="animate-spin text-indigo-500" aria-label="Loading page" />}
      </div>

      {lastPage > 1 && (
        <nav aria-label="Pagination" className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            onClick={() => onPageChange(page - 1)}
            disabled={page <= 1}
            aria-label="Previous page"
            className={`${navButton} gap-1 border border-slate-200 bg-white text-slate-600 hover:bg-slate-100`}
          >
            <ChevronLeft size={15} />
            <span className="hidden sm:inline">Prev</span>
          </button>
          {pageItems(page, lastPage).map((item) =>
            typeof item === "string" ? (
              <span key={item} className="px-1 text-xs text-slate-400" aria-hidden="true">
                …
              </span>
            ) : (
              <button
                key={item}
                type="button"
                onClick={() => onPageChange(item)}
                aria-label={`Page ${item}`}
                aria-current={item === page ? "page" : undefined}
                className={`${navButton} ${
                  item === page
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-600 hover:bg-white hover:text-slate-900"
                }`}
              >
                {item}
              </button>
            ),
          )}
          <button
            type="button"
            onClick={() => onPageChange(page + 1)}
            disabled={page >= lastPage}
            aria-label="Next page"
            className={`${navButton} gap-1 border border-slate-200 bg-white text-slate-600 hover:bg-slate-100`}
          >
            <span className="hidden sm:inline">Next</span>
            <ChevronRight size={15} />
          </button>
        </nav>
      )}
    </div>
  );
}

function TableSkeleton() {
  return (
    <div aria-label="Loading documents" aria-busy="true">
      <div className="h-10 border-b border-slate-200 bg-slate-50" />
      {[0, 1, 2, 3, 4].map((row) => (
        <div key={row} className="flex items-center gap-4 border-b border-slate-100 px-5 py-4 last:border-0">
          <div className="h-9 w-9 shrink-0 animate-pulse rounded-lg bg-slate-100" />
          <div className="flex-1 space-y-2">
            <div className="h-3.5 animate-pulse rounded bg-slate-200" style={{ width: `${70 - row * 7}%` }} />
            <div className="h-3 w-1/4 animate-pulse rounded bg-slate-100" />
          </div>
          <div className="hidden h-5 w-20 animate-pulse rounded-md bg-slate-100 sm:block" />
          <div className="hidden h-6 w-20 animate-pulse rounded-full bg-slate-100 md:block" />
        </div>
      ))}
    </div>
  );
}

function DocumentDetailsModal({ document, onClose, onProcess, processDisabled, starting }) {
  const status = document.processing_status;
  const title = document.title || document.original_filename;
  const closeRef = useRef(null);

  useEffect(() => {
    closeRef.current?.focus();
  }, []);

  const links = [
    document.source_url && { href: document.source_url, label: "Source page", Icon: ExternalLink },
    document.pdf_url && /^https?:\/\//i.test(document.pdf_url) && {
      href: document.pdf_url,
      label: "Original PDF",
      Icon: ArrowUpRight,
    },
    document.doi && { href: doiHref(document.doi), label: "DOI", Icon: Link2 },
  ].filter(Boolean);

  return (
    // The backdrop is a sibling of the dialog, not its parent: dark mode restores
    // the light palette inside [class*="bg-slate-950/"], which would turn the
    // dialog light if it were nested in the backdrop.
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/50 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="document-details-title"
        className="relative flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl animate-result-enter"
      >
        {/* Header */}
        <div className="flex items-start gap-4 border-b border-slate-200 px-6 py-5">
          <div className="min-w-0 flex-1">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <StatusBadge status={status} />
              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
                {sourceLabel(document.source_name)}
              </span>
              {document.published_date && (
                <span className="inline-flex items-center gap-1 text-xs text-slate-500">
                  <CalendarDays size={13} />
                  {formatDate(document.published_date)}
                </span>
              )}
            </div>
            <h2 id="document-details-title" className="text-xl font-bold leading-snug tracking-tight text-slate-900">
              {title}
            </h2>
            {document.authors?.length > 0 && (
              <p className="mt-2 flex items-start gap-1.5 text-sm text-slate-500">
                <Users size={14} className="mt-0.5 shrink-0 text-slate-400" />
                <span>{document.authors.join(", ")}</span>
              </p>
            )}
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close details"
            className="rounded-lg p-2 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X size={19} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {document.processing_error && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3">
              <p className="flex items-center gap-2 text-sm font-semibold text-red-700">
                <CircleAlert size={16} />
                Processing error
              </p>
              <p className="mt-1.5 whitespace-pre-wrap break-words font-mono text-xs leading-5 text-red-700">
                {document.processing_error}
              </p>
            </div>
          )}

          <section>
            <SectionHeading>Abstract</SectionHeading>
            <p className="whitespace-pre-line text-sm leading-7 text-slate-600">
              {document.abstract || <span className="text-slate-400">No abstract available.</span>}
            </p>
          </section>

          {links.length > 0 && (
            <section>
              <SectionHeading>Links</SectionHeading>
              <div className="flex flex-wrap gap-2">
                {links.map(({ href, label, Icon }) => (
                  <a
                    key={label}
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:border-indigo-200 hover:bg-indigo-50 hover:text-indigo-700"
                  >
                    <Icon size={14} />
                    {label}
                  </a>
                ))}
              </div>
            </section>
          )}

          <section>
            <SectionHeading>Publication</SectionHeading>
            <dl className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
              <Detail label="Published" value={formatDate(document.published_date)} />
              <Detail label="Source" value={sourceLabel(document.source_name)} />
              <Detail label="DOI" value={document.doi ? doiText(document.doi) : null} mono />
              <Detail label="External ID" value={document.external_id} mono />
            </dl>
          </section>

          <section>
            <SectionHeading>Processing</SectionHeading>
            <dl className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
              <Detail label="Status" value={<StatusBadge status={status} />} />
              <Detail
                label="Stored chunks"
                value={(document.chunk_count ?? 0).toLocaleString()}
                Icon={Layers}
              />
              <Detail
                label="Figures"
                value={Number.isFinite(document.figure_count) ? document.figure_count.toLocaleString() : null}
                Icon={ImageIcon}
              />
              <Detail label="Processed" value={formatDateTime(document.processed_at)} />
              <Detail label="Registered" value={formatDateTime(document.created_at)} />
              <Detail label="Downloaded" value={formatDateTime(document.downloaded_at)} />
            </dl>
          </section>

          <section>
            <SectionHeading>File</SectionHeading>
            <dl className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
              <Detail label="Size" value={formatFileSize(document.file_size)} Icon={HardDrive} />
              <Detail label="Type" value={document.content_type || "application/pdf"} />
              <Detail label="Filename" value={document.original_filename} mono wide />
              <Detail label="Document ID" value={document.document_id} mono wide />
            </dl>
          </section>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-6 py-3.5">
          <ProcessButton status={status} onClick={onProcess} disabled={processDisabled} starting={starting} size="md" />
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

function SectionHeading({ children }) {
  return (
    <h3 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{children}</h3>
  );
}

function Detail({ label, value, Icon, mono = false, wide = false }) {
  const empty = value === null || value === undefined || value === "" || value === "—";
  return (
    <div className={`flex items-start justify-between gap-4 border-b border-slate-100 py-2.5 ${wide ? "sm:col-span-2" : ""}`}>
      <dt className="flex shrink-0 items-center gap-1.5 text-sm text-slate-500">
        {Icon && <Icon size={14} className="text-slate-400" />}
        {label}
      </dt>
      <dd
        className={`min-w-0 break-all text-right text-sm font-medium ${empty ? "text-slate-400" : "text-slate-800"} ${
          mono && !empty ? "font-mono text-xs" : ""
        }`}
      >
        {empty ? "—" : value}
      </dd>
    </div>
  );
}

export default Documents;
