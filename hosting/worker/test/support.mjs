// What the tests and check.mjs put in the place of Cloudflare and of a browser (WEB-15): a D1 database over node's own
// SQLite running the real schema.sql, an asset store that records every read, a software authenticator, and a small made-up
// export in the format of hosting/vectors.json. Every value is made up; the host is site.example.
import { createCipheriv, createDecipheriv, createHash, createHmac, hkdfSync, webcrypto } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import { gunzipSync, gzipSync } from 'node:zlib'
import { isoBase64URL, isoCBOR } from '@simplewebauthn/server/helpers'

export const HOST = 'site.example'
export const ORIGIN = `https://${HOST}`
export const PREFIX = '0123456789abcdef0123456789abcdef'
export const CODE = 'ABCDE23456'
export const vectors = JSON.parse(readFileSync(new URL('../../vectors.json', import.meta.url), 'utf8'))
const SCHEMA = readFileSync(new URL('../../schema.sql', import.meta.url), 'utf8')

export const sha256 = data => createHash('sha256').update(data).digest('hex')
export const b64 = bytes => isoBase64URL.fromBuffer(new Uint8Array(bytes))
export const unb64 = text => new Uint8Array(isoBase64URL.toBuffer(text))

// --- D1 -------------------------------------------------------------------------------------------------------------

export class D1 {
  constructor() {
    this.db = new DatabaseSync(':memory:')
    this.db.exec(SCHEMA)
    this.queries = 0
    this.fail = false
  }

  prepare(sql) {
    const run = args => {
      this.queries++
      if (this.fail) throw new Error('D1_ERROR: made-up failure')
      return this.db.prepare(sql).all(...args).map(row => ({ ...row }))
    }
    const bound = args => ({
      bind: (...more) => bound(more),
      first: async () => run(args)[0] ?? null,
      all: async () => ({ success: true, results: run(args) }),
      run: async () => ({ success: true, results: run(args) }),
      now: () => ({ success: true, results: run(args) }),
    })
    return bound([])
  }

  async batch(statements) { // one transaction, as D1 does it
    this.db.exec('BEGIN')
    try {
      const out = statements.map(s => s.now())
      this.db.exec('COMMIT')
      return out
    } catch (e) {
      this.db.exec('ROLLBACK')
      throw e
    }
  }

  all(sql, ...args) {
    return this.db.prepare(sql).all(...args)
  }

  /** What `tools.web gate invite` does: the new code replaces the one before it. */
  invite(code, expires) {
    this.db.prepare('INSERT OR REPLACE INTO invites (id, hash, expires, tries) VALUES (1, ?, ?, 0)').run(sha256(code), expires)
  }
}

// --- assets ---------------------------------------------------------------------------------------------------------

export class Assets {
  /** `get(path)`: the bytes of a file below the assets folder, or undefined. */
  constructor(get) {
    this.get = get
    this.reads = []
  }

  async fetch(request) {
    const path = new URL(request.url).pathname.slice(1)
    this.reads.push(path)
    const data = await this.get(path)
    return data === undefined ? new Response('no such file', { status: 404 }) : new Response(data)
  }
}

/** The key text of an address by the rules of vectors.json, written apart from the Worker's. */
export function plainKey(address) {
  const [, path, query] = /^\/([^?#]*)\??([^#]*)/.exec(address)
  const pairs = query.split('&').filter(Boolean)
    .map(p => [p.split('=')[0], p.split('=').slice(1).join('=')].map(x => decodeURIComponent(x.replace(/\+/g, ' '))))
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0)
  return JSON.stringify([path.split('/').map(decodeURIComponent), pairs.sort((a, b) => cmp(a[0], b[0]) || cmp(a[1], b[1]))])
}

export const digestOf = (address, open) => sha256((open ? 'public:' : '') + plainKey(address))
export const isFile = address => vectors.file_segments.includes(address.split('/')[1])
export const fileOf = (address, open) => {
  const digest = digestOf(address, open)
  return isFile(address) ? `f/${digest}` : `p/${digest.slice(0, 3)}.bin`
}

export function pack(entries) { // [[digest, type, body]]
  const header = {}
  const bodies = []
  let at = 0
  for (const [digest, type, body] of entries) {
    const gz = gzipSync(body, { level: 9 })
    header[digest] = [at, gz.length, type]
    bodies.push(gz)
    at += gz.length
  }
  const text = Buffer.from(JSON.stringify(header))
  const length = Buffer.alloc(4)
  length.writeUInt32BE(text.length)
  return Buffer.concat([length, text, ...bodies])
}

export const HTML = 'text/html; charset=utf-8'
const page = text => `<!DOCTYPE html><title>made up</title><p>${text}</p>\n`

// --- the sealed files, written apart from the Worker's reader

const derive = (master, use) => Buffer.from(hkdfSync('sha256', master, Buffer.alloc(0), `stage-browser file v1 ${use}`, 32))
/** {id, enc, nonce} of a master key. */
export const keyFrom = (id, master) => ({ id, enc: derive(master, 'enc'), nonce: derive(master, 'nonce') })
export const KEY = keyFrom(1, Buffer.alloc(32, 7)) // made up
export const secretOf = (...keys) => JSON.stringify(Object.fromEntries(keys.map(k => [k.id, k.enc.toString('hex')])))

export function seal(name, plain, key = KEY) {
  const head = Buffer.from([0x53, 0x42, 0x45, 1, key.id])
  const bound = Buffer.concat([head, Buffer.from(name)])
  const size = Buffer.alloc(2)
  size.writeUInt16BE(bound.length)
  const nonce = createHmac('sha256', key.nonce).update(size).update(bound).update(plain).digest().subarray(0, 12)
  const c = createCipheriv('aes-256-gcm', key.enc, nonce).setAAD(bound)
  return Buffer.concat([head, nonce, c.update(plain), c.final(), c.getAuthTag()])
}

/** The plain bytes, or null when the file does not open with this key. */
export function unseal(name, stored, enc) {
  try {
    const d = createDecipheriv('aes-256-gcm', enc, stored.subarray(5, 17), { authTagLength: 16 })
      .setAAD(Buffer.concat([stored.subarray(0, 5), Buffer.from(name)])).setAuthTag(stored.subarray(-16))
    return Buffer.concat([d.update(stored.subarray(17, -16)), d.final()])
  } catch {
    return null
  }
}

/** A made-up export: one address of every route, public copies of the open ones. {files, plain, list}: sealed files by path
    below the assets folder, the same before sealing, list as `[copy, address, type, sha256]`, the lines of addresses.jsonl. */
export function madeUpExport(prefix = PREFIX) {
  const items = []
  const add = (copy, address, type, body) => items.push({ copy, address, type, body: Buffer.from(body) })
  for (const a of ['/', '/line/1', '/stage/1', '/stage/1?view=x', '/modes', '/modes/a/b', '/heroes', '/heroes?job=1', '/account',
    '/today', '/upgrades', '/stats', '/synergy', '/guide', '/search', '/lore/unlisted', '/lore/unlisted/1', '/hero/1', '/404']) {
    add('full', a, HTML, page(`private ${a}`))
  }
  add('full', '/search/titles.json', 'application/json; charset=utf-8', '[["made up","/stage/1"]]')
  const open = ['/glossary', '/lore', '/lore?g=f', '/lore/archive', '/lore/archive/a%2Fb%20%C3%A9', '/lore/cases', '/lore/story',
    '/lore/chapter/1', '/lore/line/1', '/lore/talk/1/a', '/lore/talk/1/a?g=m&page=2', '/lore/plot/1']
  for (const a of open) {
    add('full', a, HTML, page(`full ${a}`))
    add('public', a, HTML, page(`open ${a}`))
  }
  add('full', '/lore/plot/2', HTML, page('private plot')) // an open shape without a public copy
  for (const copy of ['full', 'public']) add(copy, '/static/ui.css', 'text/css; charset=utf-8', 'body { color: #eee }\n')
  add('full', '/static/stage.js', 'text/javascript; charset=utf-8', '"private";\n')
  for (const copy of ['full', 'public']) add(copy, '/static/face.woff2', 'font/woff2', 'made-up font')
  const picture = (copy, a) => add(copy, a, a.endsWith('.webp') ? 'image/webp' : 'image/png', `picture ${a}`)
  for (const a of ['/art/unit/1', '/pic/some_key']) for (const copy of ['full', 'public']) picture(copy, a)
  for (const a of ['/art/unit/2', '/art/scene/shore.webp', '/pic/other_key', '/share/1/a.png', '/stage-card/0123456789abcdef.webp',
    '/modes-card/a/0123456789abcdef.webp']) picture('full', a)

  const files = new Map()
  const packs = new Map()
  for (const { copy, address, type, body } of items) {
    const digest = digestOf(address, copy === 'public')
    if (isFile(address)) files.set(`${prefix}/f/${digest}`, body)
    else packs.set(digest.slice(0, 3), [...(packs.get(digest.slice(0, 3)) ?? []), [digest, type, body]])
  }
  for (let i = 0; i < 4096; i++) {
    const name = i.toString(16).padStart(3, '0')
    files.set(`${prefix}/p/${name}.bin`, pack(packs.get(name) ?? []))
  }
  const plain = new Map(files)
  for (const [path, data] of plain) files.set(path, seal(path.slice(prefix.length + 1), data))
  return { files, plain, list: items.map(i => [i.copy, i.address, i.type, sha256(i.body)]) }
}

export const unpack = (bytes, digest) => { // the reader of the tests, apart from the Worker's
  const n = bytes.readUInt32BE(0)
  const [offset, length] = JSON.parse(bytes.subarray(4, 4 + n))[digest]
  return gunzipSync(bytes.subarray(4 + n + offset, 4 + n + offset + length))
}

// --- a software authenticator ---------------------------------------------------------------------------------------

const ALG = {
  ES256: { make: { name: 'ECDSA', namedCurve: 'P-256' }, sign: { name: 'ECDSA', hash: 'SHA-256' } },
  RS256: { make: { name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' },
    sign: { name: 'RSASSA-PKCS1-v1_5' } },
}

function derInteger(bytes) {
  let b = Buffer.from(bytes)
  while (b.length > 1 && b[0] === 0 && b[1] < 128) b = b.subarray(1)
  if (b[0] >= 128) b = Buffer.concat([Buffer.from([0]), b])
  return Buffer.concat([Buffer.from([2, b.length]), b])
}

export class Authenticator {
  static async make(alg = 'ES256', counting = false) {
    const me = new Authenticator()
    me.alg = alg
    me.counting = counting // false: the sign count stays 0, as platform passkeys do it
    me.count = 0
    me.id = webcrypto.getRandomValues(new Uint8Array(16))
    me.keys = await webcrypto.subtle.generateKey(ALG[alg].make, true, ['sign', 'verify'])
    const jwk = await webcrypto.subtle.exportKey('jwk', me.keys.publicKey)
    me.cose = isoCBOR.encode(new Map(alg === 'ES256'
      ? [[1, 2], [3, -7], [-1, 1], [-2, unb64(jwk.x)], [-3, unb64(jwk.y)]]
      : [[1, 3], [3, -257], [-1, unb64(jwk.n)], [-2, unb64(jwk.e)]]))
    return me
  }

  clientData(type, challenge, over = {}) {
    return Buffer.from(JSON.stringify({ type, challenge, origin: ORIGIN, crossOrigin: false, ...over }))
  }

  authData({ rpID = HOST, flags = 0x05, count = this.count }, attested) {
    const tail = attested
      ? [Buffer.alloc(16), Buffer.from([0, this.id.length]), Buffer.from(this.id), Buffer.from(this.cose)] : []
    const n = Buffer.alloc(4)
    n.writeUInt32BE(count)
    return Buffer.concat([createHash('sha256').update(rpID).digest(), Buffer.from([flags | (attested ? 0x40 : 0)]), n, ...tail])
  }

  /** The reply of navigator.credentials.create() as JSON. `over`: what a test changes. */
  create(options, over = {}) {
    this.user = options.user.id
    const authData = this.authData(over, true)
    const attestation = over.attestation ?? new Map([['fmt', 'none'], ['attStmt', new Map()], ['authData', new Uint8Array(authData)]])
    return {
      id: b64(this.id), rawId: b64(this.id), type: 'public-key',
      response: {
        clientDataJSON: b64(this.clientData('webauthn.create', over.challenge ?? options.challenge, over.client)),
        attestationObject: b64(isoCBOR.encode(attestation)),
      },
    }
  }

  async sign(data) {
    const raw = Buffer.from(await webcrypto.subtle.sign(ALG[this.alg].sign, this.keys.privateKey, data))
    if (this.alg === 'RS256') return raw
    const body = Buffer.concat([derInteger(raw.subarray(0, 32)), derInteger(raw.subarray(32))])
    return Buffer.concat([Buffer.from([0x30, body.length]), body])
  }

  /** The reply of navigator.credentials.get() as JSON. */
  async get(options, over = {}) {
    if (this.counting) this.count++
    const authData = this.authData(over, false)
    const client = this.clientData('webauthn.get', over.challenge ?? options.challenge, over.client)
    const signature = await this.sign(Buffer.concat([authData, createHash('sha256').update(client).digest()]))
    return {
      id: b64(this.id), rawId: b64(this.id), type: 'public-key',
      response: { clientDataJSON: b64(client), authenticatorData: b64(authData), signature: b64(signature), userHandle: over.user ?? this.user },
    }
  }
}

// --- the site as a client sees it -------------------------------------------------------------------------------------

/** The real handler with a clock of its own. `get(path)`: the assets; without it, the made-up export. */
export class Site {
  constructor(makeHandler, { get, prefix = PREFIX, secret = secretOf(KEY) } = {}) {
    if (!get) {
      this.export = madeUpExport(prefix)
      get = path => this.export.files.get(path)
    }
    this.time = Date.UTC(2030, 0, 1)
    this.db = new D1()
    this.assets = new Assets(get)
    this.env = { SITE_HOST: HOST, ASSET_PREFIX: prefix, ASSET_KEYS: secret, DB: this.db, ASSETS: this.assets }
    this.handler = makeHandler({ now: () => this.time })
    this.client = 0
  }

  get secs() { return this.time / 1000 }

  wait(seconds) { this.time += seconds * 1000 }

  fetch(method, address, { token, headers = {}, body, base = ORIGIN } = {}) {
    const all = { ...(token ? { Cookie: `__Host-sb=${token}` } : {}), ...headers }
    return this.handler(new Request(base + address, { method, headers: all, body }), this.env)
  }

  /** A sign-in POST as our page sends it, from a new client address each time unless `headers` names one. */
  post(path, doc, { headers = {}, ...more } = {}) {
    this.client++
    const from = `198.51.100.${this.client % 250}`
    return this.fetch('POST', path, { body: typeof doc === 'string' ? doc : JSON.stringify(doc), ...more,
      headers: { Origin: ORIGIN, 'Content-Type': 'application/json', 'CF-Connecting-IP': from, ...headers } })
  }

  async options(kind, body = {}) {
    const reply = await this.post(`/auth/${kind}/options`, body)
    if (reply.status !== 200) throw new Error(`${kind} options: ${reply.status}`)
    return reply.json()
  }

  async register(device, over) {
    this.db.invite(CODE, this.secs + 600)
    return this.post('/auth/register/verify', { credential: device.create(await this.options('register', { code: CODE }), over) })
  }

  async login(device, over) {
    return this.post('/auth/login/verify', { credential: await device.get(await this.options('login'), over) })
  }

  /** The token of a new session of a new device. */
  async signIn(device) {
    if (!device) {
      device = await Authenticator.make()
      if ((await this.register(device)).status !== 200) throw new Error('registration refused')
    }
    const token = tokenIn(await this.login(device))
    if (!token) throw new Error('sign-in refused')
    return token
  }
}

export const tokenIn = reply => /^__Host-sb=([A-Za-z0-9_-]{43}); Path=\/; Max-Age=2592000; Secure; HttpOnly; SameSite=Lax$/
  .exec(reply.headers.get('Set-Cookie') ?? '')?.[1]
