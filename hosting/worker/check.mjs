// The check of the hosted copy (WEB-15): the real handler over the real export, before anything is deployed.
//
//     node hosting/worker/check.mjs              # WORK/hosting/assets and WORK/hosting/addresses.jsonl
//     node hosting/worker/check.mjs --made-up    # a small made-up export; also used when there is no export
//
// Every address of the list is asked for with a session (it must be the full copy, byte for byte) and without one (the public
// copy where the list has one, else the refusal, and no read of any other name). Should Cloudflare ever serve the files
// without the Worker, only the folder's name hides them: so every file must be below it, and no reply to a visitor may hold
// it, or a name like a stored file's, or an address that has no public copy; and every file must open with its key of
// WORK/keys/site.cipher and with no other. No key is printed. Cloudflare's parts are stand-ins
// (test/support.mjs): D1 is node's SQLite, the asset store a folder; so this says nothing about the deployment, which
// `tools.web probe` asks. Exit codes: 0 all as it must be, 1 not, 2 the export cannot be read.
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gunzipSync } from 'node:zlib'
import { open as openFile, readKeys } from './src/cipher.mjs'
import { makeHandler } from './src/index.mjs'
import { DEVICE, SIGN_IN } from './src/signin.mjs'
import { fileOf, isFile, KEY, keyFrom, secretOf, sha256, Site, unseal, vectors } from './test/support.mjs'

/** As gamelab.paths: GAMELAB_WORK_DIR, else afk-work/ beside the outermost checkout. */
function workDir() {
  const set = process.env.GAMELAB_WORK_DIR
  if (set) return set.replace(/^~(?=\/|$)/, homedir())
  let root = dirname(dirname(dirname(fileURLToPath(import.meta.url))))
  for (let d = root; d !== dirname(d);) {
    d = dirname(d)
    if (existsSync(join(d, '.analysis-root'))) root = d
  }
  return join(dirname(root), 'afk-work')
}

/** The keys of WORK/keys/site.cipher; without that file the all-zero one, which the export uses then. */
function fileKeys() {
  const path = join(workDir(), 'keys', 'site.cipher')
  if (!existsSync(path)) return [keyFrom(1, Buffer.alloc(32))]
  const lines = readFileSync(path, 'utf8').split('\n').filter(Boolean).map(line => /^([1-9]\d{0,2}) ([0-9a-f]{64})$/.exec(line))
  if (!lines.length || lines.includes(null)) throw new Error('site.cipher is not a key file')
  return lines.map(([, id, master]) => keyFrom(Number(id), Buffer.from(master, 'hex')))
}

function load() {
  const folder = join(workDir(), 'hosting')
  const assets = join(folder, 'assets')
  if (process.argv.includes('--made-up') || !existsSync(assets)) {
    const site = new Site(makeHandler)
    return { site, name: 'a made-up export', list: site.export.list, names: [...site.export.files.keys()], keys: [KEY] }
  }
  const prefixes = readdirSync(assets)
  if (prefixes.length !== 1) throw new Error(`assets/ holds ${prefixes.length} names, want the one folder`)
  const [prefix] = prefixes
  const list = readFileSync(join(folder, 'addresses.jsonl'), 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line))
  const names = readdirSync(assets, { recursive: true, withFileTypes: true }).filter(e => !e.isDirectory())
    .map(e => relative(assets, join(e.parentPath, e.name)))
  const get = path => { try { return readFileSync(join(assets, path)) } catch (e) { if (e.code === 'ENOENT') return undefined; throw e } }
  const keys = fileKeys()
  return { site: new Site(makeHandler, { get, prefix, secret: secretOf(...keys) }), name: 'the export', list, names, keys }
}

const { site, name, list, names, keys } = (() => {
  try {
    return load()
  } catch (e) {
    console.error(`the export cannot be read: ${e.code ?? e.message}`)
    process.exit(2)
  }
})()
const prefix = site.env.ASSET_PREFIX
const OPEN = new RegExp(`^(?:${[...vectors.public_pages, '/static/[^/]+', '/(?:art|pic)/.+'].join('|')})$`)

const open = new Set(list.filter(line => line[0] === 'public').map(line => line[1]))
const hidden = new Set(list.map(line => line[1]).filter(address => address !== '/' && !open.has(address)))
const count = { served: 0, full: 0, refused: 0, requests: 0, ordinary: 0, shared: 0, open: 0, publicly: 0, visits: 0, telling: 0 }
const wrong = []
async function ask(method, address, more) { // as a browser asks: with gzip
  const reply = await site.fetch(method, address, { ...more, headers: { 'Accept-Encoding': 'gzip, br' } })
  if (!/^(no-store|private(, (max-age=\d+|no-store))?)$/.test(reply.headers.get('Cache-Control') ?? '')) count.shared++
  return reply
}
async function same(reply, status, [, , type, digest]) {
  let body = Buffer.from(await reply.arrayBuffer())
  if (reply.headers.get('Content-Encoding') === 'gzip') body = gunzipSync(body)
  return reply.status === status && reply.headers.get('Content-Type') === type && sha256(body) === digest
}

/** One request without a session: what it read must be the public name of an open address, or nothing. */
async function visit(method, address) {
  site.assets.reads = []
  const reply = await ask(method, address, method === 'POST' ? { body: '{}' } : {})
  const allowed = method !== 'POST' && OPEN.test(address.split('?')[0]) ? `${prefix}/${fileOf(address, true)}` : null
  count.ordinary += site.assets.reads.filter(path => path !== allowed).length
  count.visits++
  const said = JSON.stringify([...reply.headers]) + Buffer.from(await reply.clone().arrayBuffer()).toString('latin1')
  if (said.includes(prefix) || /[0-9a-f]{32}/.test(said) ||
      (said.match(/\/[^\s"'<>()\\]+/g) ?? []).some(a => hidden.has(a.replaceAll('&amp;', '&').split('#')[0]))) {
    count.telling++
    wrong.push(`names something hidden: ${method} ${address}`)
  }
  return reply
}
async function refused(method, address) {
  const reply = await visit(method, address)
  const body = { GET: SIGN_IN, HEAD: '', POST: '{"error":"Sign in first."}' }[method]
  count.requests++
  if (reply.status === 401 && await reply.text() === body && !reply.headers.has('Set-Cookie')) count.refused++
  else wrong.push(`not refused: ${method} ${address}`)
}

// What a request pays to open the largest file, by the Worker's own code. The first open comes before any other in this
// process, as in an isolate that has just started.
const opened = await readKeys(site.env.ASSET_KEYS)
let largest = ['', Buffer.alloc(0)]
for (const path of names) {
  const bytes = await site.assets.get(path)
  if (bytes.length > largest[1].length) largest = [path.slice(prefix.length + 1), bytes]
}
async function openLargest() {
  const start = performance.now()
  try { await openFile(...largest, opened) } catch { return NaN } // counted below as a file that does not open
  return performance.now() - start
}
const first = await openLargest()

const token = await site.signIn()
for (const line of list) {
  const [copy, address] = line
  if (copy === 'full') {
    count.full++
    site.time += 1000 // a second a page: the session is asked for again as in real use
    if (await same(await ask('GET', address, { token }), address === vectors.special.not_found ? 404 : 200, line)) count.served++
    else wrong.push(`not the full copy: ${address}`)
    await refused('POST', address)
    if (!open.has(address)) for (const method of ['GET', 'HEAD']) await refused(method, address)
  } else {
    count.publicly++
    if (await same(await visit('GET', address), 200, line) && (await visit('HEAD', address)).status === 200) count.open++
    else wrong.push(`not the public copy: ${address}`)
  }
}
// names of files, and addresses that are in no list
for (const address of ['/nothing', '/auth/device', '/lore/plot/999999999', '/search?q=x', '//stage/1', '/lore/../account', `/${prefix}/p/000.bin`, '/p/000.bin']) {
  for (const method of ['GET', 'HEAD', 'POST']) await refused(method, address)
}

const device = await ask('GET', '/auth/device', { token })
if (device.status !== 200 || await device.text() !== DEVICE) wrong.push('the page that signs out is not served with a session')

// a stored reply that the list does not name was not checked
let stored = 0
let sealed = 0
const wrongKey = Buffer.alloc(32, 0xa5)
for (const path of names) {
  const inner = path.slice(prefix.length + 1)
  const bytes = Buffer.from(await site.assets.get(path))
  const key = keys.find(k => k.id === bytes[4])
  const plain = bytes.subarray(0, 4).equals(Buffer.from([0x53, 0x42, 0x45, 1])) && key ? unseal(inner, bytes, key.enc) : null
  if (plain && !unseal(inner, bytes, wrongKey) && !keys.some(k => k !== key && unseal(inner, bytes, k.enc))) sealed++
  else wrong.push(`${inner.slice(0, 2)}...: does not open with its key alone`)
  if (path.startsWith(`${prefix}/f/`)) stored++
  else if (!/^p\/[0-9a-f]{3}\.bin$/.test(path.slice(prefix.length + 1))) wrong.push(`no file of the export: ${path.slice(prefix.length + 1)}`)
  else if (plain) stored += Object.keys(JSON.parse(plain.subarray(4, 4 + plain.readUInt32BE(0)))).length
}
if (stored !== list.length) wrong.push(`${stored} replies are stored, ${list.length} are in the list`)

const times = []
for (let i = 0; i < 50; i++) times.push(await openLargest())
times.sort((a, b) => a - b)
console.error(`largest file: ${largest[1].length} bytes, first open ${first.toFixed(2)} ms; 50 later ones: median ${times[25].toFixed(2)}, at most ${times[49].toFixed(2)}`)

wrong.slice(0, 8).forEach(line => console.error(line))
if (wrong.length > 8) console.error(`and ${wrong.length - 8} more`)
console.error(`data: ${name}, ${list.filter(line => isFile(line[1])).length} pictures`)
console.log(`hidden: ${count.telling} of ${count.visits} replies without a session name the folder, a stored file or a private address`)
console.log(`hosted: ${count.served} of ${count.full} exported addresses served byte-equal with a session; ` +
  `${count.refused} of ${count.requests} requests without one refused; ${count.ordinary} reads of an ordinary key without a session; ` +
  `${count.shared} replies cacheable by a shared cache; ${count.open} of ${count.publicly} public addresses served without one; ${sealed} of ${names.length} stored files open only with the key`)
process.exitCode = wrong.length || count.ordinary || count.shared || count.telling || !count.full || !count.publicly ? 1 : 0
