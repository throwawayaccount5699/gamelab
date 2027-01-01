import { Button } from '../astryx.js'
import { DataTable } from '../parts/DataTable.jsx'
import { Details } from '../parts/Details.jsx'
import { Figure } from '../parts/Figure.jsx'
import { Fold } from '../parts/Fold.jsx'
import { FreshLine, shape as fresh } from '../parts/FreshLine.jsx'
import { Meter, shape as meter } from '../parts/Meter.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Pager, shape as pager } from '../parts/Pager.jsx'
import { about, Held, held, Lost, Played, run, Runs } from '../parts/Plan.jsx'
import { Mark } from '../parts/State.jsx'
import { Crew, shape as heroes, Team } from '../parts/Team.jsx'
import { oneOf } from '../shape.mjs'

// what the searches of a stage found: the words, and the mark of the grid
const FOUND = { every: ['Wins every test', 'done', 'good'], some: ['Wins some tests', 'unfinished'], nowinner: ['None wins', 'blocked'], none: ['Not searched'] }
const PLACE = {
  passed: 'You have passed every stage of this line.',
  unknown: 'Your place on this line is not known yet, so it opens at the first stage. It appears after the next login is read.',
}
const team = {
  heroes, 'one?': 'text', won: 'number', of: 'number', 'secs?': 'text', 'held?': held, lost: [{ number: 'number', href: 'text' }], carried: 'bool', unplayed: 'number',
  'errors?': { n: 'number', of: 'number' },
}
const plan = { ...about, covered: 'number', stages: 'number', teams: 'number', rows: [{ state: oneOf('covered', 'open', 'unknown'), runs: [run], stages: 'number', 'team?': team }] }

export const shape = {
  hosted: 'bool', account: 'text', name: 'text', 'season?': 'text', fresh, place: oneOf('next', 'passed', 'unknown'), 'next?': { number: 'number', href: 'text' }, 'reach?': 'number', 'meter?': meter, team: heroes,
  keys: [{ state: oneOf('all', ...Object.keys(FOUND)), count: 'number', href: 'text', on: 'bool' }], shown: 'number', 'pager?': pager,
  cells: [{ href: 'text', 'number?': 'number', state: oneOf(...Object.keys(FOUND)), next: 'bool' }], 'plan?': plan, details: ['code'],
}

const BARE = { open: 'No team tried here wins every test battle.', unknown: 'Not searched yet, and no team reaches across.' }

function Use({ team, stages }) {
  if (!team) return null
  return <>
    <Team heroes={team.heroes} />
    {team.held && <p><Held {...team.held} />{team.lost.length > 0 && <> <Lost stages={team.lost} /></>}</p>}
    {team.unplayed > 0 && <p>Not played yet on {team.unplayed} of {stages} stages.</p>}
    {team.one && <p>{team.one}</p>}
    {team.carried && !team.one && <p>Taken over from other stages; no search was made here with your own heroes.</p>}
    {team.errors && <p>{team.errors.n} of {team.errors.of} battles did not finish.</p>}
  </>
}

function Plan({ rows, covered, stages, teams, battles, ...age }) {
  return <Fold className="sheet" id="push" data-key="push" summary={`How far your teams reach (${covered} of ${stages} stages)`}>
    <p>{teams === 1 ? '1 team wins' : `${teams} teams win`} {covered} of the {stages} stages ahead. <Played {...age} /> Each stage had {battles} test battles{rows.some(r => r.team?.one) && ', except where a team was accepted on one battle'}; an extra battle is one that no search used.</p>
    <DataTable head={[{ label: 'Stages' }, { label: 'Team' }, { label: 'Won', number: true }, { label: 'Seconds', number: true }]} rows={rows.map(r => [
      <span className="runs" data-status={r.state}><Runs runs={r.runs} />{r.stages > 1 && ` (${r.stages} stages)`}</span>,
      r.team ? <Use {...r} /> : BARE[r.state], r.team && (r.team.one && !r.team.of ? 'One battle a stage' : `${r.team.won} of ${r.team.of}`), r.team?.secs])} />
  </Fold>
}

const label = (cell, word) => `${cell.number == null ? 'A stage without a number' : `Stage ${cell.number}`}, ${word.toLowerCase()}${cell.next ? ', your next stage' : ''}`

export default function Line({ hosted, account, name, season, fresh, place, next, reach, meter, team, keys, shown, pager, cells, plan, details }) {
  return <main className="line">
    <PageHead back={[{ href: '/lines', name: ['Stage lines'] }]} title={name} account={account}>
      <FreshLine {...fresh} changed="The account may have changed since." />
      {season && <p className="muted">{season}</p>}
    </PageHead>
    <section className="road here">
      {meter && <Figure value={meter.done} unit={`of ${meter.cap}`} />}
      {team.length > 0 && <Crew heroes={team} />}
      {meter && <Meter {...meter} />}
      {place === 'next' && reach != null && <p>Your teams reach stage {reach}</p>}
      {place === 'next' ? <div className="onward"><Button label={`Your next stage: ${next.number}`} variant="primary" size="lg" href={next.href} />
        {cells.some(c => c.next) && <a className="tap" href="#next">Find it in the list</a>}</div> : <p className="muted">{PLACE[place]}</p>}
    </section>
    <div className="keys" role="group" aria-label="Show the stages">
      {keys.map(k => <a key={k.state} href={k.href} aria-current={k.on ? 'true' : undefined}>
        {FOUND[k.state]?.[1] && <Mark state={FOUND[k.state][1]} tone={FOUND[k.state][2]} />}<span>{k.state === 'all' ? 'All' : FOUND[k.state][0]}</span> <b>{k.count.toLocaleString('en')}</b></a>)}
    </div>
    {pager && <Pager {...pager} />}
    {shown === 0 ? <p>No stage of this line is like that. <a href={keys[0].href}>Show all stages</a></p> : <div className="cells" id="grid">
      {cells.map(c => { const [word, mark, tone] = FOUND[c.state]; return <a key={c.href} href={c.href} id={c.next ? 'next' : undefined} data-state={c.state} title={word} aria-label={label(c, word)}>
        <span>{c.number ?? '–'}{mark && <Mark state={mark} tone={tone} />}</span>{c.next && <small>next</small>}</a> })}
    </div>}
    {pager && <Pager {...pager} />}
    {plan && <Plan {...plan} />}
    <Details>{details.map((x, i) => <p key={i}>{x}</p>)}</Details>
    {hosted && <script src="/static/when.js" defer />}
  </main>
}
