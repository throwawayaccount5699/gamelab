import { Rich } from './Rich.jsx'

/** A dialogue row and the answers of the choice it asks for; an answer holds rows of the same kind. */
const row = { row: 'number', 'speaker?': 'rich', text: 'rich' }
row['options?'] = [{ text: 'rich', rows: [row], 'note?': 'text' }]

/** `name` and `href` come together: a conversation on its own page has neither, a plot without dialogue is its summary alone. */
export const shape = { id: 'number', 'name?': 'text', 'href?': 'text', summary: ['rich'], 'skip?': 'rich', rows: [row], 'other?': 'text' }

function Rows({ rows }) {
  return rows.map(r => <div key={r.row} className="said">
    <p className="dline" data-row={r.row}>{r.speaker && <><b className="by"><Rich nodes={r.speaker} /></b>{' '}</>}<Rich nodes={r.text} /></p>
    {r.options && <ol className="answers">{r.options.map((o, i) => <li key={i}>
      <p><Rich nodes={o.text} /></p>
      <Rows rows={o.rows} />
      {o.note && <p className="muted">{o.note}</p>}
    </li>)}</ol>}
  </div>)
}

/** `level` is the level of its heading. The export clears a text of the game by whole lines (hosting.allow), so no word of ours
 * stands in one text with a word of the game: the colon after a speaker comes from ui.css. */
export function Conversation({ level: H, id, name, href, summary, skip, rows, other }) {
  return <section className="talk" id={`plot-${id}`}>
    {name && <H><a href={href}>{name}</a></H>}
    {summary.map((s, i) => <p key={i}><Rich nodes={s} /></p>)}
    <Rows rows={rows} />
    {skip && <p className="muted"><span>Shown when it is skipped:</span> <Rich nodes={skip} /></p>}
    {other && <p><a className="go" href={other}>The lines of this conversation that the game does list</a></p>}
  </section>
}
