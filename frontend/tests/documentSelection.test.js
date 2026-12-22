import test from 'node:test'
import assert from 'node:assert/strict'
import { keepPending, toggleDocument, togglePage } from '../src/utils/documentSelection.js'

test('toggling selects, unselects and stops at the limit', () => {
  assert.deepEqual(toggleDocument(['a'], 'b', 2), ['a', 'b'])
  assert.deepEqual(toggleDocument(['a', 'b'], 'a', 2), ['b'])
  assert.deepEqual(toggleDocument(['a', 'b'], 'c', 2), ['a', 'b'])
})

test('the page checkbox fills up to the limit, then clears only this page', () => {
  assert.deepEqual(togglePage(['x'], ['a', 'b', 'c'], 3), ['x', 'a', 'b'])
  assert.deepEqual(togglePage(['x', 'a', 'b'], ['a', 'b', 'c'], 3), ['x'])
  assert.deepEqual(togglePage(['a', 'b'], ['a', 'b'], 10), [])
})

test('documents that stopped being pending are dropped, other pages are kept', () => {
  const rows = [
    { document_id: 'a', processing_status: 'completed' },
    { document_id: 'b', processing_status: 'pending' },
  ]
  assert.deepEqual(keepPending(['a', 'b', 'other-page'], rows), ['b', 'other-page'])
})
