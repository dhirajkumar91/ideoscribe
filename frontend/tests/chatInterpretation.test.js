import test from 'node:test'
import assert from 'node:assert/strict'
import { cardNumber, describeFilters, describePaperRefs, projectNameSuggestion, searchedFor } from '../src/utils/chatInterpretation.js'

test('a follow-up is highlighted and summarised by what was searched', () => {
  const turn = { query: 'only after 2020', interpretation: { kind: 'search', query: 'machine learning' } }
  assert.equal(searchedFor(turn), 'machine learning')
})

test('older chats and replies fall back to the words typed', () => {
  assert.equal(searchedFor({ query: 'machine learning', interpretation: null }), 'machine learning')
  assert.equal(searchedFor({ query: 'hi', interpretation: { kind: 'chat', query: '' } }), 'hi')
})

test('filters read as short plain text', () => {
  assert.equal(describeFilters({}), '')
  assert.equal(describeFilters(null), '')
  assert.equal(describeFilters({ year_from: 2021 }), '2021 onwards')
  assert.equal(describeFilters({ year_to: 2014 }), 'up to 2014')
  assert.equal(describeFilters({ year_from: 2018, year_to: 2021 }), '2018–2021')
  assert.equal(describeFilters({ year_from: 2021, year_to: 2021 }), '2021')
  assert.equal(describeFilters({ year_from: 2021, sources: ['arXiv', 'CORE'] }), '2021 onwards · arXiv, CORE')
})

test('a question about shown papers uses the topic it was matched to', () => {
  const turn = { query: 'compare #1 and #3', interpretation: { kind: 'papers', query: 'graph neural networks', papers: [1, 3] } }
  assert.equal(searchedFor(turn), 'graph neural networks')
})

test('cards keep the numbers they were first shown with', () => {
  assert.equal(cardNumber({ card_number: 3 }, 1), 3)
  assert.equal(cardNumber({}, 1), 2)
  assert.equal(cardNumber({ card_number: '3' }, 0), 1)
})

test('paper references read as plain text', () => {
  assert.equal(describePaperRefs([]), 'the papers shown earlier')
  assert.equal(describePaperRefs(undefined), 'the papers shown earlier')
  assert.equal(describePaperRefs([2]), 'paper #2')
  assert.equal(describePaperRefs([1, 3]), 'papers #1 and #3')
  assert.equal(describePaperRefs([2, 4, 5]), 'papers #2, #4 and #5')
})

test('a project started from picked papers is named after the latest search that found papers', () => {
  const turns = [
    { query: 'dysarthria detection', results: [{}], interpretation: { kind: 'search', query: 'dysarthria detection using machine learning' } },
    { query: 'compare papers 1 and 3', results: [{}], interpretation: { kind: 'papers', query: 'compare' } },
    { query: 'quantum cryptography', results: [] },
  ]
  assert.equal(projectNameSuggestion(turns), 'Dysarthria detection using machine learning')
  assert.equal(projectNameSuggestion([]), '')
})
