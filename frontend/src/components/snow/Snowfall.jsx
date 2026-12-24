import { useEffect, useRef, useState } from 'react'
import useTheme from '../../hooks/useTheme'
import {
  COLUMN_WIDTH,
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
// settles on the top of `surfaceRef` (the search bar). Visitors can grab the
// settled snow to make a snowball, roll it along the pile to make it bigger,
// and throw it. Flakes swirl away from the cursor, and passing the cursor
// through the pile cuts a round hole in it. Shown only in the snow season and never to visitors who ask
// for reduced motion.

const MAX_HEIGHT = 42 // px of snow the tallest drift can hold
const EDGE_INSET = 10 // px kept clear at each end, past the bar's rounded corners
const START_FILL = 0.75 // how full the pile is when the page opens
const FLAKE_AREA = 9000 // px² of page per flake
const MAX_FLAKES = 160
const DEPOSIT = 2 // px of snow a flake of radius 1 adds when it lands
const GRAVITY = 1600 // px/s²
const MAX_THROW = 2400 // px/s
const SPLAT_SPEED = 900 // px/s: a ball landing faster than this bursts
const MIN_SCOOP = 30 // px² of snow needed to make a ball
const MAX_BALLS = 6
const FLOOR_MELT = 4 // s a ball lies at the bottom of the page before it melts
const PUSH_RADIUS = 90 // px around the cursor that flakes react in
const PUSH = 900 // px/s²: how hard the cursor pushes flakes away
const WIND = 7 // how much of the cursor's movement carries into nearby flakes
const FLAKE_CALM = 1.6 // per s: how fast a pushed flake settles back to falling
const MAX_GUST = 500 // px/s: the fastest a pushed flake can move
const SCRAPE_RADIUS = 22 // px: the size of the hole the cursor cuts in the pile
const GRAB_REACH = 30 // px: how far from the cursor a press gathers snow for a ball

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
    const flakes = []
    let pile = null
    const balls = []
    const bits = [] // pieces of burst snowballs
    let drag = null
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

    // Where the snow-holding edge of the bar is, in canvas px.
    const surface = () => {
      const element = surfaceRef.current
      if (!element) return null
      const box = canvas.getBoundingClientRect()
      const bar = element.getBoundingClientRect()
      if (bar.width <= EDGE_INSET * 2) return null
      const left = bar.left - box.left + EDGE_INSET
      const barWidth = bar.width - EDGE_INSET * 2
      if (!pile) pile = createPile(barWidth, MAX_HEIGHT, START_FILL)
      else pile = resizePile(pile, barWidth, MAX_HEIGHT)
      return { left, right: left + pileWidth(pile), top: bar.top - box.top }
    }

    const surfaceY = (s, x) => s.top - heightAt(pile, x - s.left)
    const onPile = (s, x) => x >= s.left && x <= s.right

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

    const updateBall = (ball, s, dt) => {
      if (ball === drag?.ball) return
      if (ball.resting) {
        // Sits in the snow and moves with the bar when the page scrolls.
        if (s && ball.restX <= s.right - s.left) {
          ball.x = s.left + ball.restX
          ball.y = surfaceY(s, ball.x) - ball.r * 0.8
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
      // Lands on the pile, or bursts if thrown down hard.
      if (s && ball.vy > 0 && onPile(s, ball.x)) {
        const top = surfaceY(s, ball.x)
        if (previousY + ball.r * 0.8 <= top + 2 && ball.y + ball.r * 0.8 >= top) {
          if (Math.hypot(ball.vx, ball.vy) > SPLAT_SPEED) {
            for (let x = -ball.r; x <= ball.r; x += COLUMN_WIDTH) {
              addSnow(pile, ball.x - s.left + x, ball.r * 0.9)
            }
            burst(ball)
          } else {
            ball.resting = true
            ball.restX = ball.x - s.left
            ball.vx = 0
            ball.vy = 0
          }
          return
        }
      }
      // The bottom of the page: bounce, burst if hard, or lie there and melt.
      if (ball.y + ball.r >= height) {
        if (ball.vy > 500) {
          burst(ball)
          return
        }
        ball.y = height - ball.r
        ball.vy = Math.abs(ball.vy) < 60 ? 0 : -ball.vy * 0.3
        ball.vx *= 0.85
        ball.floorTime = (ball.floorTime || 0) + dt
        if (ball.floorTime > FLOOR_MELT) burst(ball)
      }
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

    const step = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      const s = surface()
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
        if (s && onPile(s, flake.x)) {
          const top = surfaceY(s, flake.x)
          if (previousY < top && flake.y >= top) {
            addSnow(pile, flake.x - s.left, flake.r * DEPOSIT)
            Object.assign(flake, makeFlake(width, height, false))
            continue
          }
        }
        if (flake.y > height + 5) Object.assign(flake, makeFlake(width, height, false))
      }
      if (pile) settle(pile)
      for (const ball of [...balls]) updateBall(ball, s, dt)
      for (const bit of bits) {
        bit.vy += GRAVITY * dt
        bit.x += bit.vx * dt
        bit.y += bit.vy * dt
        bit.life -= dt * 1.2
      }
      for (let i = bits.length - 1; i >= 0; i -= 1) if (bits[i].life <= 0) bits.splice(i, 1)

      draw(s)
      frame = requestAnimationFrame(step)
    }

    const draw = (s) => {
      const dark = themeRef.current === 'dark'
      const snow = dark ? '#eef2f7' : '#ffffff'
      const edge = dark ? 'rgba(148, 163, 184, 0.35)' : 'rgba(148, 163, 184, 0.7)'
      ctx.clearRect(0, 0, width, height)

      ctx.fillStyle = dark ? 'rgba(255, 255, 255, 0.7)' : 'rgba(148, 163, 184, 0.6)'
      ctx.beginPath()
      for (const flake of flakes) {
        ctx.moveTo(flake.x + flake.r, flake.y)
        ctx.arc(flake.x, flake.y, flake.r, 0, Math.PI * 2)
      }
      ctx.fill()

      if (s && pile) {
        // A smooth curve through the columns, so the drifts look soft.
        const { heights } = pile
        const point = (i) => [s.left + (i + 0.5) * COLUMN_WIDTH, s.top - heights[i]]
        ctx.beginPath()
        ctx.moveTo(s.left, s.top + 1)
        let [px, py] = point(0)
        ctx.lineTo(px, py)
        for (let i = 1; i < heights.length; i += 1) {
          const [x, y] = point(i)
          ctx.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2)
          px = x
          py = y
        }
        ctx.lineTo(px, py)
        ctx.lineTo(s.right, s.top + 1)
        ctx.closePath()
        const shade = ctx.createLinearGradient(0, s.top - MAX_HEIGHT, 0, s.top)
        shade.addColorStop(0, '#ffffff')
        shade.addColorStop(1, dark ? '#d5dde7' : '#e8edf3')
        ctx.fillStyle = shade
        ctx.fill()
        ctx.strokeStyle = edge
        ctx.lineWidth = 1
        ctx.stroke()
      }

      for (const ball of balls) {
        const shade = ctx.createRadialGradient(
          ball.x - ball.r * 0.35, ball.y - ball.r * 0.35, ball.r * 0.1,
          ball.x, ball.y, ball.r,
        )
        shade.addColorStop(0, '#ffffff')
        shade.addColorStop(1, dark ? '#c9d3df' : '#dfe6ee')
        ctx.beginPath()
        ctx.arc(ball.x, ball.y, ball.r, 0, Math.PI * 2)
        ctx.fillStyle = shade
        ctx.fill()
        ctx.strokeStyle = edge
        ctx.stroke()
      }

      for (const bit of bits) {
        ctx.globalAlpha = Math.max(0, bit.life)
        ctx.beginPath()
        ctx.arc(bit.x, bit.y, bit.r, 0, Math.PI * 2)
        ctx.fillStyle = snow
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
    const deepestNear = (s, x) => {
      let deepest = 0
      for (let dx = -GRAB_REACH; dx <= GRAB_REACH; dx += COLUMN_WIDTH) {
        deepest = Math.max(deepest, heightAt(pile, x + dx - s.left))
      }
      return deepest
    }

    // True when a press at `p` can gather snow for a ball.
    const overSnow = (s, p) => {
      if (!s || !pile || p.x < s.left - GRAB_REACH || p.x > s.right + GRAB_REACH) return false
      const depth = deepestNear(s, p.x)
      return depth > 2 && p.y >= s.top - depth - SCRAPE_RADIUS - 4 && p.y <= s.top + 4
    }

    // The cursor moving through the pile cuts a round hole along its path,
    // flinging the snow the way the cursor moves.
    const scrape = (s, from, to) => {
      if (!s || !pile) return
      const vx = to.x - from.x
      const vy = to.y - from.y
      const distance = Math.hypot(vx, vy)
      if (distance < 1) return
      if (Math.max(from.y, to.y) < s.top - MAX_HEIGHT - SCRAPE_RADIUS) return
      if (Math.min(from.y, to.y) > s.top + SCRAPE_RADIUS) return
      const fling = Math.min(1, 8 / distance)
      const onTake = (x, keep, amount) => {
        const count = Math.min(3, Math.round(amount / 6 + Math.random()))
        for (let i = 0; i < count; i += 1) {
          bits.push({
            x: s.left + x + (Math.random() - 0.5) * COLUMN_WIDTH,
            y: s.top - keep - Math.random() * amount,
            vx: vx * fling * 30 * (0.4 + Math.random()) + (Math.random() - 0.5) * 120,
            vy: -60 - Math.random() * 200 + Math.min(0, vy * fling * 25),
            r: 1 + Math.random() * 2,
            life: 1,
          })
        }
      }
      const steps = Math.ceil(distance / 6)
      for (let i = 1; i <= steps; i += 1) {
        const x = from.x + (vx * i) / steps
        const y = from.y + (vy * i) / steps
        carve(pile, x - s.left, s.top - y, SCRAPE_RADIUS, onTake)
      }
      if (bits.length > 400) bits.splice(0, bits.length - 400)
    }

    const onPointerDown = (event) => {
      if (event.button !== 0) return
      const p = local(event)
      let ball = ballAt(p)
      if (!ball) {
        const s = surface()
        if (!overSnow(s, p)) return
        const area = scoop(pile, p.x - s.left, GRAB_REACH)
        if (area < MIN_SCOOP) return
        ball = { x: p.x, y: p.y, vx: 0, vy: 0, r: snowballRadius(area), area, resting: false }
        balls.push(ball)
        if (balls.length > MAX_BALLS) balls.shift()
      }
      ball.resting = false
      ball.floorTime = 0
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
      if (!drag) {
        const s = surface()
        if (previous) scrape(s, previous, p)
        setCursor(ballAt(p) || overSnow(s, p) ? 'grab' : '')
        return
      }
      const { ball, history } = drag
      ball.x = p.x
      ball.y = p.y
      history.push({ x: p.x, y: p.y, t: event.timeStamp })
      while (history.length > 2 && event.timeStamp - history[0].t > 100) history.shift()
      // Rolling the ball along the pile picks up more snow.
      const s = surface()
      if (s && onPile(s, ball.x) && ball.y + ball.r >= surfaceY(s, ball.x) - 2) {
        ball.area += scoop(pile, ball.x - s.left, ball.r * 0.8, 0.15)
        ball.r = snowballRadius(ball.area)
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
