import {
  AlertTriangle,
  BarChart3,
  BookOpen,
  Flag,
  FlaskConical,
  Lightbulb,
  ListChecks,
  Sparkles,
  Tags,
  Target,
} from 'lucide-react'

// Renders a paper's summary as a research brief.
// New summaries carry `summary.brief` (structured, see backend
// search/research_brief.py). Older ones, e.g. in saved chats, only have the
// four text fields; those are cleaned and shown in the same layout.

// The server cleans summaries (search/research_brief.py scrub_ids); this is
// a safety net for ones already held in the page.
const ID = '(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{8}-[0-9a-f-]*(?:\\.{3}|…))'
const ID_LABEL = '(?:document|doc|paper|chunk|table|source)s?(?:[_ ]?id)?\\s*[:#]?\\s*'
const TABLE_ID = new RegExp(`\\btables?\\s*[:#]?\\s*${ID}`, 'gi')
const LABELLED_ID = new RegExp(`\\b${ID_LABEL}${ID}`, 'gi')
const BARE_ID = new RegExp(`\\b${ID}`, 'gi')
const BOILERPLATE = /^(grounded (limitations|directions):|not supported by the retrieved evidence)/i

function cleanLegacyText(text) {
  return String(text || '')
    .replace(/[\u2010\u2011]/g, '-')
    .replace(/[\u00a0\u202f\u2009]/g, ' ')
    .replace(/【[^】]*?(?:】|\}(?:\s*\(\d+\))?)/g, '')
    .replace(TABLE_ID, 'a table')
    .replace(LABELLED_ID, '')
    .replace(BARE_ID, '')
    .replace(/\s*\[(\d+(\s*[,–-]\s*\d+)*)\]/g, '')
    .replace(/\(\s*[,;]?\s*\)/g, '')
    .replace(/\(\s+/g, '(')
    .replace(/[ \t]+([,.;:)])/g, '$1')
    .replace(/[ \t]+/g, ' ')
    .trim()
}

// "1. a 2. b 3. c" -> items, only when the numbers run 1, 2, 3... so values
// like "99.5" or "Table 3. Results" are never split.
function splitNumbered(text) {
  const marks = []
  let expected = 1
  for (const match of text.matchAll(/(?:^|(?<=\s))(\d{1,2})[.)]\s+(?=\S)/g)) {
    if (Number(match[1]) === expected) {
      marks.push(match)
      expected += 1
    }
  }
  if (marks.length < 2) return [text]
  const pieces = [text.slice(0, marks[0].index)]
  marks.forEach((match, index) => {
    const end = index + 1 < marks.length ? marks[index + 1].index : text.length
    pieces.push(text.slice(match.index + match[0].length, end))
  })
  return pieces
}

function splitLegacyItems(text) {
  const cleaned = cleanLegacyText(text)
  if (!cleaned || BOILERPLATE.test(cleaned)) return []
  return cleaned
    .split(/\s*(?:\n+|•)\s*/)
    .flatMap(splitNumbered)
    .map((item) => item.replace(/^[-*]\s+/, '').trim())
    .filter((item) => item.length > 2 && !BOILERPLATE.test(item))
}

function legacyToBrief(summary) {
  const overview = cleanLegacyText(summary.executive_synthesis)
  return {
    overview: BOILERPLATE.test(overview) ? '' : overview,
    key_findings: splitLegacyItems(summary.key_findings_methods_quantitative_highlights).map((text) => ({ text, page: null })),
    limitations: splitLegacyItems(summary.research_gaps_limitations),
    future_work: splitLegacyItems(summary.actionable_research_directions),
  }
}

function pageHref(pdfUrl, page) {
  if (!pdfUrl || !page) return null
  return `${pdfUrl.split('#')[0]}#page=${page}`
}

function PageChip({ page, pdfUrl }) {
  if (!page) return null
  const className = 'ml-1.5 inline-flex rounded border border-slate-200 px-1.5 align-[1px] text-[11px] font-medium text-slate-500'
  const href = pageHref(pdfUrl, page)
  if (!href) return <span className={className}>p. {page}</span>
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={`Open the PDF at page ${page}`}
      className={`${className} hover:border-slate-300 hover:text-slate-900`}
    >
      p. {page}
    </a>
  )
}

function Section({ icon: Icon, color, title, children, className = '' }) {
  return (
    <section className={`p-4 sm:p-5 ${className}`}>
      <h5 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <Icon size={14} className={color} aria-hidden="true" />
        {title}
      </h5>
      {children}
    </section>
  )
}

// Items are strings, or { text, page } for points that cite a page.
function BulletList({ items, pdfUrl }) {
  return (
    <ul className="space-y-1.5">
      {items.map((item, index) => {
        const text = typeof item === 'string' ? item : item.text
        return (
          <li key={`${index}-${text}`} className="flex gap-2 text-sm leading-6 text-slate-700">
            <span className="mt-2.5 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-900" aria-hidden="true" />
            <span>
              {text}
              {typeof item !== 'string' && <PageChip page={item.page} pdfUrl={pdfUrl} />}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

// Two sections side by side on wide screens; one alone takes the full width.
function SectionPair({ left, right }) {
  if (!left && !right) return null
  return (
    <div className={`grid border-t border-slate-200 ${left && right ? 'md:grid-cols-2' : ''}`}>
      {left}
      {right && (
        <div className={left ? 'border-t border-slate-200 md:border-l md:border-t-0' : ''}>{right}</div>
      )}
    </div>
  )
}

function LoadingBrief() {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4" aria-busy="true" aria-label="Loading summary">
      <div className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <Sparkles size={14} className="text-indigo-600" />
        Reading the paper…
      </div>
      <div className="space-y-2">
        <div className="h-3 animate-pulse rounded bg-slate-200" />
        <div className="h-3 w-11/12 animate-pulse rounded bg-slate-200" />
        <div className="h-3 w-4/6 animate-pulse rounded bg-slate-200" />
      </div>
      <div className="mt-4 grid gap-2 sm:grid-cols-3">
        {[0, 1, 2].map((index) => <div key={index} className="h-10 animate-pulse rounded-lg bg-slate-100" />)}
      </div>
    </div>
  )
}

export default function DocumentSummaryBlock({ summary, loading = false, pdfUrl = null }) {
  if (loading && !summary) return <LoadingBrief />

  if (!summary) {
    return <p className="text-sm italic text-slate-500">No summary available for this document.</p>
  }

  const brief = summary.brief || legacyToBrief(summary)
  const overview = brief.overview || brief.tldr
  const findings = brief.key_findings || []
  const has = (list) => Array.isArray(list) && list.length > 0
  if (!overview && !findings.length && !has(brief.limitations) && !has(brief.future_work)) {
    return <p className="text-sm italic text-slate-500">No summary available for this document.</p>
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      {overview && (
        <Section icon={Sparkles} color="text-indigo-600" title="Overview">
          <p className="text-[15px] leading-7 text-slate-800">{overview}</p>
          {brief.relevance && (
            <p className="mt-3 flex gap-2 rounded-lg bg-slate-50 px-3 py-2 text-sm leading-6 text-slate-700">
              <Target size={15} className="mt-1 shrink-0 text-indigo-600" aria-hidden="true" />
              <span><span className="font-semibold text-slate-900">For your search: </span>{brief.relevance}</span>
            </p>
          )}
          {brief.objective && (
            <p className="mt-3 text-sm leading-6 text-slate-700">
              <span className="font-semibold text-slate-900">Research aim: </span>{brief.objective}
            </p>
          )}
        </Section>
      )}

      {has(brief.facts) && (
        <dl className="grid gap-px border-t border-slate-200 bg-slate-200 sm:grid-cols-2 lg:grid-cols-3">
          {brief.facts.map((fact) => (
            <div key={fact.label} className="bg-slate-50 px-4 py-2.5">
              <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{fact.label}</dt>
              <dd className="mt-0.5 text-sm leading-5 text-slate-800">{fact.value}</dd>
            </div>
          ))}
        </dl>
      )}

      {has(brief.contents) && (
        <Section icon={BookOpen} color="text-sky-600" title="What’s inside the paper" className="border-t border-slate-200">
          <dl className="divide-y divide-slate-100">
            {brief.contents.map((part) => (
              <div key={part.section} className="grid gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0 sm:grid-cols-[minmax(0,12rem)_1fr]">
                <dt className="text-sm font-medium leading-6 text-slate-900">{part.section}</dt>
                <dd className="text-sm leading-6 text-slate-600">{part.summary}</dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {findings.length > 0 && (
        <Section icon={ListChecks} color="text-emerald-600" title="Key findings" className="border-t border-slate-200">
          <ol className="space-y-2.5">
            {findings.map((finding, index) => (
              <li key={`${index}-${finding.text}`} className="flex gap-3 text-sm leading-6 text-slate-700">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-semibold text-slate-900">
                  {index + 1}
                </span>
                <span>
                  {finding.text}
                  <PageChip page={finding.page} pdfUrl={pdfUrl} />
                </span>
              </li>
            ))}
          </ol>
        </Section>
      )}

      <SectionPair
        left={has(brief.methods) && (
          <Section icon={FlaskConical} color="text-blue-600" title="Methodology">
            <BulletList items={brief.methods} />
          </Section>
        )}
        right={has(brief.data_highlights) && (
          <Section icon={BarChart3} color="text-cyan-600" title="Data, tables &amp; figures">
            <BulletList items={brief.data_highlights} pdfUrl={pdfUrl} />
          </Section>
        )}
      />

      {brief.conclusion && (
        <Section icon={Flag} color="text-purple-600" title="Conclusion" className="border-t border-slate-200">
          <p className="text-sm leading-6 text-slate-700">{brief.conclusion}</p>
        </Section>
      )}

      <SectionPair
        left={has(brief.limitations) && (
          <Section icon={AlertTriangle} color="text-amber-600" title="Limitations">
            <BulletList items={brief.limitations} />
          </Section>
        )}
        right={has(brief.future_work) && (
          <Section icon={Lightbulb} color="text-violet-600" title="Open questions &amp; next steps">
            <BulletList items={brief.future_work} />
          </Section>
        )}
      />

      {has(brief.topics) && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-200 px-4 py-3 sm:px-5">
          <Tags size={14} className="mr-0.5 text-slate-400" aria-label="Keywords" />
          {brief.topics.map((topic) => (
            <span key={topic} className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">{topic}</span>
          ))}
        </div>
      )}
    </div>
  )
}
