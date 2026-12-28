// Incremental parser for server-sent events ("event: x\ndata: {...}\n\n").
// feed() takes text as it arrives (any chunking) and calls onEvent(name, data)
// for each complete event; data is parsed as JSON.
export function createSseParser(onEvent) {
  let buffer = ''
  return function feed(text) {
    // CR may arrive in one chunk and LF in the next, so drop CRs as they come.
    buffer += String(text).replace(/\r/g, '')
    let end = buffer.indexOf('\n\n')
    while (end >= 0) {
      const block = buffer.slice(0, end)
      buffer = buffer.slice(end + 2)
      let name = 'message'
      const data = []
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) name = line.slice(6).trim()
        else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
      }
      if (data.length) {
        let parsed
        try {
          parsed = JSON.parse(data.join('\n'))
        } catch {
          parsed = null
        }
        if (parsed !== null) onEvent(name, parsed)
      }
      end = buffer.indexOf('\n\n')
    }
  }
}
