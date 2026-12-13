import { useEffect } from 'react'
import { Check, Loader2, Mic, X } from 'lucide-react'

// Search-bar voice controls: the mic button, and the strip that replaces the
// input while recording (live level meter, timer, cancel and done).
// State lives in hooks/useVoiceInput.js.

const ROUND_BUTTON =
  'flex h-10 w-10 shrink-0 items-center justify-center rounded-full transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500'

function formatTime(seconds) {
  const minutes = Math.floor(seconds / 60)
  return `${minutes}:${String(seconds % 60).padStart(2, '0')}`
}

export function MicButton({ voice, disabled = false }) {
  if (!voice.supported) return null
  return (
    <button
      type="button"
      onClick={voice.start}
      disabled={disabled}
      aria-label="Dictate your question"
      title="Dictate"
      className={`${ROUND_BUTTON} text-slate-500 hover:bg-slate-100 hover:text-slate-900 disabled:cursor-not-allowed disabled:text-slate-300 disabled:hover:bg-transparent`}
    >
      <Mic size={18} />
    </button>
  )
}

// Listening orb shown above the search bar while the mic is on. With a live
// level meter (server transcription) it swells with your voice; otherwise
// (browser speech recognition, or while starting/transcribing) it breathes.
export function VoiceOrb({ voice, className = '' }) {
  const { state, levels, mode } = voice
  const recent = levels.slice(-4)
  const level = recent.reduce((sum, value) => sum + value, 0) / (recent.length || 1)
  const reactive = state === 'recording' && mode === 'server'
  const scale = reactive ? 1 + Math.min(level, 1) * 0.32 : 1

  return (
    <div className={`pointer-events-none flex justify-center ${className}`} aria-hidden="true">
      <span className={`voice-orb-breathe ${reactive ? '' : 'is-breathing'}`}>
        <span className="voice-orb" data-state={state} style={{ transform: `scale(${scale})` }}>
          <span className="voice-orb-swirl" />
          <span className="voice-orb-sheen" />
        </span>
      </span>
    </div>
  )
}

export function VoiceRecordingStrip({ voice }) {
  const { state, levels, elapsed, maxSeconds, interim, mode, stop, cancel } = voice
  const recording = state === 'recording'
  const transcribing = state === 'transcribing'
  const remaining = maxSeconds - elapsed

  // Enter finishes, Escape discards - wherever focus is.
  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === 'Escape') {
        event.preventDefault()
        cancel()
      } else if (event.key === 'Enter' && recording) {
        event.preventDefault()
        stop()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [recording, stop, cancel])

  let middle
  if (transcribing) {
    middle = <span className="text-sm text-slate-500">Transcribing…</span>
  } else if (state === 'starting') {
    middle = <span className="text-sm text-slate-500">Waiting for microphone…</span>
  } else if (mode === 'browser') {
    // The browser recognizer streams words as you speak.
    middle = (
      <span className={`min-w-0 truncate text-[15px] ${interim ? 'text-slate-800' : 'text-slate-400'}`}>
        {interim || 'Listening…'}
      </span>
    )
  } else {
    middle = (
      <span className="flex h-8 min-w-0 flex-1 items-center justify-end gap-[3px] overflow-hidden" aria-hidden="true">
        {levels.map((level, index) => (
          <span
            key={index}
            className="w-[3px] shrink-0 rounded-full bg-slate-400 transition-[height] duration-75"
            style={{ height: `${Math.max(3, Math.round(level * 28))}px` }}
          />
        ))}
      </span>
    )
  }

  return (
    <div className="flex min-w-0 flex-1 items-center gap-3 pl-1" role="group" aria-label="Voice input">
      <span className="relative flex h-2.5 w-2.5 shrink-0" aria-hidden="true">
        {recording && <span className="absolute inset-0 animate-ping rounded-full bg-red-500/60" />}
        {transcribing
          ? <Loader2 size={14} className="-m-0.5 animate-spin text-slate-400" />
          : <span className={`relative h-2.5 w-2.5 rounded-full ${recording ? 'bg-red-500' : 'bg-slate-300'}`} />}
      </span>

      <div className="flex min-w-0 flex-1 items-center py-2" aria-live="polite">
        {middle}
        <span className="sr-only">{recording ? 'Recording. Press Enter when done, Escape to cancel.' : ''}</span>
      </div>

      {(recording || state === 'starting') && (
        <span
          className={`shrink-0 text-xs tabular-nums ${remaining <= 10 ? 'text-red-600' : 'text-slate-500'}`}
          title={`Recording stops automatically after ${formatTime(maxSeconds)}`}
        >
          {formatTime(elapsed)}
        </span>
      )}

      <button
        type="button"
        onClick={cancel}
        aria-label="Cancel voice input"
        title="Cancel (Esc)"
        className={`${ROUND_BUTTON} text-slate-500 hover:bg-slate-100 hover:text-slate-900`}
      >
        <X size={18} />
      </button>
      <button
        type="button"
        onClick={stop}
        disabled={!recording}
        aria-label="Finish and transcribe"
        title="Done (Enter)"
        className={`${ROUND_BUTTON} bg-slate-100 text-slate-900 hover:bg-slate-200 disabled:cursor-not-allowed disabled:text-slate-400`}
      >
        {transcribing ? <Loader2 size={18} className="animate-spin" /> : <Check size={18} strokeWidth={2.25} />}
      </button>
    </div>
  )
}
