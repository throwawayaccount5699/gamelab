// The pages of the gate (WEB-15): "This device", which only a session opens, and what the page script says and does in each
// case, run over the real pages against the real handler. The browser's part is a stand-in built from the page's own HTML.
import assert from 'node:assert/strict'
import test from 'node:test'
import vm from 'node:vm'
import { SESSION_SECS } from '../src/gate.mjs'
import { makeHandler } from '../src/index.mjs'
import { DEVICE, REGISTER, SCRIPT, SIGN_IN, STYLE, TROUBLE } from '../src/signin.mjs'
import { Authenticator, CODE, HOST, Site, tokenIn, vectors } from './support.mjs'

const make = () => new Site(makeHandler)
/** Runs `work` without what the handler logs of a failing database. */
async function quiet(work) {
  const real = console.error
  console.error = () => {}
  try { return await work() } finally { console.error = real }
}

test('/auth/device without a session: the bytes, headers, reads and queries of any closed address', async () => {
  const site = make()
  const seen = async (method, address, more) => {
    const queries = site.db.queries
    site.assets.reads = []
    const reply = await site.fetch(method, address, more)
    return { status: reply.status, headers: [...reply.headers], body: await reply.text(), queries: site.db.queries - queries, reads: site.assets.reads }
  }
  const token = await site.signIn()
  site.wait(SESSION_SECS) // the session is over
  for (const more of [{}, { token }, { token: 'A'.repeat(43) }, { token: 'x' }, { headers: { Cookie: `__Host-sb=${token}; __Host-sb=${token}` } }]) {
    for (const method of ['GET', 'HEAD']) {
      const closed = await seen(method, '/no-such-page', more)
      assert.deepEqual([closed.status, closed.body, closed.reads], [401, method === 'GET' ? SIGN_IN : '', []])
      for (const a of ['/auth/device', '/auth/device?x=1', '/auth/device/']) assert.deepEqual(await seen(method, a, more), closed, a)
    }
  }
  const post = await site.fetch('POST', '/auth/device', { body: '{}' })
  assert.deepEqual([post.status, await post.text()], [401, '{"error":"Sign in first."}'])
})

test('/auth/device with a session: the page that signs out, never stored; without the database it is a 503', async () => {
  const site = make()
  const token = await site.signIn()
  const reply = await site.fetch('GET', vectors.special.device, { token })
  assert.deepEqual([reply.status, reply.headers.get('Cache-Control'), await reply.text()], [200, 'no-store', DEVICE])
  assert.deepEqual([(await site.fetch('HEAD', '/auth/device', { token })).status, site.assets.reads], [200, []])
  assert.equal((await site.fetch('GET', '/auth/device/', { token })).headers.get('Location'), 'https://' + HOST + '/auth/device')
  site.wait(120) // past the minute that a session is remembered
  site.db.fail = true
  await quiet(async () => {
    assert.equal((await site.fetch('GET', '/auth/device', { token })).status, 503)
    const register = await site.fetch('GET', '/auth/register', { token }) // so signing out is there too
    assert.deepEqual([register.status, await register.text()], [200, REGISTER])
  })
})

test('the pages: buttons off and a sentence until the script runs, and each leads on', () => {
  for (const html of [SIGN_IN, REGISTER, DEVICE]) {
    for (const [button] of html.matchAll(/<button\b[^>]*>/g)) assert.match(button, / disabled=""/) // so no code reaches the address bar
    assert.match(html, /<p id="note" role="status">The buttons on this page need its script, which has not run\./)
    assert.match(html, /<p id="error" role="alert"><\/p>/)
    assert.ok(!/ on[a-z]+=|<script>|<style|style=|[0-9a-f]{32}/.test(html))
  }
  assert.match(SIGN_IN, /private or does not exist/)
  for (const to of ['/auth/register', '/lore', '/glossary']) assert.ok(SIGN_IN.includes(`href="${to}"`), to)
  assert.ok(!SIGN_IN.includes('/auth/device')) // a visitor has no use for it
  assert.ok(DEVICE.includes(`at most ${SESSION_SECS / 86400} days`))
  assert.match(STYLE, /min-height: 44px/)
})

const bytesOf = text => new Uint8Array(Buffer.from(text, 'base64url')).buffer
const textOf = data => Buffer.from(data).toString('base64url')
const asBrowser = made => ({ id: made.id, type: made.type, rawId: bytesOf(made.rawId),
  response: Object.fromEntries(Object.entries(made.response).map(([k, v]) => [k, bytesOf(v)])) })
const named = name => new DOMException('the words of the browser', name)

/** `html` in a stand-in browser with `device`; `went`: where the script sent it. `over`: what a test changes. */
function open(site, html, device, { token, ...over } = {}) {
  const page = { nodes: {}, went: [], focus: 'code', notes: [], posts: [], token }
  for (const [tag, name, id] of html.matchAll(/<(\w+)\b[^>]*? id="(\w+)"[^>]*>/g)) {
    const node = { id, tag: name, disabled: / disabled=""/.test(tag), hidden: / hidden=""/.test(tag), attributes: {}, value: '',
      textContent: html.slice(html.indexOf(tag) + tag.length).split('<')[0],
      setAttribute(k, v) { this.attributes[k] = v }, removeAttribute(k) { delete this.attributes[k] },
      focus() { page.focus = id },
      querySelector: () => ({ focus() { page.focus = `in ${id}` } }) }
    page.nodes[id] = node
  }
  const submit = { tag: 'button', disabled: true, focus() { page.focus = 'submit' } }
  if (page.nodes.register) page.nodes.register.querySelector = () => submit
  page.buttons = [...Object.values(page.nodes).filter(n => n.tag === 'button'), ...(page.nodes.register ? [submit] : [])]
  let text = ''
  if (page.nodes.note) Object.defineProperty(page.nodes.note, 'textContent', { get: () => text, set(t) { text = t; page.notes.push(t) } })
  const credentials = {
    create: async ({ publicKey: o }) => asBrowser(device.create({ challenge: textOf(o.challenge), user: { id: textOf(o.user.id) } })),
    get: async ({ publicKey: o }) => asBrowser(await device.get({ challenge: textOf(o.challenge) })),
    ...over.credentials,
  }
  const context = vm.createContext({ atob, btoa, PublicKeyCredential: class {}, navigator: { credentials },
    document: { getElementById: id => page.nodes[id] ?? null, querySelectorAll: () => page.buttons },
    location: { search: '?next=https://other.example/', hash: '#https://other.example/', reload() { page.went.push('reload') }, assign(to) { page.went.push(to) } },
    async fetch(path, { method, headers, body }) {
      assert.equal(method, 'POST')
      page.posts.push(path)
      assert.ok(page.buttons.every(b => b.disabled)) // nothing can be pressed while it waits
      const reply = await (over.fetch?.(path) ?? site.post(path, body, { headers, token: page.token }))
      page.token = tokenIn(reply) ?? page.token
      return reply
    }, ...over.globals })
  vm.runInContext(SCRIPT, context)
  page.press = id => page.nodes[id].onclick({ target: page.nodes[id] })
  page.enter = code => {
    page.nodes.code.value = code
    return page.nodes.register.onsubmit({ preventDefault() {}, target: page.nodes.register })
  }
  page.error = () => page.nodes.error.textContent
  return page
}

const KEEPS = ' If this keeps happening, add this device with a new code.'

test('a new device: a wrong code, the right one, "Sign in now" on the same page, and then /', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  const page = open(site, REGISTER, await Authenticator.make())
  assert.ok(page.buttons.every(b => !b.disabled))
  assert.equal(page.nodes.note.textContent, '')
  await page.enter('WRONG23456')
  assert.equal(page.error(), 'This code is not valid. Ask for a new one. Check the letters first. A code lasts 10 minutes and works once.')
  assert.deepEqual([page.nodes.code.attributes['aria-invalid'], page.focus], ['true', 'code'])
  await page.enter(CODE)
  assert.deepEqual([page.nodes.note.textContent, page.error(), page.nodes.code.attributes], ['This device is registered.', '', {}])
  assert.deepEqual([page.nodes.register.hidden, page.nodes.done.hidden, page.nodes.code.value, page.focus], [true, false, '', 'in done'])
  assert.equal(page.token, undefined) // registering gives no session
  await page.press('login')
  assert.deepEqual([page.went, page.nodes.note.textContent, page.error()], [['/'], 'Signed in', ''])
  assert.ok(page.notes.includes('Waiting for your passkey'))
  assert.equal((await site.fetch('GET', '/stage/1', { token: page.token })).status, 200)
})

test('signing in at a closed address loads that address again', async () => {
  const site = make()
  const device = await Authenticator.make()
  await site.register(device)
  const page = open(site, SIGN_IN, device)
  await page.press('login')
  assert.deepEqual([page.went, page.nodes.note.textContent, page.error()], [['reload'], 'Signed in', ''])
})

test('every refused passkey gets the same words, which lead to a new code: they do not say whether it is known', async () => {
  const site = make()
  const known = await Authenticator.make()
  await site.register(known)
  const stranger = await Authenticator.make()
  stranger.user = known.user
  const signs = (device, over) => open(site, SIGN_IN, device, { credentials: { get: async ({ publicKey: o }) => asBrowser(await device.get({ challenge: textOf(o.challenge) }, over)) } })
  for (const page of [signs(stranger), signs(known, { flags: 1 }), signs(known, { client: { origin: 'https://other.example' } })]) {
    await page.press('login')
    assert.equal(page.error(), `The passkey was not accepted. Try again.${KEEPS}`)
    assert.deepEqual([page.went, page.focus, page.nodes.login.disabled], [[], 'login', false])
  }
})

test('each other failure has its own sentence, never the words of the browser', async () => {
  const site = make()
  const device = await Authenticator.make()
  await site.register(device)
  const fails = name => ({ credentials: { create: async () => { throw named(name) }, get: async () => { throw named(name) } } })
  const NOT_USED = 'The passkey was not used. Try again, or add this device with a code.'
  const AWAY = 'The site is not answering. Try again later.'
  const answer = (status, body) => ({ fetch: async () => new Response(body, { status }) })
  for (const [over, want] of [
    [fails('NotAllowedError'), NOT_USED],
    [fails('SecurityError'), 'That did not work. Try again.'],
    [{ credentials: { get: async () => null, create: async () => null } }, 'That did not work. Try again.'],
    [{ globals: { navigator: {} } }, 'This browser cannot use passkeys. Open the site in another one.'],
    [{ globals: { PublicKeyCredential: undefined } }, 'This browser cannot use passkeys. Open the site in another one.'],
    [{ fetch: async () => { throw new TypeError('Failed to fetch') } }, 'There is no connection. Check it and try again.'],
    [answer(503, 'unavailable\n'), AWAY], [answer(500, 'error\n'), AWAY], [answer(200, '<p>a page of the network</p>'), AWAY],
    [answer(429, '{"error":"Too many tries. Wait a minute."}'), 'Too many tries. Wait a minute.'],
  ]) {
    site.db.invite(CODE, site.secs + 600)
    const signIn = open(site, SIGN_IN, device, over)
    await signIn.press('login')
    const register = open(site, REGISTER, await Authenticator.make(), over)
    await register.enter(CODE)
    for (const page of [signIn, register]) {
      assert.deepEqual([page.error(), page.nodes.note.textContent, page.went], [want, '', []])
      assert.ok(page.buttons.every(b => !b.disabled))
    }
    assert.deepEqual([signIn.focus, register.focus, register.nodes.register.hidden, register.nodes.code.attributes], ['login', 'submit', false, {}])
    if (over.globals) assert.deepEqual([...signIn.posts, ...register.posts], []) // the code is not tried in vain
  }
})

test('a device that holds a passkey of the site already is led to the sign-in', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  const page = open(site, REGISTER, await Authenticator.make(), { credentials: { create: async () => { throw named('InvalidStateError') } } })
  await page.enter(CODE)
  assert.deepEqual([page.nodes.note.textContent, page.error(), page.nodes.register.hidden, page.nodes.done.hidden],
    ['This device is registered already.', '', true, false])
})

test('signing out: on "This device" and, for an outage, on the page for a code', async () => {
  const site = make()
  const device = await Authenticator.make()
  await site.register(device)
  for (const html of [DEVICE, REGISTER]) {
    const page = open(site, html, device, { token: await site.signIn(device) })
    const form = page.nodes.register
    await page.press('logout')
    assert.deepEqual([page.nodes.note.textContent, page.error()], ['Signed out.', ''])
    assert.equal((await site.fetch('GET', '/stage/1', { token: page.token })).status, 401)
    if (form) assert.deepEqual([form.hidden, page.nodes.done.hidden], [false, true])
    else assert.deepEqual([page.nodes.signed.hidden, page.nodes.done.hidden, page.focus], [true, false, 'in done'])

    const later = open(site, html, device, { token: await site.signIn(device) })
    site.db.fail = true
    await quiet(() => later.press('logout'))
    site.db.fail = false
    assert.match(later.error(), /^This device is signed out, but the session could not be deleted on the server and is still valid/)
    if (!form) assert.deepEqual([later.nodes.signed.hidden, later.nodes.done.hidden], [true, false]) // the cookie is gone all the same

    const offline = open(site, html, device, { fetch: async () => { throw new TypeError('Failed to fetch') } })
    await offline.press('logout')
    assert.equal(offline.error(), 'There is no connection. Check it and try again.')
    if (!form) assert.deepEqual([offline.nodes.signed.hidden, offline.nodes.done.hidden], [false, true])
  }
  assert.ok(DEVICE.includes('href="/lore"'))
})
