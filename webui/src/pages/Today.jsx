// What to play today, target by target (gamelab/web/today.py, `today_doc`; DESIGN.md, section 7).
import { Button, Heading } from '../astryx.js'
import { clock, day, moment } from '../dates.mjs'
import { DataTable } from '../parts/DataTable.jsx'
import { Figure } from '../parts/Figure.jsx'
import { Fold } from '../parts/Fold.jsx'
import { Freshness, shape as freshness } from '../parts/Freshness.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { Meter, shape as meter } from '../parts/Meter.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { State, states } from '../parts/State.jsx'
import { Crew, Party, shape as heroes, Team } from '../parts/Team.jsx'
import { oneOf } from '../shape.mjs'

const state = oneOf(...states)
const count = { left: 'number', max: 'number', said: oneOf('exact', 'at most', 'up to') }
const result = { href: 'text', title: 'code', label: 'code', teams: [heroes], text: 'code', note: 'code', 'saved?': 'number', floors: 'number' }
const battle = {
  'boss?': 'code', state, bosses: ['code'], 'none?': 'code', 'start?': 'text',
  teams: [{ kind: oneOf('best', 'newest-login', 'unusable', 'other-strength'), href: 'text', text: 'code', 'aged?': 'code', limit: 'bool',
    'figure?': { value: 'text', unit: 'text', 'note?': 'text' }, fields: [{ 'title?': 'code', heroes }] }],
}
const card = {
  mode: 'text', title: 'code', state, bare: 'bool', 'why?': 'code', 'attempts?': count, 'read?': { what: 'text', at: 'number' }, 'closes?': 'number',
  assumed: [oneOf('closes', 'calendar')], 'standing?': 'code', battles: [battle],
  'meter?': meter, foes: heroes,  // `foes`: the bosses of a mode
  'progress?': { what: oneOf('floor', 'stage'), 'done?': 'number', 'source?': oneOf('login', 'panel', 'stated'), 'at?': 'number', command: 'code' },
  'line?': { href: 'text', passed: 'bool', 'reach?': 'code', next: [{ stages: 'text', count: 'number', text: 'code' }],
    'team?': { stage: 'number', counts: 'bool', href: 'text', text: 'code', heroes } },
  'tower?': { 'sweep?': ['number'], open: 'bool', 'next_unlock?': 'text', starts: 'bool', rows: [result], passed: [result], uncompared: 'bool',
    lacking: [{ floors: 'text', text: 'code', unusable: [{ floor: 'number', href: 'text', text: 'code' }] }] },
}
const which = oneOf('today', 'tomorrow', 'plan')
export const shape = {
  account: 'text', command: 'code', 'refresh?': { running: 'bool', text: 'code', 'error?': 'code' }, 'seconds?': 'number', notes: ['code'],
  'sheet?': {
    reset: 'number', freshness, reasons: [{ about: 'text', text: 'code' }],
    'runner?': { state: oneOf('running', 'waiting', 'idle', 'held', 'no-answer', 'stopped'), text: 'code', 'fix?': 'code', 'login?': 'code' },
    days: [{ day: which, date: 'text', title: 'text', cards: [card], 'said?': 'text' }],
    counts: [{ day: which, date: 'text', ready: 'number', open: 'number', rest: [{ state, targets: ['code'] }] }],
    'others?': { rows: [{ name: 'code', text: 'text', 'opens?': 'number', 'closes?': 'number' }], quiet: 'number' },
    'ends?': { 'days?': 'number', 'rows?': [{ text: 'code', time: 'number', 'days?': 'number' }] },
    'claims?': [{ text: 'code', 'count?': count, unsure: 'bool' }],
    upgrade: { plan: 'bool', 'login?': 'number', reasons: [{ about: 'text', text: 'code' }], follow: 'bool', costs: 'bool', command: 'code',
      'steps?': [{ kind: oneOf('buy', 'resonance', 'play'), name: 'code', 'from?': 'number', 'to?': 'number', 'cost?': 'code', 'pays?': 'code', why: 'code' }] },
    details: { made: 'text', login: 'text', file: 'code', 'stated?': 'code', unread: ['code'], 'events?': { 'why?': 'code', rows: ['code'] },
      rows: [{ date: 'text', mode: 'code', ids: 'code', team: 'code', state: 'code' }] },
  },
}

const KINDS = { best: null, 'newest-login': 'Best team since the last change', unusable: 'Saved team that does not count', 'other-strength': 'Saved team at another strength' }
const GONE = <p>This part could not be shown.</p>
const several = (n, one, more) => `${n} ${n === 1 ? one : more}`
const amount = c => `${c.said === 'exact' ? '' : `${c.said} `}${c.left} of ${c.max}`

/** The button to a formation: outlined, so that no card is louder than another. */
const Open = ({ href, label = 'See the formation' }) => <Button className="open" variant="secondary" size="md" label={label} href={href} />

/** The one team that a target goes by, when it is one: it stands large in the first target and in the boss's card. */
const teamOf = c => {
  const fields = c.battles[0]?.teams[0]?.fields ?? []
  return c.line?.team?.heroes ?? (c.tower?.starts ? c.tower.rows[0].teams[0] : fields.length === 1 ? fields[0].heroes : null)
}
/** A team in its place; `party` is the one that is drawn large already. */
const Cast = ({ heroes, party }) => heroes !== party && <Team heroes={heroes} />

/** `lead`: the first battle of the target, whose number is its figure. */
function Battle({ battle: b, party, lead }) {
  return <>
    {b.boss && <Heading level={4}>After the kill: {b.boss}</Heading>}
    {b.boss && b.state !== 'ready' && <p><State state={b.state} /></p>}
    {b.bosses.length > 0 && <p>Bosses: {b.bosses.join(', ')}.</p>}
    {b.none && <p>{b.none}</p>}
    {b.teams.map((t, i) => <div className="played" key={i}>
      {KINDS[t.kind] && <p><b>{KINDS[t.kind]}</b></p>}
      {lead && i === 0 && t.figure ? <><Figure value={t.figure.value} unit={t.figure.unit} />{t.figure.note && <p>{t.figure.note}</p>}</> : <p>{t.text}.</p>}
      {t.aged && <p className="muted">This team is {t.aged}.</p>}
      {t.limit && <p className="muted">The tests ended on their limit of battles, so there may be a better team.</p>}
      {t.fields.map((f, n) => <div key={n}>{f.title && <p className="field">{f.title}</p>}<Cast heroes={f.heroes} party={party} /></div>)}
      <Open href={t.href} />
    </div>)}
    {b.start && <p className="muted">{b.start}</p>}
  </>
}

function Line({ line, party }) {
  const all = <a className="tap" href={line.href}>All stages of this line</a>
  if (line.passed) return <><p>You have passed every open stage.</p>{all}</>
  return <>
    {line.reach && <p>{line.reach}</p>}
    {line.team && !line.team.counts && <p><b>Saved team for stage {line.team.stage} that does not count</b></p>}
    {line.team && <Cast heroes={line.team.heroes} party={party} />}
    <ul className="plain">{line.next.map(x => <li key={x.stages}>{x.count === 1 ? 'Stage' : 'Stages'} {x.stages}: {x.text}.</li>)}</ul>
    <div className="acts">{line.team && <Open href={line.team.href} label={`See stage ${line.team.stage}`} />}{all}</div>
  </>
}

const saved = r => r.saved && `Saved ${day(r.saved)}.`

const Results = ({ rows }) => <ul className="results">{rows.map((r, i) => <li key={i}>
  <a className="tap" href={r.href} aria-label={r.title}>{r.label}</a>
  <p>{r.text}</p>
  {r.teams.map((t, n) => <Team key={n} heroes={t} />)}
  <p className="muted">{saved(r)} {r.note}</p>
</li>)}</ul>

function Tower({ tower: t, name, party }) {
  const [first, later] = t.starts ? [t.rows[0], t.rows.slice(1)] : [null, t.rows]
  const last = later.length > 0 && <Fold data-key={`${name}-later`} summary={`${first ? 'Later floors' : 'Floors'} (${several(later.length, 'team', 'teams')})`}><Results rows={later} /></Fold>
  return <>
    {!t.open && <p>{t.sweep ? 'There is no other open floor.' : 'You have passed every open floor.'}{t.next_unlock && ` The next floor opens on ${day(t.next_unlock)}.`}</p>}
    {first && <div className="played">
      <p><b>{first.label}</b>: {first.text}</p>
      {first.teams.map((x, n) => <Cast key={n} heroes={x} party={party} />)}
      <Open href={first.href} />
      <p className="muted">{saved(first)} {first.note}</p>
    </div>}
    {last}
    {t.lacking.map(x => <p key={x.floors}>{x.floors}: {x.text}{x.unusable.length > 0 && <> The saved results: {x.unusable.map((u, i) =>
      <span key={i}>{i > 0 && ', '}<a href={u.href}>floor {u.floor}, {u.text}</a></span>)}.</>}</p>)}
    {t.passed.length > 0 && <Fold data-key={`${name}-passed`} summary={`Floors you have passed (${t.passed.reduce((n, x) => n + x.floors, 0)})`}><Results rows={t.passed} /></Fold>}
    {t.uncompared && <p className="muted">None of these results could be compared with a real battle of this mode yet, so they are less certain than those of the other modes.</p>}
  </>
}

const TOLD = { login: 'as of your login of', panel: "as the tower's screen said on", stated: 'as you said on' }

/** A target. `look`: the `first` of the day in glass and a boss as a `scene`, each with its team as a party; any other is a row. */
function Target({ card: c, name, look }) {
  const p = c.progress, party = look ? teamOf(c) : null
  return <article className={['target', c.bare && 'bare', look === 'first' ? 'glass first' : look].filter(Boolean).join(' ')} data-mode={c.mode}>
    <div className="head"><Heading level={3}>{c.title}</Heading><State state={c.state} /></div>
    {(c.meter || c.foes.length > 0) && <div className="place">
      {c.meter && <><Figure value={c.meter.done} unit={`of ${c.meter.cap}`} /><Meter {...c.meter} /></>}
      {c.foes.length > 0 && <Crew heroes={c.foes} />}
    </div>}
    {party && <Party heroes={party} />}
    <div className="body">
      {c.why && <p>{c.why}</p>}
      {c.state === 'done' && c.attempts?.left === 0 && <p>No attempts left.</p>}
      {c.tower?.sweep && <p><b>Sweep {c.tower.sweep[0] === c.tower.sweep[1] ? `floor ${c.tower.sweep[0]}` : `floors ${c.tower.sweep.join(' to ')}`}</b> in the game, no battle needed.</p>}
      {c.standing && <p>{c.standing}</p>}
      {c.battles.map((b, i) => <Battle key={i} battle={b} party={party} lead={i === 0} />)}
      {c.line && <Line line={c.line} party={party} />}
      {c.tower && <Tower tower={c.tower} name={name} party={party} />}
    </div>
    <div className="facts">
      {c.attempts && <p>Free attempts left: <b>{amount(c.attempts)}</b>.</p>}
      {c.assumed.includes('closes')
        ? <p>The fighting days end on {moment(c.closes)}, if they are counted from the opening day, as we assume. How much health the boss has left now is
          not shown here. New teams for this boss are not tested by themselves yet.</p>
        : c.closes && <p>Open until {moment(c.closes)}.</p>}
      {c.read && <p>{c.read.what} was read from the game on {day(c.read.at)}. It may have changed since.</p>}
      {c.assumed.includes('calendar') && <p>The calendar that was read ends before this day. We assume that it starts again from the front.</p>}
      {p && <p>{p.source ? `You have finished ${p.what} ${p.done}, ${TOLD[p.source]} ${day(p.at)}.` : 'Your floor is not known, so this starts at floor 1.'} <a href="#details">{p.source ? 'Further by now?' : 'Say where you are'}</a></p>}
    </div>
  </article>
}

const BOSSES = ['dream-realm', 'primal-lord']
/** `main`: the day to play now, which has its first target and one boss large. */
function Cards({ day: d, main }) {
  if (!d.cards.length) return <p>{d.said}</p>
  const boss = main ? d.cards.findIndex((c, i) => i > 0 && BOSSES.includes(c.mode) && teamOf(c)) : -1
  return <div className="targets">{d.cards.map((c, i) => <Target key={i} card={c} name={`${d.day}-${i}-${c.mode}`} look={main && i === 0 ? 'first' : i === boss ? 'scene' : null} />)}</div>
}

/** The count of one day. It names its date where the title over it does not. */
function Count({ count: c, dated }) {
  return <div className="count"><Figure value={`${c.ready} of ${c.open}`} unit={dated ? `ready on ${day(c.date)}` : 'ready'} />
    {c.rest.length > 0 && <p className="split">{c.rest.map(x => <State key={x.state} state={x.state} count={x.targets.length} />)}</p>}
  </div>
}

const Others = ({ others: o }) => <Fold className="part" id="others" data-key="others" summary={<h2>Other open modes ({o.rows.length})</h2>}>
  <p className="muted">These are not in the count.</p>
  <DataTable head={[{ label: 'Mode' }, { label: 'Why it has no card' }, { label: 'Open' }]} rows={o.rows.map(x => [<b>{x.name}</b>, x.text,
    [x.opens && `from ${moment(x.opens)}`, x.closes && `until ${moment(x.closes)}`].filter(Boolean).join(' ') || 'End not known'])} />
  {o.quiet > 0 && <p className="muted">Not listed: {o.quiet} open shops, quests, passes, notices, gifts, votes, recruitment pools and other events without battles.</p>}
</Fold>

const until = n => n === 0 ? 'today' : n === 1 ? 'tomorrow' : `in ${n} days`

function Ends({ ends }) {
  if (!ends) return GONE
  if (!ends.rows) return <p>The list of events could not be read.</p>
  if (!ends.rows.length) return <p>Nothing ends in the next {ends.days} days.</p>
  return <ul className="list">{ends.rows.map((x, i) => <li key={i}><span>{x.text}</span><span>{moment(x.time)}{typeof x.days === 'number' && <span className="muted"> {until(x.days)}</span>}</span></li>)}</ul>
}

function Claims({ claims }) {
  if (!claims) return GONE
  if (!claims.length) return <p>Nothing left to claim.</p>
  const has = test => claims.some(test)
  return <>
    <ul className="list">{claims.map((c, i) => <li key={i}><span>{c.text}{c.count && c.unsure && <span className="muted">, if it is open for you</span>}</span><span>{c.count ? amount(c.count) : 'Not known since its reset'}</span></li>)}</ul>
    {has(c => c.count?.said === 'up to') && <p className="muted">“Up to” means that it was refilled at the reset and has not been seen since.</p>}
  </>
}

function Upgrades({ upgrade: u }) {
  const steps = u.steps ?? [], price = u.costs ? '' : ' It may have changed.'
  return <>
    {!u.plan ? <p>No upgrade plan yet.</p> : !u.follow ? <p>No purchase to follow until a new plan is made.</p> : !u.steps ? <p>The upgrade plan could not be read.</p>
      : !steps.length ? <p>Nothing to buy now.</p> : <ol className="buys">{steps.map((x, i) => <li key={i}>
        <b>{x.kind === 'play' ? `Play ${x.name}` : `${x.name}, level ${x.from} to ${x.to}`}</b>
        {x.kind === 'play' && <p>You have saved wins for it. It pays {x.pays}.</p>}
        {x.cost && <p>Costs {x.cost}{x.pays && `, pays ${x.pays}`}.{price}{x.kind === 'buy' && ` Stop at level ${x.to}.`}</p>}
        {x.why && <p className="muted">Why: {x.why}.</p>}
      </li>)}</ol>}
    <p><a className="tap" href="/upgrades">The whole upgrade plan</a></p>
  </>
}

/** Every command and id of the page, and nothing that a player needs. */
function Details({ sheet: s, command, error, notes }) {
  const d = s.details
  const commands = new Map([['Targets of the day', command], ['Upgrade plan', s.upgrade.command], ...(s.runner?.fix ? [["The PC's search", s.runner.fix]] : []),
    ...s.days.flatMap(x => x.cards).filter(c => c.progress).map(c => [`Your place: ${c.title}`, c.progress.command])].map(([name, text]) => [text, name]))
  return <Fold className="part details" id="details" data-key="today-details" summary="Details">
    <p>Made {d.made} from the login of {d.login}: <code>{d.file}</code></p>
    <dl>{[...commands].map(([text, name]) => <div key={text}><dt>{name}</dt><dd><code>{text}</code></dd></div>)}</dl>
    {error && <p>The update of your heroes failed: {error}</p>}
    {notes.map((n, i) => <p key={i}>{n}</p>)}
    {d.stated && <p>{d.stated}</p>}
    {d.unread.length > 0 && <p>Result files that cannot be read: {d.unread.join(', ')}.</p>}
    <DataTable head={['Date', 'Mode', 'Ids', 'Saved team', 'State'].map(label => ({ label }))} rows={d.rows.map(r => [r.date, r.mode, r.ids, r.team, r.state])} />
    {d.events?.why && <p>Events: {d.events.why}</p>}
    {d.events?.rows.length > 0 && <ul>{d.events.rows.map((x, i) => <li key={i}>{x}</li>)}</ul>}
  </Fold>
}

// static/reset.js counts down in it, on a hosted copy only while it is the copy's day
const Left = ({ reset, only }) => <span id="reset" data-at={reset % 86400} data-only={only ?? undefined}>at {clock(reset)}</span>

/** A day of a hosted copy, which is read on other days too: static/when.js says "Play" of the reader's own day and puts it first, and closes the others. */
const Dated = ({ day: d, id, count }) => <Fold className="part" id={id} data-key={`today-${id}`} data-day={Date.parse(d.date) / 1000} open summary={<h2>{d.title}</h2>}>
  {count && <Count count={count} />}
  <Cards day={d} main />
</Fold>

function Sheet({ sheet: s, command, refresh, notes, live }) {
  const [first, ...later] = s.days, count = d => s.counts.find(c => c.day === d?.day), told = live && count(first)
  const fresh = { ...s.freshness, rows: [...s.freshness.rows, ...(s.runner ? [{ name: "The PC's search", text: s.runner.text + (s.runner.login ? ` Last login: ${s.runner.login}.` : '') }] : [])] }
  const jumps = [first && ['play', first.title], ...later.map(d => ['tomorrow', d.title]), s.others && ['others', 'Other open modes'], ['ends', 'Ends soon'],
    ['resets', 'Before the reset'], ['upgrade', 'Upgrades']].filter(Boolean)
  return <>
    <Freshness {...fresh} notes={[...s.reasons, ...s.upgrade.reasons].map(x => x.text).concat(notes.length ? ['The data of this site is older than its program. Details has more.'] : [])} />
    {refresh && <p className="muted">{refresh.text}</p>}
    {told && <Count count={told} dated={first.day === 'plan'} />}
    <Jumps to={jumps} />
    {!live && s.days.map((d, i) => <Dated key={d.date} day={d} id={i ? 'tomorrow' : 'play'} count={count(d)} />)}
    {(live || !first) && <section className="part" id="play"><h2>{first ? first.title : 'Play'}</h2>{first ? <Cards day={first} main /> : <p>No target of any day is known.</p>}</section>}
    {live && later.map(d => <Fold key={d.date} className="part" id="tomorrow" data-key="today-tomorrow" summary={<h2>{d.title}</h2>}>
      {count(d) && <Count count={count(d)} />}
      <Cards day={d} />
    </Fold>)}
    {s.others && <Others others={s.others} />}
    <div className="foot">
    <section className="part" id="ends"><h2>Ends soon</h2><Ends ends={s.ends} /></section>
    <section className="part" id="resets">
      <h2>{live ? `Before the reset at ${clock(s.reset)}` : <>Resets <Left reset={s.reset} only={s.freshness.later} /></>}</h2>
      <p>Days are UTC days. Left to claim {live ? 'before the reset' : `on ${day(s.freshness.later)}`}:</p>
      <Claims claims={s.claims} />
    </section>
    <section className="part" id="upgrade"><h2>Upgrades</h2><Upgrades upgrade={s.upgrade} /></section>
    </div>
    <Details sheet={s} command={command} error={refresh?.error} notes={notes} />
  </>
}

export default function Today({ account, command, refresh, seconds, notes, sheet }) {
  const live = Boolean(seconds)
  return <main className="today">
    {/* the countdown stands outside #live: a page that changes every minute would be put in anew every minute */}
    <PageHead title="Today" account={account}>{live && sheet && <p>Resets <Left reset={sheet.reset} /></p>}</PageHead>
    <div id="live" data-refresh={seconds ?? undefined}>
      {sheet ? <Sheet {...{ sheet, command, refresh, notes, live }} /> : <>
        {refresh && <p className="muted">{refresh.text}</p>}
        <p>Today's targets are not known yet. They appear after the next login is read.</p>
        <Fold id="details" className="part details" data-key="today-details" summary="Details">
          <p>To make them by hand: <code>{command}</code></p>
          {refresh?.error && <p>The update of your heroes failed: {refresh.error}</p>}
          {notes.map((n, i) => <p key={i}>{n}</p>)}
        </Fold>
      </>}
    </div>
    {live && <script src="/static/live.js" defer />}
    {sheet && <script src="/static/reset.js" defer />}
  </main>
}
