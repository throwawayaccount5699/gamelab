import { Choices, shape as choices } from '../parts/Choices.jsx'
import { DataTable } from '../parts/DataTable.jsx'
import { Details } from '../parts/Details.jsx'
import { Figure } from '../parts/Figure.jsx'
import { Fold } from '../parts/Fold.jsx'
import { HeroNames, shape as heroes } from '../parts/HeroNames.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Party } from '../parts/Team.jsx'

const hero = heroes[0]
const pairs = [{ heroes, points: 'text', 'range?': 'text', 'same?': 'text' }]
export const shape = {
  says: 'text', 'newer?': 'text', groups: choices.options, lines: choices.options, chance: 'text', together: pairs, apart: pairs,
  heroes: [{ hero, points: 'text', 'range?': 'text', clear: 'bool' }], teams: { stages: 'number', rows: [{ heroes, won: 'number' }] },
  all: { heroes: ['code'], rows: [{ hero, cells: [{ points: 'text', clear: 'bool' }] }] }, details: ['text'],
}
const SHOWN = 10  // of one list; the rest is in a fold

const number = label => ({ label, number: true })
const Names = ({ hero: h }) => <HeroNames heroes={[h]} />

function Pairs({ id, rows, none }) {
  if (!rows.length) return <p className="empty">{none}</p>
  const table = list => <DataTable head={[{ label: 'Pair' }, number('Points'), number('Range'), number('Same on')]}
    rows={list.map(r => [<HeroNames heroes={r.heroes} join=" and " />, r.points, r.range, r.same && `${r.same} lines`])} />
  return <>{table(rows.slice(0, SHOWN))}
    {rows.length > SHOWN && <Fold className="fold" data-key={id} summary={`The rest of this list (${rows.length - SHOWN})`}>{table(rows.slice(SHOWN))}</Fold>}</>
}

// The team that won most stands in the picture too.
function Teams({ stages, rows }) {
  const [best] = rows
  const table = list => <DataTable head={[{ label: 'Team' }, number(`Stages won, of ${stages}`)]} rows={list.map(r => [<HeroNames heroes={r.heroes} />, r.won])} />
  return <>
    <div className="topteam"><Figure value={best.won} unit={`stages won, of ${stages}`} /><Party heroes={best.heroes} /></div>
    {table(rows.slice(0, SHOWN))}
    {rows.length > SHOWN && <Fold className="fold" data-key="teams-rest" summary={`The rest of this list (${rows.length - SHOWN})`}>{table(rows.slice(SHOWN))}</Fold>}
  </>
}

export default function Synergy({ says, newer, groups, lines, chance, together, apart, heroes, teams, all, details }) {
  return <main className="synergy">
    <PageHead title="Hero synergy"><p>{says}</p>{newer && <p className="muted">{newer}</p>}</PageHead>
    <Choices name="Heroes tested" options={groups} />
    <Choices name="Stages" options={lines} />
    <Jumps to={[['together', 'Strong together'], ['apart', 'Better apart'], ['heroes', 'Heroes that help most'], ['teams', 'Teams that won most'], ['all', 'All pairs']]} />
    <p>{chance}</p>
    <div className="two">
      <section className="sec" id="together"><h2>Strong together</h2><Pairs id="together-rest" rows={together} none="No pair is clearly better together here." /></section>
      <section className="sec" id="apart"><h2>Better apart</h2><Pairs id="apart-rest" rows={apart} none="No pair is clearly worse together here." /></section>
      <section className="sec" id="heroes"><h2>Heroes that help most</h2>
        <DataTable head={[{ label: 'Hero' }, number('Points'), number('Range'), { label: 'How sure' }]}
          rows={heroes.map(h => [<Names {...h} />, h.points, h.range, h.clear ? 'Clear' : <span className="muted">Not clear</span>])} /></section>
      <section className="sec" id="teams"><h2>Teams that won most</h2>
        {teams.rows.length ? <Teams {...teams} /> : <p className="empty">No team won here yet.</p>}</section>
    </div>
    <section className="sec" id="all"><Fold className="fold" data-key="all" summary={<h2>All pairs</h2>}>
      <p>Points of each hero with every other. The clear ones are bold.</p>
      <DataTable head={[{ label: 'Hero' }, ...all.heroes.map(number)]} rows={all.rows.map(r => [<Names {...r} />, ...r.cells.map((c, i) => c.clear ? <strong key={i}>{c.points}</strong> : <span key={i} className="muted">{c.points}</span>)])} />
    </Fold></section>
    <p><a className="go" href="/guide">Formation guide</a></p>
    <Details>{details.map((x, i) => <p key={i}>{x}</p>)}</Details>
  </main>
}
