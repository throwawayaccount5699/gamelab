// The lists of the lore: the front, the archive by zone, the story's chapters, the parts of a chapter.
import { shape as back } from '../parts/Back.jsx'
import { Contents } from '../parts/Contents.jsx'
import { Details } from '../parts/Details.jsx'
import { Fold } from '../parts/Fold.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Rich, words } from '../parts/Rich.jsx'
import { shape as toggle, Toggle } from '../parts/Toggle.jsx'

/** An entry without `href` has nothing to open; its note says why. `sentences`: the notes are sentences, below the names. `silent`: the parts of a chapter with nothing to read. */
const entry = { 'id?': 'text', 'href?': 'text', name: 'rich', note: 'text' }
export const shape = {
  heading: 'rich', 'back?': back, 'toggle?': toggle, 'texts?': ['rich'], 'note?': 'text', 'command?': 'text',
  sections: [{ 'id?': 'text', 'heading?': 'rich', 'note?': 'text', 'sentences?': 'bool', entries: [entry] }], 'silent?': [entry],
}

function Entries({ entries, sentences }) {
  return <ul className={`rows index${sentences ? ' told' : ''}${entries.length > 12 ? ' many' : ''}`}>{entries.map((e, i) => <li key={i} id={e.id ?? undefined}>
    {e.href ? <a href={e.href}><Rich nodes={e.name} /></a> : <span><Rich nodes={e.name} /></span>} <span className="muted">{e.note}</span>
  </li>)}</ul>
}

export default function LoreList({ heading, back, toggle, texts, note, command, sections, silent }) {
  const named = sections.filter(s => s.heading)
  const said = texts?.map((t, i) => <p key={i}><Rich nodes={t} /></p>)
  const front = !back  // the front of the open side; its sentence is ours and stands in the head, a text of the game never does
  return <main className={front ? 'lore front' : 'lore'}>
    <PageHead back={back} title={<Rich nodes={heading} />}>{front && said}{note && <p className="muted">{note}</p>}</PageHead>
    {toggle && <Toggle {...toggle} />}
    {!front && said}
    {named.length > 1 && <Contents to={named.map(s => [s.id, words(s.heading)])} />}
    {sections.map((s, i) => <section key={i} className={front ? 'sec glass' : 'sec'} id={s.id ?? undefined}>
      {s.heading && <h2><Rich nodes={s.heading} /></h2>}
      {s.note && <p className="muted">{s.note}</p>}
      <Entries {...s} />
    </section>)}
    {silent && <Fold className="fold sec" summary={`Parts without a text (${silent.length})`}><Entries entries={silent} /></Fold>}
    {command && <Details><p>To store it: <code>{command}</code></p></Details>}
  </main>
}
