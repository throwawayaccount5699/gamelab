// From an address to the stored reply (WEB-15): the reading side of hosting/vectors.json, which gamelab/web/export.py writes.
// It decides nothing about who may read: index.mjs says which copy, `full` or public, an address is looked up in.

const FILE_SEGMENTS = new Set(['art', 'modes-card', 'pic', 'share', 'stage-card']) // vectors.json, file_segments
const LARGE = 64 * 1024 // stored bytes from which a gzip stream is sent as it is, to a client that takes it
const DIGEST = /^[0-9a-f]{64}$/

const before = (a, b) => (a < b ? -1 : a > b ? 1 : 0) // UTF-16 code units, as the contract sorts

/** {segments, key} of a raw path and query, or null for an address that has no key (a bad escape). */
export function keyOf(path, query = '') {
  if (!path.startsWith('/')) return null
  try {
    const segments = path.slice(1).split('/').map(decodeURIComponent)
    const pairs = query.replace(/^\?/, '').split('&').filter(Boolean).map(piece => {
      const at = piece.indexOf('=')
      const pair = at < 0 ? [piece, ''] : [piece.slice(0, at), piece.slice(at + 1)]
      return pair.map(text => decodeURIComponent(text.replaceAll('+', ' ')))
    })
    pairs.sort((a, b) => before(a[0], b[0]) || before(a[1], b[1]))
    return { segments, key: JSON.stringify([segments, pairs]) }
  } catch {
    return null
  }
}

export async function sha256(data) {
  const bytes = typeof data === 'string' ? new TextEncoder().encode(data) : data
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  return Array.from(hash, b => b.toString(16).padStart(2, '0')).join('')
}

/** Whether an address with these segments is stored as a picture file, not in a pack. */
export const isPicture = segments => FILE_SEGMENTS.has(segments[0])

/** {body, type, gzip} of the stored reply, or null when the copy does not hold it. `open`: look in the public copy, and only there:
    a key text starts with `[`, so no public digest is ever the full digest of another address. `read(name)` gives the
    opened bytes of a stored file, or null for no such file. Damage throws. `gzip`: the client takes gzip, so a large body may stay packed: on
    Cloudflare's free plan a request gets 10 ms, and the list of titles needs about that to inflate (MEASURED on a Mac, 25 runs). */
export async function find(read, address, open, gzip = false) {
  const digest = await sha256((open ? 'public:' : '') + address.key)
  if (isPicture(address.segments)) {
    const file = await read(`f/${digest}`)
    return file && { body: file, type: address.segments.at(-1).endsWith('.webp') ? 'image/webp' : 'image/png' }
  }
  const file = await read(`p/${digest.slice(0, 3)}.bin`)
  if (!file) throw new Error('missing pack') // all 4096 packs always exist
  return entry(file, digest, gzip)
}

async function entry(pack, digest, gzip) {
  const start = pack.length < 4 ? NaN : 4 + new DataView(pack.buffer, pack.byteOffset).getUint32(0)
  if (!(start <= pack.length)) throw new Error('damaged pack')
  const header = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(pack.subarray(4, start)))
  if (header === null || typeof header !== 'object' || Array.isArray(header)) throw new Error('damaged pack')
  if (!DIGEST.test(digest) || !Object.hasOwn(header, digest)) return null
  const [offset, length, type] = header[digest]
  if (!Number.isInteger(offset) || !Number.isInteger(length) || offset < 0 || length < 1 || start + offset + length > pack.length ||
      typeof type !== 'string') throw new Error('damaged pack')
  const stored = pack.subarray(start + offset, start + offset + length)
  if (gzip && length >= LARGE) return { body: stored, type, gzip: true }
  // inflated whole before anything is sent, so a damaged body is a 500 and not half a page
  const stream = new Blob([stored]).stream().pipeThrough(new DecompressionStream('gzip'))
  return { body: await new Response(stream).arrayBuffer(), type }
}
