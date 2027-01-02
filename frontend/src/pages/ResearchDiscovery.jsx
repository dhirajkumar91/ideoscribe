import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ArrowUpRight,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronUp,
  CircleAlert,
  CircleCheck,
  Download,
  ExternalLink,
  FileText,
  Library,
  Link2,
  Loader2,
  Minus,
  Search,
  SlidersHorizontal,
  Sparkles,
  TriangleAlert,
  Upload,
  Users,
  X,
} from "lucide-react";
import {
  discoverResearch,
  downloadSelectedPapers,
  uploadManualPdf,
} from "../services/discoveryService";
import { SOURCES, SOURCE_LABELS, doiHref, doiText, sourceLabel } from "../utils/papers";

const PER_SOURCE_OPTIONS = [3, 5, 10, 15, 20, 25];
const MIN_QUERY_LENGTH = 3; // Matches the API's validation.
const SUGGESTIONS = [
  "Fake news detection",
  "Federated learning in healthcare",
  "Graph neural networks for drug discovery",
  "Speech recognition for low-resource languages",
];

function describeSourceError(message) {
  const text = String(message || "");
  if (/429|too many requests|rate.?limit/i.test(text)) return "Rate limited";
  if (/time(d)?\s?out/i.test(text)) return "Timed out";
  return "Unavailable";
}

function formatDate(value) {
  if (!value) return null;
  const match = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?/.exec(String(value));
  if (!match) return String(value);
  const [, year, month, day] = match;
  if (!month) return year;
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day || 1)));
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    ...(day ? { day: "numeric" } : {}),
    timeZone: "UTC",
  });
}


// Papers downloaded at the same time by "Add to library".
const PARALLEL_DOWNLOADS = 3;

const hasDirectPdf = (paper) => Boolean(paper?.pdf_url && String(paper.pdf_url).trim());

function getSourceNames(paper) {
  if (Array.isArray(paper.sources) && paper.sources.length) return paper.sources;
  if (paper.source_name) return [paper.source_name];
  return [];
}

export default function ResearchDiscovery() {
  const [query, setQuery] = useState("");
  const [lastQuery, setLastQuery] = useState("");
  const [papers, setPapers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [downloadLoading, setDownloadLoading] = useState(false);
  const [error, setError] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [downloadSummary, setDownloadSummary] = useState(null);
  const [searched, setSearched] = useState(false);
  const [expandedAbstracts, setExpandedAbstracts] = useState({});
  const [maxResults, setMaxResults] = useState(10);
  const [selectedPapers, setSelectedPapers] = useState([]);
  const [manualUploadLoading, setManualUploadLoading] = useState({});
  const [manualUploadResults, setManualUploadResults] = useState({});
  const [sourceErrors, setSourceErrors] = useState({});
  // How the server read the topic: { correctedFrom, missingTerms } (see DiscoveryResponse).
  const [topicNotice, setTopicNotice] = useState(null);
  const [filter, setFilter] = useState("all");
  const [showSourceDetails, setShowSourceDetails] = useState(false);
  // Live download progress: { total, done, saved, duplicate, failed, current, phase }.
  const [downloadProgress, setDownloadProgress] = useState(null);
  // Per-paper download state, keyed by result index: queued | downloading | saved | duplicate | failed.
  const [downloadStatuses, setDownloadStatuses] = useState({});
  const inputRef = useRef(null);
  const stopRequestedRef = useRef(false);
  const hideProgressTimerRef = useRef(null);
  const mountedRef = useRef(true);

  // Leaving the page stops a running download after the papers in progress.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopRequestedRef.current = true;
      window.clearTimeout(hideProgressTimerRef.current);
    };
  }, []);

  // Ctrl/Cmd + K focuses the search field.
  useEffect(() => {
    function handleKeyDown(event) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const handleManualUpload = async (file, paper, index) => {
    if (!file) return;

    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setManualUploadResults((prev) => ({
        ...prev,
        [index]: { status: "failed", message: "Please select a PDF file." },
      }));
      return;
    }

    setManualUploadLoading((prev) => ({ ...prev, [index]: true }));
    setManualUploadResults((prev) => ({ ...prev, [index]: null }));

    try {
      const result = await uploadManualPdf(file, paper);
      setManualUploadResults((prev) => ({
        ...prev,
        [index]: {
          status: result.status || "saved",
          message: result.message || "PDF uploaded and registered successfully.",
          filename: result.filename,
          document_id: result.document_id,
        },
      }));
    } catch (err) {
      setManualUploadResults((prev) => ({
        ...prev,
        [index]: { status: "failed", message: err.message || "Manual PDF upload failed." },
      }));
    } finally {
      setManualUploadLoading((prev) => ({ ...prev, [index]: false }));
    }
  };

  const runSearch = async (rawQuery, { exact = false } = {}) => {
    const topic = rawQuery.trim();
    // A running download refers to the current results by index: finish or stop it first.
    if (topic.length < MIN_QUERY_LENGTH || loading || downloadLoading) return;

    window.clearTimeout(hideProgressTimerRef.current);
    setDownloadProgress(null);
    setDownloadStatuses({});
    setLoading(true);
    setError("");
    setPapers([]);
    setSearched(true);
    setLastQuery(topic);
    setExpandedAbstracts({});
    setSelectedPapers([]);
    setManualUploadLoading({});
    setManualUploadResults({});
    setDownloadError("");
    setDownloadSummary(null);
    setSourceErrors({});
    setTopicNotice(null);
    setFilter("all");
    setShowSourceDetails(false);

    try {
      const data = await discoverResearch(topic, maxResults, { exact });
      setPapers(data.results || []);
      setSourceErrors(data.source_errors || {});
      if (data.query) setLastQuery(data.query);
      const missingTerms = Array.isArray(data.missing_terms) ? data.missing_terms : [];
      if (data.corrected_from || missingTerms.length) {
        setTopicNotice({ correctedFrom: data.corrected_from || null, missingTerms });
      }
    } catch (err) {
      setError(err.message || "Research discovery failed.");
    } finally {
      setLoading(false);
    }
  };

  // /admin/discovery?q=topic (from a library search that found nothing)
  // fills in the topic and searches it once.
  const [searchParams, setSearchParams] = useSearchParams();
  const linkedTopic = searchParams.get("q") || "";
  useEffect(() => {
    if (!linkedTopic.trim()) return;
    setQuery(linkedTopic);
    setSearchParams({}, { replace: true });
    runSearch(linkedTopic);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once per linked topic
  }, [linkedTopic]);

  const handleSearch = (event) => {
    event.preventDefault();
    runSearch(query);
  };

  const applySuggestion = (suggestion) => {
    setQuery(suggestion);
    runSearch(suggestion);
  };

  // Each paper is its own request, so the progress bar reflects real
  // completed work. A few run at once (each paper's time is mostly spent
  // waiting on remote servers), which makes a bulk add several times faster.
  const handleDownloadSelected = async () => {
    if (selectedPapers.length === 0 || downloadLoading) return;

    const queue = [...selectedPapers].sort((a, b) => a - b); // relevance order
    const counts = { saved: 0, duplicate: 0, failed: 0 };
    const results = [];
    const inFlight = new Map(); // index -> title, in start order
    let nextPosition = 0;

    window.clearTimeout(hideProgressTimerRef.current);
    stopRequestedRef.current = false;
    setDownloadLoading(true);
    setDownloadError("");
    setDownloadSummary(null);
    setDownloadStatuses(Object.fromEntries(queue.map((index) => [index, "queued"])));
    setDownloadProgress({ total: queue.length, done: 0, ...counts, current: null, phase: "running" });

    const currentLabel = () => {
      const titles = [...inFlight.values()];
      if (titles.length === 0) return null;
      return titles.length === 1 ? titles[0] : `${titles[0]} (+${titles.length - 1} more)`;
    };

    const worker = async () => {
      while (!stopRequestedRef.current && nextPosition < queue.length) {
        const index = queue[nextPosition++];
        const paper = papers[index];

        inFlight.set(index, paper.title || "Untitled paper");
        setDownloadStatuses((prev) => ({ ...prev, [index]: "downloading" }));
        setDownloadProgress((prev) => prev && { ...prev, current: currentLabel() });

        let result;
        try {
          const data = await downloadSelectedPapers([paper]);
          result = data.results?.[0] || { status: "failed", title: paper.title, message: "No result returned." };
        } catch (err) {
          result = { status: "failed", title: paper.title, message: err.message || "Request failed." };
        }

        const status = result.status === "saved" || result.status === "duplicate" ? result.status : "failed";
        counts[status] += 1;
        results.push({ ...result, status, _order: index });
        inFlight.delete(index);

        setDownloadStatuses((prev) => ({ ...prev, [index]: status }));
        setDownloadProgress((prev) => prev && { ...prev, done: results.length, ...counts, current: currentLabel() });
      }
    };

    await Promise.all(
      Array.from({ length: Math.min(PARALLEL_DOWNLOADS, queue.length) }, worker)
    );

    // Papers finish out of order; the summary lists them in relevance order.
    results.sort((a, b) => a._order - b._order);
    results.forEach((result) => delete result._order);

    if (!mountedRef.current) return;

    const stopped = results.length < queue.length;
    if (stopped) {
      // Papers that never started go back to no status.
      setDownloadStatuses((prev) =>
        Object.fromEntries(Object.entries(prev).filter(([, status]) => status !== "queued"))
      );
    }
    setDownloadProgress((prev) => prev && { ...prev, current: null, phase: stopped ? "stopped" : "done" });
    setDownloadSummary({
      total_requested: results.length,
      planned: queue.length,
      stopped,
      downloaded: counts.saved,
      duplicates: counts.duplicate,
      failed: counts.failed,
      results,
    });
    setDownloadLoading(false);

    // The bar shows the completion message briefly, then disappears.
    hideProgressTimerRef.current = window.setTimeout(() => setDownloadProgress(null), 5000);
  };

  const stopDownload = () => {
    stopRequestedRef.current = true;
    setDownloadProgress((prev) => prev && { ...prev, phase: "stopping" });
  };

  const toggleAbstract = (index) => {
    setExpandedAbstracts((prev) => ({ ...prev, [index]: !prev[index] }));
  };

  const togglePaperSelection = (index) => {
    setSelectedPapers((prev) =>
      prev.includes(index) ? prev.filter((i) => i !== index) : [...prev, index]
    );
  };

  const downloadableIndexes = useMemo(
    () =>
      papers
        .map((paper, index) => (hasDirectPdf(paper) ? index : null))
        .filter((index) => index !== null),
    [papers]
  );

  // Papers shown under the active filter, keeping each paper's original index.
  const visiblePapers = useMemo(
    () =>
      papers
        .map((paper, index) => ({ paper, index }))
        .filter(({ paper }) =>
          filter === "pdf" ? hasDirectPdf(paper) : filter === "nopdf" ? !hasDirectPdf(paper) : true
        ),
    [papers, filter]
  );

  const visibleIndexes = visiblePapers.map(({ index }) => index);
  const allVisibleSelected =
    visibleIndexes.length > 0 && visibleIndexes.every((i) => selectedPapers.includes(i));
  const someVisibleSelected = visibleIndexes.some((i) => selectedPapers.includes(i));

  const toggleSelectVisible = () => {
    setSelectedPapers((prev) =>
      allVisibleSelected
        ? prev.filter((i) => !visibleIndexes.includes(i))
        : [...new Set([...prev, ...visibleIndexes])]
    );
  };

  const sourceErrorEntries = Object.entries(sourceErrors || {}).filter(([, message]) =>
    Boolean(message && String(message).trim())
  );

  // Status of each source for the strip under the search field.
  const sourceStatuses = useMemo(() => {
    const errorMap = Object.fromEntries(
      Object.entries(sourceErrors || {}).map(([key, message]) => [key.toLowerCase(), message])
    );
    const counts = {};
    papers.forEach((paper) => {
      getSourceNames(paper).forEach((name) => {
        const key = String(name).toLowerCase();
        counts[key] = (counts[key] || 0) + 1;
      });
    });
    const finished = searched && !loading && !error;
    const keys = [
      ...SOURCES.map((s) => s.key),
      ...Object.keys(errorMap).filter((key) => !SOURCE_LABELS[key]),
    ];
    return keys.map((key) => {
      let state = "idle";
      if (loading) state = "loading";
      else if (finished) state = errorMap[key] ? "error" : "ok";
      return {
        key,
        label: sourceLabel(key),
        state,
        count: counts[key] || 0,
        reason: errorMap[key] ? describeSourceError(errorMap[key]) : null,
        message: errorMap[key] || null,
      };
    });
  }, [sourceErrors, papers, searched, loading, error]);

  const queryTooShort = query.trim().length > 0 && query.trim().length < MIN_QUERY_LENGTH;
  const canSearch = query.trim().length >= MIN_QUERY_LENGTH && !loading && !downloadLoading;

  return (
    <div className="mx-auto max-w-6xl pb-12">
      {/* Page header */}
      <header className="mb-7 flex flex-col gap-5 md:flex-row md:items-end md:justify-between">
        <div className="min-w-0">
          <h1 className="text-3xl font-bold tracking-tight text-slate-900">Research Discovery</h1>
          <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-slate-500">
            Search external academic sources, review what they return, and add the papers you
            choose to your knowledge base.
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
            <Library size={18} />
          </div>
          <div className="leading-tight">
            <p className="text-sm font-semibold text-slate-800">{SOURCES.length} sources connected</p>
            <p className="text-xs text-slate-500">Results are merged and de-duplicated</p>
          </div>
        </div>
      </header>

      {/* Search panel */}
      <section className="mb-6 rounded-2xl border border-slate-200 bg-white shadow-sm">
        <form onSubmit={handleSearch} className="p-4 sm:p-5">
          <label htmlFor="discovery-query" className="mb-2 block text-sm font-semibold text-slate-800">
            Research topic
          </label>
          <div className="flex flex-col gap-3 sm:flex-row">
            <div className="group flex min-h-13 flex-1 items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 transition focus-within:border-indigo-400 focus-within:bg-white focus-within:ring-4 focus-within:ring-indigo-100">
              <Search size={19} className="shrink-0 text-slate-400 group-focus-within:text-indigo-500" />
              <input
                id="discovery-query"
                ref={inputRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="e.g. machine learning in healthcare"
                autoComplete="off"
                className="w-full bg-transparent py-3 text-[15px] text-slate-800 outline-none placeholder:text-slate-400"
              />
              {query && !loading && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    inputRef.current?.focus();
                  }}
                  aria-label="Clear search"
                  className="rounded-md p-1 text-slate-400 transition hover:bg-slate-200 hover:text-slate-600"
                >
                  <X size={16} />
                </button>
              )}
              <kbd className="hidden shrink-0 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 font-sans text-[11px] font-medium text-slate-400 lg:inline">
                Ctrl K
              </kbd>
            </div>
            <button
              type="submit"
              disabled={!canSearch}
              className="inline-flex min-h-13 items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 text-sm font-semibold text-white shadow-sm shadow-indigo-600/20 transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-600/50 disabled:shadow-none"
            >
              {loading ? <Loader2 size={17} className="animate-spin" /> : <Search size={17} />}
              {loading ? "Searching…" : "Discover papers"}
            </button>
          </div>
          {queryTooShort && (
            <p className="mt-2 text-xs text-slate-500">Enter at least {MIN_QUERY_LENGTH} characters.</p>
          )}
        </form>

        {/* Sources + per-source limit */}
        <div className="flex flex-col gap-4 rounded-b-2xl border-t border-slate-200 bg-slate-50 px-4 py-3.5 sm:px-5 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="mr-1 text-xs font-semibold uppercase tracking-wider text-slate-400">Sources</span>
            {sourceStatuses.map((source) => (
              <SourceChip key={source.key} source={source} />
            ))}
          </div>
          <div className="flex shrink-0 items-center gap-2.5">
            <span className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
              <SlidersHorizontal size={14} />
              Per source
            </span>
            <div role="radiogroup" aria-label="Results per source" className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
              {PER_SOURCE_OPTIONS.map((value) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={maxResults === value}
                  onClick={() => setMaxResults(value)}
                  disabled={loading}
                  className={`min-w-8 rounded-md px-2 py-1 text-xs font-semibold tabular-nums transition disabled:cursor-not-allowed ${
                    maxResults === value
                      ? "bg-indigo-600 text-white shadow-sm"
                      : "text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                  }`}
                >
                  {value}
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Errors */}
      {error && (
        <Alert tone="error" title="Discovery failed" onDismiss={() => setError("")}>
          {error}. Check that the backend is running, then try again.
        </Alert>
      )}
      {downloadError && (
        <Alert tone="error" title="Download failed" onDismiss={() => setDownloadError("")}>
          {downloadError}
        </Alert>
      )}

      {/* Partial-source notice: compact, with details on demand */}
      {!loading && sourceErrorEntries.length > 0 && (
        <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
            <TriangleAlert size={17} className="shrink-0 text-amber-600" />
            <p className="min-w-0 flex-1 text-sm text-amber-800">
              <span className="font-semibold">
                {sourceErrorEntries.length} of {sourceStatuses.length} sources didn’t respond.
              </span>{" "}
              Showing results from the rest.
            </p>
            <button
              type="button"
              onClick={() => setShowSourceDetails((open) => !open)}
              aria-expanded={showSourceDetails}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-semibold text-amber-800 transition hover:bg-amber-100"
            >
              {showSourceDetails ? "Hide details" : "Details"}
              {showSourceDetails ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
          </div>
          {showSourceDetails && (
            <ul className="space-y-2 border-t border-amber-200 px-4 py-3">
              {sourceErrorEntries.map(([source, message]) => (
                <li key={source} className="text-xs">
                  <span className="font-semibold text-amber-800">
                    {sourceLabel(source)} · {describeSourceError(message)}
                  </span>
                  <p className="mt-0.5 break-all font-mono text-[11px] leading-5 text-amber-700">{String(message)}</p>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Download summary */}
      {downloadSummary && (
        <DownloadSummary summary={downloadSummary} onDismiss={() => setDownloadSummary(null)} />
      )}

      {/* Loading */}
      {loading && (
        <div aria-live="polite" aria-busy="true">
          <div className="mb-4 flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={16} className="animate-spin text-indigo-600" />
            Searching {SOURCES.length} sources for <span className="font-medium text-slate-700">“{lastQuery}”</span>…
          </div>
          <div className="space-y-3">
            {[0, 1, 2].map((i) => (
              <SkeletonCard key={i} />
            ))}
          </div>
        </div>
      )}

      {/* How the topic was read: spelling corrected, or words no paper mentions */}
      {!loading && topicNotice && (
        <TopicNotice
          notice={topicNotice}
          searched={lastQuery}
          onSearchExact={() => {
            setQuery(topicNotice.correctedFrom);
            runSearch(topicNotice.correctedFrom, { exact: true });
          }}
        />
      )}

      {/* Results */}
      {!loading && papers.length > 0 && (
        <section aria-label="Discovery results">
          <div className="flex flex-col gap-1 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">
                Results for <span className="text-indigo-600">“{lastQuery}”</span>
              </h2>
              <p className="mt-0.5 text-sm text-slate-500">
                {papers.length} {papers.length === 1 ? "paper" : "papers"} found ·{" "}
                {downloadableIndexes.length} with a direct PDF · ranked by relevance
              </p>
            </div>
          </div>

          {/* Toolbar: stays visible while scrolling the results */}
          {/* Solid page-coloured backing so cards scrolling underneath never show through.
              Sticky elements stop at the scroll container's padding edge, and AdminLayout's
              <main> has p-4 / sm:p-6 / lg:p-8: the negative top (and matching padding)
              pulls the backing up over that padding strip so nothing peeks out above the bar. */}
          <div className="sticky -top-4 z-20 -mx-2 mb-2 bg-slate-50 px-2 pt-4 pb-3 sm:-top-6 sm:pt-6 lg:-top-8 lg:pt-8">
            <div
              className={`flex flex-col gap-3 rounded-xl border px-3 py-2.5 shadow-sm transition-colors lg:flex-row lg:items-center lg:justify-between ${
                selectedPapers.length ? "border-indigo-200 bg-indigo-50" : "border-slate-200 bg-white"
              }`}
            >
              <div className="flex flex-wrap items-center gap-3">
                <Checkbox
                  checked={allVisibleSelected}
                  indeterminate={!allVisibleSelected && someVisibleSelected}
                  onChange={toggleSelectVisible}
                  disabled={downloadLoading || visibleIndexes.length === 0}
                  label={allVisibleSelected ? "Deselect all shown papers" : "Select all shown papers"}
                />
                <div role="tablist" aria-label="Filter results" className="inline-flex rounded-lg bg-slate-100 p-0.5">
                  {[
                    { id: "all", label: "All", count: papers.length },
                    { id: "pdf", label: "With PDF", count: downloadableIndexes.length },
                    { id: "nopdf", label: "No PDF", count: papers.length - downloadableIndexes.length },
                  ].map((tab) => (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={filter === tab.id}
                      onClick={() => setFilter(tab.id)}
                      className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-semibold transition ${
                        filter === tab.id
                          ? "bg-white text-slate-900 shadow-sm"
                          : "text-slate-500 hover:text-slate-800"
                      }`}
                    >
                      {tab.label}
                      <span className={`rounded px-1 tabular-nums ${filter === tab.id ? "bg-slate-100 text-slate-600" : "text-slate-400"}`}>
                        {tab.count}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {selectedPapers.length > 0 ? (
                  <span className="text-sm text-slate-600">
                    <span className="font-semibold text-indigo-700">{selectedPapers.length}</span> selected
                    <button
                      type="button"
                      onClick={() => setSelectedPapers([])}
                      disabled={downloadLoading}
                      className="ml-2 font-medium text-slate-500 underline-offset-2 hover:text-slate-800 hover:underline disabled:opacity-50"
                    >
                      Clear
                    </button>
                  </span>
                ) : (
                  <span className="text-sm text-slate-400">No papers selected</span>
                )}
                <span className="mx-1 hidden h-5 w-px bg-slate-200 sm:block" aria-hidden="true" />
                <button
                  type="button"
                  onClick={() => setSelectedPapers(downloadableIndexes)}
                  disabled={downloadLoading || downloadableIndexes.length === 0}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <FileText size={14} />
                  Select all with PDF ({downloadableIndexes.length})
                </button>
                <button
                  type="button"
                  onClick={handleDownloadSelected}
                  disabled={selectedPapers.length === 0 || downloadLoading}
                  className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-indigo-600/40 disabled:shadow-none"
                >
                  {downloadLoading ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
                  {downloadLoading && downloadProgress
                    ? `Adding ${Math.min(downloadProgress.done + 1, downloadProgress.total)} of ${downloadProgress.total}…`
                    : `Add to library${selectedPapers.length ? ` (${selectedPapers.length})` : ""}`}
                </button>
              </div>
            </div>

            {/* Download progress: part of the sticky bar so it stays in view while scrolling */}
            {downloadProgress && (
              <DownloadProgress
                progress={downloadProgress}
                onStop={stopDownload}
                onDismiss={() => {
                  window.clearTimeout(hideProgressTimerRef.current);
                  setDownloadProgress(null);
                }}
              />
            )}
          </div>

          {visiblePapers.length > 0 ? (
            <div className="space-y-3">
              {visiblePapers.map(({ paper, index }, position) => (
                <PaperCard
                  key={`${paper.external_id || paper.doi || paper.title}-${index}`}
                  paper={paper}
                  rank={index + 1}
                  animationDelay={Math.min(position * 40, 400)}
                  selected={selectedPapers.includes(index)}
                  onToggleSelected={() => togglePaperSelection(index)}
                  selectionDisabled={downloadLoading}
                  expanded={Boolean(expandedAbstracts[index])}
                  onToggleExpanded={() => toggleAbstract(index)}
                  uploading={Boolean(manualUploadLoading[index])}
                  uploadResult={manualUploadResults[index]}
                  onUpload={(file) => handleManualUpload(file, paper, index)}
                  downloadStatus={downloadStatuses[index]}
                />
              ))}
            </div>
          ) : (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-10 text-center text-sm text-slate-500">
              No papers match this filter.{" "}
              <button type="button" onClick={() => setFilter("all")} className="font-semibold text-indigo-600 hover:underline">
                Show all results
              </button>
            </div>
          )}
        </section>
      )}

      {/* No results */}
      {!loading && searched && papers.length === 0 && !error && (
        <div className="rounded-2xl border border-slate-200 bg-white px-6 py-14 text-center shadow-sm">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-100">
            <Search size={24} className="text-slate-400" />
          </div>
          <h3 className="text-lg font-semibold text-slate-900">No papers found for “{lastQuery}”</h3>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-500">
            Try broader keywords, fewer terms, or raise the results per source.
            {sourceErrorEntries.length > 0 && " Some sources didn’t respond, so trying again later may help."}
          </p>
        </div>
      )}

      {/* Initial state */}
      {!loading && !searched && <EmptyState onSuggestion={applySuggestion} />}
    </div>
  );
}

/* -------------------------------------------------------------------------- */

function SourceChip({ source }) {
  const styles = {
    idle: { dot: "bg-slate-300", chip: "border-slate-200 bg-white text-slate-600" },
    loading: { dot: "bg-indigo-500 animate-pulse", chip: "border-slate-200 bg-white text-slate-600" },
    ok: { dot: "bg-emerald-500", chip: "border-slate-200 bg-white text-slate-700" },
    error: { dot: "bg-amber-500", chip: "border-amber-200 bg-amber-50 text-amber-800" },
  }[source.state];

  const title =
    source.state === "error"
      ? `${source.label}: ${source.reason}`
      : source.state === "ok"
      ? `${source.label}: ${source.count} ${source.count === 1 ? "result" : "results"}`
      : source.label;

  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${styles.chip}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${styles.dot}`} aria-hidden="true" />
      {source.label}
      {source.state === "ok" && (
        <span className="tabular-nums text-slate-400">{source.count}</span>
      )}
      {source.state === "error" && <span className="text-amber-700/80">· {source.reason}</span>}
    </span>
  );
}

function Checkbox({ checked, indeterminate = false, onChange, disabled, label }) {
  const active = checked || indeterminate;
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={indeterminate ? "mixed" : checked}
      aria-label={label}
      title={label}
      onClick={onChange}
      disabled={disabled}
      className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md border transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 disabled:cursor-not-allowed disabled:opacity-50 ${
        active
          ? "border-indigo-600 bg-indigo-600 text-white"
          : "border-slate-300 bg-white hover:border-indigo-400"
      }`}
    >
      {checked ? <Check size={13} strokeWidth={3} /> : indeterminate ? <Minus size={13} strokeWidth={3} /> : null}
    </button>
  );
}

function PaperCard({
  paper,
  rank,
  animationDelay,
  selected,
  onToggleSelected,
  selectionDisabled,
  expanded,
  onToggleExpanded,
  uploading,
  uploadResult,
  onUpload,
  downloadStatus,
}) {
  const sources = getSourceNames(paper);
  const date = formatDate(paper.published_date);
  const withPdf = hasDirectPdf(paper);
  const authors = paper.authors || [];

  return (
    <article
      style={{ animationDelay: `${animationDelay}ms` }}
      className={`animate-result-enter rounded-2xl border bg-white p-5 shadow-sm transition-[border-color,box-shadow] ${
        selected
          ? "border-indigo-400 ring-1 ring-indigo-400"
          : "border-slate-200 hover:border-slate-300 hover:shadow-md"
      }`}
    >
      <div className="flex gap-4">
        <div className="flex flex-col items-center gap-2 pt-0.5">
          <Checkbox
            checked={selected}
            onChange={onToggleSelected}
            disabled={selectionDisabled}
            label={`Select ${paper.title || "paper"}`}
          />
          <span className="text-[11px] font-medium tabular-nums text-slate-400" title="Relevance rank">
            #{rank}
          </span>
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
            <h3 className="text-[17px] font-semibold leading-snug text-slate-900">
              {paper.source_url ? (
                <a
                  href={paper.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="decoration-indigo-300 underline-offset-4 hover:text-indigo-700 hover:underline"
                >
                  {paper.title || "Untitled paper"}
                </a>
              ) : (
                paper.title || "Untitled paper"
              )}
            </h3>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5 self-start">
              {downloadStatus && <DownloadStatusBadge status={downloadStatus} />}
              {withPdf ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
                  <CircleCheck size={12} />
                  PDF available
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-500">
                  <Minus size={12} />
                  No direct PDF
                </span>
              )}
            </div>
          </div>

          {/* Metadata */}
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-slate-500">
            {date && (
              <span className="inline-flex items-center gap-1.5">
                <CalendarDays size={13} className="text-slate-400" />
                {date}
              </span>
            )}
            {authors.length > 0 && (
              <span className="inline-flex min-w-0 items-center gap-1.5" title={authors.join(", ")}>
                <Users size={13} className="shrink-0 text-slate-400" />
                <span className="truncate">
                  {authors.slice(0, 3).join(", ")}
                  {authors.length > 3 && <span className="text-slate-400"> +{authors.length - 3} more</span>}
                </span>
              </span>
            )}
            {paper.doi && (
              <a
                href={doiHref(paper.doi)}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex min-w-0 items-center gap-1.5 hover:text-indigo-600"
                title="Open DOI"
              >
                <Link2 size={13} className="shrink-0 text-slate-400" />
                <span className="truncate font-mono text-[11px]">{doiText(paper.doi)}</span>
              </a>
            )}
          </div>

          {/* Abstract */}
          {paper.abstract && (
            <div className="mt-3">
              <p className={`whitespace-pre-wrap text-sm leading-6 text-slate-600 ${expanded ? "" : "line-clamp-3"}`}>
                {paper.abstract}
              </p>
              {paper.abstract.length > 260 && (
                <button
                  type="button"
                  onClick={onToggleExpanded}
                  aria-expanded={expanded}
                  className="mt-1.5 inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-700"
                >
                  {expanded ? "Show less" : "Read full abstract"}
                  {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                </button>
              )}
            </div>
          )}

          {/* Footer: sources + actions */}
          <div className="mt-4 flex flex-col gap-3 border-t border-slate-100 pt-3.5 md:flex-row md:items-center md:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              {sources.length > 0 && <span className="mr-0.5 text-[11px] font-medium text-slate-400">Found in</span>}
              {sources.map((source) => (
                <span
                  key={source}
                  className="rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600"
                >
                  {sourceLabel(source)}
                </span>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {paper.source_url && (
                <a href={paper.source_url} target="_blank" rel="noopener noreferrer" className={actionClass}>
                  <ExternalLink size={14} />
                  Source
                </a>
              )}
              {withPdf && (
                <a href={paper.pdf_url} target="_blank" rel="noopener noreferrer" className={actionClass}>
                  <ArrowUpRight size={14} />
                  Open PDF
                </a>
              )}
              <label
                className={`${actionClass} cursor-pointer ${
                  !withPdf ? "border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100" : ""
                } ${uploading ? "pointer-events-none opacity-60" : ""}`}
                title="Upload a PDF you obtained for this paper"
              >
                {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
                {uploading ? "Uploading…" : "Upload PDF"}
                <input
                  type="file"
                  accept="application/pdf,.pdf"
                  className="sr-only"
                  disabled={uploading}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) onUpload(file);
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
          </div>

          {uploadResult && (
            <div
              className={`mt-3 flex items-start gap-2 rounded-lg border px-3 py-2.5 text-sm ${
                uploadResult.status === "failed"
                  ? "border-red-200 bg-red-50 text-red-700"
                  : "border-emerald-200 bg-emerald-50 text-emerald-700"
              }`}
            >
              {uploadResult.status === "failed" ? (
                <CircleAlert size={16} className="mt-0.5 shrink-0" />
              ) : (
                <CircleCheck size={16} className="mt-0.5 shrink-0" />
              )}
              <div className="min-w-0">
                <p>{uploadResult.message}</p>
                {uploadResult.filename && (
                  <p className="mt-0.5 truncate font-mono text-[11px] opacity-80">{uploadResult.filename}</p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}

const actionClass =
  "inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900";

function DownloadStatusBadge({ status }) {
  const meta = {
    queued: { label: "Queued", cls: "border-slate-200 bg-slate-50 text-slate-500", Icon: null },
    downloading: { label: "Downloading…", cls: "border-indigo-200 bg-indigo-50 text-indigo-700", Icon: Loader2 },
    saved: { label: "Added to library", cls: "border-emerald-200 bg-emerald-50 text-emerald-700", Icon: Check },
    duplicate: { label: "Already in library", cls: "border-amber-200 bg-amber-50 text-amber-700", Icon: Library },
    failed: { label: "Download failed", cls: "border-red-200 bg-red-50 text-red-700", Icon: CircleAlert },
  }[status];
  if (!meta) return null;
  const { label, cls, Icon } = meta;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${cls}`}>
      {Icon && <Icon size={12} className={status === "downloading" ? "animate-spin" : ""} />}
      {label}
    </span>
  );
}

// Live progress for "Add to library": counts, a segmented bar and the paper in
// flight. On completion it shows the result, then the parent removes it.
function DownloadProgress({ progress, onStop, onDismiss }) {
  const { total, done, saved, duplicate, failed, current, phase } = progress;
  const finished = phase === "done" || phase === "stopped";
  const percent = total ? Math.round((done / total) * 100) : 0;
  const segments = [
    { key: "saved", value: saved, cls: "bg-emerald-500" },
    { key: "duplicate", value: duplicate, cls: "bg-amber-400" },
    { key: "failed", value: failed, cls: "bg-red-500" },
  ];

  let title;
  if (phase === "done") title = failed === total ? "No papers could be added" : "All selected papers processed";
  else if (phase === "stopped") title = `Stopped after ${done} of ${total} papers`;
  else if (phase === "stopping") title = "Stopping after the papers in progress…";
  else title = "Adding papers to your library";

  const Icon = finished ? (failed === total ? CircleAlert : CircleCheck) : Loader2;
  const iconCls = finished
    ? failed === total
      ? "bg-red-50 text-red-600"
      : "bg-emerald-50 text-emerald-600"
    : "bg-indigo-50 text-indigo-600";

  return (
    <div
      role="status"
      aria-live="polite"
      className="mt-2 animate-result-enter rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm"
    >
      <div className="flex items-center gap-3">
        <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${iconCls}`}>
          <Icon size={16} className={finished ? "" : "animate-spin"} />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <p className="truncate text-sm font-semibold text-slate-900">{title}</p>
            <p className="shrink-0 text-xs tabular-nums text-slate-500">
              <span className="font-semibold text-slate-800">{done}</span> / {total} · {percent}%
            </p>
          </div>

          <div
            role="progressbar"
            aria-label="Download progress"
            aria-valuemin={0}
            aria-valuemax={total}
            aria-valuenow={done}
            className="mt-2 flex h-2 overflow-hidden rounded-full bg-slate-100"
          >
            {segments
              .filter((segment) => segment.value > 0)
              .map((segment) => (
                <div
                  key={segment.key}
                  className={`${segment.cls} transition-[width] duration-500 ease-out`}
                  style={{ width: `${(segment.value / total) * 100}%` }}
                />
              ))}
            {!finished && done < total && (
              // The paper currently downloading: a pulsing slice of the next step.
              <div className="animate-pulse bg-indigo-300" style={{ width: `${100 / total}%` }} />
            )}
          </div>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-slate-500">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-emerald-500" /> {saved} added
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-amber-400" /> {duplicate} already in library
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-red-500" /> {failed} failed
              </span>
              {!finished && <span className="text-slate-400">{total - done} remaining</span>}
            </div>
            {finished && <span className="text-slate-400">See the summary above for details</span>}
          </div>

          {current && !finished && (
            <p className="mt-1.5 truncate text-xs text-slate-500" title={current}>
              <span className="font-medium text-slate-600">Now:</span> {current}
            </p>
          )}
        </div>

        {finished ? (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss"
            className="shrink-0 self-start rounded-md p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
          >
            <X size={15} />
          </button>
        ) : (
          <button
            type="button"
            onClick={onStop}
            disabled={phase === "stopping"}
            className="shrink-0 self-start rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-600 transition hover:border-red-200 hover:bg-red-50 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Stop
          </button>
        )}
      </div>
    </div>
  );
}

function DownloadSummary({ summary, onDismiss }) {
  const [showDetails, setShowDetails] = useState(false);
  const total = summary.total_requested || 0;
  const stats = [
    { label: "Requested", value: summary.total_requested, tone: "text-slate-900", bar: null },
    { label: "Registered", value: summary.downloaded, tone: "text-emerald-600", bar: "bg-emerald-500" },
    { label: "Duplicates", value: summary.duplicates, tone: "text-amber-600", bar: "bg-amber-400" },
    { label: "Failed", value: summary.failed, tone: "text-red-600", bar: "bg-red-500" },
  ];
  const results = summary.results || [];

  return (
    <section className="mb-6 animate-result-enter rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-start justify-between gap-4 px-5 pt-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
            <Download size={18} />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              {summary.stopped ? "Library update stopped" : "Library update complete"}
            </h3>
            <p className="text-xs text-slate-500">
              {summary.downloaded || 0} of {total} papers added to your knowledge base
              {summary.stopped && ` · stopped after ${total} of ${summary.planned}`}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss summary"
          className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
        >
          <X size={16} />
        </button>
      </div>

      <div className="grid grid-cols-2 gap-px overflow-hidden px-5 pt-4 sm:grid-cols-4">
        {stats.map((stat) => (
          <div key={stat.label} className="py-1 pr-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">{stat.label}</p>
            <p className={`mt-0.5 text-2xl font-bold tabular-nums ${stat.tone}`}>{stat.value ?? 0}</p>
          </div>
        ))}
      </div>

      {total > 0 && (
        <div className="mx-5 mt-3 flex h-1.5 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
          {stats
            .filter((stat) => stat.bar && stat.value)
            .map((stat) => (
              <div key={stat.label} className={stat.bar} style={{ width: `${(stat.value / total) * 100}%` }} />
            ))}
        </div>
      )}

      {results.length > 0 ? (
        <div className="mt-4 border-t border-slate-100">
          <button
            type="button"
            onClick={() => setShowDetails((open) => !open)}
            aria-expanded={showDetails}
            className="flex w-full items-center justify-between px-5 py-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-50"
          >
            {showDetails ? "Hide" : "Show"} details for each paper
            {showDetails ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          </button>
          {showDetails && (
            <ul className="divide-y divide-slate-100 border-t border-slate-100">
              {results.map((result, index) => {
                const meta =
                  result.status === "saved"
                    ? { label: "Registered", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" }
                    : result.status === "duplicate"
                    ? { label: "Duplicate", cls: "bg-amber-50 text-amber-700 border-amber-200" }
                    : { label: "Failed", cls: "bg-red-50 text-red-700 border-red-200" };
                return (
                  <li key={index} className="flex items-start justify-between gap-4 px-5 py-3">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-slate-800">{result.title || "Untitled paper"}</p>
                      {result.message && result.status !== "saved" && (
                        <p className="mt-0.5 text-xs text-slate-500">{result.message}</p>
                      )}
                      {result.filename && (
                        <p className="mt-0.5 truncate font-mono text-[11px] text-slate-400">{result.filename}</p>
                      )}
                    </div>
                    <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${meta.cls}`}>
                      {meta.label}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      ) : (
        <div className="h-5" />
      )}
    </section>
  );
}

function Alert({ tone, title, children, onDismiss }) {
  const cls = tone === "error" ? "border-red-200 bg-red-50 text-red-700" : "border-amber-200 bg-amber-50 text-amber-800";
  return (
    <div role="alert" className={`mb-6 flex items-start gap-3 rounded-xl border px-4 py-3 ${cls}`}>
      <CircleAlert size={18} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5 break-words opacity-90">{children}</p>
      </div>
      {onDismiss && (
        <button type="button" onClick={onDismiss} aria-label="Dismiss" className="rounded-md p-1 opacity-70 transition hover:opacity-100">
          <X size={15} />
        </button>
      )}
    </div>
  );
}

// Says how the topic was read: misspelled words corrected before searching
// (with a way back to the words as typed), or topic words that no paper
// mentions, so results that only match the rest of the topic are not taken
// for relevant ones.
function TopicNotice({ notice, searched, onSearchExact }) {
  const { correctedFrom, missingTerms } = notice;
  if (correctedFrom) {
    return (
      <div role="status" className="mb-6 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm text-indigo-900">
        <Sparkles size={16} className="shrink-0 text-indigo-600" aria-hidden="true" />
        <span>
          Showing results for <span className="font-semibold">“{searched}”</span>. You typed “{correctedFrom}”.
        </span>
        <button
          type="button"
          onClick={onSearchExact}
          className="font-medium text-indigo-700 underline underline-offset-2 hover:text-indigo-900"
        >
          Search “{correctedFrom}” instead
        </button>
      </div>
    );
  }
  if (!missingTerms.length) return null;
  const words = missingTerms.map((term) => `“${term}”`).join(", ");
  return (
    <div role="status" className="mb-6 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
      <TriangleAlert size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
      <p>
        <span className="font-semibold">No paper found mentions {words}.</span>{" "}
        The results below only match the rest of your topic. Check the spelling, or try another term.
      </p>
    </div>
  );
}

function SkeletonCard() {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex gap-4">
        <div className="h-5 w-5 animate-pulse rounded-md bg-slate-100" />
        <div className="flex-1 space-y-3">
          <div className="flex justify-between gap-4">
            <div className="h-4 w-2/3 animate-pulse rounded bg-slate-200" />
            <div className="h-5 w-24 animate-pulse rounded-full bg-slate-100" />
          </div>
          <div className="h-3 w-1/3 animate-pulse rounded bg-slate-100" />
          <div className="space-y-2 pt-1">
            <div className="h-3 w-full animate-pulse rounded bg-slate-100" />
            <div className="h-3 w-11/12 animate-pulse rounded bg-slate-100" />
            <div className="h-3 w-3/4 animate-pulse rounded bg-slate-100" />
          </div>
        </div>
      </div>
    </div>
  );
}

function EmptyState({ onSuggestion }) {
  const steps = [
    { Icon: Search, title: "Search", text: "Enter a topic to query every connected source at once." },
    { Icon: Check, title: "Review & select", text: "Compare ranked results, filter by PDF availability and pick what you need." },
    { Icon: Library, title: "Add to library", text: "Selected PDFs are downloaded and registered in your knowledge base." },
  ];
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
      <div className="grid gap-6 sm:grid-cols-3">
        {steps.map(({ Icon, title, text }, index) => (
          <div key={title} className="relative">
            <div className="mb-3 flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
                <Icon size={18} />
              </div>
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Step {index + 1}</span>
            </div>
            <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
            <p className="mt-1 text-sm leading-6 text-slate-500">{text}</p>
          </div>
        ))}
      </div>
      <div className="mt-7 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-5">
        <span className="mr-1 inline-flex items-center gap-1.5 text-xs font-semibold text-slate-500">
          <Sparkles size={14} className="text-indigo-500" />
          Try a topic
        </span>
        {SUGGESTIONS.map((suggestion) => (
          <button
            key={suggestion}
            type="button"
            onClick={() => onSuggestion(suggestion)}
            className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700"
          >
            {suggestion}
          </button>
        ))}
      </div>
    </section>
  );
}
