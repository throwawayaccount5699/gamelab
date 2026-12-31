// The investigation log: each case once, with its entries beside it.
import { shape as back } from '../parts/Back.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Rich, words } from '../parts/Rich.jsx'
import { shape as toggle, Toggle } from '../parts/Toggle.jsx'

export const shape = { back, 'toggle?': toggle, 'note?': 'text', cases: [{ name: 'rich', text: 'rich' }] }

/** The game stores a case's name with each of its entries: entries that follow each other under one name are one case. */
function grouped(cases) {
  const out = []
  cases.forEach((c, i) => {
    if (!out.length || words(out.at(-1).name) !== words(c.name)) out.push({ name: c.name, entries: [] })
    out.at(-1).entries.push([`case-${i + 1}`, c.text])
  })
  return out
}

export default function LoreCases({ back, toggle, note, cases }) {
  return <main className="lore">
    <PageHead back={back} title="Investigation log" />
    {toggle && <Toggle {...toggle} />}
    {note && <p className="muted">{note}</p>}
    {grouped(cases).map((c, i) => <section key={i} className="sec">
      <h2><Rich nodes={c.name} /></h2>
      <ul className="rows">{c.entries.map(([id, text]) => <li key={id} id={id}><Rich nodes={text} /></li>)}</ul>
    </section>)}
  </main>
}
