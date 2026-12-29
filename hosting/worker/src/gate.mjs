// The gate of the hosted copy (WEB-15): registration codes, passkeys, sessions and the limit on tries, in the D1 tables of
// hosting/schema.sql. It knows no pages: index.mjs asks it.
//
// Why our own: the copy shows private account data, so a session comes only from a WebAuthn sign-in whose signature the
// pinned library verified, and a passkey only from a one-time code that `tools.web gate invite` prints on the Mac.
// Registration gives no session: with attestation `none` it proves no signature.
//
// What the library checks (READ IN CODE, @simplewebauthn/server 14.2.1, verifyRegistrationResponse and
// verifyAuthenticationResponse): client data type, challenge, exact origin, rpID hash, user present, user verified, key
// algorithm, signature, sign count (0 then 0 passes, else it must grow). Ours, because it leaves them open: strict base64url,
// `crossOrigin` without a `topOrigin` (it accepts that), that the credential id is the one in the authenticator data, the user
// handle, no attestation with certificates (it would fetch revocation lists), the outer tag and length of an ES256 signature (its
// parser reads past wrong ones; r and s are verified either way), and that a challenge is spent before anything is verified. Its metadata services, which fetch from the internet, stay off as long as nobody initialises them.
//
// The library's errors quote what the client sent, so none is logged or returned: every refusal is one of five fixed texts.
import { generateAuthenticationOptions, generateRegistrationOptions, verifyAuthenticationResponse,
  verifyRegistrationResponse } from '@simplewebauthn/server'
import { COSEALG, decodeAttestationObject, decodeCredentialPublicKey, isoBase64URL } from '@simplewebauthn/server/helpers'
import { sha256 } from './packs.mjs'

export const COOKIE = '__Host-sb'
export const SESSION_SECS = 30 * 86400
const REMEMBER_SECS = 60 // how long a session seen as valid is not asked for again: a removal takes up to this long
const CHALLENGE_SECS = 300
const CODE_TRIES = 100 // of 31^10 codes: a guess stays hopeless, and a stranger's wrong tries do not soon use an open code up
const PER_MINUTE = 10
const MAX_BODY = 16 * 1024
const ALGS = [COSEALG.ES256, COSEALG.RS256]
const B64URL = /^[A-Za-z0-9_-]+$/
const TOKEN = /^[A-Za-z0-9_-]{43}$/

/** The client gets `status` and `message`. */
export class Refused extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}
/** D1 did not answer. */
export class Unavailable extends Error {}

const malformed = () => new Refused(400, 'The request was not understood.')
const noCode = () => new Refused(403, 'This code is not valid. Ask for a new one.')
const noPasskey = () => new Refused(403, 'The passkey was not accepted. Try again.')

const isObject = x => x !== null && typeof x === 'object' && !Array.isArray(x)
const random = () => isoBase64URL.fromBuffer(crypto.getRandomValues(new Uint8Array(32)))

function bytes(text) {
  if (typeof text !== 'string' || !B64URL.test(text) || text.length % 4 === 1) throw malformed()
  return new Uint8Array(isoBase64URL.toBuffer(text))
}

async function ask(query) {
  try {
    return await query()
  } catch {
    throw new Unavailable('D1')
  }
}
const first = (db, sql, ...args) => ask(() => db.prepare(sql).bind(...args).first())
const run = (db, ...statements) => ask(() => db.batch(statements.map(([sql, ...args]) => db.prepare(sql).bind(...args))))

/** The JSON object of a request body of at most 16 KiB; the length header is not trusted. */
export async function readBody(request) {
  const parts = []
  let size = 0
  for (let reader = request.body?.getReader(); reader;) {
    const { done, value } = await reader.read()
    if (done) break
    size += value.length
    if (size > MAX_BODY) {
      await reader.cancel()
      throw new Refused(413, 'The request was too large.')
    }
    parts.push(value)
  }
  const whole = new Uint8Array(size)
  let at = 0
  for (const part of parts) {
    whole.set(part, at)
    at += part.length
  }
  let doc
  try {
    doc = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(whole))
  } catch {
    throw malformed()
  }
  if (!isObject(doc)) throw malformed()
  return doc
}

/** The session token of a Cookie header: null for none, for two of the name, and for any other form. */
export function tokenOf(cookies) {
  const found = (cookies ?? '').split(';').map(p => p.trim()).filter(p => p.startsWith(`${COOKIE}=`))
  const token = found.length === 1 ? found[0].slice(COOKIE.length + 1) : ''
  return TOKEN.test(token) ? token : null
}

/** One client: an IPv4 address, or the /64 of an IPv6 one, which a single line holds whole. */
function client(address) {
  if (!address?.includes(':')) return address || 'unknown'
  const [head, tail] = address.toLowerCase().split('::').map(half => half.split(':').filter(Boolean))
  const groups = tail ? [...head, ...Array(Math.max(0, 8 - head.length - tail.length)).fill('0'), ...tail] : head
  return groups.slice(0, 4).map(g => g.replace(/^0+(?=.)/, '')).join(':')
}

/** The gate of `host`. `now`: milliseconds, a parameter for the tests. */
export function makeGate(host, now) {
  const expected = { expectedOrigin: `https://${host}`, expectedRPID: host, requireUserVerification: true }
  const secs = () => Math.floor(now() / 1000)
  const seen = new Map() // hash of a session token -> until when it is remembered

  async function challenge(db, kind, invite) {
    const text = random()
    await run(db, ['DELETE FROM challenges WHERE expires <= ?', secs()],
      ['INSERT INTO challenges (challenge, kind, invite, expires) VALUES (?, ?, ?, ?)', text, kind, invite, secs() + CHALLENGE_SECS])
    return text
  }

  /** The row of the open challenge that a reply of the browser answers. It is gone afterwards, whatever becomes of the reply. */
  async function spend(db, reply, kind, fields) {
    if (!isObject(reply) || !isObject(reply.response) || reply.type !== 'public-key' || reply.id !== reply.rawId) throw malformed()
    bytes(reply.id)
    fields.forEach(name => bytes(reply.response[name]))
    let data
    try {
      data = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes(reply.response.clientDataJSON)))
    } catch {
      throw malformed()
    }
    if (!isObject(data)) throw malformed()
    bytes(data.challenge)
    const row = await first(db, 'DELETE FROM challenges WHERE challenge = ? RETURNING challenge, kind, invite, expires', data.challenge)
    if (!row || row.kind !== kind || row.expires <= secs()) throw noPasskey()
    if ((data.crossOrigin ?? false) !== false || data.topOrigin !== undefined) throw noPasskey() // asked for inside another page
    return row
  }

  /** What the library says of a reply; whatever it throws on foreign bytes is a refusal. */
  async function verify(check) {
    let result
    try {
      result = await check()
    } catch {
      throw noPasskey()
    }
    if (result?.verified !== true) throw noPasskey()
    return result
  }

  // one fixed handle for the site; it says nothing about anyone, and the authenticator returns it at sign-in
  const user = async () => isoBase64URL.fromBuffer(new Uint8Array(
    await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`user:${host}`))))

  return {
    /** Counts a sign-in request of this address; refuses the 11th within a minute of the first. */
    async limit(db, address) {
      const row = await ask(async () => (await db.batch([
        db.prepare('DELETE FROM limits WHERE start <= ?').bind(secs() - 60),
        // no row comes back at the limit, and nothing is written
        db.prepare('INSERT INTO limits (who, start, n) VALUES (?, ?, 1) ON CONFLICT (who) DO UPDATE SET n = n + 1 WHERE n < ? RETURNING n')
          .bind(await sha256(`address:${client(address)}`), secs(), PER_MINUTE),
      ]))[1].results[0])
      if (!row) throw new Refused(429, 'Too many tries. Wait a minute.')
    },

    /** Whether the token is of an open session whose passkey is still registered. */
    async session(db, token) {
      if (!token) return false
      const hash = await sha256(token)
      if (seen.get(hash) > now()) return true
      seen.delete(hash)
      const row = await first(db, 'SELECT sessions.expires FROM sessions JOIN passkeys ON passkeys.id = sessions.passkey ' +
        'WHERE sessions.hash = ? AND sessions.expires > ?', hash, secs())
      if (!row) return false
      if (seen.size >= 1000) seen.clear()
      seen.set(hash, Math.min(now() + REMEMBER_SECS * 1000, row.expires * 1000))
      return true
    },

    async logout(db, token) {
      if (!token) return
      const hash = await sha256(token)
      seen.delete(hash)
      await run(db, ['DELETE FROM sessions WHERE hash = ?', hash])
    },

    /** The options of a registration, for a body {code}. A wrong code counts against the open one, in the same statement that
        compares it, so tries sent at once cannot pass the limit. */
    async registerOptions(db, { code }) {
      if (typeof code !== 'string') throw malformed()
      const given = await sha256(code.replace(/[\s-]/g, '').toUpperCase())
      const row = await first(db, 'UPDATE invites SET tries = tries + (hash <> ?1) WHERE id = 1 AND expires > ?2 AND tries < ?3 ' +
        'RETURNING hash = ?1 AS ok', given, secs(), CODE_TRIES)
      if (row?.ok !== 1) throw noCode()
      const known = await ask(() => db.prepare('SELECT credential FROM passkeys').all())
      return generateRegistrationOptions({
        rpName: 'Stage browser', rpID: host, userName: 'Stage browser', userID: bytes(await user()),
        challenge: bytes(await challenge(db, 'register', given)), timeout: CHALLENGE_SECS * 1000, attestationType: 'none',
        authenticatorSelection: { residentKey: 'required', userVerification: 'required' }, supportedAlgorithmIDs: ALGS,
        excludeCredentials: known.results.map(row => ({ id: row.credential })),
      })
    },

    /** Stores the passkey of a body {credential} and uses the code up. */
    async registerVerify(db, { credential: reply }) {
      const open = await spend(db, reply, 'register', ['clientDataJSON', 'attestationObject'])
      const { registrationInfo: { credential } } = await verify(() => {
        const attestation = decodeAttestationObject(bytes(reply.response.attestationObject))
        const format = attestation.get('fmt') // `none`, or `packed` signed by the new key itself
        if (format !== 'none' && !(format === 'packed' && !attestation.get('attStmt').has('x5c'))) return null
        return verifyRegistrationResponse({ response: reply, expectedChallenge: open.challenge, expectedType: 'webauthn.create',
          requireUserPresence: true, supportedAlgorithmIDs: ALGS, ...expected })
      })
      if (credential.id !== reply.id) throw noPasskey()
      const id = await sha256(bytes(credential.id))
      const [made] = await run(db,
        ['INSERT INTO passkeys (id, credential, public_key, count, created) SELECT ?, ?, ?, ?, ? WHERE EXISTS ' +
         '(SELECT 1 FROM invites WHERE hash = ? AND expires > ? AND tries < ?) ON CONFLICT DO NOTHING RETURNING id',
        id, credential.id, isoBase64URL.fromBuffer(credential.publicKey), credential.counter, secs(), open.invite, secs(), CODE_TRIES],
        ['DELETE FROM invites WHERE hash = ?', open.invite])
      if (made.results.length !== 1) throw noCode() // used, replaced or expired since, or a passkey that is registered already
    },

    async loginOptions(db) {
      return generateAuthenticationOptions({ rpID: host, challenge: bytes(await challenge(db, 'login', null)),
        timeout: CHALLENGE_SECS * 1000, userVerification: 'required' })
    },

    /** The token of a new session, for a body {credential}. */
    async loginVerify(db, { credential: reply }) {
      const open = await spend(db, reply, 'login', ['clientDataJSON', 'authenticatorData', 'signature', 'userHandle'])
      const id = await sha256(bytes(reply.id))
      const row = await first(db, 'SELECT credential, public_key, count FROM passkeys WHERE id = ?', id)
      if (!row || row.credential !== reply.id || reply.response.userHandle !== await user()) throw noPasskey()
      const publicKey = bytes(row.public_key)
      const { authenticationInfo } = await verify(() => {
        const signature = bytes(reply.response.signature)
        if (decodeCredentialPublicKey(publicKey).get(3) === COSEALG.ES256 && // 3: `alg`
            (signature[0] !== 0x30 || signature[1] !== signature.length - 2)) return null
        return verifyAuthenticationResponse({ response: reply, expectedChallenge: open.challenge, expectedType: 'webauthn.get',
          credential: { id: row.credential, publicKey, counter: row.count }, ...expected })
      })
      // the count is still the one that was compared, so of two replies at once with a count only one passes
      const used = await first(db, 'UPDATE passkeys SET count = ?, used = ? WHERE id = ? AND count = ? RETURNING id',
        authenticationInfo.newCounter, secs(), id, row.count)
      if (!used) throw noPasskey()
      const token = random()
      await run(db, ['DELETE FROM sessions WHERE expires <= ?', secs()],
        ['INSERT INTO sessions (hash, passkey, expires) VALUES (?, ?, ?)', await sha256(token), id, secs() + SESSION_SECS])
      return token
    },
  }
}
