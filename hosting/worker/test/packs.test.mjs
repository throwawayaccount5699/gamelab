// The address keys and the pack reader against the contract, hosting/vectors.json (WEB-15).
import assert from 'node:assert/strict'
import test from 'node:test'
import { find, isPicture, keyOf, sha256 } from '../src/packs.mjs'
import { OPEN } from '../src/index.mjs'
import { digestOf, vectors } from './support.mjs'

const split = address => {
  const plain = address.split('#')[0]
  const at = plain.indexOf('?')
  return at < 0 ? [plain, ''] : [plain.slice(0, at), plain.slice(at)]
}

for (const v of vectors.keys) {
  test(`key: ${v.case}`, async () => {
    const { key } = keyOf(...split(v.address))
    assert.equal(key, v.key)
    assert.equal(await sha256(key), v.digest)
    assert.equal(await sha256(`public:${key}`), v.public_digest)
    assert.equal(digestOf(v.address, false), v.digest) // the tests' own reading, which check.mjs uses
    const url = new URL(`https://site.example${v.address}`) // as the Worker gets it
    assert.equal(keyOf(url.pathname, url.search).key, v.key)
  })
}
for (const v of vectors.no_key) test(`no key: ${v.case}`, () => assert.equal(keyOf(...split(v.address)), null))

test('files: which addresses are pictures', () => {
  for (const v of vectors.files) assert.equal(isPicture(keyOf(v.address).segments), v.file, v.address)
})

test('the open pages are those of the contract', () => assert.deepEqual(OPEN.slice(0, vectors.public_pages.length), vectors.public_pages))

const PACK = Buffer.from(vectors.pack.base64, 'base64')
const reading = bytes => async () => new Uint8Array(bytes)
const decode = async found => ({ type: found.type, body: await new Response(found.body).text() })

test('the pack of the contract gives both its replies, each only under its own key', async () => {
  for (const e of vectors.pack.entries) {
    assert.deepEqual(await decode(await find(reading(PACK), keyOf(e.address), e.public)), { type: e.type, body: e.body })
    assert.equal(await find(reading(PACK), keyOf(e.address), !e.public), null)
  }
})

test('an empty pack holds nothing', async () => {
  assert.equal(await find(reading(Buffer.from(vectors.empty_pack_base64, 'base64')), keyOf('/stage/101'), false), null)
})

const { digest } = vectors.keys[1] // /stage/101
const damaged = header => {
  const text = Buffer.from(typeof header === 'string' ? header : JSON.stringify(header))
  return Buffer.concat([Buffer.from([0, 0, 0, text.length]), text, Buffer.from('not a gzip stream')])
}
for (const [name, bytes] of Object.entries({
  'no bytes': Buffer.alloc(0),
  'a length past the end': Buffer.from([255, 255, 255, 255, 123, 125]),
  'a header that is no JSON': damaged('{'),
  'a header that is a list': damaged([]),
  'a header that is null': damaged(null),
  'an entry past the end': damaged({ [digest]: [0, 9999, 'text/html'] }),
  'a negative offset': damaged({ [digest]: [-5, 5, 'text/html'] }),
  'an entry without a type': damaged({ [digest]: [0, 5] }),
  'a body that is no gzip': damaged({ [digest]: [0, 17, 'text/html'] }),
  'a cut body': PACK.subarray(0, 4 + PACK.readUInt32BE(0) + 20),
})) test(`damage: ${name}`, () => assert.rejects(find(reading(bytes), keyOf('/stage/101'), false)))

test('damage: a missing pack', () => assert.rejects(find(async () => null, keyOf('/stage/101'), false)))
