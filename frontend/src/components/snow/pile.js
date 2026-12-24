// Snow that settles on a surface (the top of the search bar). The pile is a
// row of columns, each COLUMN_WIDTH px wide, holding a height in px. Each
// column also has a capacity, which varies along the pile so the snow builds
// up into uneven drifts instead of a flat strip. Plain functions, so they can
// be tested without a browser.

export const COLUMN_WIDTH = 4
// Within this many px of either end, a column holds less snow, so the pile
// slopes down at the ends instead of stopping in a wall.
const EDGE_TAPER = 48
// The drifts: waves of these lengths (px) and weights, added together.
const DRIFTS = [
  [260, 0.5],
  [113, 0.32],
  [47, 0.18],
]
const LOWEST = 0.35 // the lowest a drift dips, as a share of the full height

// The snow season: December and January.
export function isSnowSeason(date) {
  const month = date.getMonth()
  return month === 11 || month === 0
}

export function columnCount(width) {
  return Math.max(1, Math.round(width / COLUMN_WIDTH))
}

// How tall the drift is at `x` px, from 0 to 1. With no `phases`, flat.
function drift(x, phases) {
  if (!phases) return 1
  let total = 0
  DRIFTS.forEach(([length, weight], i) => {
    total += weight * (0.5 + 0.5 * Math.sin((x / length) * Math.PI * 2 + phases[i]))
  })
  return total
}

// The most snow column `index` of `count` can hold.
export function capacity(index, count, maxHeight, phases) {
  const fromEdge = Math.min(index + 0.5, count - index - 0.5) * COLUMN_WIDTH
  const taper = Math.sqrt(Math.min(1, fromEdge / EDGE_TAPER))
  const lump = LOWEST + (1 - LOWEST) * drift((index + 0.5) * COLUMN_WIDTH, phases)
  return maxHeight * taper * lump
}

function capacities(count, maxHeight, phases) {
  const caps = new Float32Array(count)
  for (let i = 0; i < count; i += 1) caps[i] = capacity(i, count, maxHeight, phases)
  return caps
}

// A pile for a surface `width` px wide, already `fill` (0 to 1) full, unevenly.
export function createPile(width, maxHeight, fill = 0, random = Math.random) {
  const count = columnCount(width)
  const phases = DRIFTS.map(() => random() * Math.PI * 2)
  const caps = capacities(count, maxHeight, phases)
  const heights = new Float32Array(count)
  for (let i = 0; i < count; i += 1) {
    heights[i] = Math.min(caps[i], caps[i] * fill * (0.85 + random() * 0.3))
  }
  return { heights, caps, phases, maxHeight }
}

// The same snow on a surface that changed width.
export function resizePile(pile, width, maxHeight = pile.maxHeight) {
  const count = columnCount(width)
  if (count === pile.heights.length && maxHeight === pile.maxHeight) return pile
  const caps = capacities(count, maxHeight, pile.phases)
  const heights = new Float32Array(count)
  for (let i = 0; i < count; i += 1) {
    const from = Math.min(pile.heights.length - 1, Math.floor((i / count) * pile.heights.length))
    heights[i] = Math.min(pile.heights[from], caps[i])
  }
  return { heights, caps, phases: pile.phases, maxHeight }
}

// The width of the pile in px.
export function pileWidth(pile) {
  return pile.heights.length * COLUMN_WIDTH
}

// Snow height at `x` px from the start of the pile; 0 off either end.
export function heightAt(pile, x) {
  const { heights } = pile
  const position = x / COLUMN_WIDTH - 0.5
  if (position < -0.5 || position > heights.length - 0.5) return 0
  const left = Math.max(0, Math.floor(position))
  const right = Math.min(heights.length - 1, left + 1)
  const share = Math.min(1, Math.max(0, position - left))
  return heights[left] * (1 - share) + heights[right] * share
}

// Adds `amount` px of snow around `x`: half on its column, a quarter on each
// neighbour. Snow beyond a column's capacity falls off.
export function addSnow(pile, x, amount) {
  const { heights, caps } = pile
  const center = Math.floor(x / COLUMN_WIDTH)
  for (const [offset, share] of [[-1, 0.25], [0, 0.5], [1, 0.25]]) {
    const i = center + offset
    if (i < 0 || i >= heights.length) continue
    heights[i] = Math.min(caps[i], heights[i] + amount * share)
  }
}

// Lets snow slide where neighbouring columns differ by more than `maxStep` px,
// which rounds sharp edges into soft drifts.
export function settle(pile, maxStep = 2.5) {
  const { heights, caps } = pile
  for (let i = 0; i < heights.length - 1; i += 1) {
    const difference = heights[i] - heights[i + 1]
    if (Math.abs(difference) <= maxStep) continue
    const moved = ((Math.abs(difference) - maxStep) / 2) * Math.sign(difference)
    const target = moved > 0 ? i + 1 : i
    const room = caps[target] - heights[target]
    const actual = Math.sign(moved) * Math.min(Math.abs(moved), Math.max(0, room))
    heights[i] -= actual
    heights[i + 1] += actual
  }
}

// Takes snow within `radius` px of `x`, most at the centre; `share` (0 to 1) is
// how much of it. Returns the snow taken as an area in px².
export function scoop(pile, x, radius, share = 1) {
  const { heights } = pile
  let taken = 0
  const first = Math.max(0, Math.floor((x - radius) / COLUMN_WIDTH))
  const last = Math.min(heights.length - 1, Math.floor((x + radius) / COLUMN_WIDTH))
  for (let i = first; i <= last; i += 1) {
    const distance = Math.abs((i + 0.5) * COLUMN_WIDTH - x)
    if (distance > radius) continue
    const amount = heights[i] * share * (1 - distance / radius)
    heights[i] -= amount
    taken += amount
  }
  return taken * COLUMN_WIDTH
}

// Cuts a round hole: removes the snow a circle of `radius` px touches, its
// centre `x` px along the pile and `y` px above the surface the snow sits on.
// Snow above the circle goes too, since the pile has no overhangs. Calls
// `onTake(x, height, amount)` for each column it takes from, and returns the
// snow taken as an area in px².
export function carve(pile, x, y, radius, onTake) {
  const { heights } = pile
  let taken = 0
  const first = Math.max(0, Math.floor((x - radius) / COLUMN_WIDTH))
  const last = Math.min(heights.length - 1, Math.floor((x + radius) / COLUMN_WIDTH))
  for (let i = first; i <= last; i += 1) {
    const dx = (i + 0.5) * COLUMN_WIDTH - x
    if (Math.abs(dx) > radius) continue
    const half = Math.sqrt(radius * radius - dx * dx)
    const bottom = y - half
    if (bottom >= heights[i] || y + half <= 0) continue
    const keep = Math.max(0, bottom)
    const amount = heights[i] - keep
    heights[i] = keep
    taken += amount
    onTake?.((i + 0.5) * COLUMN_WIDTH, keep, amount)
  }
  return taken * COLUMN_WIDTH
}

// The radius of a snowball packed from `area` px² of snow.
export function snowballRadius(area) {
  return Math.min(26, Math.max(4, Math.sqrt((area * 0.7) / Math.PI)))
}
