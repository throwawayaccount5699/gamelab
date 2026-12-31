import { Button } from '../astryx.js'
import { Choices, shape as choices } from '../parts/Choices.jsx'
import { Details } from '../parts/Details.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Pager, shape as pager } from '../parts/Pager.jsx'
import { Face } from '../parts/Team.jsx'

const rows = [{ href: 'text', title: 'code', 'note?': 'text', 'face?': 'text', text: [{ text: 'code', mark: 'bool' }] }]
export const shape = {
  // `titles`: a hosted copy, where static/search.js looks through the titles in the browser
  titles: 'bool', longest: 'number', q: 'code', 'kind?': 'text', 'says?': 'code', notes: ['text'], 'command?': 'text', kinds: choices.options,
  groups: [{ name: 'text', count: 'text', 'href?': 'text', rows }], rows, 'pager?': pager,
}

const Results = ({ rows }) => <ul className="hits">{rows.map((r, i) => <li key={i} className={r.face ? 'pictured' : undefined}>
  {r.face && <Face src={r.face} />}<a href={r.href}>{r.title}</a>{r.note && <span className="muted"> {r.note}</span>}
  <div>{r.text.map((p, k) => p.mark ? <mark key={k}>{p.text}</mark> : p.text)}</div>
</li>)}</ul>

export default function Search({ titles, longest, q, kind, says, notes, command, kinds, groups, rows, pager }) {
  return <main className="find">
    <PageHead title="Search">
    <form className="choose" method="get" action="/search" role="search">
      <label>{titles ? 'Search the titles of the pages' : "Search the site's text"}<input type="search" name="q" id={titles ? 'titles-q' : undefined} defaultValue={titles ? undefined : q} maxLength={longest} /></label>
      {kind && <input type="hidden" name="kind" value={kind} />}
      <Button type="submit" variant="secondary" label="Search" />
    </form>
    <p className="muted">{titles ? "Every word must be in the title. The text inside the pages is searched only on the site at home." :
      'Type part of a word; every word must be in the text. Case and accents do not matter.'}</p>
    </PageHead>
    {kinds.length > 0 && <Choices name="Kind" options={kinds} />}
    {notes.map(n => <p key={n} className="muted">{n}</p>)}
    {says && <p className="tally"><strong>{says}</strong></p>}
    {pager && <Pager {...pager} />}
    {rows.length > 0 && <Results rows={rows} />}
    {pager && <Pager {...pager} />}
    {groups.map(g => <section key={g.name} className="sec leaf"><h2>{g.name} <small className="muted">{g.count}</small></h2>
      <div><Results rows={g.rows} />{g.href && <p><a className="go" href={g.href}>All {g.count} in {g.name}</a></p>}</div></section>)}
    {titles && <><p id="titles-count" className="muted">Searching the titles needs JavaScript.</p><ul id="titles" className="hits" /><script src="/static/search.js" defer /></>}
    {command && <Details><p>Run <code>{command}</code></p></Details>}
  </main>
}
