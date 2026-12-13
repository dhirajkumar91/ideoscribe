let context = null
let output = null

function makeReverbImpulse(ctx, seconds = 0.5, decay = 4) {
  const length = Math.floor(ctx.sampleRate * seconds)
  const impulse = ctx.createBuffer(2, length, ctx.sampleRate)
  for (let channel = 0; channel < 2; channel += 1) {
    const data = impulse.getChannelData(channel)
    for (let i = 0; i < length; i += 1) {
      data[i] = (Math.random() * 2 - 1) * (1 - i / length) ** decay
    }
  }
  return impulse
}

function getOutput() {
  if (typeof window === 'undefined') return null
  const AudioContextClass = window.AudioContext || window.webkitAudioContext
  if (!AudioContextClass) return null

  if (!context || context.state === 'closed') {
    context = new AudioContextClass()

    const compressor = context.createDynamicsCompressor()
    compressor.threshold.value = -18
    compressor.knee.value = 12
    compressor.ratio.value = 3
    compressor.attack.value = 0.003
    compressor.release.value = 0.15
    compressor.connect(context.destination)

    const dry = context.createGain()
    dry.gain.value = 1
    dry.connect(compressor)

    const reverb = context.createConvolver()
    reverb.buffer = makeReverbImpulse(context)
    const wet = context.createGain()
    wet.gain.value = 0.08
    reverb.connect(wet).connect(compressor)

    // Notes connect to `input`, which feeds both the dry and the reverb path.
    const input = context.createGain()
    input.connect(dry)
    input.connect(reverb)
    output = input
  }

  // Browsers start audio suspended until a user gesture; the mic click counts.
  if (context.state === 'suspended') context.resume().catch(() => {})
  return output
}

// [frequency ratio, relative level, decay time as a share of the note]
// The 0.5x layer (an octave below, quiet) gives the chime its body.
const PARTIALS = [
  [0.5, 0.48, 1],
  [1, 1, 1],
  [1.5, 0.12, 0.65],
  [2, 0.32, 0.55],
  [3, 0.1, 0.35],
  [4.2, 0.05, 0.22],
]

function bell(frequency, startAt, { duration = 0.42, velocity = 0.22 } = {}) {
  const input = getOutput()
  if (!input) return
  const ctx = context

  // A low-pass that starts open and closes: bright attack, soft tail.
  const filter = ctx.createBiquadFilter()
  filter.type = 'lowpass'
  filter.Q.value = 0.7
  filter.frequency.setValueAtTime(Math.min(frequency * 8, 16000), startAt)
  filter.frequency.exponentialRampToValueAtTime(Math.max(frequency * 1.5, 800), startAt + duration)
  filter.connect(input)

  for (const [ratio, level, decayShare] of PARTIALS) {
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    const target = frequency * ratio
    const decay = duration * decayShare
    const peak = velocity * level

    osc.type = 'sine'
    // A 3% glide up into the pitch over 60 ms: a soft, unhurried "bloop".
    osc.frequency.setValueAtTime(target * 0.97, startAt)
    osc.frequency.exponentialRampToValueAtTime(target, startAt + 0.06)

    gain.gain.setValueAtTime(0.0001, startAt)
    // An 18 ms onset: still a chime, but placed rather than struck.
    gain.gain.exponentialRampToValueAtTime(peak, startAt + 0.018)
    gain.gain.exponentialRampToValueAtTime(0.0001, startAt + decay)

    osc.connect(gain).connect(filter)
    osc.start(startAt)
    osc.stop(startAt + decay + 0.05)
  }
}

function play(notes) {
  try {
    if (!getOutput()) return
    const now = context.currentTime + 0.015
    notes.forEach(({ frequency, delay = 0, ...options }) => bell(frequency, now + delay, options))
  } catch {
    // Sound is a nicety; never let it break voice input.
  }
}

const G5 = 783.99
const D6 = 1174.66

export function playMicOn() {
  play([
    { frequency: G5, velocity: 0.18, duration: 0.5 },
    { frequency: D6, delay: 0.14, velocity: 0.21, duration: 0.8 },
  ])
}

export function playMicOff() {
  play([
    { frequency: D6, velocity: 0.16, duration: 0.42 },
    { frequency: G5, delay: 0.13, velocity: 0.17, duration: 0.7 },
  ])
}
