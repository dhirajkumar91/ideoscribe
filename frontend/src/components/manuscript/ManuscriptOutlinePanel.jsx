import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'

export default function ManuscriptOutlinePanel({
  sections = [],
  selectedSectionId,
  onSelectSection,
  onGenerateOutline,
  onSaveOutline,
  generating = false,
}) {
  function move(index, delta) {
    const next = [...sections]
    const target = index + delta
    if (target < 0 || target >= next.length) return
    const [item] = next.splice(index, 1)
    next.splice(target, 0, item)
    onSaveOutline(next.map((s) => ({ section_id: s.section_id, section_type: s.section_type, heading: s.heading, evidence_references: s.evidence_references || [] })))
  }

  function remove(index) {
    if (sections.length <= 1) return
    const next = sections.filter((_, i) => i !== index)
    onSaveOutline(next.map((s) => ({ section_id: s.section_id, section_type: s.section_type, heading: s.heading, evidence_references: s.evidence_references || [] })))
  }

  function addSection() {
    const next = [
      ...sections.map((s) => ({ section_id: s.section_id, section_type: s.section_type, heading: s.heading, evidence_references: s.evidence_references || [] })),
      { section_id: null, section_type: 'discussion', heading: `${sections.length + 1}. Custom Discussion`, evidence_references: [] },
    ]
    onSaveOutline(next)
  }

  return (
    <div className="ws-card p-3.5 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h4 className="ws-label">Manuscript Outline</h4>
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => onGenerateOutline(false)}
            disabled={generating}
            className="ws-btn-primary px-2.5 py-1 text-[11px]"
          >
            {generating ? 'Building...' : 'Auto Outline'}
          </button>
          <button
            type="button"
            onClick={addSection}
            className="ws-btn-secondary px-2 py-1 text-[11px]"
          >
            <Plus size={12} /> Add
          </button>
        </div>
      </div>

      {!sections.length ? (
        <p className="text-xs ws-muted">No outline generated yet. Click &ldquo;Auto Outline&rdquo; to propose sections from verified project evidence.</p>
      ) : (
        <div className="space-y-1.5">
          {sections.map((sec, idx) => {
            const active = sec.section_id === selectedSectionId
            return (
              <div
                key={sec.section_id || `${sec.section_type}-${idx}`}
                className="flex items-center justify-between gap-1 rounded-lg border px-2.5 py-2 text-xs transition"
                style={
                  active
                    ? {
                        borderColor: 'var(--ws-accent)',
                        backgroundColor: 'var(--ws-accent-subtle)',
                        color: 'var(--ws-text-primary)',
                      }
                    : {
                        borderColor: 'var(--ws-border-subtle)',
                        backgroundColor: 'var(--ws-panel)',
                        color: 'var(--ws-text-secondary)',
                      }
                }
              >
                <button type="button" onClick={() => onSelectSection(sec.section_id)} className="min-w-0 flex-1 text-left">
                  <div className="truncate font-medium ws-title">{sec.heading}</div>
                  <div className="mt-0.5 flex items-center gap-2 text-[10px] ws-muted">
                    <span>{sec.status}</span>
                    {sec.ai_generated && <span className="ws-badge-accent px-1.5 py-0 text-[10px]">AI</span>}
                    {!sec.ai_generated && sec.content && (
                      <span
                        className="rounded px-1.5 py-0 text-[10px] font-medium"
                        style={{ backgroundColor: 'color-mix(in srgb, var(--ws-success) 16%, transparent)', color: 'var(--ws-success)' }}
                      >
                        Researcher
                      </span>
                    )}
                    <span>{sec.evidence_references?.length || 0} ev</span>
                  </div>
                </button>
                <div className="flex shrink-0 items-center gap-0.5">
                  <button type="button" aria-label="Move up" onClick={() => move(idx, -1)} className="ws-btn-ghost p-1"><ArrowUp size={12} /></button>
                  <button type="button" aria-label="Move down" onClick={() => move(idx, 1)} className="ws-btn-ghost p-1"><ArrowDown size={12} /></button>
                  <button type="button" aria-label="Remove section" onClick={() => remove(idx)} className="ws-btn-ghost p-1"><Trash2 size={12} /></button>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
