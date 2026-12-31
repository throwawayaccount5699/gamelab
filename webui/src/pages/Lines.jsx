import { Button } from '../astryx.js'
import { DataTable } from '../parts/DataTable.jsx'
import { Details } from '../parts/Details.jsx'
import { Figure } from '../parts/Figure.jsx'
import { FreshLine, shape as fresh } from '../parts/FreshLine.jsx'
import { Meter, shape as meter } from '../parts/Meter.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Mark } from '../parts/State.jsx'
import { Crew, shape as team } from '../parts/Team.jsx'

// `counts`: stages by what the searches found, in the order of COUNTS
const line = { name: 'text', 'season?': 'text', href: 'text', stages: 'text', counts: ['text'] }
export const shape = { hosted: 'bool', account: 'text', fresh, others: [line], details: ['code'],
  mine: [{ ...line, passed: 'bool', 'next?': { number: 'number', href: 'text' }, 'reach?': 'number', 'meter?': meter, team }] }

const number = label => ({ label, number: true })
const COUNTS = [['Won every test', 'done', 'good'], ['Won some tests', 'unfinished', ''], ['None won', 'blocked', 'bad'], ['Not searched']]
const name = l => <a href={l.href}><span>{l.name}</span>{l.season && <small>{l.season}</small>}</a>

/** A line that the owner is on: the place as a figure, the team for the next stage on the meter, and the way to that stage. */
function Mine({ line: l }) {
  return <li className="road">
    <div className="top"><h3>{name(l)}</h3>{l.next && <Button label={`Your next stage: ${l.next.number}`} variant="primary" size="lg" href={l.next.href} />}</div>
    {l.meter && <Figure value={l.meter.done} unit={`of ${l.meter.cap}`} />}
    {l.team.length > 0 && <Crew heroes={l.team} />}
    {l.meter && <Meter {...l.meter} />}
    {l.passed ? <p className="muted">You have passed every stage of this line.</p> : l.reach != null && <p>Your teams reach stage {l.reach}</p>}
    <dl>{COUNTS.map(([word, mark, tone], i) => <div key={word}><dt>{mark && <Mark state={mark} tone={tone} />}{word}</dt><dd>{l.counts[i]}</dd></div>)}
      <div><dt>Stages</dt><dd>{l.stages}</dd></div></dl>
  </li>
}

export default function Lines({ hosted, account, fresh, mine, others, details }) {
  return <main className="lines">
    <PageHead title="Stage lines" account={account}><FreshLine {...fresh} changed="The account may have changed since." /></PageHead>
    {mine.length > 0 && <section><h2>Your lines</h2><ul className="roads">{mine.map(l => <Mine key={l.href} line={l} />)}</ul></section>}
    {others.length > 0 && <section>
      <h2>{mine.length ? 'Other lines' : 'All lines'}</h2>
      {mine.length === 0 && <p className="empty">Your place on them is not known yet. It appears after the next login is read.</p>}
      <DataTable head={[{ label: 'Line' }, ...COUNTS.map(c => number(c[0])), number('Stages')]} rows={others.map(l => [name(l), ...l.counts, l.stages])} />
    </section>}
    {mine.length + others.length === 0 && <p className="empty">No stage line is stored yet.</p>}
    <Details>{details.map((x, i) => <p key={i}>{x}</p>)}</Details>
    {hosted && <script src="/static/when.js" defer />}
  </main>
}
