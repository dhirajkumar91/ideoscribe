import test from 'node:test'
import assert from 'node:assert/strict'
import {
  COLUMN_WIDTH,
  addSnow,
  capacity,
  carve,
  createPile,
  heightAt,
  isSnowSeason,
  pileWidth,
  resizePile,
  scoop,
  settle,
  snowballRadius,
} from '../src/components/snow/pile.js'

const MAX = 42
const total = (pile) => pile.heights.reduce((a, b) => a + b, 0)

test('snow falls only in December and January', () => {
  assert.equal(isSnowSeason(new Date(2026, 11, 25)), true)
  assert.equal(isSnowSeason(new Date(2027, 0, 31)), true)
  assert.equal(isSnowSeason(new Date(2027, 1, 1)), false)
  assert.equal(isSnowSeason(new Date(2026, 6, 15)), false)
})

test('the pile slopes down at both ends', () => {
  const count = 100
  assert.ok(capacity(0, count, MAX) < MAX / 2)
  assert.ok(capacity(count - 1, count, MAX) < MAX / 2)
  assert.equal(capacity(50, count, MAX), MAX)
})

test('the pile builds into drifts of different heights', () => {
  const pile = createPile(800, MAX, 1, () => 0.3)
  const middle = pile.caps.slice(20, -20)
  assert.ok(Math.max(...middle) - Math.min(...middle) > MAX / 4)
  assert.ok(Math.max(...pile.caps) <= MAX + 1e-6)
})

test('a new pile is never over capacity', () => {
  const pile = createPile(400, MAX, 1, () => 1)
  pile.heights.forEach((height, i) => assert.ok(height <= pile.caps[i] + 1e-6))
})

test('landing snow builds up but never past capacity', () => {
  const pile = createPile(400, MAX, 0)
  const x = 200
  addSnow(pile, x, 4)
  assert.ok(heightAt(pile, x) > 0)
  for (let i = 0; i < 1000; i += 1) addSnow(pile, x, 4)
  pile.heights.forEach((height, i) => assert.ok(height <= pile.caps[i] + 1e-6))
})

test('snow pushed by hand heaps above capacity, but only so far', () => {
  const pile = createPile(400, MAX, 1, () => 1)
  const x = 200
  const column = Math.floor(x / 4)
  for (let i = 0; i < 1000; i += 1) addSnow(pile, x, 4, 1.3)
  assert.ok(pile.heights[column] > pile.caps[column])
  pile.heights.forEach((height, i) => assert.ok(height <= pile.caps[i] * 1.3 + 1e-3)) // heights are 32-bit floats
})

test('heightAt is 0 off the pile', () => {
  const pile = createPile(400, MAX, 1, () => 0.5)
  assert.equal(heightAt(pile, -10), 0)
  assert.equal(heightAt(pile, pileWidth(pile) + 10), 0)
})

test('settling smooths a spike into its neighbours', () => {
  const pile = createPile(80, MAX, 0)
  pile.heights[10] = 10
  const before = total(pile)
  for (let i = 0; i < 50; i += 1) settle(pile)
  assert.ok(pile.heights[10] < 10)
  for (let i = 0; i < pile.heights.length - 1; i += 1) {
    assert.ok(Math.abs(pile.heights[i] - pile.heights[i + 1]) <= 2.5 + 1e-6)
  }
  assert.ok(total(pile) <= before + 1e-6) // snow is never created
})

test('scooping removes snow and returns its area', () => {
  const pile = createPile(400, MAX, 1, () => 0.5)
  const x = 200
  const before = heightAt(pile, x)
  const area = scoop(pile, x, 24)
  assert.ok(area > 0)
  assert.ok(heightAt(pile, x) < before)
  const half = createPile(400, MAX, 1, () => 0.5)
  assert.ok(scoop(half, x, 24, 0.5) < area)
})

test('the cursor cuts a round hole, deepest in the middle', () => {
  const pile = createPile(400, MAX, 1, () => 0.5)
  const x = 200
  const taken = []
  const area = carve(pile, x, 10, 20, (at, keep, amount) => taken.push(amount))
  assert.ok(area > 0)
  assert.ok(taken.length > 5)
  assert.ok(heightAt(pile, x) < 0.5) // down to the bar under the centre
  assert.ok(heightAt(pile, x + 18) > heightAt(pile, x + 4)) // shallower at the sides
  assert.equal(carve(pile, x, 100, 20), 0) // a circle above the snow takes nothing
})

test('resizing keeps the snow within the new capacity', () => {
  const pile = createPile(400, MAX, 1, () => 0.5)
  const wider = resizePile(pile, 600, MAX)
  assert.equal(wider.heights.length, 150)
  wider.heights.forEach((height, i) => assert.ok(height <= wider.caps[i] + 1e-6))
  assert.equal(resizePile(pile, 400, MAX), pile)
})

test('snowballs stay between 4 and 26 px in radius', () => {
  assert.equal(snowballRadius(0), 4)
  assert.equal(snowballRadius(1e6), 26)
  assert.ok(snowballRadius(300) > snowballRadius(100))
})
