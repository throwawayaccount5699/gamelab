import { Fold } from './Fold.jsx'
import { Later, shape as when, When } from './When.jsx'

/** From gamelab/web/upgrades.py `fresh`: `warning` is the one amber sentence, `reasons` are all there is to say. */
export const shape = { line: when, 'later?': 'number', 'warning?': 'text', reasons: [{ about: 'text', text: 'text' }], sources: [{ name: 'text', 'login?': 'text', renew: 'text' }] }

/** How old the page is, and in the fold what each part of it is from. `children` go into the fold too. */
export function Fresh({ line, later, warning, reasons, sources, children }) {
  return <Fold className="fresh" data-key="fresh" summary={<span><When pieces={line} />{warning && <> <strong>{warning}</strong></>}<Later at={later} says="The account may have changed since." /> <u>How fresh is this?</u></span>}>
    {reasons.map((r, i) => <p key={i}>{r.text}</p>)}
    {children}
    <dl>{sources.map(s => <div key={s.name}><dt>{s.name}</dt><dd><span>{s.login ? `From the login of ${s.login}.` : 'Does not say its login.'}</span> <span>{s.renew}</span></dd></div>)}</dl>
    {later != null && <script src="/static/when.js" defer />}
  </Fold>
}
