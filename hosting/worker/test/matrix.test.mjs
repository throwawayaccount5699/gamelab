// Who gets what (WEB-15): the closed addresses, the open ones, and the replies around them, through the real handler. The
// asset store records every read, so "refused" also means that nothing was looked up.
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'
import { gunzipSync } from 'node:zlib'
import worker, { makeHandler } from '../src/index.mjs'
import { find, keyOf } from '../src/packs.mjs'
import { SCRIPT, SIGN_IN } from '../src/signin.mjs'
import { Authenticator, CODE, digestOf, fileOf, HOST, KEY, keyFrom, ORIGIN, pack, PREFIX, seal, secretOf, sha256, Site, tokenIn, unpack, vectors } from './support.mjs'

const make = options => new Site(makeHandler, options)
const bytes = async reply => Buffer.from(await reply.arrayBuffer())
const path = (address, open) => `${PREFIX}/${fileOf(address, open)}`
const LINES = make().export.list
const OPEN = LINES.filter(l => l[0] === 'public').map(l => l[1])
const FULL = LINES.filter(l => l[0] === 'full').map(l => l[1])
/** The stored bytes of an address, read by the tests' own reader. */
const stored = (site, address, open) => {
  const file = site.export.plain.get(path(address, open))
  return address.startsWith('/pic') || /^\/(art|share|stage-card|modes-card)/.test(address) ? file : unpack(file, digestOf(address, open))
}

function headers(reply) {
  assert.equal(reply.headers.get('Content-Security-Policy'), "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
  assert.equal(reply.headers.get('X-Robots-Tag'), 'noindex')
  assert.equal(reply.headers.get('Referrer-Policy'), 'no-referrer')
  assert.equal(reply.headers.get('X-Content-Type-Options'), 'nosniff')
  assert.match(reply.headers.get('Strict-Transport-Security'), /^max-age=\d{8}$/)
  assert.match(reply.headers.get('Cache-Control'), /^(no-store|private, no-store|private, max-age=86400)$/)
  assert.equal(reply.headers.get('Access-Control-Allow-Origin'), null)
}

// One sample of every closed route, known and unknown, and the ways around a path check.
const CLOSED = ['/', '/line/1', '/stage/1', '/stage/1?view=x', '/stage/999', '/modes', '/modes/a/b', '/heroes', '/hero/1', '/hero/1?q=5', '/account',
  '/today', '/upgrades', '/stats', '/synergy', '/guide', '/search', '/search?q=x', '/search/titles.json', '/lore/unlisted',
  '/lore/unlisted/1', '/api/job/0123456789ab', '/share/1/a.png', '/stage-card/0123456789abcdef.webp',
  '/modes-card/a/0123456789abcdef.webp', '/404', '/favicon.ico', '/robots.txt', '/auth', '/auth/', '/auth/login/options',
  '/auth/register/', '/auth/register%2f', '//stage/1', '/stage/1/', '/auth/../account', '/auth/login%2f..%2faccount', '/authx',
  '/%2e%2e/account', '/lore/../account', '/lore/%2e%2e/account', '/lore/archive/../../account', '/lore/', '/lore//', '//lore', '/Lore',
  '/lore/unlisted/', '/lore/%75nlisted', '/lore/archive/', '/lore/archive/a/b', '/lore/archive/a/../../unlisted', '/lore/chapter/x', '/lore/chapter/1/',
  '/lore/line/1x', '/lore/talk/1', '/lore/plot/', '/glossary/', '/glossary/account', '/glossary%2f..%2faccount', '/glossary%0a', '/glossary;/account',
  '/static/', '/static/a/b', '/static/../account', '/art/unit/x', '/art/unit/1/', '/pic/', '/pic/a/b', '/%zz', '/%E9',
  `/${'a'.repeat(8000)}`, `/${PREFIX}/${fileOf('/account', false)}`, `/${fileOf('/account', false)}`, '/p/000.bin',
  `/${'f'.repeat(32)}/p/000.bin`, `/${PREFIX}/${fileOf('/share/1/a.png', false)}`]

test(`closed: ${CLOSED.length} addresses, GET, HEAD and POST: one refusal, 0 reads, 0 queries, no cookie`, async () => {
  const site = make()
  for (const address of CLOSED) {
    for (const [method, status, body] of [['GET', 401, SIGN_IN], ['HEAD', 401, ''], ['POST', 401, '{"error":"Sign in first."}']]) {
      if (method === 'POST' && address === '/auth/login/options') continue // the sign-in itself
      const reply = await site.fetch(method, address, method === 'POST' ? { body: '{}', headers: { Origin: ORIGIN, 'Content-Type': 'application/json' } } : {})
      assert.equal(reply.status, status, `${method} ${address}`)
      assert.equal(await reply.text(), body, `${method} ${address}`)
      assert.deepEqual([...reply.headers].filter(([k]) => k === 'set-cookie' || k === 'location'), [])
      headers(reply)
    }
  }
  assert.deepEqual(site.assets.reads, [])
  assert.equal(site.db.queries, 0)
})

test('closed: the headers too are the same for a known, an unknown and a not public address', async () => {
  const site = make()
  const all = []
  for (const a of ['/stage/1', '/stage/999', '/nothing', '/lore/plot/2', '/lore/plot/999', '/art/unit/2', '/static/stage.js']) {
    all.push(JSON.stringify([...(await site.fetch('GET', a)).headers]))
  }
  assert.equal(new Set(all).size, 1)
})

test('other methods: 405 for every address, with and without a session, 0 reads', async () => {
  const site = make()
  const token = await site.signIn()
  for (const method of ['PUT', 'DELETE', 'PATCH', 'OPTIONS']) {
    for (const address of ['/stage/1', '/stage/999', '/lore', '/auth/register', '/auth/login/verify']) {
      for (const more of [{}, { token }]) {
        const reply = await site.fetch(method, address, more)
        assert.equal(reply.status, 405)
        headers(reply)
      }
    }
  }
  assert.deepEqual(site.assets.reads, [])
})

test(`open: ${OPEN.length} addresses are answered without a session from the public copy, which is all that is read`, async () => {
  const site = make()
  for (const address of OPEN) {
    site.assets.reads = []
    const reply = await site.fetch('GET', address)
    assert.equal(reply.status, 200, address)
    assert.deepEqual(await bytes(reply), stored(site, address, true))
    assert.equal(reply.headers.get('Cache-Control'), /^\/(art|pic)\//.test(address) ? 'private, max-age=86400' : 'no-store')
    headers(reply)
    const head = await site.fetch('HEAD', address)
    assert.deepEqual([head.status, (await bytes(head)).length], [200, 0])
    assert.deepEqual(site.assets.reads, Array(2).fill(path(address, true)))
    assert.equal((await site.fetch('POST', address)).status, 401)
  }
  assert.equal(site.db.queries, 0)
})

test('open by its shape but without a public copy: refused, and only the public name was read', async () => {
  const site = make()
  for (const address of ['/lore/plot/2', '/lore/plot/999', '/lore?x=1', '/glossary?a=%zz', '/static/stage.js', '/art/unit/2', '/pic/other_key', '/art/unit/999']) {
    site.assets.reads = []
    const reply = await site.fetch('GET', address)
    assert.equal(reply.status, 401, address)
    assert.equal(await reply.text(), SIGN_IN)
    assert.deepEqual(site.assets.reads, address.includes('%zz') ? [] : [path(address, true)])
  }
})

test('the second lock alone: no private address is found when it is looked up without a session', async () => {
  const site = make()
  const read = async n => site.export.plain.get(`${PREFIX}/${n}`) ?? null
  const closed = FULL.filter(a => !OPEN.includes(a))
  assert.ok(closed.length > 25)
  for (const a of closed) {
    const address = keyOf(...a.split(/(?=\?)/))
    assert.equal(await find(read, address, true), null, a)
    assert.ok(await find(read, address, false), a)
  }
})

test(`with a session: all ${FULL.length} addresses are the full copy, byte for byte, GET and HEAD`, async () => {
  const site = make()
  const token = await site.signIn()
  for (const [copy, address, type, digest] of LINES) {
    if (copy !== 'full') continue
    site.assets.reads = []
    const reply = await site.fetch('GET', address, { token })
    assert.equal(reply.status, address === '/404' ? 404 : 200, address)
    assert.equal(reply.headers.get('Content-Type'), type)
    assert.equal(sha256(await bytes(reply)), digest, address)
    assert.equal(reply.headers.get('Cache-Control'), type.startsWith('image/') ? 'private, no-store' : 'no-store')
    headers(reply)
    const head = await site.fetch('HEAD', address, { token })
    assert.deepEqual([head.status, (await bytes(head)).length], [reply.status, 0])
    assert.deepEqual(site.assets.reads, Array(2).fill(path(address, false)))
  }
})

test('with a session every address of the contract is looked up under its full digest', async () => {
  const site = make()
  const token = await site.signIn()
  for (const v of vectors.keys) {
    site.assets.reads = []
    await site.fetch('GET', v.address, { token })
    assert.equal(site.assets.reads[0], `${PREFIX}/p/${v.digest.slice(0, 3)}.bin`, v.case)
  }
})

test('with a session: an address that is not in the copy, or has no key, is the page of /404', async () => {
  const site = make()
  const token = await site.signIn()
  for (const a of ['/stage/999', '/stage/1?x=1', '/lore/plot/999', '/art/unit/999', '/%zz', '/x?q=%2', `/${PREFIX}/p/000.bin`]) {
    const reply = await site.fetch('GET', a, { token })
    assert.equal(reply.status, 404, a)
    assert.equal(reply.headers.get('Cache-Control'), 'no-store')
    assert.deepEqual(await bytes(reply), stored(site, '/404', false))
  }
  assert.equal((await site.fetch('POST', '/stage/1', { token })).status, 401)
})

test('/search with any query, also a broken one, is the page of /search, with a session only', async () => {
  const site = make()
  const token = await site.signIn()
  for (const q of ['', '?q=a', '?q=a&kind=b', '?q=%zz']) {
    assert.deepEqual(await bytes(await site.fetch('GET', `/search${q}`, { token })), stored(site, '/search', false))
    assert.equal((await site.fetch('GET', `/search${q}`)).status, 401)
  }
})

test('a large reply goes out as the gzip bytes it is stored as, to a client that takes gzip and has a session', async () => {
  const large = randomBytes(80 * 1024)
  const type = 'application/json; charset=utf-8'
  const both = pack([[digestOf('/search/titles.json', false), type, large], [digestOf('/search', false), type, 'small']])
  const site = make({ get: async p => seal(p.slice(PREFIX.length + 1), both) })
  const token = await site.signIn()
  const get = (a, accept, more = { token }) => site.fetch('GET', a, { ...more, headers: { 'Accept-Encoding': accept } })
  for (const accept of ['gzip', 'gzip, br', 'br, GZIP']) {
    const reply = await get('/search/titles.json', accept)
    assert.deepEqual([reply.status, reply.headers.get('Content-Encoding'), reply.headers.get('Content-Type')], [200, 'gzip', type])
    headers(reply)
    assert.deepEqual(gunzipSync(await bytes(reply)), large)
  }
  for (const [a, accept, want] of [['/search/titles.json', 'br', large], ['/search/titles.json', 'xgzip', large], ['/search', 'gzip', Buffer.from('small')]]) {
    const reply = await get(a, accept)
    assert.equal(reply.headers.get('Content-Encoding'), null)
    assert.deepEqual(await bytes(reply), want)
  }
  const refused = await get('/search/titles.json', 'gzip', {})
  assert.deepEqual([refused.status, await refused.text()], [401, SIGN_IN])
})

test('a missing pack, a damaged header and a failing store are a 500 that is not stored, for both kinds of reader', async () => {
  for (const broken of [undefined, Buffer.from([255, 255, 255, 255]), Buffer.from('\0\0\0\x02{]'), new Error('store')]) {
    const site = make({ get: async p => { if (broken instanceof Error) throw broken; return broken && seal(p.slice(PREFIX.length + 1), broken) } })
    const token = await site.signIn()
    for (const [a, more] of [['/stage/1', { token }], ['/lore', { token }], ['/lore', {}]]) {
      const reply = await quiet(() => site.fetch('GET', a, more))
      assert.deepEqual([reply.status, reply.headers.get('Cache-Control'), await reply.text()], [500, 'no-store', 'error\n'])
      headers(reply)
    }
  }
})

/** Runs `work` with every console method recorded instead of printed. */
const said = []
async function quiet(work) {
  const real = {}
  for (const name of ['log', 'info', 'warn', 'error', 'debug']) {
    real[name] = console[name]
    console[name] = (...args) => said.push(args.map(String).join(' '))
  }
  try {
    return await work()
  } finally {
    Object.assign(console, real)
  }
}

test('hosts: www and http answer 308 to the one address, any other host 403, 0 reads', async () => {
  const site = make()
  const token = await site.signIn()
  for (const base of [`https://www.${HOST}`, `http://${HOST}`, `http://www.${HOST}`]) {
    for (const more of [{}, { token }]) {
      const reply = await site.fetch('GET', '/stage/1?view=x', { base, ...more })
      assert.deepEqual([reply.status, reply.headers.get('Location')], [308, `${ORIGIN}/stage/1?view=x`])
      headers(reply)
    }
    assert.equal((await site.fetch('GET', '//other.example/', { base })).headers.get('Location'), `${ORIGIN}//other.example/`)
  }
  for (const base of ['https://stage-browser.someone.workers.dev', 'https://other.example', `https://${HOST}.other.example`, `https://x.${HOST}`,
    `https://www.www.${HOST}`, `https://${HOST}:8443`, `https://${HOST}.`, 'https://203.0.113.5']) {
    for (const more of [{}, { token }]) {
      for (const a of ['/stage/1', '/lore', '/auth/register']) assert.equal((await site.fetch('GET', a, { base, ...more })).status, 403, base)
    }
    assert.equal((await site.post('/auth/login/options', {}, { base })).status, 403)
  }
  assert.deepEqual(site.assets.reads, [])
})

test('a POST without the right Origin or type is refused before the database is asked', async () => {
  const site = make()
  const good = { Origin: ORIGIN, 'Content-Type': 'application/json' }
  const before = site.db.queries
  for (const path of ['/auth/login/options', '/auth/login/verify', '/auth/register/options', '/auth/register/verify', '/auth/logout']) {
    for (const origin of [undefined, 'null', '', `http://${HOST}`, `https://www.${HOST}`, `${ORIGIN}:8443`, `${ORIGIN}/`, 'https://other.example']) {
      const headers = { ...good, Origin: origin }
      if (origin === undefined) delete headers.Origin
      assert.equal((await site.fetch('POST', path, { body: '{}', headers })).status, 403, String(origin))
    }
    for (const type of ['text/plain', 'application/x-www-form-urlencoded', 'multipart/form-data', 'application/jsonx', '']) {
      assert.equal((await site.fetch('POST', path, { body: '{}', headers: { ...good, 'Content-Type': type } })).status, 415, type)
    }
  }
  assert.equal(site.db.queries, before)
})

test('D1 fails: 503, nothing served or signed in; a visitor without a cookie does not need it', async () => {
  const site = make()
  const token = await site.signIn()
  site.db.fail = true
  await quiet(async () => {
    for (const a of ['/stage/1', '/lore', '/nothing']) {
      const reply = await site.fetch('GET', a, { token })
      assert.deepEqual([reply.status, reply.headers.get('Cache-Control'), await reply.text()], [503, 'no-store', 'unavailable\n'])
      headers(reply)
    }
    for (const p of ['/auth/login/options', '/auth/login/verify', '/auth/register/options', '/auth/register/verify', '/auth/logout']) {
      assert.equal((await site.post(p, {}, { token })).status, 503)
    }
  })
  assert.deepEqual(site.assets.reads, [])
  assert.equal((await site.fetch('GET', '/stage/1')).status, 401)
  assert.equal((await site.fetch('GET', '/lore')).status, 200)
})

test('should the files ever be served without the Worker: nothing is found without the folder name, which no reply gives', async () => {
  const site = make()
  const token = await site.signIn()
  // the store alone, asked for every address as it stands and for every stored file without its folder or in another
  const names = [...site.export.files.keys()]
  assert.ok(names.every(n => /^[0-9a-f]{32}\/(p\/[0-9a-f]{3}\.bin|f\/[0-9a-f]{64})$/.test(n)))
  const inner = names.map(n => n.slice(PREFIX.length + 1))
  for (const a of [...FULL, ...CLOSED].map(a => a.slice(1)).filter(a => !a.startsWith(PREFIX))) assert.equal(site.export.files.has(a), false, a)
  for (const n of inner) for (const guess of [n, `${'0'.repeat(32)}/${n}`, `assets/${n}`]) assert.equal(site.export.files.has(guess), false)
  // every kind of reply, the errors included
  const replies = await quiet(async () => {
    const out = [await site.fetch('PUT', '/stage/1'), await site.fetch('GET', '/stage/1', { base: `https://www.${HOST}` }),
      await site.fetch('GET', '/stage/1', { base: 'https://other.example' }), await site.fetch('GET', '/none', { token }),
      await site.fetch('GET', '/stage/1', { token }), await site.fetch('GET', '/art/unit/1', { token }), await site.fetch('GET', '/'),
      await site.fetch('GET', '/lore'), await site.fetch('GET', '/auth/register'), await site.fetch('GET', '/auth/sign.js'), await site.post('/auth/login/options', {})]
    site.assets.get = async p => { throw new Error(p) }
    out.push(await site.fetch('GET', '/lore'), await site.fetch('GET', '/art/unit/1'), await site.handler(new Request(`${ORIGIN}/`), { ...site.env, SITE_HOST: '' }))
    site.db.fail = true
    out.push(await site.post('/auth/login/options', {}))
    return out
  })
  assert.deepEqual([...new Set(replies.map(r => r.status))].sort(), [200, 308, 401, 403, 404, 405, 500, 503])
  for (const r of replies) assert.ok(!(JSON.stringify([...r.headers]) + await r.text()).includes(PREFIX))
})

test('a Worker without its settings, or with the prefix of a test export, serves nothing', async () => {
  const site = make()
  const url = new Request(`${ORIGIN}/lore`)
  await quiet(async () => {
    for (const wrong of [{ SITE_HOST: undefined }, { SITE_HOST: '' }, { SITE_HOST: '@SITE_HOST@' }, { ASSET_PREFIX: undefined }, { ASSET_PREFIX: '' }, { ASSET_PREFIX: '../x' },
      { ASSET_KEYS: undefined }]) {
      assert.equal((await site.handler(url, { ...site.env, ...wrong })).status, 500)
    }
    assert.equal((await worker.fetch(url, { ...site.env, ASSET_PREFIX: '0'.repeat(32) })).status, 500)
  })
  assert.deepEqual(site.assets.reads, [])
  assert.equal((await worker.fetch(url, site.env)).status, 200)
})

test('no code, challenge, token or key is logged or repeated in a reply', async () => {
  said.length = 0
  const site = make()
  const secrets = [CODE, PREFIX]
  const replies = []
  await quiet(async () => {
    const device = await Authenticator.make()
    const keep = async reply => { replies.push(await reply.text() + JSON.stringify([...reply.headers])); return reply }
    await keep(await site.register(device))
    const signed = await site.login(device)
    const token = tokenIn(signed)
    secrets.push(token, sha256(token))
    replies.push(await signed.text())
    for (const over of [{ flags: 1 }, { client: { origin: `https://${CODE}.example` } }, { rpID: 'x' }, { challenge: token }]) {
      await keep(await site.login(device, over))
    }
    await keep(await site.fetch('GET', '/stage/1', { token }))
    await keep(await site.post('/auth/register/options', { code: CODE }))
    site.db.fail = true
    await keep(await site.post('/auth/login/options', {}, { token }))
    site.assets.get = () => { throw new Error(`${PREFIX} ${token}`) }
    await keep(await site.fetch('GET', '/stage/1', { token }))
  })
  assert.ok(said.length >= 2)
  for (const secret of secrets) for (const text of [...said, ...replies]) assert.ok(!text.includes(secret))
})

test('the sign-in page: fixed, with links to Lore and Glossary, and its files are served to everyone', async () => {
  const site = make()
  const root = await site.fetch('GET', '/')
  const text = await root.text()
  assert.equal(root.status, 401)
  assert.ok(text.includes('href="/lore"') && text.includes('href="/glossary"'))
  for (const [a, type] of [['/auth/register', 'text/html'], ['/auth/sign.js', 'text/javascript'], ['/auth/sign.css', 'text/css']]) {
    const reply = await site.fetch('GET', a)
    assert.equal(reply.status, 200)
    assert.ok(reply.headers.get('Content-Type').startsWith(type))
    headers(reply)
    const html = await reply.text()
    assert.ok(!/ on[a-z]+=|<script>|<style|style=/.test(html) || type !== 'text/html') // the policy allows none of them
  }
  assert.deepEqual(site.assets.reads, [])
})

test("the page's own script registers a device and signs in, against the real handler", async () => {
  const site = make()
  const device = await Authenticator.make()
  site.db.invite(CODE, site.secs + 600)
  const nodes = {}
  for (const id of ['login', 'logout', 'register', 'note']) nodes[id] = { id }
  let token
  let reloads = 0
  const buffer = b => new Uint8Array(b).buffer
  const text = b => Buffer.from(b).toString('base64url')
  // what a browser does between the script and the device: bytes in, bytes out
  const credentials = {
    async create({ publicKey: o }) {
      assert.ok(o.challenge instanceof vm.runInContext('Uint8Array', context))
      const made = device.create({ challenge: text(o.challenge), user: { id: text(o.user.id) } })
      return browser(made)
    },
    async get({ publicKey: o }) { return browser(await device.get({ challenge: text(o.challenge) })) },
  }
  const browser = made => ({ id: made.id, type: made.type, rawId: buffer(Buffer.from(made.rawId, 'base64url')),
    response: Object.fromEntries(Object.entries(made.response).map(([k, v]) => [k, buffer(Buffer.from(v, 'base64url'))])) })
  const context = vm.createContext({ atob, btoa, document: { getElementById: id => nodes[id] }, navigator: { credentials },
    location: { reload() { reloads++ } },
    async fetch(path, { method, headers, body }) {
      assert.equal(method, 'POST')
      const reply = await site.post(path, body, { headers, token })
      token = tokenIn(reply) ?? token
      return reply
    } })
  vm.runInContext(SCRIPT, context)
  const button = {}
  const form = { querySelector: () => button, elements: { code: { value: 'WRONG23456' } } }
  await nodes.register.onsubmit({ preventDefault() {}, target: form })
  assert.equal(nodes.note.textContent, 'This code is not valid. Ask for a new one.')
  form.elements.code.value = CODE
  await nodes.register.onsubmit({ preventDefault() {}, target: form })
  assert.equal(nodes.note.textContent, 'This device is registered.')
  await nodes.login.onclick({ target: button })
  assert.equal(nodes.note.textContent, '')
  assert.equal(reloads, 1)
  assert.equal((await site.fetch('GET', '/stage/1', { token })).status, 200)
  await nodes.logout.onclick({ target: button })
  assert.equal(nodes.note.textContent, 'Signed out.')
  assert.equal((await site.fetch('GET', '/stage/1', { token })).status, 401)
  token = await site.signIn(device)
  site.db.fail = true
  await quiet(() => nodes.logout.onclick({ target: button }))
  assert.match(nodes.note.textContent, /the session could not be deleted on the server and is still valid/)
})

test('the pages keep to the policy of forms and of the base address', async () => {
  const site = make()
  for (const a of ['/', '/auth/register']) {
    const reply = await site.fetch('GET', a)
    assert.match(reply.headers.get('Content-Security-Policy'), /; base-uri 'none'; form-action 'self';/)
    const html = await reply.text()
    assert.ok(!/<base\b|\s(form)?action=/i.test(html)) // the form goes to its own page, if ever without the script
    assert.equal(/<form\b/.test(html), a !== '/')
  }
})

test('the deployment template: the Worker first, no other address, no logs, no real value', () => {
  const text = readFileSync(new URL('../../wrangler.template.jsonc', import.meta.url), 'utf8')
  const doc = JSON.parse(text.replace(/(^|\s)\/\/.*$/gm, ''))
  assert.equal(doc.assets.run_worker_first, true)
  assert.equal(doc.assets.not_found_handling, 'none')
  assert.equal(doc.workers_dev, false)
  assert.equal(doc.preview_urls, false)
  assert.equal(doc.observability.enabled, false)
  assert.deepEqual(doc.vars, { SITE_HOST: '@SITE_HOST@', ASSET_PREFIX: '@ASSET_PREFIX@' })
  assert.deepEqual(doc.routes.map(r => r.pattern), ['@SITE_HOST@', 'www.@SITE_HOST@'])
})
