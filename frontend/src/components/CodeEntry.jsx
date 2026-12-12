import { useEffect, useRef, useState } from 'react'

const LENGTH = 6

// Six one-digit boxes for an emailed code. Typing moves forward, Backspace
// moves back, and pasting the whole code fills every box.
export function CodeInput({ value, onChange, onComplete, disabled = false, autoFocus = true, invalid = false }) {
  const refs = useRef([])
  const digits = Array.from({ length: LENGTH }, (_, index) => value[index] || '')

  useEffect(() => {
    if (autoFocus) refs.current[0]?.focus()
  }, [autoFocus])

  function setDigits(next, focusIndex) {
    const code = next.join('').slice(0, LENGTH)
    onChange(code)
    if (focusIndex !== undefined) refs.current[Math.min(focusIndex, LENGTH - 1)]?.focus()
    if (code.length === LENGTH && !next.includes('')) onComplete?.(code)
  }

  function handleChange(index, raw) {
    const typed = raw.replace(/\D/g, '')
    if (!typed) return
    const next = [...digits]
    // Several digits at once (autofill or paste into one box): spread them.
    typed.split('').forEach((digit, offset) => {
      if (index + offset < LENGTH) next[index + offset] = digit
    })
    setDigits(next, index + typed.length)
  }

  function handleKeyDown(index, event) {
    if (event.key === 'Backspace') {
      event.preventDefault()
      const next = [...digits]
      if (next[index]) {
        next[index] = ''
        setDigits(next, index)
      } else if (index > 0) {
        next[index - 1] = ''
        setDigits(next, index - 1)
      }
    } else if (event.key === 'ArrowLeft' && index > 0) {
      refs.current[index - 1]?.focus()
    } else if (event.key === 'ArrowRight' && index < LENGTH - 1) {
      refs.current[index + 1]?.focus()
    }
  }

  function handlePaste(event) {
    const pasted = event.clipboardData.getData('text').replace(/\D/g, '').slice(0, LENGTH)
    if (!pasted) return
    event.preventDefault()
    const next = Array.from({ length: LENGTH }, (_, index) => pasted[index] || '')
    setDigits(next, pasted.length)
  }

  return (
    <div className="flex justify-between gap-2" role="group" aria-label="Verification code">
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(element) => { refs.current[index] = element }}
          value={digit}
          onChange={(event) => handleChange(index, event.target.value)}
          onKeyDown={(event) => handleKeyDown(index, event)}
          onPaste={handlePaste}
          onFocus={(event) => event.target.select()}
          inputMode="numeric"
          autoComplete={index === 0 ? 'one-time-code' : 'off'}
          maxLength={LENGTH}
          disabled={disabled}
          aria-label={`Digit ${index + 1}`}
          aria-invalid={invalid || undefined}
          className="h-12 w-full min-w-0 rounded-lg border border-slate-300 bg-white text-center text-xl font-semibold text-slate-900 transition focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-60 aria-[invalid=true]:border-red-400 sm:h-14"
        />
      ))}
    </div>
  )
}

// "Resend code" with a countdown; onResend should return a promise.
export function ResendCode({ initialSeconds = 60, onResend }) {
  const [seconds, setSeconds] = useState(initialSeconds)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (seconds <= 0) return undefined
    const timer = setTimeout(() => setSeconds((value) => value - 1), 1000)
    return () => clearTimeout(timer)
  }, [seconds])

  async function handleClick() {
    setBusy(true)
    setMessage('')
    try {
      const result = await onResend()
      setSeconds(result?.resend_in || initialSeconds)
      setMessage('A new code is on its way.')
    } catch (err) {
      setMessage(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="text-center text-sm text-slate-500">
      {seconds > 0 ? (
        <span>Didn&apos;t get it? You can resend in {seconds}s</span>
      ) : (
        <button type="button" onClick={handleClick} disabled={busy} className="font-semibold text-indigo-700 hover:underline disabled:opacity-60">
          {busy ? 'Sending…' : 'Resend code'}
        </button>
      )}
      {message && <p role="status" className="mt-1 text-xs text-slate-500">{message}</p>}
    </div>
  )
}

// delivery "console": the server has no mail settings, so the code was
// written to the backend log instead of emailed (local development).
export function DeliveryNotice({ delivery }) {
  if (delivery !== 'console') return null
  return (
    <p role="status" className="mb-5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800">
      Email isn&apos;t set up on this server yet, so no email was sent. The code is in the backend console, on the line
      starting with [EMAIL CODE].
    </p>
  )
}

export function CodeSentNote({ email, delivery }) {
  return (
    <>
      <DeliveryNotice delivery={delivery} />
      <p className="mb-5 text-sm leading-relaxed text-slate-600">
        {delivery === 'console' ? 'Enter the 6-digit code for ' : 'We sent a 6-digit code to '}
        <span className="font-semibold text-slate-900">{email}</span>. It expires in 10 minutes.
        {delivery !== 'console' && " Check your spam folder if you don't see it."}
      </p>
    </>
  )
}
