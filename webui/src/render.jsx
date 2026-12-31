// Draws a document of gamelab/web/ui.py as one HTML page. `node render.cjs serve FD` reads a JSON document a line on stdin and
// answers each with a JSON line on the descriptor FD: { html } or { error }. It ends when stdin closes. `node render.cjs gate`
// prints the module of the Worker's own pages (gate/), for `scripts/webui_build.py --gate`.
import { writeFileSync } from 'node:fs'
import { createInterface } from 'node:readline'
import { renderToStaticMarkup } from 'react-dom/server'
import { pages } from '../dist/pages.js'
import Device from './gate/Device.jsx'
import STYLE from './gate/gate.css'
import Register from './gate/Register.jsx'
import SignIn from './gate/SignIn.jsx'
import Trouble from './gate/Trouble.jsx'
import { shape as shellShape, Shell } from './Shell.jsx'
import { check } from './shape.mjs'

export { DataTable } from './parts/DataTable.jsx'  // these for the tests: no page draws them in every shape yet
export { Board } from './parts/Board.jsx'
export { Meter } from './parts/Meter.jsx'
export { PageHead } from './parts/PageHead.jsx'
export { Pager } from './parts/Pager.jsx'
export { State } from './parts/State.jsx'
export { Tower } from './parts/Tower.jsx'
export { pages }

const TAG = /<([a-z][^\s/>]*)((?:[^>"']|"[^"]*"|'[^']*')*)>/gi
const ATTRIBUTE = /([^\s"'>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g
const ADDRESSES = ['href', 'xlink:href', 'src', 'srcset', 'action', 'formaction', 'poster', 'data']
const OWN = /^(?:\/(?![/\\])|[?#]|$)/  // a path of this site, a query, a fragment, or nothing
const CONTROL = /[\t\n\r]/             // browsers drop these, so `/<tab>/host` is another host

/** Throws when the page holds what the site's Content-Security-Policy would block, or an address of another site. */
function refuse(html) {
  for (const { 0: whole, 1: name, 2: attributes, index } of html.matchAll(TAG)) {
    const tag = name.toLowerCase()
    if (tag === 'style') throw new Error('a <style> tag')
    let src = false
    for (const [, key, a, b, c] of attributes.matchAll(ATTRIBUTE)) {
      const attribute = key.toLowerCase(), value = a ?? b ?? c ?? ''
      if (attribute === 'style') throw new Error(`a style attribute on <${tag}>`)
      if (attribute.startsWith('on')) throw new Error(`a handler ${attribute} on <${tag}>`)
      if (attribute === 'src') src = true
      if (!ADDRESSES.includes(attribute)) continue
      for (const to of attribute === 'srcset' ? value.split(',').map(s => s.trim()) : [value])
        if (!OWN.test(to) || CONTROL.test(to)) throw new Error(`an address outside the site in ${attribute} on <${tag}>: ${JSON.stringify(to)}`)
    }
    if (tag === 'script' && !(src && html.startsWith('</script>', index + whole.length))) throw new Error('an inline script')
  }
}

/** The HTML of `doc`, or an Error that begins with the page's name. */
export function render(doc, from = pages) {
  try {
    if (!Object.hasOwn(from, doc.page)) throw new Error('no such page in webui/src/pages')
    const { default: Page, shape } = from[doc.page]
    check({ page: 'text', title: 'code', shell: shellShape, props: shape }, doc, 'doc')
    const html = renderToStaticMarkup(<Shell shell={doc.shell} title={doc.title}><Page {...doc.props} /></Shell>)
    refuse(html)
    return `<!DOCTYPE html>\n${html}\n`
  } catch (e) {
    throw new Error(`${doc.page}: ${e.message}`)
  }
}

/** The text of hosting/worker/src/pages.gen.mjs. */
function gate() {
  const texts = { STYLE }
  for (const [name, Page] of Object.entries({ SIGN_IN: SignIn, REGISTER: Register, DEVICE: Device, TROUBLE: Trouble })) {
    const html = renderToStaticMarkup(<Page />)
    refuse(html)
    texts[name] = `<!DOCTYPE html>\n${html}\n`
  }
  const quoted = text => '`' + text.replace(/[\\`]|\$\{/g, '\\$&') + '`'
  return '// Generated from webui/src/gate/ by `scripts/webui_build.py --gate`. Do not edit.\n' +
    Object.entries(texts).map(([name, text]) => `export const ${name} = ${quoted(text)}\n`).join('')
}

if (process.argv[2] === 'gate') process.stdout.write(gate())
if (process.argv[2] === 'serve') {
  const replies = Number(process.argv[3])
  createInterface({ input: process.stdin }).on('line', line => {
    let reply
    try {
      reply = { html: render(JSON.parse(line)) }
    } catch (e) {
      reply = { error: e.message }
    }
    writeFileSync(replies, JSON.stringify(reply) + '\n')
  })
}
