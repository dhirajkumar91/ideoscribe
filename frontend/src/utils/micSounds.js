// "Mic on" / "mic off" sounds, synthesized with Web Audio: no audio files to
// load, and nothing borrowed from another product.
//
// A soft, breathy, voice-like swell: "suo" when the mic opens, "sua" when it
// closes. What makes it smooth and premium:
//   - shaped curves, not straight ramps: volume rises on a sine-squared curve
//     (no edge at all) and the pitch glides on an ease-in-out S-curve, the
//     way a voice or a breath moves;
//   - a vowel layer: a soft triangle tone through two "formant" filters that
//     move between vowel shapes ("u/o" <-> "a"), so it sounds breathed or
//     sung rather than beeped;
//   - width: two slightly detuned sines placed left and right;
//   - air: darker (low-passed) noise that leads the tone a little, like the
//     "s" before a vowel;
//   - a soft, dark room tail with a short pre-delay, and a gentle low-pass
//     and compressor on the output so nothing is sharp or loud.

let context = null
let output = null
let noiseBuffer = null

const CURVE_POINTS = 256

// Sine-squared rise to the peak, then a smooth power-curve fade to silence.
function envelopeCurve(peak, attackShare, releasePower = 2.4) {
  const curve = new Float32Array(CURVE_POINTS)
  for (let i = 0; i < CURVE_POINTS; i += 1) {
    const x = i / (CURVE_POINTS - 1)
    const value = x < attackShare
      ? Math.sin((Math.PI / 2) * (x / attackShare)) ** 2
      : ((1 - x) / (1 - attackShare)) ** releasePower
    curve[i] = peak * value
  }
  return curve
}

// Ease-in-out glide between two positive values (frequencies), geometric so
// equal musical steps take equal time.
function glideCurve(from, to) {
  const curve = new Float32Array(CURVE_POINTS)
  for (let i = 0; i < CURVE_POINTS; i += 1) {
    const x = i / (CURVE_POINTS - 1)
    const eased = x < 0.5 ? 2 * x * x : 1 - ((-2 * x + 2) ** 2) / 2
    curve[i] = from * (to / from) ** eased
  }
  return curve
}

function makeRoomImpulse(ctx, seconds = 1.4, decay = 3.6, preDelay = 0.018) {
  const length = Math.floor(ctx.sampleRate * seconds)
  const offset = Math.floor(ctx.sampleRate * preDelay)
  const impulse = ctx.createBuffer(2, length, ctx.sampleRate)
  for (let channel = 0; channel < 2; channel += 1) {
    const data = impulse.getChannelData(channel)
    let smooth = 0
    for (let i = offset; i < length; i += 1) {
      // One-pole low-pass on the noise: a darker, softer room.
      smooth += 0.35 * ((Math.random() * 2 - 1) - smooth)
      data[i] = smooth * (1 - (i - offset) / (length - offset)) ** decay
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
    compressor.threshold.value = -20
    compressor.knee.value = 18
    compressor.ratio.value = 2.5
    compressor.attack.value = 0.01
    compressor.release.value = 0.25
    compressor.connect(context.destination)

    const softener = context.createBiquadFilter()
    softener.type = 'lowpass'
    softener.frequency.value = 2600
    softener.Q.value = 0.5
    softener.connect(compressor)

    const dry = context.createGain()
    dry.gain.value = 1
    dry.connect(softener)

    const room = context.createConvolver()
    room.buffer = makeRoomImpulse(context)
    const wet = context.createGain()
    wet.gain.value = 0.2
    room.connect(wet).connect(softener)

    const input = context.createGain()
    input.connect(dry)
    input.connect(room)
    output = input

    // One second of noise, reused for every breath layer.
    noiseBuffer = context.createBuffer(1, context.sampleRate, context.sampleRate)
    const data = noiseBuffer.getChannelData(0)
    for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1
  }

  // Browsers start audio suspended until a user gesture; the mic click counts.
  if (context.state === 'suspended') context.resume().catch(() => {})
  return output
}

function pan(ctx, value) {
  if (!ctx.createStereoPanner) return ctx.createGain()
  const panner = ctx.createStereoPanner()
  panner.pan.value = value
  return panner
}

// Formants (F1, F2 in Hz) of the vowel shapes the voice layer moves between.
const VOWEL_U_O = [450, 850]
const VOWEL_A = [750, 1200]

function swell({ from, to, duration, volume, vowelFrom, vowelTo, attackShare = 0.22, bell = null }) {
  const input = getOutput()
  if (!input) return
  const ctx = context
  const start = ctx.currentTime + 0.01
  const glideTime = duration * 0.75
  const stopAt = start + duration + 0.05

  const master = ctx.createGain()
  master.gain.setValueCurveAtTime(envelopeCurve(volume, attackShare), start, duration)
  master.connect(input)

  const pitch = glideCurve(from, to)

  // Pure tone: two sines a few cents apart, one left and one right.
  for (const [cents, side] of [[-6, -0.35], [6, 0.35]]) {
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = 'sine'
    osc.detune.value = cents
    osc.frequency.setValueCurveAtTime(pitch, start, glideTime)
    gain.gain.value = 0.5
    osc.connect(gain).connect(pan(ctx, side)).connect(master)
    osc.start(start)
    osc.stop(stopAt)
  }

  // Body: a quiet sine an octave below.
  const body = ctx.createOscillator()
  const bodyGain = ctx.createGain()
  body.type = 'sine'
  body.frequency.setValueCurveAtTime(glideCurve(from / 2, to / 2), start, glideTime)
  bodyGain.gain.value = 0.3
  body.connect(bodyGain).connect(master)
  body.start(start)
  body.stop(stopAt)

  // Vowel: a soft triangle through two moving formant filters.
  const voice = ctx.createOscillator()
  voice.type = 'triangle'
  voice.frequency.setValueCurveAtTime(pitch, start, glideTime)
  const voiceGain = ctx.createGain()
  voiceGain.gain.value = 0.55
  vowelFrom.forEach((formantFrom, index) => {
    const formant = ctx.createBiquadFilter()
    formant.type = 'bandpass'
    formant.Q.value = 4
    formant.frequency.setValueCurveAtTime(glideCurve(formantFrom, vowelTo[index]), start, duration * 0.8)
    voice.connect(formant).connect(voiceGain)
  })
  voiceGain.connect(master)
  voice.start(start)
  voice.stop(stopAt)

  // Breath: dark noise that peaks a little before the tone, then fades.
  const air = ctx.createBufferSource()
  air.buffer = noiseBuffer
  const airTone = ctx.createBiquadFilter()
  airTone.type = 'bandpass'
  airTone.Q.value = 0.9
  airTone.frequency.setValueCurveAtTime(glideCurve(from * 2.5, to * 2.5), start, glideTime)
  const airDark = ctx.createBiquadFilter()
  airDark.type = 'lowpass'
  airDark.frequency.value = 3000
  const airGain = ctx.createGain()
  airGain.gain.setValueCurveAtTime(envelopeCurve(0.22, attackShare * 0.7, 3.5), start, duration * 0.7)
  air.connect(airTone).connect(airDark).connect(airGain).connect(master)
  air.start(start)
  air.stop(stopAt)

  if (bell) shimmer(ctx, input, to, start + duration * bell.at, bell.level)
}

// A hint of bell, kept low: the swell's final pitch, a softer octave and a
// faint inharmonic 2.76x, but with a soft 30 ms onset instead of a strike and kept very
// quiet, so it reads as a glint on the swell rather than a bell. It blooms
// as the swell reaches its final pitch and rings out into the room tail.
const BELL_PARTIALS = [
  [1, 1, 0.24],
  [2, 0.3, 0.14],
  [2.76, 0.1, 0.08],
]

function shimmer(ctx, input, frequency, startAt, level) {
  for (const [ratio, share, ringTime] of BELL_PARTIALS) {
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = 'sine'
    osc.frequency.value = frequency * ratio
    gain.gain.setValueAtTime(0, startAt)
    gain.gain.linearRampToValueAtTime(level * share, startAt + 0.03)
    gain.gain.setTargetAtTime(0, startAt + 0.03, ringTime)
    osc.connect(gain).connect(pan(ctx, ratio === 1 ? 0.1 : -0.1)).connect(input)
    osc.start(startAt)
    osc.stop(startAt + 0.03 + ringTime * 7)
  }
}

function safely(play) {
  try {
    play()
  } catch {
    // Sound is a nicety; never let it break voice input.
  }
}

// Mic opens: "suo", a soft breath rising and opening up.
export function playMicOn() {
  safely(() => swell({
    from: 392, to: 587, duration: 0.6, volume: 0.17,
    vowelFrom: VOWEL_U_O, vowelTo: VOWEL_A,
    bell: { at: 0.4, level: 0.018 },
  }))
}

// Mic closes: "sua", the same breath settling back down.
export function playMicOff() {
  safely(() => swell({
    from: 587, to: 392, duration: 0.52, volume: 0.14,
    vowelFrom: VOWEL_A, vowelTo: VOWEL_U_O,
    bell: { at: 0.4, level: 0.013 },
  }))
}
