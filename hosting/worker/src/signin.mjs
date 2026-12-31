// The page script of the gate (WEB-15) and, from pages.gen.mjs, its pages. They are texts of the Worker, not of the export, so
// they are the same bytes for every address and need no asset read. Nothing of a request goes into them. The pages are written
// in React (webui/src/gate/) and drawn by `scripts/webui_build.py --gate`.
export { DEVICE, REGISTER, SIGN_IN, STYLE, TROUBLE } from './pages.gen.mjs'

// The two ceremonies. The conversions are by hand because PublicKeyCredential.toJSON is missing in older browsers. `Told` holds
// words for the reader; of any other error nothing is shown, since the browser's own words help nobody. The advice hangs on the
// server's fixed sentence alone, so it cannot tell a passkey that is not known from one that was refused for another reason.
export const SCRIPT = `'use strict'
const $ = id => document.getElementById(id)
class Told extends Error {}
const NOT_USED = 'The passkey was not used. Try again, or add this device with a code.'
const ADVICE = {
  'The passkey was not accepted. Try again.': ' If this keeps happening, add this device with a new code.',
  'This code is not valid. Ask for a new one.': ' Check the letters first. A code lasts 10 minutes and works once.',
}
const unb64 = text => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))
const b64 = data => btoa(Array.from(new Uint8Array(data), b => String.fromCharCode(b)).join(''))
  .replace(/[+]/g, '-').replace(/[/]/g, '_').replace(/=+$/, '')
async function post(path, body) {
  const reply = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .catch(() => { throw new Told('There is no connection. Check it and try again.') })
  const doc = await reply.json().catch(() => null)
  if (reply.ok && doc) return doc
  if (!doc || !doc.error) throw new Told('The site is not answering. Try again later.')
  throw Object.assign(new Told(doc.error + (ADVICE[doc.error] || '')), { status: reply.status, code: doc.error.startsWith('This code') })
}
function toJSON(credential, fields) {
  const response = {}
  for (const name of fields) if (credential.response[name]) response[name] = b64(credential.response[name])
  return { id: credential.id, rawId: b64(credential.rawId), type: credential.type, response }
}
const ids = list => (list || []).map(c => ({ ...c, id: unb64(c.id) }))
function canUse() {
  if (typeof PublicKeyCredential === 'undefined' || !navigator.credentials) throw new Told('This browser cannot use passkeys. Open the site in another one.')
}
function finish(part, text) { // the part that is over goes, and what comes next takes its place
  $('note').textContent = text
  if (!$(part)) return
  $(part).hidden = true
  $('done').hidden = false
}
async function register() {
  canUse()
  const o = await post('/auth/register/options', { code: $('code').value })
  const publicKey = { ...o, challenge: unb64(o.challenge), user: { ...o.user, id: unb64(o.user.id) }, excludeCredentials: ids(o.excludeCredentials) }
  let text = 'This device is registered.'
  try {
    const made = await navigator.credentials.create({ publicKey })
    await post('/auth/register/verify', { credential: toJSON(made, ['clientDataJSON', 'attestationObject']) })
  } catch (e) {
    if (e.name !== 'InvalidStateError') throw e
    text = 'This device is registered already.'
  }
  $('code').value = ''
  finish('register', text)
}
async function login() {
  canUse()
  const o = await post('/auth/login/options', {})
  const publicKey = { ...o, challenge: unb64(o.challenge), allowCredentials: ids(o.allowCredentials) }
  const got = await navigator.credentials.get({ publicKey })
  await post('/auth/login/verify', { credential: toJSON(got, ['clientDataJSON', 'authenticatorData', 'signature', 'userHandle']) })
  $('note').textContent = 'Signed in'
  if ($('register')) location.assign('/') // on a closed address, that address is the one wanted
  else location.reload()
}
async function logout() {
  try {
    await post('/auth/logout', {})
  } catch (e) {
    if (e.status === 503) finish('signed', '') // the cookie is gone all the same
    throw e
  }
  finish('signed', 'Signed out.')
}
const off = on => { for (const button of document.querySelectorAll('button')) button.disabled = on }
async function run(button, waiting, work) {
  off(true)
  $('error').textContent = ''
  if ($('code')) $('code').removeAttribute('aria-invalid')
  $('note').textContent = waiting
  let next = button
  try {
    await work()
  } catch (e) {
    $('note').textContent = ''
    $('error').textContent = e instanceof Told ? e.message : e.name === 'NotAllowedError' ? NOT_USED : 'That did not work. Try again.'
    if (e instanceof Told && e.code) { // a DOMException has a number there
      $('code').setAttribute('aria-invalid', 'true')
      next = $('code')
    }
  }
  off(false)
  const over = $('signed') || $('register')
  if (over && over.hidden && button !== $('login')) next = $('done').querySelector('button, a')
  next.focus()
}
if ($('login')) $('login').onclick = e => run(e.target, 'Waiting for your passkey', login)
if ($('logout')) $('logout').onclick = e => run(e.target, 'Signing out', logout)
if ($('register')) $('register').onsubmit = e => {
  e.preventDefault()
  return run(e.target.querySelector('button'), 'Waiting for your passkey', register)
}
$('note').textContent = ''
off(false)
`
