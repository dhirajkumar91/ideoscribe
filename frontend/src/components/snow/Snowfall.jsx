import { useEffect, useRef, useState } from 'react'
import useTheme from '../../hooks/useTheme'
import {
  BAR_SHAPE,
  COLUMN_WIDTH,
  GROUND_SHAPE,
  addSnow,
  carve,
  createPile,
  heightAt,
  isSnowSeason,
  pileWidth,
  resizePile,
  scoop,
  settle,
  snowballRadius,
} from './pile'

// Seasonal snow over the research home page. Snow falls continuously and
// settles in two places: a cap on top of `surfaceRef` (the search bar) and a
// bank of rolling drifts along the bottom of the page. Both are drawn as soft,
// matte snow. Dragging the cursor through either scrapes it like a finger: the
// snow gathers into round clumps that drop off, with a small ridge pushed ahead
// and a little powder. Pressing on the snow makes a snowball to roll and throw.
// Flakes drift a little away from the cursor. Shown only in the snow season and
// never to visitors who ask for reduced motion.

const BAR_MAX = 46 // px of snow the tallest drift on the bar can hold
const BAR_FILL = 0.55 // how full the bar's cap is when the page opens
const BAR_INSET = 2 // px kept clear at each end of the bar
const BAR_SINK = 2 // px the cap sits down over the bar's top edge, so it rests on it
const GROUND_MAX = 90 // px: the tallest the bank at the bottom can get...
const GROUND_SHARE = 0.12 // ...and at most this share of the page height
const GROUND_FILL = 0.8 // how full the bank is when the page opens
const FLAKE_AREA = 9000 // px² of page per flake
const MAX_FLAKES = 160
const DEPOSIT = 3 // px of snow a flake of radius 1 adds when it lands
const GRAVITY = 1600 // px/s²
const MAX_THROW = 2400 // px/s
const SPLAT_SPEED = 900 // px/s: a ball landing faster than this bursts
const MIN_SCOOP = 30 // px² of snow needed to make a ball
const MAX_BALLS = 24 // snowballs and scraped clumps on the page at once; the oldest bursts
// The cursor only nudges flakes: a small reach, a soft push, a light gust
// from fast movements, and flakes that soon go back to falling.
const PUSH_RADIUS = 60 // px around the cursor that flakes react in
const PUSH = 260 // px/s²: how hard the cursor pushes flakes away
const WIND = 2.5 // how much of the cursor's movement carries into nearby flakes
const FLAKE_CALM = 2.6 // per s: how fast a pushed flake settles back to falling
const MAX_GUST = 180 // px/s: the fastest a pushed flake can move
const SCRAPE_RADIUS = 18 // px: the size of the hole the cursor cuts in the snow
const PUSH_ASIDE = 0.2 // share of scraped snow pushed into a ridge beside the cut
const CLUMP_SHARE = 0.15 // share that gathers into clumps; the rest falls away
const CLUMP_MIN = 60 // px² of gathered snow needed to make a clump; less just crumbles
const CLUMP_SIZES = [380, 1100] // px²: a clump is let go at a random size in this range
const CLUMP_LET_GO = 0.12 // s without scraping before the gathered clump drops
const CLUMP_MERGE = 1.2 // s a scraped clump sits in the snow before it starts to melt in
const MELT_TIME = 1.1 // s a clump takes to melt into the snow it lies on
const ROLL_MIN = 240 // px/s: a clump rolling off the bar never slows below this
const ROLL_FRICTION = 0.6 // per s: how fast a rolling clump loses extra speed
const POWDER_CHANCE = 0.12 // chance that a scraped column also sheds a grain of powder
const POWDER_DRAG = 1.8 // per s: air slowing the flicked powder
const RIDGE_HEAP = 1.3 // a pushed ridge can heap this many times the normal drift height
const END_ROUND = 16 // px over which the bar's cap rounds down at each end
const SMOOTH = 4 // columns each side averaged when drawing, so outlines are soft curves
const GRAB_REACH = 30 // px: how far from the cursor a press gathers snow for a ball
// Presses on these go to the page, never to the snow.
const INTERACTIVE = 'a, button, input, textarea, select, label, summary, [role="button"], [contenteditable="true"]'

const PALETTES = {
  dark: {
    flake: 'rgba(255, 255, 255, 0.72)',
    top: '#f1f1f1',
    mid: '#e3e3e3',
    low: '#c7c7c7',
    ball: ['#f7f7f7', '#e7e7e7', '#c2c2c2'],
    bit: '#ececec',
    grain: 0.22,
    edge: null,
  },
  light: {
    flake: 'rgba(148, 163, 184, 0.6)',
    top: '#ffffff',
    mid: '#f6f7f9',
    low: '#d3d9e1',
    ball: ['#ffffff', '#f3f5f7', '#cfd6de'],
    bit: '#ffffff',
    grain: 0.16,
    edge: 'rgba(71, 85, 105, 0.4)',
  },
}

function makeFlake(width, height, anywhere) {
  const r = 0.6 + Math.random() * 1.6
  return {
    x: Math.random() * width,
    y: anywhere ? Math.random() * height : -5,
    r,
    speed: 14 + r * 13 + Math.random() * 9, // bigger flakes fall faster
    drift: 5 + Math.random() * 9,
    phase: Math.random() * Math.PI * 2,
    vx: 0, // push from the cursor, which fades
    vy: 0,
  }
}

// A small tile of faint grey speckles, repeated over the snow as texture.
function makeGrain(ctx) {
  const size = 96
  const tile = document.createElement('canvas')
  tile.width = size
  tile.height = size
  const tileCtx = tile.getContext('2d')
  if (!tileCtx) return 'rgba(0, 0, 0, 0)'
  const image = tileCtx.createImageData(size, size)
  for (let i = 0; i < image.data.length; i += 4) {
    const shade = 120 + Math.random() * 60
    image.data[i] = shade
    image.data[i + 1] = shade
    image.data[i + 2] = shade
    image.data[i + 3] = Math.random() < 0.35 ? Math.random() * 60 : 0
  }
  tileCtx.putImageData(image, 0, 0)
  return ctx.createPattern(tile, 'repeat') || 'rgba(0, 0, 0, 0)'
}

function prefersReducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

export default function Snowfall({ surfaceRef }) {
  const canvasRef = useRef(null)
  const { theme } = useTheme()
  const themeRef = useRef(theme)
  const [enabled] = useState(() => isSnowSeason(new Date()) && !prefersReducedMotion())

  useEffect(() => {
    themeRef.current = theme
  }, [theme])

  useEffect(() => {
    if (!enabled) return undefined
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    if (!ctx) return undefined

    let width = 0
    let height = 0
    const grain = makeGrain(ctx)
    const flakes = []
    let barPile = null
    let groundPile = null
    const balls = []
    const bits = [] // powder and pieces of burst snowballs
    let drag = null
    let clump = null // snow gathering at the cursor while it scrapes
    let pointer = null // where the cursor is and how fast it moves, in canvas px
    let cursor = ''
    let frame = 0
    let last = performance.now()

    const resize = () => {
      const rect = canvas.getBoundingClientRect()
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      width = rect.width
      height = rect.height
      canvas.width = Math.round(width * dpr)
      canvas.height = Math.round(height * dpr)
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      const wanted = Math.min(MAX_FLAKES, Math.round((width * height) / FLAKE_AREA))
      while (flakes.length < wanted) flakes.push(makeFlake(width, height, true))
      flakes.length = wanted
    }

    // The cap on the search bar, in canvas px. `top` is the line the snow sits on.
    const barSurface = () => {
      const element = surfaceRef.current
      if (!element) return null
      const box = canvas.getBoundingClientRect()
      const bar = element.getBoundingClientRect()
      if (bar.width < 60) return null
      const barWidth = bar.width - BAR_INSET * 2
      barPile = barPile
        ? resizePile(barPile, barWidth, BAR_MAX)
        : createPile(barWidth, BAR_MAX, BAR_FILL, Math.random, BAR_SHAPE)
      const left = bar.left - box.left + BAR_INSET
      return { kind: 'bar', pile: barPile, left, right: left + pileWidth(barPile), top: bar.top - box.top + BAR_SINK }
    }

    // The bank along the bottom of the page.
    const groundSurface = () => {
      if (width < 60 || height < 160) return null
      const max = Math.round(Math.min(GROUND_MAX, Math.max(28, height * GROUND_SHARE)))
      groundPile = groundPile
        ? resizePile(groundPile, width, max)
        : createPile(width, max, GROUND_FILL, Math.random, GROUND_SHAPE)
      return { kind: 'ground', pile: groundPile, left: 0, right: pileWidth(groundPile), top: height }
    }

    const surfaces = () => [barSurface(), groundSurface()].filter(Boolean)
    const surfaceY = (surf, x) => surf.top - heightAt(surf.pile, x - surf.left)
    const onPile = (surf, x) => x >= surf.left && x <= surf.right

    const setCursor = (value) => {
      if (value === cursor) return
      cursor = value
      document.body.style.cursor = value
    }

    const burst = (ball) => {
      for (let i = 0; i < 14; i += 1) {
        const angle = -Math.PI * (0.1 + Math.random() * 0.8)
        const speed = 120 + Math.random() * 260
        bits.push({
          x: ball.x,
          y: ball.y,
          vx: Math.cos(angle) * speed + ball.vx * 0.15,
          vy: Math.sin(angle) * speed,
          r: 1 + Math.random() * 1.8,
          life: 1,
        })
      }
      balls.splice(balls.indexOf(ball), 1)
    }

    const addBall = (ball) => {
      balls.push(ball)
      if (balls.length > MAX_BALLS) burst(balls.find((b) => b !== drag?.ball) || balls[0])
    }

    const updateBall = (ball, surfs, dt) => {
      if (ball === drag?.ball) return
      if (ball.rolling) {
        // A scraped clump rolls along the bar's snow until it drops off an end.
        const surf = surfs.find((s) => s.kind === ball.on)
        if (surf && onPile(surf, ball.x)) {
          const side = Math.sign(ball.vx) || 1
          const speed = Math.max(ROLL_MIN, Math.abs(ball.vx) * Math.exp(-ROLL_FRICTION * dt))
          ball.vx = side * speed
          ball.x += ball.vx * dt
          const target = surfaceY(surf, ball.x) - ball.r * 0.85
          ball.y += (target - ball.y) * Math.min(1, dt * 18) // glide over bumps
          return
        }
        ball.rolling = false // off the end: it falls
        ball.vy = Math.max(ball.vy, 0)
      }
      if (ball.resting) {
        // Sits in the snow and moves with it when the page scrolls.
        const surf = surfs.find((s) => s.kind === ball.on)
        if (surf && ball.restX <= surf.right - surf.left) {
          ball.x = surf.left + ball.restX
          ball.y = surfaceY(surf, ball.x) - ball.r * 0.8
          ball.restTime += dt
          // A scraped clump melts back into the snow, shrinking smoothly.
          if (ball.clump && ball.restTime > CLUMP_MERGE) {
            ball.r0 = ball.r0 || ball.r
            const next = ball.r - (ball.r0 / MELT_TIME) * dt
            const melted = Math.PI * (ball.r * ball.r - Math.max(0, next) * Math.max(0, next)) * 0.7
            for (let x = -ball.r; x <= ball.r; x += COLUMN_WIDTH) {
              const weight = 1 - Math.abs(x) / (ball.r + 1)
              addSnow(surf.pile, ball.restX + x, (melted / (ball.r * 2)) * weight * 1.4, 1.15)
            }
            ball.r = next
            if (ball.r < 1.5) balls.splice(balls.indexOf(ball), 1)
          }
          return
        }
        ball.resting = false
      }
      const previousY = ball.y
      ball.vy += GRAVITY * dt
      ball.x += ball.vx * dt
      ball.y += ball.vy * dt
      if (ball.x < ball.r || ball.x > width - ball.r) {
        ball.x = Math.min(width - ball.r, Math.max(ball.r, ball.x))
        ball.vx *= -0.5
      }
      if (ball.vy <= 0) return
      // Lands in the snow, or bursts if thrown down hard.
      for (const surf of surfs) {
        if (!onPile(surf, ball.x)) continue
        const top = surfaceY(surf, ball.x)
        const crossed = previousY + ball.r * 0.8 <= top + 2 && ball.y + ball.r * 0.8 >= top
        const below = surf.kind === 'ground' && ball.y + ball.r * 0.8 >= top
        if (!crossed && !below) continue
        if (ball.clump) {
          // Scraped clumps never burst. On the bar they roll off; elsewhere they
          // bounce once, softly, and then lie in the snow.
          if (surf.kind === 'bar') {
            ball.rolling = true
            ball.on = 'bar'
            if (Math.abs(ball.vx) < 1) ball.vx = ball.x - surf.left < surf.right - ball.x ? -ROLL_MIN : ROLL_MIN
            ball.vy = 0
            return
          }
          ball.y = top - ball.r * 0.8
          if (!ball.bounced && ball.vy > 250) {
            ball.bounced = true
            ball.vy = -Math.min(260, ball.vy * 0.22)
            ball.vx *= 0.5
            return
          }
          ball.resting = true
          ball.on = surf.kind
          ball.restX = ball.x - surf.left
          ball.restTime = 0
          ball.vx = 0
          ball.vy = 0
          return
        }
        if (Math.hypot(ball.vx, ball.vy) > SPLAT_SPEED) {
          for (let x = -ball.r; x <= ball.r; x += COLUMN_WIDTH) {
            addSnow(surf.pile, ball.x - surf.left + x, ball.r * 0.9)
          }
          burst(ball)
        } else {
          ball.resting = true
          ball.on = surf.kind
          ball.restX = ball.x - surf.left
          ball.restTime = 0
          ball.vx = 0
          ball.vy = 0
        }
        return
      }
      if (ball.y - ball.r > height) balls.splice(balls.indexOf(ball), 1)
    }

    // Pushes a flake away from the cursor and along with its movement.
    const blow = (flake, dt) => {
      if (pointer) {
        const dx = flake.x - pointer.x
        const dy = flake.y - pointer.y
        const distance = Math.hypot(dx, dy) || 1
        if (distance < PUSH_RADIUS) {
          const near = 1 - distance / PUSH_RADIUS
          flake.vx += ((dx / distance) * PUSH + pointer.vx * WIND) * near * dt
          flake.vy += ((dy / distance) * PUSH + pointer.vy * WIND) * near * dt
          const speed = Math.hypot(flake.vx, flake.vy)
          if (speed > MAX_GUST) {
            flake.vx *= MAX_GUST / speed
            flake.vy *= MAX_GUST / speed
          }
        }
      }
      const calm = Math.exp(-FLAKE_CALM * dt)
      flake.vx *= calm
      flake.vy *= calm
    }

    // Snow moving from previousY to y at `x` joins whichever surface it hits.
    const land = (surfs, x, previousY, y, amount) => {
      for (const surf of surfs) {
        if (!onPile(surf, x)) continue
        const top = surfaceY(surf, x)
        if (previousY < top && y >= top) {
          addSnow(surf.pile, x - surf.left, amount)
          return true
        }
      }
      return false
    }

    const step = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      const surfs = surfaces()
      if (pointer) {
        // The cursor's speed fades when it stops moving.
        const fade = Math.exp(-10 * dt)
        pointer.vx *= fade
        pointer.vy *= fade
      }

      for (const flake of flakes) {
        const previousY = flake.y
        blow(flake, dt)
        flake.y += (flake.speed + flake.vy) * dt
        flake.x += (Math.sin(flake.phase + now / 1600) * flake.drift + flake.vx) * dt
        if (flake.y < -20) {
          flake.y = -20
          flake.vy = 0
        }
        if (flake.x < -5) flake.x = width + 5
        if (flake.x > width + 5) flake.x = -5
        if (land(surfs, flake.x, previousY, flake.y, flake.r * DEPOSIT) || flake.y > height + 5) {
          Object.assign(flake, makeFlake(width, height, false))
        }
      }
      for (const surf of surfs) settle(surf.pile)
      if (clump && now - clump.time > CLUMP_LET_GO * 1000) letGo(surfs)
      for (const ball of [...balls]) updateBall(ball, surfs, dt)

      const air = Math.exp(-POWDER_DRAG * dt)
      for (const bit of bits) {
        const previousY = bit.y
        bit.vx *= air
        bit.vy = bit.vy * air + GRAVITY * dt
        bit.x += bit.vx * dt
        bit.y += bit.vy * dt
        bit.life -= dt * 0.9
        // Powder that falls back onto the snow becomes part of it again.
        if (bit.vy > 0 && land(surfs, bit.x, previousY, bit.y, bit.r * 1.6)) bit.life = 0
        if (bit.y > height + 10) bit.life = 0
      }
      for (let i = bits.length - 1; i >= 0; i -= 1) if (bits[i].life <= 0) bits.splice(i, 1)

      draw(surfs)
      frame = requestAnimationFrame(step)
    }

    // One drift: a smooth curve through its columns, filled with soft matte
    // snow that is bright on top and greyer low down, with a fine grain.
    // The outline drawn: the pile's heights averaged over nearby columns, so
    // single flakes landing never show as spikes.
    const smoothed = (heights) => {
      const out = new Float32Array(heights.length)
      let sum = 0
      let count = 0
      for (let i = 0; i < Math.min(heights.length, SMOOTH); i += 1) {
        sum += heights[i]
        count += 1
      }
      for (let i = 0; i < heights.length; i += 1) {
        const add = i + SMOOTH
        const drop = i - SMOOTH - 1
        if (add < heights.length) {
          sum += heights[add]
          count += 1
        }
        if (drop >= 0) {
          sum -= heights[drop]
          count -= 1
        }
        out[i] = sum / count
      }
      return out
    }

    const drawPile = (surf, colors) => {
      const { maxHeight } = surf.pile
      const heights = smoothed(surf.pile.heights)
      const ground = surf.kind === 'ground'
      if (!ground) {
        // The cap rounds down to nothing at the bar's ends, draping over them.
        for (let i = 0; i < heights.length; i += 1) {
          const fromEnd = Math.min(i + 0.5, heights.length - i - 0.5) * COLUMN_WIDTH
          heights[i] *= Math.sqrt(Math.min(1, fromEnd / END_ROUND))
        }
      }
      const base = ground ? height + 2 : surf.top + 1
      const point = (i) => [surf.left + (i + 0.5) * COLUMN_WIDTH, surf.top - heights[i]]
      const path = new Path2D()
      let [px, py] = point(0)
      path.moveTo(surf.left, base)
      path.lineTo(surf.left, ground ? py : surf.top)
      path.lineTo(px, py)
      for (let i = 1; i < heights.length; i += 1) {
        const [x, y] = point(i)
        path.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2)
        px = x
        py = y
      }
      path.lineTo(px, py)
      path.lineTo(surf.right, ground ? py : surf.top)
      path.lineTo(surf.right, base)
      path.closePath()

      ctx.save()
      if (colors.edge) {
        ctx.shadowColor = colors.edge
        ctx.shadowBlur = 3
        ctx.shadowOffsetY = 1
      }
      const shade = ctx.createLinearGradient(0, surf.top - maxHeight, 0, ground ? height : surf.top)
      shade.addColorStop(0, colors.top)
      shade.addColorStop(0.5, colors.mid)
      shade.addColorStop(1, colors.low)
      ctx.fillStyle = shade
      ctx.fill(path)
      ctx.restore()

      ctx.save()
      ctx.clip(path)
      ctx.globalAlpha = colors.grain
      ctx.fillStyle = grain
      ctx.fillRect(surf.left, surf.top - maxHeight * 1.4 - 4, surf.right - surf.left, maxHeight * 1.4 + 8)
      ctx.restore()
    }

    const draw = (surfs) => {
      const colors = PALETTES[themeRef.current === 'dark' ? 'dark' : 'light']
      ctx.clearRect(0, 0, width, height)

      ctx.fillStyle = colors.flake
      ctx.beginPath()
      for (const flake of flakes) {
        ctx.moveTo(flake.x + flake.r, flake.y)
        ctx.arc(flake.x, flake.y, flake.r, 0, Math.PI * 2)
      }
      ctx.fill()

      for (const surf of surfs) drawPile(surf, colors)

      for (const ball of balls) {
        const [light, mid, darkEdge] = colors.ball
        const shade = ctx.createRadialGradient(
          ball.x - ball.r * 0.35, ball.y - ball.r * 0.4, ball.r * 0.15,
          ball.x, ball.y, ball.r,
        )
        shade.addColorStop(0, light)
        shade.addColorStop(0.65, mid)
        shade.addColorStop(1, darkEdge)
        ctx.save()
        if (colors.edge) {
          ctx.shadowColor = colors.edge
          ctx.shadowBlur = 3
          ctx.shadowOffsetY = 1
        }
        ctx.beginPath()
        ctx.arc(ball.x, ball.y, ball.r, 0, Math.PI * 2)
        ctx.fillStyle = shade
        ctx.fill()
        ctx.restore()
        ctx.save()
        ctx.clip()
        ctx.globalAlpha = colors.grain
        ctx.fillStyle = grain
        ctx.fillRect(ball.x - ball.r, ball.y - ball.r, ball.r * 2, ball.r * 2)
        ctx.restore()
      }

      ctx.fillStyle = colors.bit
      for (const bit of bits) {
        ctx.globalAlpha = Math.max(0, bit.life)
        ctx.beginPath()
        ctx.arc(bit.x, bit.y, bit.r, 0, Math.PI * 2)
        ctx.fill()
      }
      ctx.globalAlpha = 1
    }

    const local = (event) => {
      const box = canvas.getBoundingClientRect()
      return { x: event.clientX - box.left, y: event.clientY - box.top }
    }

    const ballAt = (p) => balls.find((ball) => Math.hypot(ball.x - p.x, ball.y - p.y) <= ball.r + 6)

    // The deepest snow within GRAB_REACH px of `x`.
    const deepestNear = (surf, x) => {
      let deepest = 0
      for (let dx = -GRAB_REACH; dx <= GRAB_REACH; dx += COLUMN_WIDTH) {
        deepest = Math.max(deepest, heightAt(surf.pile, x + dx - surf.left))
      }
      return deepest
    }

    // The surface a press at `p` can gather snow from, if any.
    const snowAt = (surfs, p) => surfs.find((surf) => {
      if (p.x < surf.left - GRAB_REACH || p.x > surf.right + GRAB_REACH) return false
      const depth = deepestNear(surf, p.x)
      return depth > 2 && p.y >= surf.top - depth - SCRAPE_RADIUS - 4 && p.y <= surf.top + 4
    })

    // Scraped snow gathers into a clump just ahead of the cursor. It drops as a
    // round snowball once it is big enough, or when the cursor stops scraping.
    const gather = (surf, x, area, dir) => {
      if (clump && clump.kind !== surf.kind) letGo(surfaces())
      if (!clump) {
        clump = {
          kind: surf.kind,
          area: 0,
          x,
          target: CLUMP_SIZES[0] + Math.random() * (CLUMP_SIZES[1] - CLUMP_SIZES[0]),
        }
      }
      clump.area += area
      clump.dir = dir
      clump.x = Math.min(surf.right, Math.max(surf.left, x))
      clump.time = performance.now()
      if (clump.area >= clump.target) letGo([surf])
    }

    const letGo = (surfs) => {
      const gathered = clump
      clump = null
      const surf = gathered && surfs.find((s) => s.kind === gathered.kind)
      if (!surf) return
      const x = gathered.x
      if (gathered.area < CLUMP_MIN) {
        // Too little to hold together: it crumbles.
        for (let i = 0; i < 3; i += 1) {
          bits.push({ x, y: surfaceY(surf, x) - 2, vx: (Math.random() - 0.5) * 80, vy: -40 - Math.random() * 60, r: 0.8 + Math.random(), life: 1 })
        }
        return
      }
      const r = snowballRadius(gathered.area)
      const push = pointer ? Math.min(320, Math.abs(pointer.vx) * 0.3) : 0
      const side = Math.abs(gathered.dir || 0) > 0.3
        ? Math.sign(gathered.dir)
        : x - surf.left < surf.right - x ? -1 : 1
      addBall({
        x,
        y: surfaceY(surf, x) - r - 1,
        vx: side * (ROLL_MIN + push * 0.8),
        vy: -40 - Math.random() * 50, // pops up a little, then rolls
        r,
        area: gathered.area,
        resting: false,
        clump: true,
      })
    }

    // The cursor moving through the snow scrapes it like a finger. Each step
    // cuts a round hole; part of that snow is pushed into a ridge just ahead of
    // the cursor (or to both sides when pressing straight down), part gathers
    // into a clump, and a few grains are flicked up as powder.
    const scrape = (surf, from, to) => {
      const { pile } = surf
      const vx = to.x - from.x
      const vy = to.y - from.y
      const distance = Math.hypot(vx, vy)
      if (distance < 1) return
      if (Math.max(from.y, to.y) < surf.top - pile.maxHeight * RIDGE_HEAP - SCRAPE_RADIUS) return
      if (Math.min(from.y, to.y) > surf.top + SCRAPE_RADIUS) return
      const dirX = vx / distance
      const dirY = vy / distance
      const sweep = Math.min(1, distance / 12) // faster strokes throw powder further
      const onTake = (x, keep, amount) => {
        if (amount <= 1 || Math.random() >= POWDER_CHANCE) return
        bits.push({
          x: surf.left + x + (Math.random() - 0.5) * COLUMN_WIDTH,
          y: surf.top - keep - Math.random() * amount,
          vx: dirX * (60 + Math.random() * 220) * (0.5 + sweep) + (Math.random() - 0.5) * 70,
          vy: -40 - Math.random() * 140 * (0.5 + sweep) + Math.min(0, dirY * 90),
          r: 0.7 + Math.random() * 1.3,
          life: 1,
        })
      }
      const pushAside = (x, amount) => {
        if (amount <= 0) return
        const edge = SCRAPE_RADIUS + COLUMN_WIDTH
        const ridge = (side, share) => {
          // Spread over a few columns so the ridge is rounded, not a spike.
          for (let k = 0; k < 3; k += 1) {
            addSnow(pile, x + side * (edge + k * COLUMN_WIDTH), (amount * share) / 3, RIDGE_HEAP)
          }
        }
        if (Math.abs(dirX) > 0.35) ridge(Math.sign(dirX), 1)
        else {
          ridge(-1, 0.5)
          ridge(1, 0.5)
        }
      }
      const steps = Math.ceil(distance / 4)
      for (let i = 1; i <= steps; i += 1) {
        const x = from.x + (vx * i) / steps
        const y = from.y + (vy * i) / steps
        const area = carve(pile, x - surf.left, surf.top - y, SCRAPE_RADIUS, onTake)
        if (area <= 0) continue
        pushAside(x - surf.left, (area / COLUMN_WIDTH) * PUSH_ASIDE)
        gather(surf, x + dirX * SCRAPE_RADIUS * 0.6, area * CLUMP_SHARE, dirX)
      }
      if (bits.length > 500) bits.splice(0, bits.length - 500)
    }

    const onInteractive = (event) => Boolean(event.target?.closest?.(INTERACTIVE))

    const onPointerDown = (event) => {
      if (event.button !== 0 || onInteractive(event)) return
      const p = local(event)
      let ball = ballAt(p)
      if (!ball) {
        const surf = snowAt(surfaces(), p)
        if (!surf) return
        const area = scoop(surf.pile, p.x - surf.left, GRAB_REACH)
        if (area < MIN_SCOOP) return
        ball = { x: p.x, y: p.y, vx: 0, vy: 0, r: snowballRadius(area), area, resting: false }
        addBall(ball)
      }
      ball.resting = false
      ball.rolling = false
      ball.clump = false // a ball someone picked up is kept, not merged back
      drag = { ball, history: [{ x: p.x, y: p.y, t: event.timeStamp }] }
      setCursor('grabbing')
      event.preventDefault() // no text selection while dragging
    }

    const onPointerMove = (event) => {
      const p = local(event)
      const previous = pointer
      if (previous) {
        const seconds = Math.max(0.008, (event.timeStamp - previous.t) / 1000)
        pointer = {
          x: p.x,
          y: p.y,
          t: event.timeStamp,
          vx: previous.vx * 0.5 + ((p.x - previous.x) / seconds) * 0.5,
          vy: previous.vy * 0.5 + ((p.y - previous.y) / seconds) * 0.5,
        }
      } else {
        pointer = { x: p.x, y: p.y, t: event.timeStamp, vx: 0, vy: 0 }
      }
      const surfs = surfaces()
      if (!drag) {
        if (previous) for (const surf of surfs) scrape(surf, previous, p)
        setCursor(!onInteractive(event) && (ballAt(p) || snowAt(surfs, p)) ? 'grab' : '')
        return
      }
      const { ball, history } = drag
      ball.x = p.x
      ball.y = p.y
      history.push({ x: p.x, y: p.y, t: event.timeStamp })
      while (history.length > 2 && event.timeStamp - history[0].t > 100) history.shift()
      // Rolling the ball along the snow picks up more.
      for (const surf of surfs) {
        if (onPile(surf, ball.x) && ball.y + ball.r >= surfaceY(surf, ball.x) - 2) {
          ball.area += scoop(surf.pile, ball.x - surf.left, ball.r * 0.8, 0.15)
          ball.r = snowballRadius(ball.area)
        }
      }
    }

    const onPointerUp = (event) => {
      if (!drag) return
      const { ball, history } = drag
      const first = history[0]
      const seconds = (event.timeStamp - first.t) / 1000
      if (seconds > 0) {
        ball.vx = Math.max(-MAX_THROW, Math.min(MAX_THROW, (ball.x - first.x) / seconds))
        ball.vy = Math.max(-MAX_THROW, Math.min(MAX_THROW, (ball.y - first.y) / seconds))
      }
      drag = null
      setCursor('')
    }

    // The cursor left the window.
    const onPointerOut = (event) => {
      if (!event.relatedTarget) pointer = null
    }

    // Stops the page scrolling while a ball is dragged on a touch screen.
    const onTouchMove = (event) => {
      if (drag) event.preventDefault()
    }

    resize()
    const observer = new ResizeObserver(resize)
    observer.observe(canvas)
    window.addEventListener('pointerdown', onPointerDown)
    window.addEventListener('pointermove', onPointerMove)
    window.addEventListener('pointerup', onPointerUp)
    window.addEventListener('pointercancel', onPointerUp)
    window.addEventListener('touchmove', onTouchMove, { passive: false })
    document.addEventListener('pointerout', onPointerOut)
    frame = requestAnimationFrame(step)

    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      window.removeEventListener('pointerdown', onPointerDown)
      window.removeEventListener('pointermove', onPointerMove)
      window.removeEventListener('pointerup', onPointerUp)
      window.removeEventListener('pointercancel', onPointerUp)
      window.removeEventListener('touchmove', onTouchMove)
      document.removeEventListener('pointerout', onPointerOut)
      document.body.style.cursor = ''
    }
  }, [enabled, surfaceRef])

  if (!enabled) return null
  return <canvas ref={canvasRef} aria-hidden="true" className="pointer-events-none absolute inset-0 z-10 h-full w-full" />
}
