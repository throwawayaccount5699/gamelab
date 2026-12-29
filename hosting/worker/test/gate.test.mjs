// The gate, through the real handler (WEB-15): what gives a passkey and a session, and one test for each thing that must not.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { verifyRegistrationResponse } from '@simplewebauthn/server'
import { isoCBOR } from '@simplewebauthn/server/helpers'
import * as x509 from '@peculiar/x509' // a dependency of the library, which must be loaded first
import { makeHandler } from '../src/index.mjs'
import { Authenticator, b64, CODE, HOST, ORIGIN, sha256, Site, tokenIn, unb64 } from './support.mjs'

const make = () => new Site(makeHandler)
const is = async (reply, status) => {
  assert.equal(reply.status, status)
  assert.equal(reply.headers.get('Set-Cookie'), null)
  assert.equal(reply.headers.get('Cache-Control'), 'no-store')
}
const inside = async (site, token) => (await site.fetch('GET', '/stage/1', { token })).status === 200
const passkeys = site => site.db.all('SELECT * FROM passkeys').length
const sessions = site => site.db.all('SELECT * FROM sessions').length
/** A site with one registered device. */
async function ready(alg, counting) {
  const site = make()
  const device = await Authenticator.make(alg, counting)
  assert.equal((await site.register(device)).status, 200)
  return { site, device }
}

// --- accepted

for (const alg of ['ES256', 'RS256']) {
  test(`accepted: registration with a fresh code, then a sign-in, ${alg}`, async () => {
    const { site, device } = await ready(alg)
    const token = tokenIn(await site.login(device))
    assert.ok(token)
    assert.ok(await inside(site, token))
    assert.equal(site.db.all('SELECT hash FROM sessions')[0].hash, sha256(token)) // the token itself is not stored
  })
}

test('accepted: a second passkey, and both sign in', async () => {
  const { site, device } = await ready()
  const second = await Authenticator.make()
  assert.equal((await site.register(second)).status, 200)
  for (const d of [device, second]) assert.ok(tokenIn(await site.login(d)))
})

test('accepted: a sign count that stays 0, twice, and one that grows', async () => {
  for (const counting of [false, true]) {
    const { site, device } = await ready('ES256', counting)
    assert.ok(tokenIn(await site.login(device)))
    assert.ok(tokenIn(await site.login(device)))
    assert.equal(site.db.all('SELECT count FROM passkeys')[0].count, counting ? 2 : 0)
  }
})

test('accepted: a code typed in small letters with a hyphen', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  assert.ok((await site.options('register', { code: ' abcde-23456 ' })).challenge)
})

test('the options ask for what is checked', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  const create = await site.options('register', { code: CODE })
  assert.equal(create.rp.id, HOST)
  assert.equal(create.attestation, 'none')
  assert.deepEqual(create.pubKeyCredParams.map(p => p.alg), [-7, -257])
  assert.equal(create.authenticatorSelection.residentKey, 'required')
  assert.equal(create.authenticatorSelection.userVerification, 'required')
  const get = await site.options('login')
  assert.equal(get.rpId, HOST)
  assert.equal(get.userVerification, 'required')
  for (const o of [create, get]) assert.equal(unb64(o.challenge).length, 32)
  assert.notEqual(create.challenge, get.challenge)
})

test('registration alone gives no session', async () => {
  const site = make()
  await is(await site.register(await Authenticator.make()), 200)
  assert.equal(sessions(site), 0)
})

// --- codes

const code = (site, text) => site.post('/auth/register/options', { code: text })

test('refused: a wrong code', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  await is(await code(site, 'WRONGCODE2'), 403)
})
test('refused: any code when none is open', async () => is(await code(make(), CODE), 403))
test('refused: an expired code', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  site.wait(600)
  await is(await code(site, CODE), 403)
})
test('refused: a code that expires between the two requests', async () => {
  const site = make()
  const device = await Authenticator.make()
  site.db.invite(CODE, site.secs + 100)
  const options = await site.options('register', { code: CODE })
  site.wait(100)
  await is(await site.post('/auth/register/verify', { credential: device.create(options) }), 403)
  assert.equal(passkeys(site), 0)
})
test('refused: a used code', async () => {
  const { site } = await ready()
  await is(await code(site, CODE), 403)
})
test('refused: one code for two devices that began at once', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  const begun = []
  for (let i = 0; i < 2; i++) begun.push([await Authenticator.make(), await site.options('register', { code: CODE })])
  const [a, b] = await Promise.all(begun.map(([d, o]) => site.post('/auth/register/verify', { credential: d.create(o) })))
  assert.deepEqual([a.status, b.status].sort(), [200, 403])
  assert.equal(passkeys(site), 1)
})
test('refused: a replaced code, also for a registration begun with it', async () => {
  const site = make()
  const device = await Authenticator.make()
  site.db.invite(CODE, site.secs + 600)
  const options = await site.options('register', { code: CODE })
  site.db.invite('NEWER23456', site.secs + 600)
  await is(await code(site, CODE), 403)
  await is(await site.post('/auth/register/verify', { credential: device.create(options) }), 403)
  assert.equal(passkeys(site), 0)
})
test('refused: the right code after 100 wrong ones; after 99 it still works', async () => {
  for (const [wrong, status] of [[99, 200], [100, 403]]) {
    const site = make()
    site.db.invite(CODE, site.secs + 600)
    for (let i = 0; i < wrong; i++) await is(await code(site, `WRONG234${i}`), 403)
    assert.equal((await code(site, CODE)).status, status)
  }
})
test('refused: more than 100 wrong codes sent at once are not compared', async () => {
  const site = make()
  site.db.invite(CODE, site.secs + 600)
  await Promise.all(Array.from({ length: 109 }, (_, i) => code(site, `WRONG234${i}`)))
  assert.equal(site.db.all('SELECT tries FROM invites')[0].tries, 100)
})
test('refused: the same passkey registered twice', async () => {
  const { site, device } = await ready()
  await is(await site.register(device), 403)
  assert.equal(passkeys(site), 1)
})

// --- what a reply claims, in both ceremonies

const claims = {
  'the origin over http': { client: { origin: `http://${HOST}` } },
  'the origin with www': { client: { origin: `https://www.${HOST}` } },
  'the origin with a port': { client: { origin: `${ORIGIN}:8443` } },
  'the origin of another host': { client: { origin: 'https://site.example.org' } },
  'the origin with a slash': { client: { origin: `${ORIGIN}/` } },
  'no origin': { client: { origin: undefined } },
  'a page inside another site': { client: { crossOrigin: true } },
  'a page inside a named other site': { client: { crossOrigin: true, topOrigin: 'https://other.example' } },
  'a top origin alone': { client: { topOrigin: ORIGIN } },
  'the rpID hash of another host': { rpID: 'other.example' },
  'the rpID hash of www': { rpID: `www.${HOST}` },
  'user verified clear': { flags: 0x01 },
  'user present clear': { flags: 0x04 },
  'the client data type of the other ceremony': null,
}
for (const [name, over] of Object.entries(claims)) {
  test(`refused at registration: ${name}`, async () => {
    const site = make()
    await is(await site.register(await Authenticator.make(), over ?? { client: { type: 'webauthn.get' } }), 403)
    assert.equal(passkeys(site), 0)
  })
  test(`refused at sign-in: ${name}`, async () => {
    const { site, device } = await ready()
    await is(await site.login(device, over ?? { client: { type: 'webauthn.create' } }), 403)
    assert.equal(sessions(site), 0)
  })
}

test('refused at registration: a key of another algorithm', async () => {
  const device = await Authenticator.make()
  const map = isoCBOR.decodeFirst(new Uint8Array(device.cose))
  map.set(3, -8)
  device.cose = isoCBOR.encode(map)
  await is(await make().register(device), 403)
})
test('refused at registration: a valid attestation with a certificate that names a revocation list; nothing is fetched', async () => {
  const site = make()
  const device = await Authenticator.make()
  const keys = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, true, ['sign', 'verify'])
  const made = await x509.X509CertificateGenerator.createSelfSigned({ keys, signingAlgorithm: { name: 'ECDSA', hash: 'SHA-256' },
    name: 'C=XX, O=Made up, OU=Authenticator Attestation, CN=Made up', notBefore: new Date(Date.now() - 1e6), notAfter: new Date(Date.now() + 1e9),
    extensions: [new x509.BasicConstraintsExtension(false), new x509.CRLDistributionPointsExtension(['http://crl.example/x.crl'])] })
  const maker = Object.assign(await Authenticator.make(), { keys }) // signs with the certificate's key
  const real = globalThis.fetch
  let fetched = 0
  globalThis.fetch = async () => { fetched++; return new Response('', { status: 404 }) }
  try {
    const expected = { expectedOrigin: ORIGIN, expectedRPID: HOST }
    site.db.invite(CODE, site.secs + 600)
    const options = await site.options('register', { code: CODE })
    const authData = device.authData({}, true)
    const client = device.clientData('webauthn.create', options.challenge)
    const sig = new Uint8Array(await maker.sign(Buffer.concat([authData, createHash('sha256').update(client).digest()])))
    const attestation = new Map([['fmt', 'packed'], ['authData', new Uint8Array(authData)],
      ['attStmt', new Map([['alg', -7], ['sig', sig], ['x5c', [new Uint8Array(made.rawData)]]])]])
    const credential = device.create(options, { attestation })
    // the library alone takes it, so the refusal below is the gate's
    assert.equal((await verifyRegistrationResponse({ response: credential, expectedChallenge: options.challenge, ...expected })).verified, true)
    fetched = 0
    await is(await site.post('/auth/register/verify', { credential }), 403)
  } finally {
    globalThis.fetch = real
  }
  assert.equal(fetched, 0)
  assert.equal(passkeys(site), 0)
})
test('accepted at registration: `packed` signed by the new key itself; refused when that signature is wrong', async () => {
  for (const [wrong, status] of [[0, 200], [1, 403]]) {
    const site = make()
    const device = await Authenticator.make()
    site.db.invite(CODE, site.secs + 600)
    const options = await site.options('register', { code: CODE })
    const authData = device.authData({}, true)
    const client = device.clientData('webauthn.create', options.challenge)
    const sig = new Uint8Array(await device.sign(Buffer.concat([authData, createHash('sha256').update(client).digest(), Buffer.alloc(wrong)])))
    const attestation = new Map([['fmt', 'packed'], ['attStmt', new Map([['alg', -7], ['sig', sig]])], ['authData', new Uint8Array(authData)]])
    assert.equal((await site.post('/auth/register/verify', { credential: device.create(options, { attestation }) })).status, status)
  }
})
test('refused at registration: a credential id that is not the one in the authenticator data', async () => {
  const site = make()
  const device = await Authenticator.make()
  site.db.invite(CODE, site.secs + 600)
  const reply = device.create(await site.options('register', { code: CODE }))
  reply.id = reply.rawId = b64(new Uint8Array(16))
  await is(await site.post('/auth/register/verify', { credential: reply }), 403)
  assert.equal(passkeys(site), 0)
})

// --- challenges

test('refused: a challenge used twice, at sign-in and at registration', async () => {
  const { site, device } = await ready()
  const options = await site.options('login')
  const reply = { credential: await device.get(options) }
  assert.ok(tokenIn(await site.post('/auth/login/verify', reply)))
  await is(await site.post('/auth/login/verify', reply), 403)
  await is(await site.post('/auth/login/verify', { credential: await device.get(options) }), 403)
  site.db.invite(CODE, site.secs + 600)
  const create = await site.options('register', { code: CODE })
  assert.equal((await site.post('/auth/register/verify', { credential: (await Authenticator.make()).create(create) })).status, 200)
  site.db.invite(CODE, site.secs + 600)
  await is(await site.post('/auth/register/verify', { credential: (await Authenticator.make()).create(create) }), 403)
})
test('refused: one reply sent twice at once gives one session', async () => {
  const { site, device } = await ready()
  const reply = { credential: await device.get(await site.options('login')) }
  const both = await Promise.all([site.post('/auth/login/verify', reply), site.post('/auth/login/verify', reply)])
  assert.deepEqual(both.map(r => r.status).sort(), [200, 403])
  assert.equal(sessions(site), 1)
})
test('refused: a challenge is spent by a refused reply', async () => {
  const { site, device } = await ready()
  const options = await site.options('login')
  await is(await site.post('/auth/login/verify', { credential: await device.get(options, { flags: 0x01 }) }), 403)
  await is(await site.post('/auth/login/verify', { credential: await device.get(options) }), 403)
})
test('refused: an expired challenge; one second earlier it works', async () => {
  const { site, device } = await ready()
  for (const [seconds, status] of [[299, 200], [300, 403]]) {
    const options = await site.options('login')
    site.wait(seconds)
    assert.equal((await site.post('/auth/login/verify', { credential: await device.get(options) })).status, status)
  }
})
test('refused: a challenge nobody gave', async () => {
  const { site, device } = await ready()
  await is(await site.post('/auth/login/verify', { credential: await device.get({ challenge: b64(new Uint8Array(32)) }) }), 403)
})
test('refused: a challenge of the other ceremony', async () => {
  const { site, device } = await ready()
  site.db.invite(CODE, site.secs + 600)
  await is(await site.post('/auth/login/verify', { credential: await device.get(await site.options('register', { code: CODE })) }), 403)
  const { challenge } = await site.options('login')
  await is(await site.post('/auth/register/verify', { credential: (await Authenticator.make()).create({ challenge, user: { id: 'AA' } }) }), 403)
  assert.equal(passkeys(site), 1)
})

// --- the credential and its signature

test('refused: an unknown credential', async () => {
  const { site, device } = await ready()
  const other = await Authenticator.make()
  other.user = device.user
  await is(await site.login(other), 403)
})
test("refused: another key's signature", async () => {
  const { site, device } = await ready()
  device.keys = (await Authenticator.make()).keys
  await is(await site.login(device), 403)
})
test('refused: another user handle, and none', async () => {
  const { site, device } = await ready()
  await is(await site.login(device, { user: b64(new Uint8Array(32)) }), 403)
  await is(await site.login(device, { user: '' }), 400)
})
for (const field of ['authenticatorData', 'clientDataJSON', 'signature']) {
  test(`refused: any one byte changed in ${field}`, async () => {
    const { site, device } = await ready()
    const length = unb64((await device.get(await site.options('login'))).response[field]).length
    for (let at = 0; at < 2 * length; at++) { // the lowest and the highest bit of each byte
      if (at % 100 === 0) site.wait(61)
      const credential = await device.get(await site.options('login'))
      const bytes = unb64(credential.response[field])
      if (at >> 1 >= bytes.length) continue // a DER signature varies in length
      bytes[at >> 1] ^= at % 2 ? 1 : 128
      credential.response[field] = b64(bytes)
      const reply = await site.post('/auth/login/verify', { credential })
      assert.ok([400, 403].includes(reply.status), `byte ${at >> 1}: ${reply.status}`)
    }
    assert.equal(sessions(site), 0)
  })
}
test('refused: a sign count that goes back, that stands still, or that falls to 0', async () => {
  const { site, device } = await ready('ES256', true)
  device.count = 9
  assert.ok(tokenIn(await site.login(device))) // 10
  for (const count of [9, 10, 0]) await is(await site.login(device, { count }), 403)
  assert.ok(tokenIn(await site.login(device, { count: 11 })))
})
test('refused: a removed passkey', async () => {
  const { site, device } = await ready()
  site.db.all('DELETE FROM passkeys RETURNING id')
  await is(await site.login(device), 403)
})

// --- bodies

const bodies = { 'no JSON': '{', 'no text': new Uint8Array([255, 254]), empty: '', 'a list': '[]', 'null': 'null', 'a number': '1', 'a string': '"x"' }
for (const [name, body] of Object.entries(bodies)) {
  test(`refused: a body that is ${name}`, async () => {
    const site = make()
    for (const path of ['/auth/register/options', '/auth/register/verify', '/auth/login/options', '/auth/login/verify']) {
      await is(await site.post(path, '', { body }), 400)
    }
  })
}
test('refused: a body that lacks a field, or has another type in it, or bad base64', async () => {
  const { site, device } = await ready()
  site.db.invite(CODE, site.secs + 600)
  const login = await device.get(await site.options('login'))
  const create = (await Authenticator.make()).create(await site.options('register', { code: CODE }))
  let n = 0
  for (const [path, good] of [['/auth/login/verify', login], ['/auth/register/verify', create]]) {
    const places = [...['id', 'rawId', 'type', 'response'].map(k => c => [c, k]),
      ...Object.keys(good.response).map(k => c => [c.response, k])]
    for (const place of places) {
      for (const bad of [undefined, null, 5, {}, [], '', 'a+b/', 'ab=', 'a b', 'abcde']) {
        const credential = structuredClone(good)
        const [holder, key] = place(credential)
        holder[key] = bad
        await is(await site.post(path, { credential }), 400)
        n++
      }
    }
    for (const credential of [undefined, null, 5, 'x', []]) await is(await site.post(path, { credential }), 400)
  }
  for (const bad of [undefined, null, 5, {}, ['x']]) await is(await code(site, bad), 400)
  assert.equal(n, 140)
  assert.equal(sessions(site) + passkeys(site), 1)
})
test('refused: client data that is no JSON object, or has no challenge', async () => {
  const { site, device } = await ready()
  for (const data of ['x', '[]', 'null', '{}', '{"challenge":5}', '{"challenge":"a+"}']) {
    const credential = await device.get(await site.options('login'))
    credential.response.clientDataJSON = b64(Buffer.from(data))
    await is(await site.post('/auth/login/verify', { credential }), 400)
  }
})
test('refused: a body over 16 KiB, also in pieces without a length; exactly 16 KiB is read', async () => {
  const { site } = await ready()
  const fill = n => `{"x":"${'a'.repeat(n - 8)}"}`
  assert.equal((await site.post('/auth/login/options', fill(16384))).status, 200)
  await is(await site.post('/auth/login/options', fill(16385)), 413)
  let sent = 0
  const body = new ReadableStream({ pull(c) { sent++; c.enqueue(new Uint8Array(4096).fill(32)) } })
  const request = new Request(`${ORIGIN}/auth/login/options`, { method: 'POST', duplex: 'half', body,
    headers: { Origin: ORIGIN, 'Content-Type': 'application/json', 'CF-Connecting-IP': '203.0.113.9' } })
  await is(await site.handler(request, site.env), 413)
  assert.ok(sent < 10) // the rest of an endless body is not read
})

// --- sessions

test('refused: a session token that is unknown or malformed', async () => {
  const site = make()
  const token = await site.signIn()
  const wrong = [(token[0] === 'A' ? 'B' : 'A') + token.slice(1), token.slice(1), `${token}A`, `${token.slice(0, 42)}=`, `"${token}"`, '', '%00', sha256(token)]
  for (const t of wrong) {
    assert.equal((await site.fetch('GET', '/stage/1', { headers: { Cookie: `__Host-sb=${t}` } })).status, 401, t)
  }
  for (const name of ['sb', '__host-sb', '__Secure-sb', 'x__Host-sb']) {
    assert.equal((await site.fetch('GET', '/stage/1', { headers: { Cookie: `${name}=${token}` } })).status, 401, name)
  }
  assert.ok(await inside(site, token))
})
test('refused: two cookies of the name, the same or not', async () => {
  const site = make()
  const token = await site.signIn()
  for (const other of [token, 'x', '']) {
    for (const cookies of [`__Host-sb=${token}; __Host-sb=${other}`, `__Host-sb=${other};__Host-sb=${token}`, `__Host-sb=${token}, __Host-sb=${other}`]) {
      assert.equal((await site.fetch('GET', '/stage/1', { headers: { Cookie: cookies } })).status, 401)
    }
  }
  assert.equal((await site.fetch('GET', '/stage/1', { headers: { Cookie: `a=1; __Host-sb=${token}; b=2` } })).status, 200)
})
test('refused: a session after 30 days, also while it is remembered', async () => {
  const site = make()
  const token = await site.signIn()
  site.wait(30 * 86400 - 1)
  assert.ok(await inside(site, token))
  site.wait(1)
  assert.equal(await inside(site, token), false)
})
for (const [name, sql] of [['a revoked session', 'DELETE FROM sessions RETURNING hash'], ['the session of a removed passkey', 'DELETE FROM passkeys RETURNING id']]) {
  test(`refused: ${name}, once 60 s have passed, and at once where it is not remembered`, async () => {
    const site = make()
    const [seen, fresh] = [await site.signIn(), await site.signIn()]
    assert.ok(await inside(site, seen))
    site.db.all(sql)
    assert.equal(await inside(site, fresh), false)
    site.wait(59)
    assert.ok(await inside(site, seen))
    site.wait(1)
    assert.equal(await inside(site, seen), false)
  })
}
test('refused: a session whose passkey is gone though its own row is still there', async () => {
  const site = make()
  const token = await site.signIn()
  site.db.db.exec('PRAGMA foreign_keys = OFF; DELETE FROM passkeys')
  assert.equal(sessions(site), 1)
  assert.equal(await inside(site, token), false)
})
test('signing out ends the session at once and clears the cookie', async () => {
  const site = make()
  const token = await site.signIn()
  assert.ok(await inside(site, token))
  const reply = await site.post('/auth/logout', {}, { token })
  assert.equal(reply.status, 200)
  assert.equal(reply.headers.get('Set-Cookie'), '__Host-sb=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax')
  assert.equal(reply.headers.get('Clear-Site-Data'), '"cache"')
  assert.equal(await inside(site, token), false)
  assert.equal(sessions(site), 0)
})
test('signing out works past the limit of tries, and counts for none', async () => {
  const site = make()
  const token = await site.signIn()
  const from = { headers: { 'CF-Connecting-IP': '203.0.113.7' } }
  for (let i = 0; i < 10; i++) assert.equal((await site.post('/auth/logout', {}, from)).status, 200)
  for (let i = 0; i < 10; i++) assert.equal((await site.post('/auth/login/options', {}, from)).status, 200)
  await is(await site.post('/auth/login/options', {}, from), 429)
  assert.equal((await site.post('/auth/logout', {}, { ...from, token })).status, 200)
  assert.equal(sessions(site), 0)
})
test('signing out when the session cannot be deleted: the cookie goes all the same, and the reply says what is left', async () => {
  const site = make()
  const token = await site.signIn()
  const real = console.error
  console.error = () => {}
  try {
    site.db.fail = true
    const failed = await site.post('/auth/logout', {}, { token })
    site.db.fail = false
    const two = await site.post('/auth/logout', {}, { headers: { Cookie: `__Host-sb=${token}; __Host-sb=x` } })
    for (const reply of [failed, two]) {
      assert.equal(reply.status, 503)
      assert.equal(reply.headers.get('Set-Cookie'), '__Host-sb=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax')
      assert.equal(reply.headers.get('Clear-Site-Data'), '"cache"')
      assert.match((await reply.json()).error, /signed out, but the session could not be deleted on the server and is still valid/)
    }
  } finally {
    console.error = real
  }
  assert.equal(sessions(site), 1)
})
test('signing out from another page is refused and leaves the cookie', async () => {
  const site = make()
  const token = await site.signIn()
  await is(await site.post('/auth/logout', {}, { token, headers: { Origin: 'https://other.example' } }), 403)
  assert.equal(sessions(site), 1)
})

// --- the limit

test('refused: the 11th sign-in request of an address within a minute', async () => {
  const site = make()
  const from = ip => ({ headers: { 'CF-Connecting-IP': ip } })
  const send = ip => site.post('/auth/login/options', {}, from(ip))
  for (let i = 0; i < 10; i++) assert.equal((await send('203.0.113.1')).status, 200)
  await is(await send('203.0.113.1'), 429)
  for (const path of ['/auth/login/verify', '/auth/register/options', '/auth/register/verify']) await is(await site.post(path, {}, from('203.0.113.1')), 429)
  assert.equal((await send('203.0.113.2')).status, 200)
  site.wait(59)
  await is(await send('203.0.113.1'), 429)
  site.wait(1)
  assert.equal((await send('203.0.113.1')).status, 200)
})
test('refused: the 11th request of one IPv6 line, whatever address of its /64 it uses', async () => {
  const site = make()
  const send = ip => site.post('/auth/login/options', {}, { headers: { 'CF-Connecting-IP': ip } })
  for (let i = 0; i < 10; i++) assert.equal((await send(i % 2 ? `2001:db8::${i}` : `2001:0db8:0:0:${i}::1`)).status, 200)
  await is(await send('2001:DB8::ffff'), 429)
  assert.equal((await send('2001:db8:0:1::1')).status, 200)
})
