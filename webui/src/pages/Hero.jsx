import { Choices, shape as choices } from '../parts/Choices.jsx'
import { DataTable } from '../parts/DataTable.jsx'
import { Details } from '../parts/Details.jsx'
import { Fold } from '../parts/Fold.jsx'
import { Fresh, shape as fresh } from '../parts/Fresh.jsx'
import { HeroNames, shape as heroes } from '../parts/HeroNames.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { Num, shape as num } from '../parts/Num.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Rich } from '../parts/Rich.jsx'
import { oneOf } from '../shape.mjs'

const options = choices.options
const grid = { head: ['code'], rows: [{ point: 'text', cells: [num] }] }
const values = [{ name: 'code', 'id?': 'code', value: num }]
const both = [{ name: 'code', 'id?': 'code', own: num, battle: num }]
const groups = [{ 'name?': 'code', slot: 'text', rows: [{ level: 'text', 'unlock?': 'text', 'name?': 'code', 'text?': 'rich' }] }]
const pairs = [{ hero: heroes[0], points: 'text', 'range?': 'text' }]
export const shape = {
  id: 'number', name: 'code', 'face?': 'text', 'title?': 'code', 'text?': 'code', 'account?': { label: 'text', fresh }, facts: [['code']], 'asked?': 'code',
  own: {
    state: oneOf('owned', 'hired', 'not', 'unknown', 'old'), 'text?': 'text', command: 'text',
    'copy?': { quality: 'number', 'quality_name?': 'code', level: 'number', season_level: 'number', power: num, login: 'text', rule: 'code', 'recorded?': 'text',
      match: 'text', stale: 'bool', values: both, unnamed: both },
  },
  quality: { shown: 'number', 'name?': 'code', options }, stats_command: 'text',
  'stats?': { near: grid, all: grid, fixed: values, first: values, unnamed: { grid, first: values } },
  'skills?': { shown: oneOf('ep', 'mn'), options, groups, seasons: [{ name: 'code', groups }] }, skills_command: 'text',
  stories: { state: oneOf('ok', 'none', 'no-lore'), 'options?': options, stories: [{ unlock: 'text', text: 'rich' }], command: 'text' },
  pairs: {
    state: oneOf('in', 'small', 'not', 'none'), least: 'number', command: 'text',
    'group?': { heroes: 'number', stages: 'number', href: 'text', points: 'text', 'range?': 'text', together: pairs, apart: pairs },
  },
  made: { codename: 'code', units: 'text', gallery: 'bool' },
}

const NONE = { not: 'You do not own this hero.', unknown: 'Your heroes have not been read yet. They come from a login on the computer.',
  old: 'Your heroes were stored by another version of the site and have to be read again.' }
const number = label => ({ label, number: true })
const Attribute = ({ name, id }) => id ? <a href={`/stats#${id}`}>{name}</a> : name
const Grid = ({ head, rows }) => <DataTable head={[{ label: 'Level' }, ...head.map(number)]} rows={rows.map(r => [r.point, ...r.cells.map((c, i) => <Num key={i} {...c} />)])} />
const Values = ({ list }) => <dl className="values">{list.map(v => <div key={v.name}><dt><Attribute {...v} /></dt><dd><Num {...v.value} /></dd></div>)}</dl>
const Both = ({ list }) => <DataTable head={[{ label: 'Attribute' }, number('Own'), number('At battle start')]}
  rows={list.map(v => [<Attribute {...v} />, <Num {...v.own} />, <Num {...v.battle} />])} />

function Own({ state, text, copy }) {
  if (!copy) return <p className="mine">{state === 'hired' ? `${text}.` : NONE[state]}</p>
  return <>
    {state === 'hired' && <p>{text}.</p>}
    <dl className="mine">
      <div><dt>Quality</dt><dd>{copy.quality_name ?? copy.quality}</dd></div>
      <div><dt>Level</dt><dd>{copy.level}</dd></div>
      <div><dt>Season level</dt><dd>{copy.season_level}</dd></div>
      <div><dt>Power</dt><dd><Num {...copy.power} /></dd></div>
    </dl>
  </>
}

const Skills = ({ groups }) => groups.map((g, i) => <div key={i} className="skill leaf">
  <h3>{g.name ?? g.slot}{g.name && <small>{g.slot}</small>}</h3>
  <DataTable head={[number('Level'), { label: 'Opens at' }, ...(g.name ? [] : [{ label: 'Name' }]), { label: 'Text' }]}
    rows={g.rows.map(r => [r.level, r.unlock, ...(g.name ? [] : [r.name]), r.text && <Rich nodes={r.text} />])} />
</div>)

const Pairs = ({ title, list }) => list.length > 0 && <div><h3>{title}</h3>
  <DataTable head={[{ label: 'Hero' }, number('Points'), number('Range')]} rows={list.map(p => [<HeroNames heroes={[p.hero]} />, p.points, p.range])} /></div>

function WorksWith({ state, least, group: g }) {
  if (state === 'none') return <p>Nothing is measured yet.</p>
  if (state === 'small') return <p>This hero was searched only in groups with fewer than {least} stages that count, too small to measure.</p>
  if (state === 'not') return <p>This hero has not been searched yet, so nothing is known about its pairs.</p>
  return <>
    <p>Points say how much more often teams win with both heroes than each hero's own results would give. Measured over {g.stages} stages with {g.heroes} heroes.</p>
    <p>Teams with this hero win {g.points.replace(/^[-+\u2212]/, '')} points {/^[-\u2212]/.test(g.points) ? 'less' : 'more'} often than the average team{g.range && ` (range ${g.range})`}.</p>
    <div className="two"><Pairs title="Strong together" list={g.together} /><Pairs title="Better apart" list={g.apart} /></div>
    {!g.together.length && !g.apart.length && <p>No pair of this hero is clearly better or worse.</p>}
    <p><a className="go" href={g.href}>All pairs of these heroes</a></p>
  </>
}

function Made({ id, own: { copy, command }, stats, made, commands }) {
  return <Details>
    <p>Hero number {id}, codename {made.codename}. Units it brings: {made.units}. In the game's gallery: {made.gallery ? 'yes' : 'no'}.</p>
    {copy && <>
      <p>Your copy is from the login of {copy.login}. It was played alone; its power and its values are those at battle start under rule {copy.rule}. "Own" is the engine's fixed_attribs, "At battle start" its attribs.
        {copy.recorded && ` Recorded season power: ${copy.recorded} (${copy.match}).`}</p>
      {copy.stale && <p>These rows were made with another pack or engine than the cache's: run the command again.</p>}
    </>}
    <p>The numbers under Stats come from the game's own hero panel, at the levels that are stored. None is worked out between two of them.</p>
    {copy?.unnamed.length > 0 && <><h2>Your copy: attributes without a name in the game</h2><Both list={copy.unnamed} /></>}
    {stats?.unnamed.first.length > 0 && <><h2>At level 1: attributes without a name in the game</h2><Values list={stats.unnamed.first} /></>}
    {stats?.unnamed.grid.head.length > 0 && <><h2>At every level: attributes without a name in the game</h2><Grid {...stats.unnamed.grid} /></>}
    <p>To make what is missing: {commands.map((c, i) => <span key={c}>{i > 0 && ', '}<code>{c}</code></span>)}</p>
  </Details>
}

export default function Hero({ id, name, face, title, text, account, facts, asked, own, quality, stats, stats_command, skills, skills_command, stories, pairs, made }) {
  return <main className="hero">
    <div className="meet">
      <PageHead back={[{ href: '/heroes', name: ['Heroes'] }]} title={name}>
        {title && <p className="muted">{title}</p>}
        {account && <Fresh {...account.fresh} />}
      </PageHead>
      {face ? <img className="self" src={face} alt="" width="180" height="248" /> : <span className="self blank" />}
      <section id="account" className="glass"><h2>On your account{account && <small> {account.label}</small>}</h2><Own {...own} /></section>
    </div>
    <Jumps to={[['account', 'On your account'], ['skills', 'Skills'], ['stats', 'Stats'], ['stories', 'Stories'], ['pairs', 'Works with']]} />
    {text && <p className="text">{text}</p>}
    <dl className="facts">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    {own.copy && <Fold className="fold" data-key="battle" summary={`Your copy at the start of a battle (${own.copy.values.length} attributes)`}><Both list={own.copy.values} /></Fold>}
    <p><a className="go" href="/account">My roster</a><a className="go" href="/stats">Compare heroes</a></p>
    <section className="sec" id="skills"><h2>Skills</h2>
      {skills ? <><Choices name="Text" options={skills.options} /><Skills groups={skills.groups} />
        {skills.seasons.map(s => <div key={s.name}><h3 className="season">Only in {s.name}</h3><Skills groups={s.groups} /></div>)}</> : <p>The skills of this hero have not been read yet.</p>}
    </section>
    <section className="sec" id="stats"><h2>Stats at {quality.name ?? `quality ${quality.shown}`}</h2>
      <Choices name="Quality" options={quality.options} />
      {asked && <p><strong>{asked}</strong></p>}
      {stats ? <>
        <p>{own.copy ? 'The stored levels next to yours.' : 'A few of the stored levels.'}</p>
        <Grid {...stats.near} />
        <Fold className="fold" data-key="levels" summary={`All stored levels (${stats.all.rows.length})`}><Grid {...stats.all} /></Fold>
        {stats.fixed.length > 0 && <Fold className="fold" data-key="fixed" summary={`The same at every level (${stats.fixed.length})`}><Values list={stats.fixed} /></Fold>}
        <Fold className="fold" data-key="first" summary={`All attributes at level 1 (${stats.first.length})`}><Values list={stats.first} /></Fold>
      </> : <p>The numbers of this hero at this quality have not been read yet.</p>}
    </section>
    <section className="sec" id="stories"><h2>Stories{stories.stories.length > 0 && <small> {stories.stories.length}</small>}</h2>
      {stories.options && <Choices name="Text for" options={stories.options} />}
      {stories.state === 'ok' ? stories.stories.map((s, i) => <article key={i} className="story leaf"><h3>Story {i + 1}<small>{s.unlock}</small></h3><p><Rich nodes={s.text} /></p></article>) :
        <p>{stories.state === 'none' ? 'The game has no stories of this hero.' : 'The stories have not been read from the game yet.'}</p>}
    </section>
    <section className="sec" id="pairs"><h2>Works with</h2><WorksWith {...pairs} /></section>
    <Made id={id} own={own} stats={stats} made={made} commands={[own.command, stats_command, skills_command, stories.command, pairs.command]} />
  </main>
}
