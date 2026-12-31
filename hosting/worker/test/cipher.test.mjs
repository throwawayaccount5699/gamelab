// The sealed files (WEB-15): what opens, and that whatever does not is a 500 and never its bytes.
import assert from 'node:assert/strict'
import test from 'node:test'
import { open, readKeys } from '../src/cipher.mjs'
import { makeHandler } from '../src/index.mjs'
import { TROUBLE } from '../src/signin.mjs'
import { fileOf, KEY, keyFrom, PREFIX, seal, secretOf, Site, unseal, vectors } from './support.mjs'

const OLD = keyFrom(2, Buffer.alloc(32, 9))
const NAME = 'p/abc.bin'
const plain = Buffer.from('made up')

const { keys: KEYS, asset_keys: SECRET, files: FILES } = vectors.cipher
const from = text => Buffer.from(text, 'base64')

for (const [i, f] of FILES.entries()) {
  test(`the contract's sealed file ${i + 1}, ${f.name} under key ${f.key}, opens to its bytes and under no other name or key`, async () => {
    const keys = await readKeys(SECRET)
    const [stored, plain] = [from(f.stored_base64), from(f.plain_base64)]
    assert.deepEqual(Buffer.from(await open(f.name, stored, keys)), plain)
    await assert.rejects(open(`${f.name}x`, stored, keys))
    await assert.rejects(open(f.name, stored, new Map([[f.key, keys.get(KEYS.find(k => k.id !== f.key).id)]])))
    // the tests' own sealing and opening, which check.mjs uses
    const { master } = KEYS.find(k => k.id === f.key)
    const key = keyFrom(f.key, Buffer.from(master, 'hex'))
    assert.deepEqual(seal(f.name, plain, key), stored)
    assert.deepEqual(unseal(f.name, stored, key.enc), plain)
  })
}
test("the contract's keys and secret are derived as the tests derive them", () => {
  const made = KEYS.map(k => keyFrom(k.id, Buffer.from(k.master, 'hex')))
  made.forEach((k, i) => assert.deepEqual([k.enc.toString('hex'), k.nonce.toString('hex')], [KEYS[i].file_key, KEYS[i].nonce_key]))
  assert.deepEqual(JSON.parse(secretOf(...made)), JSON.parse(SECRET))
})

test('a sealed file opens to its bytes, an empty one too, and with two keys each file opens with its own', async () => {
  const keys = await readKeys(secretOf(KEY, OLD))
  for (const key of [KEY, OLD]) for (const data of [plain, Buffer.alloc(0)]) {
    assert.deepEqual(Buffer.from(await open(NAME, seal(NAME, data, key), keys)), data)
  }
})

/** Asks for one page and one picture, as a visitor and signed in, with every stored file changed by `change(name, stored, plain)`. */
async function refusedBecause(change) {
  const site = new Site(makeHandler)
  const { files, plain } = site.export
  const before = site.assets.get
  site.assets.get = p => change(p.slice(PREFIX.length + 1), Buffer.from(files.get(p)), plain.get(p), files)
  const token = await site.signIn()
  const real = console.error
  const said = []
  console.error = (...a) => said.push(a.join(' '))
  try {
    for (const [a, more] of [['/stage/1', { token }], ['/share/1/a.png', { token }], ['/search/titles.json', { token, headers: { 'Accept-Encoding': 'gzip' } }],
      ['/lore', {}], ['/art/unit/1', {}]]) {
      const reply = await site.fetch('GET', a, more)
      const body = await reply.text()
      assert.deepEqual([reply.status, reply.headers.get('Cache-Control'), body], [500, 'no-store', TROUBLE], a)
      for (const secret of [PREFIX, KEY.enc.toString('hex'), fileOf(a, !more.token)]) {
        for (const text of [JSON.stringify([...reply.headers]), ...said]) assert.ok(!text.includes(secret))
      }
    }
    assert.ok(site.assets.reads.length >= 5)
  } finally {
    console.error = real
    site.assets.get = before
  }
}

const flip = at => (name, stored) => { stored[at < 0 ? stored.length + at : at] ^= 1; return stored }
for (const [name, change] of Object.entries({
  'one byte changed in the first letters': flip(0),
  'one byte changed in the format number': flip(3),
  'one byte changed in the key id': flip(4),
  'one byte changed in the nonce': flip(5),
  'one byte changed in the ciphertext': flip(17),
  'one byte changed in the tag': flip(-1),
  'the right file under another name': (name, stored, data) => seal(name === 'p/000.bin' ? 'p/001.bin' : 'p/000.bin', data),
  'the name with the folder in it': (name, stored, data) => seal(`${PREFIX}/${name}`, data),
  'an unknown key id': (name, stored, data) => seal(name, data, OLD),
  'the id of a known key over a file of another': (name, stored, data) => seal(name, data, { ...OLD, id: 1 }),
  'a file under 33 bytes': (name, stored) => stored.subarray(0, 32),
  'an empty file': () => Buffer.alloc(0),
  'a plain pack or picture, no fallback': (name, stored, data) => data,
  'a plain file behind the 5 header bytes': (name, stored, data) => Buffer.concat([stored.subarray(0, 5), data]),
})) test(`refused: ${name}`, () => refusedBecause(change))

for (const [name, secret] of Object.entries({
  'no secret': undefined, 'an empty secret': '', 'no JSON': `1 ${KEY.enc.toString('hex')}`, 'null': 'null', 'a list': '[]', 'no key': '{}',
  'a short key': JSON.stringify({ 1: 'ab'.repeat(31) }), 'a key that is not hex': JSON.stringify({ 1: 'zz'.repeat(32) }),
  'a key that is no text': '{"1":5}', 'id 0': JSON.stringify({ 0: 'ab'.repeat(32) }), 'id 256': JSON.stringify({ 256: 'ab'.repeat(32) }),
  'an id that is no number': JSON.stringify({ x: 'ab'.repeat(32) }), 'one good and one bad key': JSON.stringify({ 1: KEY.enc.toString('hex'), 2: 'ab' }),
})) {
  test(`refused: ${name} in ASSET_KEYS is a 500 for every address, with 0 file reads`, async () => {
    const site = new Site(makeHandler)
    site.env.ASSET_KEYS = secret
    const real = console.error
    const said = []
    console.error = (...a) => said.push(a.join(' '))
    try {
      for (const a of ['/', '/lore', '/stage/1', '/auth/register']) {
        const reply = await site.fetch('GET', a)
        assert.deepEqual([reply.status, reply.headers.get('Cache-Control'), await reply.text()], [500, 'no-store', TROUBLE])
      }
    } finally {
      console.error = real
    }
    assert.deepEqual(site.assets.reads, [])
    assert.ok(said.length === 4 && said.every(line => line === 'failed: Error'))
  })
}

test('a key is imported once for many requests, also when they come at once, and again when the secret changes', async () => {
  const site = new Site(makeHandler)
  const real = crypto.subtle.importKey
  let imports = 0
  crypto.subtle.importKey = function (format, data, algorithm, ...rest) {
    if (algorithm === 'AES-GCM') imports++
    return real.call(this, format, data, algorithm, ...rest)
  }
  try {
    await Promise.all(Array.from({ length: 5 }, () => site.fetch('GET', '/lore')))
    for (let i = 0; i < 20; i++) assert.equal((await site.fetch('GET', '/lore')).status, 200)
    assert.equal(imports, 1)
    site.env.ASSET_KEYS = secretOf(KEY, OLD)
    assert.equal((await site.fetch('GET', '/lore')).status, 200)
    assert.equal(imports, 3)
  } finally {
    crypto.subtle.importKey = real
  }
})
