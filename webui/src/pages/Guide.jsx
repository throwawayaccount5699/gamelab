import { Bust } from '../parts/Bust.jsx'
import { Details } from '../parts/Details.jsx'
import { HeroNames, shape as heroes } from '../parts/HeroNames.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { PageHead } from '../parts/PageHead.jsx'

export const shape = {
  says: 'text', 'newer?': 'text', details: [{ title: 'text', text: 'text' }],
  sections: [{ id: 'text', title: 'text', finding: 'text', says: ['text'], lists: [{ title: 'code', rows: [{ heroes, join: 'text', text: 'text' }] }] }],
}

// Single heroes stand side by side; a pair or a team is a line, whose text the search finds as it stands (gamelab/web/search.py).
function Rows({ rows }) {
  if (rows.every(r => r.heroes.length === 1)) return <ul className="gallery">{rows.map(({ heroes: [h], text }, i) => <li key={i}>
    <Bust src={h.face} />{h.href ? <a className="cover" href={h.href}>{h.name}</a> : <b className="cover">{h.name}</b>} <span>{text}</span></li>)}</ul>
  return <ul className="rows">{rows.map((r, i) => <li key={i}><HeroNames heroes={r.heroes} join={r.join} /> <span className="muted">{r.text}</span></li>)}</ul>
}

export default function Guide({ says, newer, sections, details }) {
  return <main className="guide">
    <PageHead title="Formation guide"><p>{says} <a href="/synergy">All the numbers</a></p>{newer && <p className="muted">{newer}</p>}</PageHead>
    <Jumps to={sections.map(s => [s.id, s.title])} />
    {sections.map(s => <section key={s.id} className="sec" id={s.id}>
      <div className="saying"><h2>{s.title}</h2>
        <p className="finding">{s.finding}</p>
        {s.says.map((x, i) => <p key={i}>{x}</p>)}</div>
      {s.lists.length > 0 && <div className="lists">{s.lists.map((l, i) => <div key={i}><h3>{l.title}</h3>
        <Rows rows={l.rows} /></div>)}</div>}
    </section>)}
    <Details>{details.map((d, i) => <p key={i}>{d.title}: {d.text}</p>)}</Details>
  </main>
}
