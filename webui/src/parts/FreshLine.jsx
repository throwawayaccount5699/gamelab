import { Later, shape as when, When } from './When.jsx'

/** `amber`: the one sentence in amber. `later`: the day of a hosted copy, from which on when.js shows its own sentence. */
export const shape = { line: when, 'amber?': 'text', 'later?': 'number', also: ['text'], rows: [{ name: 'text', when, renew: 'text' }] }

/** The one line of a page on its age, which opens to where each part comes from. */
export function FreshLine({ line, amber, later, also, rows, changed }) {
  return <details className="fresh" data-key="fresh">
    <summary><span><When pieces={line} />{amber && <> <b>{amber}</b></>}
      <Later at={later} says={changed} /> <u>How fresh is this?</u></span></summary>
    {also.map(text => <p key={text}>{text}</p>)}
    <dl>{rows.map(r => <div key={r.name}><dt>{r.name}</dt><dd><When pieces={r.when} /><span>{r.renew}</span></dd></div>)}</dl>
  </details>
}
