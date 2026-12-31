// One group of the archive: its texts, page by page, and the stories of its items.
import { shape as back } from '../parts/Back.jsx'
import { Contents } from '../parts/Contents.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Rich, words } from '../parts/Rich.jsx'
import { shape as toggle, Toggle } from '../parts/Toggle.jsx'

export const shape = {
  heading: 'rich', zone: 'rich', back, 'toggle?': toggle, texts: [{ name: 'rich', pages: [{ 'title?': 'rich', text: 'rich' }] }], items: ['rich'],
}

export default function LoreGroup({ heading, zone, back, toggle, texts, items }) {
  const jumps = [...texts.map((t, i) => [`text-${i + 1}`, words(t.name)]), ...(items.length ? [['items', 'Item stories']] : [])]
  return <main className="lore">
    <PageHead back={back} title={<Rich nodes={heading} />}><p><span>Zone:</span> <Rich nodes={zone} /></p></PageHead>
    {toggle && <Toggle {...toggle} />}
    {jumps.length > 2 && <Contents to={jumps} />}
    {!jumps.length && <p className="muted">No texts in this group.</p>}
    {texts.map((t, i) => <section key={i} className="sec" id={`text-${i + 1}`}>
      <h2><Rich nodes={t.name} /></h2>
      {t.pages.map((p, k) => <div key={k} className="page">{p.title && <h3><Rich nodes={p.title} /></h3>}<p><Rich nodes={p.text} /></p></div>)}
      {!t.pages.length && <p className="muted">no text</p>}
    </section>)}
    {items.length > 0 && <section className="sec" id="items">
      <h2>Item stories</h2>
      {items.map((text, i) => <div key={i}><h3>Item {i + 1}</h3><p><Rich nodes={text} /></p></div>)}
    </section>}
  </main>
}
