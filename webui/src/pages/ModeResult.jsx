import { Heading } from '../astryx.js'
import { Fold } from '../parts/Fold.jsx'
import { Board, cell } from '../parts/Board.jsx'
import { artifact, Picture, picture, Score, score, unit, Units } from '../parts/Formation.jsx'
import { Fresh, shape as aged } from '../parts/Fresh.jsx'
import { Live } from '../parts/Live.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { age, Face, Party, TeamState } from '../parts/Team.jsx'
import { oneOf } from '../shape.mjs'

const STANDS = {
  best: 'The best saved result of its kind', past: 'The best saved result of a week that is over', nowin: 'No winning team yet', other: 'Not the best saved result',
}
const team = {
  title: 'code', 'text?': 'code', 'picture?': picture, 'board?': { squares: [cell] }, units: [unit],
  'artifact?': artifact, notes: ['code'],
  'records?': 'code', 'boss?': { name: 'code', 'face?': 'text' },  // `records`: whose levels, tiers and charms stand in the list, where the page's login does not say it
}

// a file that could not be read has the first line and `details` alone
export const shape = {
  state: oneOf('shown', 'unreadable'), account: 'code', back: 'text', 'refresh?': 'number',
  'updating?': { state: oneOf('running', 'failed'), text: 'code' }, 'mode?': { key: 'text', label: 'code' }, 'title?': 'code', 'condition?': 'code',
  'week?': { state: oneOf('now', 'past', 'unknown'), 'number?': 'number', 'of?': 'number' }, 'text?': 'code', 'score?': score,
  'standing?': oneOf(...Object.keys(STANDS)), 'why?': 'code', 'fresh?': age, 'aged?': aged, 'played?': 'text',
  'others?': [{ number: 'number', title: 'code', href: 'text' }], 'notes?': ['code'], 'teams?': [team],
  details: { lines: ['code'], teams: [{ title: 'code', notes: ['code'] }], 'damage?': 'code' },
}

/** One formation: the board with its heroes, else the heroes alone, then the list with the links and what the drawn picture says. */
function Team({ team, id, said, alone }) {
  const { board, picture, units, boss } = team, heroes = units.filter(u => u.kind === 'hero')
  const text = team.text && team.text !== said ? team.text : null
  return <section className="formation" id={id}>
    <Heading level={2}>{alone ? 'Formation' : team.title}</Heading>
    {!alone && text && <p>{text}</p>}
    <div>
      {(board || heroes.length > 0) && <div className="field">
        {boss && <p className="versus"><Face src={boss.face} /><span>Against <b>{boss.name}</b></span></p>}
        {board ? <Board squares={board.squares} units={units} /> : <Party heroes={heroes} />}
      </div>}
      {picture && <Picture picture={picture} title={team.title} id={id} />}
    </div>
    <div>
      <Units units={units} artifact={team.artifact} numbered={Boolean(board)} />
      {team.records && <p className="muted">{team.records}</p>}
      {alone && text && <p className="muted">{picture ? <>The picture shows this formation's own test: {text}. The result at the top can be from another test of the same team.</> : <>Saved with this formation: {text}</>}</p>}
      {team.notes.map((n, i) => <p key={i} className="muted">{n}</p>)}
    </div>
  </section>
}

function Tech({ lines, teams, damage, units }) {
  return <Fold className="tech details" data-key="result-details" summary="Details">
    {lines.map((x, i) => <p key={i}>{x}</p>)}
    {teams.map((t, n) => <div key={n}>
      <Heading level={2}>{t.title}</Heading>
      <ol className="slots">{units[n].map((u, i) => <li key={i} data-kind={u.kind} data-tid={u.id}>
        {`${u.name} (unit ${u.id}, ${u.kind}): ${u.square == null ? 'no square' : `square ${u.square}`}`}</li>)}</ol>
      {t.notes.map((x, i) => <p key={i}>{x}</p>)}
    </div>)}
    {damage && <p>{damage}</p>}
  </Fold>
}

const back = to => [{ href: '/', name: ['Home'] }, { href: '/today', name: ['Today'] }, { href: to, name: ['Modes'] }]

export default function ModeResult({ state, account, back: to, refresh, updating, title, condition, text, score, standing, why, fresh, aged, played, others, notes, teams, details }) {
  if (state === 'unreadable') return <Live seconds={refresh}>
    <PageHead back={back(to)} title="This result cannot be shown" account={account}><p data-error="1">The file could not be read.</p></PageHead>
    <Tech {...details} units={[]} />
  </Live>
  return <Live seconds={refresh}>
    <PageHead back={back(to)} title={condition ? `${title}, ${condition}` : title} account={account}>{aged && <Fresh {...aged} />}</PageHead>
    <div className="result"><Score text={text} score={score} data-score="1" /><TeamState state={fresh} />
      <p className="muted">{STANDS[standing]}{why ? `: ${why.replace(/\.$/, '')}` : ''}{played ? `, played with your heroes of ${played}` : ''}.</p></div>
    {others.length > 0 && <p data-others="1">Other teams of this result: {others.map(o => <a key={o.href} className="go" href={o.href}>{`${o.number}. ${o.title}`}</a>)}</p>}
    {teams.map((t, i) => <Team key={i} team={t} id={`team-${i + 1}`} said={text} alone={teams.length === 1} />)}
    {(notes.length > 0 || updating) && <section className="notes">
      <Heading level={2}>About this result</Heading>
      {updating && <p data-refreshing={updating.state === 'running' ? '1' : undefined}>{updating.text}</p>}
      {notes.map((n, i) => <p key={i} data-note="1">{n}</p>)}
    </section>}
    <Tech {...details} units={teams.map(t => t.units)} />
  </Live>
}
