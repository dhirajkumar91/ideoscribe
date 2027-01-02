import { useMemo } from 'react'
import { AlertCircle, CornerDownRight, PenLine, Sparkles } from 'lucide-react'
import { parseAnswer } from '../utils/answerFormat'
import { cardNumber } from '../utils/chatInterpretation'

// The written answer above a question's papers: streamed text with citation
// chips that jump to the cited card. Its suggested follow-up questions are
// shown below the papers (FollowUpQuestions).
//
// answer.status: idle (not written yet) | streaming | done | error | unavailable
export default function ChatAnswer({ answer, papers = [], onCite, onWrite }) {
  const blocks = useMemo(() => parseAnswer(answer?.text || ''), [answer?.text])
  // Citations use the numbers on the cards, which keep their original numbers
  // when a follow-up is about some of the papers shown earlier.
  const byNumber = useMemo(() => new Map(papers.map((paper, index) => [cardNumber(paper, index), paper])), [papers])
  if (!answer) return null
  const { status } = answer

  if (status === 'idle') {
    if (!onWrite) return null
    return (
      <button
        type="button"
        onClick={onWrite}
        className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-600 transition hover:border-slate-300 hover:text-slate-900"
      >
        <PenLine size={13} aria-hidden="true" />
        Write an answer from these papers
      </button>
    )
  }

  if (status === 'error' || status === 'unavailable') {
    return (
      <p role="status" className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
        <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
        <span>
          {answer.message || 'A written answer could not be produced right now.'}
          {status === 'error' && onWrite && (
            <button type="button" onClick={onWrite} className="ml-2 font-medium underline underline-offset-2">
              Try again
            </button>
          )}
        </span>
      </p>
    )
  }

  const streaming = status === 'streaming'
  const titleFor = (n) => byNumber.get(n)?.title || `Paper ${n}`

  const renderSegments = (segments, keyPrefix) =>
    segments.map((segment, index) => {
      const key = `${keyPrefix}-${index}`
      if (segment.type === 'bold') return <strong key={key} className="font-semibold text-slate-900">{segment.text}</strong>
      if (segment.type === 'cite') {
        return (
          <span key={key} className="whitespace-nowrap">
            {segment.numbers.map((n) =>
              byNumber.has(n) ? (
                <button
                  key={n}
                  type="button"
                  onClick={() => onCite?.(n)}
                  title={titleFor(n)}
                  aria-label={`Source ${n}: ${titleFor(n)}`}
                  className="mx-0.5 inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-md bg-slate-200 px-1 align-[2px] text-[11px] font-semibold tabular-nums text-slate-700 transition hover:bg-slate-800 hover:text-white"
                >
                  {n}
                </button>
              ) : null,
            )}
          </span>
        )
      }
      return <span key={key}>{segment.text}</span>
    })

  return (
    <section aria-label="Answer" aria-busy={streaming} className="space-y-3">
      <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
        <Sparkles size={13} aria-hidden="true" />
        {streaming ? 'Writing an answer from your library…' : 'Answer from your library'}
        {status === 'done' && answer.truncated && <span className="text-slate-400">· cut short</span>}
      </div>

      {!answer.text && streaming ? (
        <div className="space-y-2" aria-hidden="true">
          <div className="h-3 w-11/12 animate-pulse rounded bg-slate-100" />
          <div className="h-3 w-9/12 animate-pulse rounded bg-slate-100" />
        </div>
      ) : (
        <div className="space-y-3 text-[15px] leading-7 text-slate-800">
          {blocks.map((block, blockIndex) =>
            block.type === 'list' ? (
              <ul key={blockIndex} className="list-disc space-y-1.5 pl-5 marker:text-slate-400">
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>{renderSegments(item, `${blockIndex}-${itemIndex}`)}</li>
                ))}
              </ul>
            ) : (
              <p key={blockIndex}>
                {renderSegments(block.segments, `${blockIndex}`)}
                {streaming && blockIndex === blocks.length - 1 && (
                  <span aria-hidden="true" className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-slate-400 align-[-2px]" />
                )}
              </p>
            ),
          )}
        </div>
      )}

    </section>
  )
}

// The answer's suggested questions, below the papers they are about: each
// one is asked as the next question when clicked. Without onFollowUp (a
// shared chat, where the viewer cannot ask) they are listed as plain text.
export function FollowUpQuestions({ answer, onFollowUp, disabled = false }) {
  if (answer?.status !== 'done' || !answer.followUps?.length) return null
  if (!onFollowUp) {
    return (
      <section aria-label="Suggested follow-up questions" className="space-y-2">
        <p className="text-xs font-medium text-slate-500">Suggested follow-up questions</p>
        <ul className="flex flex-col items-start gap-1.5">
          {answer.followUps.map((question) => (
            <li
              key={question}
              className="inline-flex max-w-full items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-600"
            >
              <CornerDownRight size={14} className="mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
              {question}
            </li>
          ))}
        </ul>
      </section>
    )
  }
  return (
    <section aria-label="Suggested follow-up questions" className="space-y-2">
      <p className="text-xs font-medium text-slate-500">Ask next about these papers</p>
      <div className="flex flex-col items-start gap-1.5">
        {answer.followUps.map((question) => (
          <button
            key={question}
            type="button"
            disabled={disabled}
            onClick={() => onFollowUp?.(question)}
            className="inline-flex max-w-full items-start gap-2 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-left text-sm text-slate-700 transition hover:border-slate-300 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <CornerDownRight size={14} className="mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
            {question}
          </button>
        ))}
      </div>
    </section>
  )
}
