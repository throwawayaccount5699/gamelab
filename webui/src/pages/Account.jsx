import { DataTable } from '../parts/DataTable.jsx'
import { Fold } from '../parts/Fold.jsx'
import { Fresh, shape as fresh } from '../parts/Fresh.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Face, Party, shape as team } from '../parts/Team.jsx'
import { oneOf } from '../shape.mjs'

const hero = { id: 'number', name: 'code', page: 'bool' }
export const shape = {
  state: oneOf('ok', 'none', 'old'), command: 'text', 'version?': { stored: 'code', read: 'text' },
  'roster?': {
    'account?': 'text', label: 'text', fresh, login: 'text', template: 'text', parts_from: oneOf('login', 'template'), rule: 'code', stale: 'bool',
    sort: oneOf('name', 'quality', 'level', 'season', 'power'), desc: 'bool',
    columns: [{ key: oneOf('name', 'quality', 'level', 'season', 'power'), label: 'text', 'order?': oneOf('ascending', 'descending'), href: 'text' }],
    'season?': { equal: 'number', compared: 'number', not_compared: 'number', off_by_one: 'number' },
    played: { differ: 'number', level: 'number', season_level: 'number', quality: 'number' },
    'changes?': {
      'before?': 'text', at: 'text', heroes: 'number', new: [hero], steps: [{ what: 'text', from: 'code', to: 'code', heroes: [hero] }],
    },
    strongest: team,
    'hired?': [{ ...hero, 'face?': 'text', 'until?': 'text', over: 'bool' }],
    heroes: [{
      ...hero, 'face?': 'text', hired: 'bool', quality: 'number', 'quality_name?': 'text', level: 'number', season_level: 'number', 'power?': 'number', 'power_text?': 'text',
      'recorded?': 'number', match: oneOf('equal', 'off by one', 'differs', 'not compared'),
    }],
  },
}

const TITLE = 'My roster'
const number = n => n == null ? '-' : n.toLocaleString('en-US')
const count = n => `${n} hero${n === 1 ? '' : 'es'}`
const Hero = ({ id, name, page }) => page ? <a href={`/hero/${id}`}>{name}</a> : name
const Heroes = ({ list }) => list.map((h, i) => <span key={h.id}>{i > 0 && ', '}<Hero {...h} /></span>)

/** A row's hero: the portrait and the name in one link, where it has a page. */
function Who({ id, name, page, face, hired }) {
  const inner = <><Face src={face} /><span>{name}{hired && <small> (hired)</small>}</span></>
  return page ? <a className="who" href={`/hero/${id}`}>{inner}</a> : <span className="who">{inner}</span>
}

const CELLS = {
  name: h => <Who {...h} />, quality: h => h.quality_name ?? h.quality, level: h => h.level, season: h => h.season_level,
  power: h => h.power_text ?? '-',
}

function Changes({ before, at, new: added, steps }) {
  if (!before) return <p>Only one login is stored, that of {at}. Changes are shown from the second one on.</p>
  return <>
    <p>Between your two newest stored logins, {before === at ? `both of ${at}` : `of ${before} and ${at}`}. {!added.length && !steps.length && 'No hero is new, and none has another quality, level or season level.'}</p>
    {added.length > 0 && <p>New: <Heroes list={added} />.</p>}
    {steps.length > 0 && <DataTable head={[{ label: 'What' }, { label: 'Change' }, { label: 'Heroes' }]} rows={steps.map((s, i) => [s.what, `${s.from} to ${s.to}`,
      s.heroes.length > 10 ? <Fold data-key={`step-${i}`} summary={count(s.heroes.length)}><Heroes list={s.heroes} /></Fold> : <Heroes list={s.heroes} />])} />}
  </>
}

function Hired({ hired }) {
  if (!hired) return <p>The hired heroes have not been read yet.</p>
  if (!hired.length) return <p>No hired hero.</p>
  return <DataTable head={[{ label: 'Hero' }, { label: 'Until' }]} rows={hired.map(h => [<Who {...h} />,
    h.until ? h.over ? `Ended on ${h.until}` : h.until : 'not known'])} />
}

/** How the numbers were made: for who checks the simulator, not for the reader. */
function Made({ account, rule, login, template, parts_from, season: s, played: p, stale, heroes }) {
  const others = heroes.filter(h => h.match !== 'equal')
  return <>
    {account && <p>Account: {account}. The heroes are of the login of {login}.</p>}
    <p>Each hero was played alone, and its numbers are those at battle start under rule {rule}. They are not the grid of the hero pages.</p>
    <p>{parts_from === 'login' ? `The levels, equipment, camp talents and camp pets come from the login of ${login}.` :
      `The levels come from the login of ${login}; the equipment, camp talents, camp pets, magic talents and artifacts come from the account's stage battle template of ${template}.`}</p>
    <p>{p.differ ? `Of ${heroes.length} heroes ${p.differ} were played at another level, season level or quality than the login's (level ${p.level}, season level ${p.season_level}, quality ${p.quality} differ); the power is for the played values.` :
      "Every hero was played at the login's level, season level and quality."}</p>
    {stale && <p>These rows were made with another pack or engine than the cache's: run the command again.</p>}
    <p>{s ? `Season power equals the login's recorded value for ${s.equal} of ${s.compared} compared heroes (${s.not_compared} not compared: no recorded value). ${s.off_by_one ? `${s.off_by_one} of the differences are one.` : ''}` :
      'Season power is not compared: this rule does not use season growth.'}</p>
    {others.length > 0 && <DataTable head={[{ label: 'Hero' }, { label: 'Power', number: true }, { label: 'Recorded by the game', number: true }, { label: 'Match' }]}
      rows={others.map(h => [h.name, number(h.power), number(h.recorded), h.match])} />}
  </>
}

function Roster(r) {
  const c = r.changes
  const changed = c?.before ? c.heroes + c.new.length : null
  return <>
    <div className={r.strongest.length ? 'stand' : 'stand alone'}>
      <PageHead title={TITLE} account={r.label}>
        <Fresh {...r.fresh} />
        <p className="count"><strong>{count(r.heroes.length)}</strong>{changed != null && <>, <a href="#changes">{changed || 'none'} changed between the last two stored logins</a></>}.</p>
      </PageHead>
      {r.strongest.length > 0 && <div className="strongest"><Party heroes={r.strongest} /><p>The strongest by power</p></div>}
    </div>
    <Jumps to={[['heroes', 'Heroes'], ['changes', 'Changes'], ['hired', 'Hired']]} />
    <section className="sec roster" id="heroes"><h2>Heroes</h2>
      <p className="muted">Power is at the start of a battle, worked out by our simulator.{r.played.differ > 0 &&
        ` The power of ${count(r.played.differ)} is for another level, season level or quality than the table shows.`}</p>
      <DataTable head={r.columns.map(x => ({ label: x.label, number: x.key !== 'name', href: x.href, order: x.order }))}
        rows={r.heroes.map(h => r.columns.map(x => CELLS[x.key](h)))} /></section>
    <section className="sec" id="changes"><h2>Changes</h2>{c ? <Changes {...c} /> : <p>No login is stored to compare with.</p>}</section>
    <section className="sec" id="hired"><h2>Hired</h2><Hired hired={r.hired} /></section>
  </>
}

export default function Account({ state, command, version, roster }) {
  return <main className="owned">
    {roster ? <Roster {...roster} /> : <PageHead title={TITLE}><p>{state === 'old' ? 'Your heroes were stored by another version of the site and have to be read again.' :
      'Your heroes have not been read yet. They come from a login on the computer.'}</p></PageHead>}
    <Fold className="fold details" data-key="details" summary="Details">
      {version && <p>The cache's account rows are of version {version.stored}; this code reads version {version.read}.</p>}
      {roster && <Made {...roster} />}
      <p>Read the heroes again: <code>{command}</code></p>
    </Fold>
  </main>
}
