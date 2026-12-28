import test from 'node:test'
import assert from 'node:assert/strict'
import { createSseParser } from '../src/utils/sse.js'
import { citationNumbers, parseAnswer, parseInline } from '../src/utils/answerFormat.js'

test('server-sent events are parsed whatever the chunking', () => {
  const stream = 'event: token\ndata: {"text":"Hel"}\n\nevent: token\r\ndata: {"text":"lo [1]"}\r\n\r\nevent: done\ndata: {"answer":{"text":"Hello [1]"}}\n\n'
  for (const size of [1, 3, 7, stream.length]) {
    const events = []
    const feed = createSseParser((name, data) => events.push([name, data]))
    for (let i = 0; i < stream.length; i += size) feed(stream.slice(i, i + size))
    assert.deepEqual(events, [
      ['token', { text: 'Hel' }],
      ['token', { text: 'lo [1]' }],
      ['done', { answer: { text: 'Hello [1]' } }],
    ])
  }
})

test('broken event data is skipped', () => {
  const events = []
  createSseParser((name) => events.push(name))('event: token\ndata: {oops\n\nevent: done\ndata: {}\n\n')
  assert.deepEqual(events, ['done'])
})

test('citations expand lists and ranges', () => {
  assert.deepEqual(citationNumbers('2'), [2])
  assert.deepEqual(citationNumbers('1, 3'), [1, 3])
  assert.deepEqual(citationNumbers('2-4'), [2, 3, 4])
  assert.deepEqual(citationNumbers('3–2'), [])
})

test('inline text keeps bold and turns citations into chips', () => {
  assert.deepEqual(parseInline('Deep **CNNs** win [2, 3].'), [
    { type: 'text', text: 'Deep ' },
    { type: 'bold', text: 'CNNs' },
    { type: 'text', text: ' win ' },
    { type: 'cite', numbers: [2, 3] },
    { type: 'text', text: '.' },
  ])
  // Half-streamed bold stays plain until it closes.
  assert.deepEqual(parseInline('Using **trans'), [{ type: 'text', text: 'Using ' }, { type: 'text', text: '**trans' }])
  // Text that only looks like a citation is left alone.
  assert.deepEqual(parseInline('see [x]'), [{ type: 'text', text: 'see [x]' }])
})

test('answers split into paragraphs and lists, including the model\'s "*   " bullets', () => {
  const blocks = parseAnswer('Machine learning helps [1].\n\n*   **Imaging:** detection [2].\n*   Triage [3].\n\nOverall it works.')
  assert.deepEqual(blocks.map((b) => b.type), ['paragraph', 'list', 'paragraph'])
  assert.equal(blocks[1].items.length, 2)
  assert.deepEqual(blocks[1].items[0][0], { type: 'bold', text: 'Imaging:' })
  assert.deepEqual(blocks[1].items[1], [{ type: 'text', text: 'Triage ' }, { type: 'cite', numbers: [3] }, { type: 'text', text: '.' }])
})

test('raw HTML in an answer stays text', () => {
  const [block] = parseAnswer('<img src=x onerror=alert(1)> hi')
  assert.deepEqual(block.segments, [{ type: 'text', text: '<img src=x onerror=alert(1)> hi' }])
})
