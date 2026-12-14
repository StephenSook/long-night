// Preserve exact integers and reject duplicate keys before hashing.
type Json = null | boolean | string | bigint | number | Json[] | { [key: string]: Json }

export function parseLine(line: string): unknown {
  // JSON string tokens must reject literal control characters.
  // eslint-disable-next-line no-control-regex
  const tokens = /[ \t\r\n]*("(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|true|false|null|[{}[\],:])/y
  let offset = 0
  let lookahead = ''
  function take(): string {
    const token = lookahead
    tokens.lastIndex = offset
    const match = tokens.exec(line)
    lookahead = match?.[1] ?? ''
    if (match) offset = tokens.lastIndex
    return token
  }
  function expect(token: string) {
    if (take() !== token) throw new Error(`Expected JSON token ${token}`)
  }
  function list(end: string, item: () => void) {
    if (lookahead !== end) {
      item()
      while (lookahead === ',') {
        take()
        item()
      }
    }
    expect(end)
  }
  function decodeString(token: string): string {
    const decoded: string = JSON.parse(token)
    if (/[\ud800-\udfff]/u.test(decoded)) throw new Error('String holds a lone surrogate escape')
    return decoded
  }
  function value(): Json {
    const token = take()
    if (token === '{') {
      const entries: Record<string, Json> = Object.create(null)
      list('}', () => {
        const key = take()
        if (!key.startsWith('"')) throw new Error('Expected a JSON key')
        const decoded = decodeString(key)
        if (Object.hasOwn(entries, decoded)) throw new Error(`Duplicate JSON key: ${decoded}`)
        expect(':')
        entries[decoded] = value()
      })
      return entries
    }
    if (token === '[') {
      const entries: Json[] = []
      list(']', () => entries.push(value()))
      return entries
    }
    if (token === 'null') return null
    if (token === 'true' || token === 'false') return token === 'true'
    if (token.startsWith('"')) return decodeString(token)
    if (/^-?\d/.test(token)) return /[.eE]/.test(token) ? Number(token) : BigInt(token)
    throw new Error('Expected a JSON value')
  }
  take()
  const result = value()
  if (lookahead || /[^ \t\r\n]/.test(line.slice(offset))) throw new Error('Extra data in JSON record')
  return result
}

function ascii(value: string): string {
  return JSON.stringify(value).replace(/[\x7f-\uffff]/g, (char) =>
    '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'))
}

// Python sorts keys by Unicode code point. JS default sorting uses UTF-16 code units.
function compareKeys(left: string, right: string): number {
  const a = Array.from(left)
  const b = Array.from(right)
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    const difference = (a[i].codePointAt(0) ?? 0) - (b[i].codePointAt(0) ?? 0)
    if (difference) return difference
  }
  return a.length - b.length
}

function pythonFloat(value: number): string {
  if (!Number.isFinite(value)) throw new Error('Non-finite number in event')
  if (Object.is(value, -0)) return '-0.0'
  const [mantissa, power] = value.toExponential().split('e')
  const exponent = Number(power)
  // CPython emits fixed notation for exponents from -4 through 15.
  if (exponent >= -4 && exponent < 16) {
    const fixed = value.toString()
    return fixed.includes('.') ? fixed : fixed + '.0'
  }
  return mantissa + 'e' + (exponent < 0 ? '-' : '+') + Math.abs(exponent).toString().padStart(2, '0')
}

export function canonicalEvent(value: unknown): string {
  if (typeof value === 'string') return ascii(value)
  if (typeof value === 'bigint') return value.toString()
  if (typeof value === 'number') return pythonFloat(value)
  if (value === null || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) return '[' + value.map(canonicalEvent).join(',') + ']'
  if (typeof value !== 'object') throw new Error('Invalid event value')
  return '{' + Object.entries(value).sort(([a], [b]) => compareKeys(a, b)).map(
    ([key, item]) => ascii(key) + ':' + canonicalEvent(item),
  ).join(',') + '}'
}
