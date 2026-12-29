// The sign-in page, the registration page and their two files (WEB-15). They are texts of the Worker, not of the export, so
// they are the same bytes for every address and need no asset read. Nothing of a request goes into them.

const page = (title, body) => `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${title}</title><link rel="stylesheet" href="/auth/sign.css"><script src="/auth/sign.js" defer></script></head>
<body><main><h1>${title}</h1>
${body}
<p id="note" role="status"></p>
<noscript><p>Signing in needs JavaScript.</p></noscript>
</main></body></html>
`

export const SIGN_IN = page('Stage browser', `<p>This page is private.</p>
<p><button id="login" type="button">Sign in with a passkey</button></p>
<p>Open to everyone: <a href="/lore">Lore</a> and <a href="/glossary">Glossary</a>.</p>`)

export const REGISTER = page('Register a passkey', `<form id="register">
<p><label>Code <input name="code" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="32" required></label>
<button>Register this device</button></p></form>
<p>Then <a href="/">sign in</a>. <button id="logout" type="button">Sign out on this device</button></p>`)

export const STYLE = `:root { color-scheme: dark; }
body { margin: 0; background: #12141b; color: #e8e3d5; font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 26rem; margin: 12vh auto 0; padding: 1.2rem 1.4rem; background: #1b1f2a; border: 1px solid #3a3f52; border-radius: 8px; }
h1 { margin: 0 0 .6rem; color: #e3b95c; font: 600 1.5rem/1.25 Georgia, serif; }
a { color: #f0c872; }
input { font: inherit; width: 9em; padding: .3rem .5rem; color: inherit; background: #0f1118; border: 1px solid #3a3f52; border-radius: 6px; }
button { font: inherit; font-weight: 600; padding: .3rem .8rem; color: #1a1405; background: #e3b95c; border: 0; border-radius: 6px; cursor: pointer; }
button:disabled { opacity: .5; }
`

// The two ceremonies. The conversions are by hand because PublicKeyCredential.toJSON is missing in older browsers.
export const SCRIPT = `'use strict'
const $ = id => document.getElementById(id)
const note = text => { $('note').textContent = text }
const unb64 = text => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))
const b64 = data => btoa(Array.from(new Uint8Array(data), b => String.fromCharCode(b)).join(''))
  .replace(/[+]/g, '-').replace(/[/]/g, '_').replace(/=+$/, '')
async function post(path, body) {
  const reply = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const doc = await reply.json().catch(() => ({}))
  if (!reply.ok) throw new Error(doc.error || 'The site did not answer. Try again later.')
  return doc
}
function toJSON(credential, fields) {
  const response = {}
  for (const name of fields) if (credential.response[name]) response[name] = b64(credential.response[name])
  return { id: credential.id, rawId: b64(credential.rawId), type: credential.type, response }
}
const ids = list => (list || []).map(c => ({ ...c, id: unb64(c.id) }))
async function register(code) {
  const o = await post('/auth/register/options', { code })
  const publicKey = { ...o, challenge: unb64(o.challenge), user: { ...o.user, id: unb64(o.user.id) }, excludeCredentials: ids(o.excludeCredentials) }
  const made = await navigator.credentials.create({ publicKey })
  await post('/auth/register/verify', { credential: toJSON(made, ['clientDataJSON', 'attestationObject']) })
  note('This device is registered.')
}
async function login() {
  const o = await post('/auth/login/options', {})
  const publicKey = { ...o, challenge: unb64(o.challenge), allowCredentials: ids(o.allowCredentials) }
  const got = await navigator.credentials.get({ publicKey })
  await post('/auth/login/verify', { credential: toJSON(got, ['clientDataJSON', 'authenticatorData', 'signature', 'userHandle']) })
  location.reload()
}
async function logout() {
  await post('/auth/logout', {})
  note('Signed out.')
}
async function run(button, work) {
  button.disabled = true
  note('')
  try { await work() } catch (e) {
    note(e.name === 'NotAllowedError' ? 'The passkey was not used.' : e.name === 'InvalidStateError' ? 'This device is registered already.' : e.message)
  }
  button.disabled = false
}
if ($('login')) $('login').onclick = e => run(e.target, login)
if ($('logout')) $('logout').onclick = e => run(e.target, logout)
if ($('register')) $('register').onsubmit = e => {
  e.preventDefault()
  return run(e.target.querySelector('button'), () => register(e.target.elements.code.value))
}
`
