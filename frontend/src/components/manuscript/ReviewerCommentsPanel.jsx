import { useState } from 'react'

export default function ReviewerCommentsPanel({ section, onAddComment, busy = false }) {
  const [comment, setComment] = useState('')
  const comments = section?.reviewer_comments || []

  async function handleSubmit(e) {
    e.preventDefault()
    if (!comment.trim() || !section?.section_id) return
    await onAddComment(section.section_id, comment.trim())
    setComment('')
  }

  return (
    <div className="ws-card p-4 space-y-3 text-xs">
      <h4 className="text-sm font-semibold ws-title">
        Reviewer Comments {section ? `— ${section.heading}` : ''}
      </h4>
      {!comments.length ? (
        <div className="ws-muted">No reviewer comments on this section yet.</div>
      ) : (
        <div className="space-y-2">
          {comments.map((cm, idx) => (
            <div key={idx} className="ws-card-inset p-2.5">
              <div className="text-[10px] ws-muted">{cm.author} | {cm.created_at}</div>
              <p className="mt-1 ws-title">{cm.comment}</p>
            </div>
          ))}
        </div>
      )}
      {section && (
        <form onSubmit={handleSubmit} className="flex gap-2">
          <input
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Add reviewer note or revision request..."
            className="ws-input flex-1 text-xs"
          />
          <button
            type="submit"
            disabled={busy}
            className="ws-btn-secondary px-3 py-1.5 text-xs"
          >
            Add Note
          </button>
        </form>
      )}
    </div>
  )
}
