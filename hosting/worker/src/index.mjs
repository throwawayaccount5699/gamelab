// The Worker in front of the hosted copy of the stage browser (WEB-15). It runs before every file (`run_worker_first`), and
// it refuses by default: the copy shows private account data on the open internet.
//
// The order is the rule: host, method, the sign-in addresses, the session, and only then one read of the stored copy.
// /auth/device, the page that signs out, comes after the session and is on no list: without one it is a closed address.
// Two locks stand between a request without a session and a private page, and either one alone holds:
//   1. The open list below, exact patterns over the raw path. An address outside it is refused before any read.
//   2. The key. Without a session an address is only ever looked up as a public copy (its digest is taken over `public:` and
//      the key), which the export writes for the open pages alone. A private address has none, so it is not found even if the
//      list were wrong, and nothing falls back to the ordinary key.
// Pictures and static files are on the list by their shape, because pages of both kinds use the same routes: which of them are
// public is known only to the export. So a request for a private picture costs one read of a public name that does not exist,
// and gets the refusal of every closed address. The routes of result pictures (/share, /modes-card, /stage-card) are closed.
//
// The refusal is one fixed page, whatever was asked for: it does not tell whether an address exists.
import { open, readKeys } from './cipher.mjs'
import { COOKIE, makeGate, readBody, Refused, SESSION_SECS, tokenOf, Unavailable } from './gate.mjs'
import { find, isPicture, keyOf } from './packs.mjs'
import { DEVICE, REGISTER, SCRIPT, SIGN_IN, STYLE, TROUBLE } from './signin.mjs'

/** What may be read without a session, if it has a public copy. The first ten are `public_pages` of hosting/vectors.json. */
export const OPEN = ['/glossary', '/lore', '/lore/archive', '/lore/archive/[^/]+', '/lore/cases', '/lore/story', '/lore/chapter/[0-9]+',
  '/lore/line/[0-9]+', '/lore/talk/[0-9]+/[^/]+', '/lore/plot/[0-9]+',
  '/static/[^/]+', '/art/[^/]+/[0-9]+', '/pic/[^/]+']
const OPEN_PATH = new RegExp(`^(?:${OPEN.join('|')})$`)

const HTML = 'text/html; charset=utf-8'
const JSON_TYPE = 'application/json; charset=utf-8'
const SIGN_PAGES = new Map([['/auth/register', [REGISTER, HTML]], ['/auth/sign.js', [SCRIPT, 'text/javascript; charset=utf-8']],
  ['/auth/sign.css', [STYLE, 'text/css; charset=utf-8']]])

const HEADERS = {
  'Content-Security-Policy': "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
  'Referrer-Policy': 'no-referrer',
  'Strict-Transport-Security': 'max-age=31536000',
  'X-Content-Type-Options': 'nosniff',
  'X-Robots-Tag': 'noindex',
}

const parts = (status, type, more = {}) => ({ status, headers: { ...HEADERS, 'Cache-Control': 'no-store', 'Content-Type': type, ...more } })
const send = (status, body, type, more) => new Response(body, parts(status, type, more))
const json = (status, doc, more) => send(status, JSON.stringify(doc), JSON_TYPE, more)
const text = (status, line, more) => send(status, `${line}\n`, 'text/plain; charset=utf-8', more)
const refusal = () => send(401, SIGN_IN, HTML)
const cookie = (token, age) => ({ 'Set-Cookie': `${COOKIE}=${token}; Path=/; Max-Age=${age}; Secure; HttpOnly; SameSite=Lax` })

/** The sign-in requests: with /auth/logout the only POSTs there are. */
const POSTS = {
  '/auth/register/options': async (gate, db, body) => json(200, await gate.registerOptions(db, body)),
  '/auth/register/verify': async (gate, db, body) => {
    await gate.registerVerify(db, body)
    return json(200, { ok: true })
  },
  '/auth/login/options': async (gate, db) => json(200, await gate.loginOptions(db)),
  '/auth/login/verify': async (gate, db, body) => json(200, { ok: true }, cookie(await gate.loginVerify(db, body), SESSION_SECS)),
}

/** Signing out. It is never counted against the limit, and the device forgets its cookie and its cached pages whatever becomes
    of the session on the server; the reply says so when that one could not be deleted. */
async function logout(env, gate, cookies) {
  const forget = { ...cookie('', 0), 'Clear-Site-Data': '"cache"' }
  const token = tokenOf(cookies)
  try {
    if (!token && (cookies ?? '').includes(`${COOKIE}=`)) throw new Error('no one session is named')
    await gate.logout(env.DB, token)
    return json(200, { ok: true }, forget)
  } catch {
    console.error('a session was not deleted')
    return json(503, { error: 'This device is signed out, but the session could not be deleted on the server and is still valid ' +
      'there. End all sessions from the computer that publishes the site.' }, forget)
  }
}

async function post(request, env, gate, host, path) {
  if (path !== '/auth/logout' && !Object.hasOwn(POSTS, path)) return json(401, { error: 'Sign in first.' })
  // a page of another site can neither set this type without a preflight, which is refused, nor hide its origin
  if (request.headers.get('Origin') !== `https://${host}`) return json(403, { error: 'The request came from another page.' })
  if ((request.headers.get('Content-Type') ?? '').split(';')[0].trim().toLowerCase() !== 'application/json') {
    return json(415, { error: 'The request was not understood.' })
  }
  if (path === '/auth/logout') return logout(env, gate, request.headers.get('Cookie'))
  await gate.limit(env.DB, request.headers.get('CF-Connecting-IP'))
  return POSTS[path](gate, env.DB, await readBody(request))
}

/** The address that `path` looks like a slip of: a slash too many at its end, or a capital letter in its first part. Else null. */
function meant(path) {
  let end = path.length
  while (end > 1 && path[end - 1] === '/') end--
  if (end < path.length) return path.slice(0, end)
  const first = path.split('/')[1] // the names below it may have capitals: /lore/archive/Abc1_2
  return /[A-Z]/.test(first) ? `/${first.toLowerCase()}${path.slice(first.length + 1)}` : null
}

async function page(env, keys, url, signedIn, gzip) {
  const read = async name => { // the only read there is: nothing is used that did not open
    const file = await env.ASSETS.fetch(new Request(`https://assets.invalid/${env.ASSET_PREFIX}/${name}`))
    if (file.status === 404) return null
    if (file.status !== 200) throw new Error('asset store')
    return open(name, new Uint8Array(await file.arrayBuffer()), keys)
  }
  if (!signedIn && !OPEN_PATH.test(url.pathname)) return refusal() // lock 1
  const missing = keyOf('/404')
  // the search page reads its query itself
  const address = keyOf(url.pathname, url.pathname === '/search' ? '' : url.search)
  const found = address && await find(read, address, !signedIn, gzip) // lock 2: `!signedIn`
  if (!found && !signedIn) return refusal()
  const slip = found ? null : meant(url.pathname)
  if (slip) return text(308, 'moved', { Location: `${url.origin}${slip}${url.search}` })
  if (!found || address.key === missing.key) {
    const none = found || await find(read, missing, false)
    return none ? send(404, none.body, none.type) : text(404, 'No such page.')
  }
  // The fonts and the scenery are the same on every page and tell nothing of the account, so the browser keeps them for a day; signing
  // out clears them. Another picture stays only when it is of the public copy: one read with a session may be private.
  const stays = found.type === 'font/woff2' || url.pathname.startsWith('/art/scene/') || (!signedIn && isPicture(address.segments))
  const caching = stays ? { 'Cache-Control': 'private, max-age=86400' } : isPicture(address.segments) ? { 'Cache-Control': 'private, no-store' } : {}
  if (found.gzip) { // `manual`: the body is packed already
    return new Response(found.body, { ...parts(200, found.type, { 'Content-Encoding': 'gzip', ...caching }), encodeBody: 'manual' })
  }
  return send(200, found.body, found.type, caching)
}

async function answer(request, env, keys, gate, host) {
  const url = new URL(request.url)
  const canonical = url.host === host
  if (!canonical && url.host !== `www.${host}`) return text(403, 'forbidden host')
  if (!canonical || url.protocol !== 'https:') {
    return text(308, 'moved', { Location: `https://${host}${url.pathname}${url.search}` })
  }
  if (request.method === 'POST') return post(request, env, gate, host, url.pathname)
  if (request.method !== 'GET' && request.method !== 'HEAD') return text(405, 'method not allowed', { Allow: 'GET, HEAD' })
  if (SIGN_PAGES.has(url.pathname)) return send(200, ...SIGN_PAGES.get(url.pathname))
  const gzip = /(^|,)\s*gzip\s*(,|$)/i.test(request.headers.get('Accept-Encoding') ?? '')
  const signedIn = await gate.session(env.DB, tokenOf(request.headers.get('Cookie')))
  if (signedIn && url.pathname === '/auth/device') return send(200, DEVICE, HTML)
  return page(env, keys, url, signedIn, gzip)
}

/** The Worker's `fetch(request, env)`. `now`: a clock in milliseconds, for the tests. */
export function makeHandler({ now = Date.now } = {}) {
  let gate
  let secret // the text the keys were read from: they are imported once for as long as it stays the same
  let keys
  return async (request, env) => {
    let reply
    try {
      const host = env.SITE_HOST
      if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(host) || !/^[0-9a-f]{32}$/.test(env.ASSET_PREFIX)) throw new Error('configuration')
      if (keys === undefined || secret !== env.ASSET_KEYS) [secret, keys] = [env.ASSET_KEYS, readKeys(env.ASSET_KEYS)]
      const opened = await keys
      gate ??= makeGate(host, now)
      reply = await answer(request, env, opened, gate, host)
    } catch (e) {
      if (e instanceof Refused) reply = json(e.status, { error: e.message })
      else {
        // the kind only: a message can quote what the client sent
        console.error(e instanceof Unavailable ? 'the database did not answer' : `failed: ${e?.name}`)
        const status = e instanceof Unavailable ? 503 : 500
        reply = request.method === 'POST' ? text(status, status === 503 ? 'unavailable' : 'error') : send(status, TROUBLE, HTML)
      }
    }
    return request.method === 'HEAD' ? new Response(null, reply) : reply
  }
}

const handler = makeHandler()
const UNSET = '0'.repeat(32) // the folder of an export made without a prefix: anyone can guess it

export default {
  fetch: (request, env) => (env.ASSET_PREFIX === UNSET ? text(500, 'error') : handler(request, env)),
}
