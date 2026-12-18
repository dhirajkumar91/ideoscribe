import { ExternalLink, Globe } from 'lucide-react'
import { normalizeWebSources, parseMessageSegments } from '../utils/projectConversation'

export default function WorkspaceMessageContent({ content, sources = [] }) {
  const segments = parseMessageSegments(content)
  const webSources = normalizeWebSources(sources)

  return (
    <>
      {content ? (
        <div className="whitespace-pre-wrap break-words">
          {segments.map((segment, index) =>
            segment.type === 'link' ? (
              <a
                key={`${segment.url}-${index}`}
                href={segment.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-baseline gap-1 font-medium underline underline-offset-2 hover:opacity-80"
                style={{ color: 'var(--ws-accent)' }}
              >
                <span>{segment.label}</span>
                <ExternalLink size={11} className="inline shrink-0 self-center" aria-hidden="true" />
              </a>
            ) : (
              <span key={index}>{segment.value}</span>
            ),
          )}
        </div>
      ) : null}

      {webSources.length > 0 && (
        <div className="ws-card-inset mt-3 p-3">
          <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide" style={{ color: 'var(--ws-accent)' }}>
            <Globe size={12} aria-hidden="true" />
            External web sources
          </p>
          <ul className="mt-2 space-y-1.5">
            {webSources.map((source) => (
              <li key={source.url} className="text-xs leading-5">
                <a
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 font-medium hover:underline"
                  style={{ color: 'var(--ws-accent)' }}
                >
                  <span className="ws-muted">[{source.index}]</span>
                  <span>{source.title}</span>
                  {source.domain && (
                    <span className="ws-muted">— {source.domain}</span>
                  )}
                  <ExternalLink size={11} className="shrink-0" aria-hidden="true" />
                </a>
                {source.snippet && (
                  <p className="mt-0.5 line-clamp-2 pl-6 text-[11px] leading-4 ws-muted">
                    {source.snippet}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}
