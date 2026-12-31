import { Fold } from './Fold.jsx'
import { Later, shape as when, When } from './When.jsx'

/** `line` and `later` are those of FreshLine, `warn` is a whole sentence, `rows` say what each source is from and what renews it. */
export const shape = { line: when, 'later?': 'number', 'warn?': 'code', rows: [{ name: 'text', text: 'code' }] }

/** The one line on age of Today; `notes`: the reasons that hold, in full. */
export function Freshness({ line, later, warn, rows, notes }) {
  return <Fold className={warn ? 'fresh old' : 'fresh'} data-key="fresh" summary={<span><When pieces={line} />{warn && <> <b>{warn}</b></>}<Later at={later} says="Bosses and floors may have changed since." /> <u>How fresh is this?</u></span>}>
    <dl>{rows.map(r => <div key={r.name}><dt>{r.name}</dt><dd>{r.text}</dd></div>)}</dl>
    {notes.map((n, i) => <p key={i}>{n}</p>)}
    {later != null && <script src="/static/when.js" defer />}
  </Fold>
}
