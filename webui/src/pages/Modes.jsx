import { Heading } from '../astryx.js'
import { DataTable } from '../parts/DataTable.jsx'
import { Fold } from '../parts/Fold.jsx'
import { Score, score } from '../parts/Formation.jsx'
import { Live } from '../parts/Live.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { age, Crew, Party, Team, shape as teamShape, TeamState } from '../parts/Team.jsx'
import { Fresh, shape as fresh } from '../parts/Fresh.jsx'
import { State } from '../parts/State.jsx'
import { oneOf } from '../shape.mjs'

const NONE = {
  passed: 'Every saved floor of this mode is one you have passed.', nowin: 'No winning team yet.', past: 'No team for this week yet.',
  unplayable: 'No result that can be played yet.',
}
const EMPTY = {
  'no-folder': 'No modes folder is set for this server.', 'no-accounts': 'No account folder with saved results yet.',
  'not-set-up': 'No account is set up on this computer: the folder with the account files is missing.',
}
const TOWER = {
  nowin: 'no winning team yet; see Other results', unplayable: 'no saved result that can be played now; see Other results', unsimulated: 'not simulated yet',
}
const SHOWN = 10  // of one list; the rest is in a fold

const row = {
  result: 'code', href: 'text', title: 'code', 'condition?': 'code', 'floors?': ['number'], text: 'code', 'score?': score, notes: ['code'],
  standing: oneOf('best', 'past', 'nowin', 'other'), fresh: age, 'played?': 'text',
  'week?': { state: oneOf('now', 'past', 'unknown'), 'number?': 'number', 'of?': 'number' },
}
const list = { same: ['code'], rows: [{ ...row, teams: [teamShape] }] }
const none = oneOf(...Object.keys(NONE))

export const shape = {
  'refresh?': 'number', 'empty?': oneOf(...Object.keys(EMPTY)), 'account?': 'text', others: [{ label: 'text', href: 'text' }], 'fresh?': fresh,
  'updating?': { state: oneOf('running', 'failed'), text: 'code' },
  modes: [{ key: 'text', label: 'code', href: 'text', results: 'number', 'none?': none, 'top?': { ...row, teams: [teamShape] } }],
  'open?': {
    key: 'text', label: 'code', close: 'text', 'none?': none, best: list, passed: list, passed_floors: 'number', past: list, other: list,
    towers: [{ name: 'code', state: oneOf(...Object.keys(TOWER)) }],
  },
  'details?': {
    roster: 'code', folder: 'code',
    files: [{ file: 'code', 'href?': 'text', mode: 'code', group: 'code', std_level: 'code', role: 'code', why: 'code', saved: 'text' }],
  },
}

const named = x => <a href={x.href}>{x.condition ? `${x.title}, ${x.condition}` : x.title}</a>

const Standing = ({ mode: m }) => m.top ? <TeamState state={m.top.fresh} /> : m.none === 'nowin' ? <TeamState state="nowin" /> : m.none === 'passed' ? null : <State state="missing" />

/** One row a mode, at its fixed place: how far its best team gets, and the team standing on the row's rule. */
function Overview({ modes, open }) {
  return <ul className="bests">{modes.map(m => <li key={m.key} className={m.key === open ? 'on' : undefined}>
    <div className="top"><h2><a className="mode" href={`${m.href}#open`} aria-current={m.key === open ? 'true' : undefined}>{m.label}</a></h2>
      <Standing mode={m} /><span className="muted">{m.results === 1 ? '1 result' : `${m.results} results`}</span></div>
    {m.top ? <div className="did"><Score text={m.top.text} score={m.top.score} /><p>{named(m.top)}</p></div> : <p className="did muted">{NONE[m.none]}</p>}
    {m.top?.teams.length > 0 && <div className={m.top.teams.length > 1 ? 'crews several' : 'crews'}>{m.top.teams.map((team, i) => <Crew key={i} heroes={team} />)}</div>}
  </li>)}</ul>
}

/** The first of the best results of the open mode: its team stands in the picture. */
function Best({ row }) {
  return <article className="scene best">
    <div className="tale">
      <h3>{named(row)}</h3><TeamState state={row.fresh} />
      <Score text={row.text} score={row.score} />
      {row.notes.length > 0 && <p>{row.notes.join(' ')}</p>}
      {row.played && <p>Played with your heroes of {row.played}.</p>}
    </div>
    <Party heroes={row.teams[0]} />
  </article>
}

function Rows({ rows }) {
  return <DataTable head={[{ label: 'Team' }, { label: 'Result' }, { label: 'Note' }, { label: 'Heroes of' }]} rows={rows.map(x => [
    <>{named(x)}{x.teams.map((team, i) => <Team key={i} heroes={team} />)}</>, x.text, x.notes.length ? x.notes.join(' ') : null, x.played,
  ])} />
}

function List({ id, same, rows }) {
  const rest = rows.slice(SHOWN)
  return <>
    {same.length > 0 && <p className="muted">For each of these: {same.join(' ')}</p>}
    {rows.length > 0 && <Rows rows={rows.slice(0, SHOWN)} />}
    {rest.length > 0 && <Fold data-key={`${id}-rest`} summary={`The rest of this list (${rest.length})`}><Rows rows={rest} /></Fold>}
  </>
}

function OpenMode({ open }) {
  const fold = (part, name, count) => open[part].rows.length > 0 && <Fold data-key={`${open.key}-${part}`} summary={`${name} (${count})`}>
    <List id={`${open.key}-${part}`} {...open[part]} />
  </Fold>
  const [first, ...rest] = open.best.rows, stands = first?.teams.length === 1  // of several teams none is the one
  return <section id="open" className="opened">
    <Heading level={2}>{open.label}</Heading>
    <p><a className="go" href={open.close}>Close this mode</a></p>
    {open.none ? <p>{NONE[open.none]}</p> : <>{stands && <Best row={first} />}<List id={`${open.key}-best`} same={open.best.same} rows={stands ? rest : open.best.rows} /></>}
    {open.towers.map(t => <p key={t.name} className="muted">{`${t.name}: ${TOWER[t.state]}`}</p>)}
    {fold('passed', "Floors you've passed", open.passed_floors)}
    {fold('past', 'Past weeks', open.past.rows.length)}
    {fold('other', 'Other results', open.other.rows.length)}
  </section>
}

function Details({ roster, folder, files, open }) {
  const broken = files.filter(f => !f.href).length
  return <Fold className="tech details" data-key="modes-details" summary="Details">
    <p>Account folder: {folder}. {roster}</p>
    {broken > 0 && <Heading level={2}>{`Files that could not be used (${broken})`}</Heading>}
    {!open && <p>The files of a mode are here when that mode is open.</p>}
    {files.length > 0 && <DataTable rows={files.map(f => [f.href ? <a href={f.href}>{f.file}</a> : f.file, f.mode, f.group, f.std_level, f.role, f.why, f.saved])}
      head={['File', 'Mode', 'Group or stage ids', 'Standard level', 'Role', 'Why not best', 'Saved'].map(label => ({ label }))} />}
  </Fold>
}

export default function Modes({ refresh, empty, account, others, fresh, updating, modes, open, details }) {
  return <Live seconds={refresh}>
    <PageHead title="Modes" account={account} others={others}>
      {fresh && <Fresh {...fresh} />}
    </PageHead>
    {empty && <p className="empty">{EMPTY[empty]}</p>}
    {account && modes.length === 0 && <p className="empty">No saved results yet. They appear here when a search of a mode has saved a team.</p>}
    {modes.length > 0 && <div className="modes">
      <Overview modes={modes} open={open?.key} />
      <p className="muted">Of several floors of a tower the highest stands here, of several bosses the one tested last. Open a mode for all of them.</p>
    </div>}
    {updating && <p data-refreshing={updating.state === 'running' ? '1' : undefined}>{updating.text}</p>}
    {open && <OpenMode open={open} />}
    {details && <Details {...details} open={open} />}
  </Live>
}
