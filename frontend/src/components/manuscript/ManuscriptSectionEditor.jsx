import { useState } from 'react'

export default function ManuscriptSectionEditor({
  section,
  onGenerate,
  onRewrite,
  onSaveEdit,
  onSuggestionAction,
  busy = false,
}) {
  const [heading, setHeading] = useState(section?.heading || '')
  const [content, setContent] = useState(section?.content || '')
  const [rewriteMode, setRewriteMode] = useState('grammar')
  const [confirmOverwrite, setConfirmOverwrite] = useState(false)

  if (!section) {
    return (
      <div className="rounded-xl border border-dashed ws-border p-6 text-center text-xs ws-muted">
        Select a section from the outline to draft, manually edit, or review AI suggestions.
      </div>
    )
  }

  return (
    <div className="ws-card p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={heading}
            onChange={(e) => setHeading(e.target.value)}
            className="ws-input w-auto min-w-[200px] py-1 text-sm font-semibold"
          />
          <span className="ws-badge text-[11px]">v{section.version}</span>
          {section.ai_generated ? (
            <span className="ws-badge-accent text-[11px]">
              AI-Generated Proposal
            </span>
          ) : (
            <span
              className="rounded-full border px-2 py-0.5 text-[11px] font-medium"
              style={{
                borderColor: 'color-mix(in srgb, var(--ws-success) 38%, transparent)',
                backgroundColor: 'color-mix(in srgb, var(--ws-success) 14%, transparent)',
                color: 'var(--ws-success)',
              }}
            >
              Researcher-Authored
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => onGenerate(section.section_id)}
            className="ws-btn-primary px-2.5 py-1 text-xs"
          >
            Generate Draft
          </button>
          <select
            value={rewriteMode}
            onChange={(e) => setRewriteMode(e.target.value)}
            className="ws-select w-auto py-1 text-xs"
          >
            <option value="grammar">Grammar Polish</option>
            <option value="tone">Academic Tone</option>
            <option value="concise">Make Concise</option>
            <option value="explain">Technical Clarity</option>
            <option value="expand">Expand</option>
            <option value="summarize">Summarize</option>
            <option value="cite">Insert Citations</option>
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={() => onRewrite(section.section_id, rewriteMode)}
            className="ws-btn-secondary px-2.5 py-1 text-xs"
          >
            Propose Rewrite
          </button>
        </div>
      </div>

      {section.pending_suggestion && (
        <div className="ws-alert-warning space-y-2 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
            <span>Pending AI Suggestion (Researcher text preserved until accepted)</span>
            <div className="flex items-center gap-2">
              {!section.ai_generated && section.content && (
                <label className="flex items-center gap-1.5 font-normal">
                  <input
                    type="checkbox"
                    checked={confirmOverwrite}
                    onChange={(e) => setConfirmOverwrite(e.target.checked)}
                    className="ws-checkbox"
                  />
                  Confirm replace researcher text
                </label>
              )}
              <button
                type="button"
                onClick={() => onSuggestionAction(section.section_id, 'accept', confirmOverwrite)}
                className="ws-btn-primary px-2.5 py-1 text-[11px]"
              >
                Accept Suggestion
              </button>
              <button
                type="button"
                onClick={() => onSuggestionAction(section.section_id, 'reject', false)}
                className="ws-btn-secondary px-2 py-1 text-[11px]"
                style={{ color: 'var(--ws-error)' }}
              >
                Reject
              </button>
            </div>
          </div>
          <pre className="ws-card-inset ws-scrollbar max-h-40 overflow-auto whitespace-pre-wrap p-2.5 font-sans text-xs ws-title">
            {section.pending_suggestion}
          </pre>
        </div>
      )}

      <textarea
        rows={12}
        value={content}
        onChange={(e) => setContent(e.target.value)}
        placeholder="Draft or manually edit this section. Claims are verified against linked project evidence."
        className="ws-textarea ws-scrollbar text-sm leading-relaxed"
      />

      <div className="flex items-center justify-between text-xs ws-muted">
        <span>Evidence linked: {(section.evidence_references || []).join(', ') || 'None'}</span>
        <button
          type="button"
          disabled={busy}
          onClick={() => onSaveEdit(section.section_id, { heading, content })}
          className="ws-btn-primary px-3 py-1.5 text-xs"
        >
          Save Researcher Edit
        </button>
      </div>
    </div>
  )
}
