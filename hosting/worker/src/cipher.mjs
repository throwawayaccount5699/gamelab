// Opens the stored files (WEB-15): the reading side of `rules.cipher` in hosting/vectors.json. Every file of the export is
// sealed with a key that is in no path and no variable, so a file that is served or listed without this Worker shows nothing.
//
// There is one format and no other way to read: a file that does not open is an error, never plain bytes. This module cannot
// write one: the Worker holds file keys only, and the key that makes the nonces stays on the Mac.

const MAGIC = [0x53, 0x42, 0x45, 0x01]
const HEAD = 5 // the magic and the key id
const NONCE = 12
const TAG = 16
const ID = /^[1-9][0-9]{0,2}$/
const HEX = /^[0-9a-f]{64}$/

/** The keys of the secret ASSET_KEYS, `{"<id>": "<file key, 64 hex>"}`, by id. Throws, without the text, for anything else. */
export async function readKeys(text) {
  let doc
  try {
    doc = JSON.parse(text)
  } catch {
    doc = null // the parser's message would quote the secret
  }
  const lines = doc !== null && typeof doc === 'object' && !Array.isArray(doc) ? Object.entries(doc) : []
  if (!lines.length || !lines.every(([id, key]) => ID.test(id) && Number(id) < 256 && typeof key === 'string' && HEX.test(key))) {
    throw new Error('asset keys')
  }
  return new Map(await Promise.all(lines.map(async ([id, key]) => [Number(id),
    await crypto.subtle.importKey('raw', Uint8Array.from(key.match(/../g), h => parseInt(h, 16)), 'AES-GCM', false, ['decrypt'])])))
}

/** The plain bytes of the stored file `name` (its path inside the folder), or it throws. */
export async function open(name, stored, keys) {
  if (stored.length < HEAD + NONCE + TAG || !MAGIC.every((byte, i) => stored[i] === byte)) throw new Error('not a sealed file')
  const key = keys.get(stored[HEAD - 1])
  if (!key) throw new Error('unknown key id')
  const path = new TextEncoder().encode(name)
  const bound = new Uint8Array(HEAD + path.length) // the header and the name: a file moved to another name does not open
  bound.set(stored.subarray(0, HEAD))
  bound.set(path, HEAD)
  return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: stored.subarray(HEAD, HEAD + NONCE), additionalData: bound,
    tagLength: TAG * 8 }, key, stored.subarray(HEAD + NONCE)))
}
