import { useCallback, useEffect, useRef, useState } from 'react'
import { getSpeechStatus, transcribeAudio } from '../services/speechService'
import { playMicOff, playMicOn } from '../utils/micSounds'

// Voice prompts for the search bar.
//
// Preferred: record with MediaRecorder and transcribe on the server
// (Whisper on Groq) - accurate for research vocabulary, any modern browser.
// Fallback: the browser's own SpeechRecognition (Chrome, Edge, Safari) when
// the server cannot transcribe. With neither, `supported` is false and the
// mic is not shown.
//
// state: idle -> starting -> recording -> transcribing -> idle
// The text is handed to onText for the user to review; nothing is sent.

export const MAX_RECORDING_SECONDS = 120
const LEVEL_BARS = 36
const LEVEL_INTERVAL_MS = 70

const RECORDER_TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']

function pickRecorderType() {
  if (typeof MediaRecorder === 'undefined') return null
  return RECORDER_TYPES.find((type) => MediaRecorder.isTypeSupported?.(type)) ?? ''
}

function getSpeechRecognition() {
  if (typeof window === 'undefined') return null
  return window.SpeechRecognition || window.webkitSpeechRecognition || null
}

function canRecord() {
  return typeof navigator !== 'undefined'
    && Boolean(navigator.mediaDevices?.getUserMedia)
    && pickRecorderType() !== null
}

function micErrorMessage(error) {
  const name = error?.name || error?.error || ''
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'not-allowed' || name === 'service-not-allowed') {
    return 'Microphone access is blocked. Allow it from the icon in the address bar, then try again.'
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError' || name === 'audio-capture') {
    return 'No microphone was found. Connect one and try again.'
  }
  if (name === 'NotReadableError') return 'Your microphone is being used by another app.'
  if (name === 'network') return 'Speech recognition needs an internet connection.'
  return 'Could not start the microphone. Please try again.'
}

const NO_SPEECH = "Didn't catch that. Please try again."
const emptyLevels = () => Array(LEVEL_BARS).fill(0)

// Stop the mic, timers, audio graph, upload and recognizer of one session.
function release(current) {
  if (!current) return
  current.abort?.abort()
  clearInterval(current.timer)
  clearInterval(current.meter)
  current.stream?.getTracks().forEach((track) => track.stop())
  current.audioContext?.close().catch(() => {})
  if (current.recognition) {
    current.recognition.onresult = null
    current.recognition.onerror = null
    current.recognition.onend = null
    try { current.recognition.abort() } catch { /* already stopped */ }
  }
}

export default function useVoiceInput({ onText, maxSeconds = MAX_RECORDING_SECONDS } = {}) {
  const [mode, setMode] = useState(null) // 'server' | 'browser' | 'none'
  const [state, setState] = useState('idle')
  const [error, setError] = useState('')
  const [elapsed, setElapsed] = useState(0)
  const [levels, setLevels] = useState(emptyLevels)
  const [interim, setInterim] = useState('')

  const onTextRef = useRef(onText)
  useEffect(() => { onTextRef.current = onText }, [onText])

  // Everything that must be released when a recording ends.
  const session = useRef(null)
  const aliveRef = useRef(true)

  useEffect(() => {
    aliveRef.current = true
    let cancelled = false
    getSpeechStatus().then(({ transcription }) => {
      if (cancelled) return
      if (transcription && canRecord()) setMode('server')
      else if (getSpeechRecognition()) setMode('browser')
      else setMode('none')
    })
    return () => {
      cancelled = true
      aliveRef.current = false
      release(session.current)
      session.current = null
    }
  }, [])

  const finish = useCallback((text, problem = '') => {
    if (!aliveRef.current) return
    release(session.current)
    session.current = null
    setState('idle')
    setElapsed(0)
    setLevels(emptyLevels())
    setInterim('')
    if (problem) setError(problem)
    else if (text) onTextRef.current?.(text)
    else setError(NO_SPEECH)
  }, [])

  // Confirm: stop recording and turn it into text.
  const stop = useCallback(() => {
    const current = session.current
    if (!current || current.stopping) return
    current.stopping = true
    clearInterval(current.timer)
    clearInterval(current.meter)
    if (current.recorder && current.recorder.state !== 'inactive') {
      setState('transcribing')
      current.recorder.stop() // onstop uploads the clip
    } else if (current.recognition) {
      setState('transcribing')
      try { current.recognition.stop() } catch { finish(current.text()) }
    }
  }, [finish])

  // Discard the recording.
  const cancel = useCallback(() => {
    release(session.current)
    session.current = null
    setState('idle')
    setElapsed(0)
    setLevels(emptyLevels())
    setInterim('')
  }, [])

  const startTimer = useCallback((current) => {
    const startedAt = Date.now()
    current.timer = setInterval(() => {
      const seconds = Math.floor((Date.now() - startedAt) / 1000)
      setElapsed(seconds)
      if (seconds >= maxSeconds) stop()
    }, 250)
  }, [maxSeconds, stop])

  const startServerRecording = useCallback(async () => {
    const current = { chunks: [] }
    session.current = current
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
    if (session.current !== current) { // cancelled while asking for permission
      stream.getTracks().forEach((track) => track.stop())
      return
    }
    current.stream = stream

    const mimeType = pickRecorderType()
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    current.recorder = recorder
    recorder.ondataavailable = (event) => { if (event.data?.size) current.chunks.push(event.data) }
    recorder.onstop = async () => {
      if (session.current !== current) return // cancelled
      current.stream?.getTracks().forEach((track) => track.stop())
      const blob = new Blob(current.chunks, { type: recorder.mimeType || mimeType || 'audio/webm' })
      current.abort = new AbortController()
      try {
        const text = await transcribeAudio(blob, { signal: current.abort.signal })
        if (session.current === current) finish(text)
      } catch (err) {
        if (err?.name === 'AbortError' || session.current !== current) return
        finish('', err.message || 'Could not transcribe your voice. Please try again.')
      }
    }

    // Live level meter (input loudness) for the waveform.
    try {
      const AudioContextClass = window.AudioContext || window.webkitAudioContext
      const audioContext = new AudioContextClass()
      const analyser = audioContext.createAnalyser()
      analyser.fftSize = 512
      audioContext.createMediaStreamSource(stream).connect(analyser)
      current.audioContext = audioContext
      const samples = new Uint8Array(analyser.fftSize)
      current.meter = setInterval(() => {
        analyser.getByteTimeDomainData(samples)
        let sum = 0
        for (const value of samples) sum += ((value - 128) / 128) ** 2
        const level = Math.min(1, Math.sqrt(sum / samples.length) * 4)
        setLevels((previous) => [...previous.slice(1), level])
      }, LEVEL_INTERVAL_MS)
    } catch {
      // The meter is decoration; recording works without it.
    }

    recorder.start(250)
    setState('recording')
    startTimer(current)
  }, [finish, startTimer])

  const startBrowserRecognition = useCallback(() => {
    const Recognition = getSpeechRecognition()
    const recognition = new Recognition()
    const current = { recognition, finalText: '', interimText: '' }
    current.text = () => `${current.finalText} ${current.interimText}`.replace(/\s+/g, ' ').trim()
    session.current = current

    recognition.lang = navigator.language || 'en-US'
    recognition.continuous = true
    recognition.interimResults = true
    recognition.onresult = (event) => {
      let interimText = ''
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i]
        if (result.isFinal) current.finalText += ` ${result[0].transcript}`
        else interimText += result[0].transcript
      }
      current.interimText = interimText
      setInterim(current.text())
    }
    recognition.onerror = (event) => {
      if (event.error === 'aborted') return
      if (event.error === 'no-speech') finish('', NO_SPEECH)
      else finish('', micErrorMessage(event))
    }
    recognition.onend = () => {
      if (session.current === current) finish(current.text())
    }
    recognition.start()
    setState('recording')
    startTimer(current)
  }, [finish, startTimer])

  const start = useCallback(async () => {
    if (session.current || !mode || mode === 'none') return
    setError('')
    setElapsed(0)
    setLevels(emptyLevels())
    setInterim('')
    setState('starting')
    try {
      if (mode === 'server') await startServerRecording()
      else startBrowserRecognition()
    } catch (err) {
      release(session.current)
      session.current = null
      setState('idle')
      setError(micErrorMessage(err))
    }
  }, [mode, startServerRecording, startBrowserRecognition])

  // Chime when the mic goes live and when it stops listening (done, cancel,
  // time limit or error), so the user can hear the mic switch on and off.
  const wasRecording = useRef(false)
  useEffect(() => {
    const recording = state === 'recording'
    if (recording && !wasRecording.current) playMicOn()
    else if (!recording && wasRecording.current) playMicOff()
    wasRecording.current = recording
  }, [state])

  const clearError = useCallback(() => setError(''), [])

  // Errors fade after a few seconds.
  useEffect(() => {
    if (!error) return undefined
    const timeout = setTimeout(() => setError(''), 6000)
    return () => clearTimeout(timeout)
  }, [error])

  return {
    supported: mode === 'server' || mode === 'browser',
    mode,
    state,
    active: state !== 'idle',
    error,
    elapsed,
    levels,
    interim,
    maxSeconds,
    start,
    stop,
    cancel,
    clearError,
  }
}
