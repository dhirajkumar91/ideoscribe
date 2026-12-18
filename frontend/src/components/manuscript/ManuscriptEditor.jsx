import ManuscriptOutlinePanel from './ManuscriptOutlinePanel'
import ManuscriptSectionEditor from './ManuscriptSectionEditor'

export default function ManuscriptEditor({
  sections = [],
  selectedSectionId,
  onSelectSection,
  onGenerateOutline,
  onSaveOutline,
  onGenerateSection,
  onRewriteSection,
  onSaveSectionEdit,
  onSuggestionAction,
  busy = false,
}) {
  const activeSection = sections.find((s) => s.section_id === selectedSectionId) || sections[0] || null

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[290px_minmax(0,1fr)]">
      <ManuscriptOutlinePanel
        sections={sections}
        selectedSectionId={activeSection?.section_id}
        onSelectSection={onSelectSection}
        onGenerateOutline={onGenerateOutline}
        onSaveOutline={onSaveOutline}
        generating={busy}
      />
      <ManuscriptSectionEditor
        key={`${activeSection?.section_id || 'none'}:${activeSection?.version || 0}:${activeSection?.pending_suggestion || ''}`}
        section={activeSection}
        onGenerate={onGenerateSection}
        onRewrite={onRewriteSection}
        onSaveEdit={onSaveSectionEdit}
        onSuggestionAction={onSuggestionAction}
        busy={busy}
      />
    </div>
  )
}
