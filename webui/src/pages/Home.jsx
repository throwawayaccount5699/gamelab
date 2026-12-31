import { Button } from '../astryx.js'
import { Details } from '../parts/Details.jsx'
import { Figure } from '../parts/Figure.jsx'
import { FreshLine, shape as fresh } from '../parts/FreshLine.jsx'
import { Meter, shape as meter } from '../parts/Meter.jsx'
import { State, shape as state } from '../parts/State.jsx'
import { Step } from '../parts/Step.jsx'
import { Crew, Party, shape as team } from '../parts/Team.jsx'
import { Tower } from '../parts/Tower.jsx'
import { shape as when, When } from '../parts/When.jsx'
import { oneOf } from '../shape.mjs'

const GROUPS = { line: 'Stage lines', dura: 'Dura\u2019s Trials', legend: 'Legend Trial, Season Towers', other: 'Bosses and weekly modes' }
export const shape = {
  hosted: 'bool', refresh: 'number', account: 'text', headline: 'code', fresh,
  // `at`: the day as seconds, on a hosted copy only; `next`: the copy has targets for the day after it
  'day?': { title: 'text', 'at?': 'number', next: 'bool' }, waiting: 'number', 'said?': 'text',
  steps: [{ kind: oneOf('sweep', 'play'), title: 'code', sub: 'code', state, href: 'text', button: 'text', 'reason?': 'code', team, 'meter?': meter }],
  upgrade: { 'said?': 'code', href: 'text', 'name?': 'code', 'from?': 'number', 'to?': 'number', 'icon?': 'text', costs: [{ name: 'code', amount: 'text' }],
    'after?': 'code', 'claim?': 'text', 'note?': 'code', changed: 'bool' },
  // `foes`: the bosses of a mode
  'panel?': { summary: 'text', closed: 'text', rows: [{ group: oneOf(...Object.keys(GROUPS)), name: 'code', href: 'text', state, 'meter?': meter, 'reach?': 'text',
    'icon?': 'text', team, foes: team, 'figure?': { value: 'text', unit: 'text' }, 'note?': 'code' }] }, panel_broken: 'bool',
  others: [{ name: 'code', text: 'text', 'opens?': when, 'closes?': when }],
  'ends?': [{ name: 'code', when, near: 'bool' }], ends_broken: 'bool', 'season?': { when, 'days?': 'number' },
  details: { notes: ['code'], commands: [{ text: 'text', code: 'code' }] },
}

const BROKEN = <p className="failed">This part could not be shown.</p>

// A sweep has its bar and numbers where another step has its reason; a second team is named, the first one stands in the picture.
function Todo({ step: s, number, party }) {
  return <Step number={number} title={s.title} state={s.state}>
    <p className="sub">{s.sub}</p>
    {s.kind === 'sweep' && s.meter ? <div className="sweep"><Meter {...s.meter} />
      <p className="metered"><span>{s.meter.done} done</span>{s.meter.reach > s.meter.done && <span className="open">{s.meter.reach - s.meter.done} to sweep</span>}<span>{s.meter.cap}</span></p></div> :
      <p>{s.reason}{s.team.length > 0 && s.team !== party && <> {s.team.map(h => h.name).join(', ')}.</>}</p>}
    <Button label={s.button} variant="primary" size="lg" href={s.href} />
  </Step>
}

// `waiting`: how many more targets have a team. The heading is seen when it names a date; "Do now" is what the steps say already.
function DoNow({ day, waiting, said, steps, party }) {
  return <section className="wrap todo">
    {day && <h2 className={day.at == null && day.title === 'Do now' ? 'unseen' : undefined} data-when={day.at == null ? undefined : 'day'} data-at={day.at ?? undefined} data-say="Do now">{day.title}</h2>}
    {said && <p className="glass none">{said} {day && <a href="/today">All of Today</a>}</p>}
    {steps.length > 0 && <ol>{steps.map((s, i) => <Todo key={i} number={i + 1} step={s} party={party} />)}</ol>}
    {(waiting > 0 || day?.next || steps.length > 0) && <p className="onward">
      {(waiting > 0 || day?.next) && <a href="/today" data-when={day?.next ? 'next' : undefined} data-href={day?.next ? '/today#tomorrow' : undefined} data-at={day?.next ? day.at : undefined}
        data-say="Today's targets" hidden={!waiting}>{`${waiting} more on Today`}</a>}
      {steps.length > 0 && <span>Steps go when your next login is read.</span>}
    </p>}
  </section>
}

function FirstUpgrade({ said, href, name, from, to, icon, costs, after, claim, note, changed }) {
  const claims = claim && <a href="/upgrades#claim">{claim}</a>
  if (!name) return <section className="wrap buy bare"><h2>First upgrade</h2><p>{said}</p><p className="onward"><a href={href}>Upgrades</a>{claims}</p></section>
  return <section className={icon ? 'wrap buy' : 'wrap buy plainly'}>
    {icon && <img src={icon} alt="" width="253" height="342" />}
    <div className="what">
      <h2>First upgrade: {name}</h2>
      {to != null && <p className="figure">{from != null ? <>Level {from} <b>to</b> {to}</> : `Level ${to}`}</p>}
      {note && <p>{note}</p>}
      {after && <p>{after}.</p>}
    </div>
    <div className="pay">
      {costs.length > 0 && <dl>{costs.map((c, i) => <div key={i}><dt>{c.name}</dt><dd>{c.amount}</dd></div>)}</dl>}
      {changed && <p>May have changed.</p>}
      <Button label="Open the plan" variant="primary" size="lg" href={href} />
      {claims}
    </div>
  </section>
}

const Word = ({ row, closed }) => <State state={row.state} word={row.state === 'closed' ? closed : undefined} />
const Name = ({ row }) => <h4><a className="cover" href={row.href}>{row.name}</a></h4>

function Road({ row, closed }) {
  return <li className="road">
    <div className="top"><Name row={row} /><Word row={row} closed={closed} /></div>
    {row.meter && <Figure value={row.meter.done} unit={`of ${row.meter.cap}`} />}
    {row.team.length > 0 && <Crew heroes={row.team} />}
    {row.meter && <Meter {...row.meter} />}
    {(row.reach || row.note) && <p>{row.reach}{row.reach && row.note && '. '}{row.note}</p>}
  </li>
}

const Foes = ({ row }) => row.foes.length > 0 && <Crew heroes={row.foes} />

function Boss({ row, closed }) {
  return <article className="scene">
    <div className="tale">
      <Name row={row} /><Word row={row} closed={closed} />
      {row.figure && <Figure {...row.figure} />}
      {row.note && <p>{row.note}</p>}
    </div>
    <Foes row={row} />
    <Party heroes={row.team} />
  </article>
}

function Panel({ summary, closed, rows, others }) {
  const of = group => rows.filter(r => r.group === group)
  const lines = of('line'), towers = ['dura', 'legend'].filter(g => of(g).length), bosses = of('other').filter(r => r.team.length), rest = of('other').filter(r => !r.team.length)
  return <section className="every">
    <div className="wrap title"><h2>Every mode</h2><p>{summary}</p></div>
    {lines.length > 0 && <div className="wrap"><h3>{GROUPS.line}</h3><ul className="roads">{lines.map((r, i) => <Road key={i} row={r} closed={closed} />)}</ul></div>}
    {towers.length > 0 && <div className="shore"><div className="wrap">{towers.map(g => <div key={g} className={`group ${g}`}><h3>{GROUPS[g]}</h3>
      <ul className="towers">{of(g).map((r, i) => <Tower key={i} {...r} closed={closed} />)}</ul></div>)}</div></div>}
    {(bosses.length > 0 || rest.length > 0) && <div className="wrap"><h3>{GROUPS.other}</h3>
      <div className={bosses.length > 0 && rest.length > 0 ? 'bosses beside' : 'bosses'}>
        {bosses.length > 0 && <div className="scenes">{bosses.map((r, i) => <Boss key={i} row={r} closed={closed} />)}</div>}
        {rest.length > 0 && <ul className="rest">{rest.map((r, i) => <li key={i}><Name row={r} />{r.reach && <p>{r.reach}</p>}{r.note && <p>{r.note}</p>}<Word row={r} closed={closed} /><Foes row={r} /></li>)}</ul>}
      </div></div>}
    {others.length > 0 && <div className="wrap"><details className="others" data-key="others"><summary>{`Other open modes (${others.length})`}</summary>
      <ul>{others.map((x, i) => <li key={i}><b>{x.name}</b> {x.text} {x.opens && <When pieces={x.opens} />} {x.closes && <When pieces={x.closes} />}</li>)}</ul>
    </details></div>}
  </section>
}

function End({ season, ends, broken }) {
  const soon = broken || ends?.length > 0
  if (!season && !soon) return null
  return <section className="end"><div className="wrap">
    {season && <div className="left">
      <h2>{season.days != null ? <><b>{season.days} {season.days === 1 ? 'day' : 'days'}</b> left in the season</> : 'The end of the season'}</h2>
      <p><When pieces={season.when} /></p>
    </div>}
    {soon && <div className="glass soon"><h3>Ends soon</h3>
      {broken ? BROKEN : <ul className="list">{ends.map((x, i) => <li key={i} className={x.near ? 'due' : undefined}><span>{x.name}</span><span><When pieces={x.when} /></span></li>)}</ul>}
      <Button label="All on Today" variant="secondary" size="lg" href="/today#ends" />
    </div>}
  </div></section>
}

export default function Home({ hosted, refresh, account, headline, fresh, day, waiting, said, steps, upgrade, panel, panel_broken, others, ends, ends_broken, season, details }) {
  const party = steps.find(s => s.team.length > 0)?.team
  return <main>
    <div id="live" className="home" data-refresh={hosted ? undefined : refresh}>
      <div className="dusk">
        <div className={party ? 'wrap ground' : 'wrap ground alone'}>
          <header><p className="whose">{account}</p><h1>{headline}</h1><FreshLine {...fresh} changed="Bosses and floors may have changed since." /></header>
          {party && <Party heroes={party} />}
        </div>
        <div className="near" />
        <div className="dark">
          <DoNow {...{ day, waiting, said, steps, party }} />
          <FirstUpgrade {...upgrade} />
        </div>
      </div>
      {panel ? <Panel {...panel} others={others} /> : panel_broken && <section className="every"><div className="wrap"><h2>Every mode</h2>{BROKEN}</div></section>}
      <End season={season} ends={ends} broken={ends_broken} />
      <div className="wrap"><Details>
        {details.notes.map((x, i) => <p key={i}>{x}</p>)}
        {details.commands.map(c => <p key={c.code}>{c.text}: <code>{c.code}</code></p>)}
      </Details></div>
    </div>
    <script src={hosted ? '/static/when.js' : '/static/live.js'} defer />
  </main>
}
