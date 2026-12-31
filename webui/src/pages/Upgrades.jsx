import { DataTable } from '../parts/DataTable.jsx'
import { Fold } from '../parts/Fold.jsx'
import { Figure } from '../parts/Figure.jsx'
import { Fresh, shape as fresh } from '../parts/Fresh.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { Live } from '../parts/Live.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { shape as when, When } from '../parts/When.jsx'
import { oneOf } from '../shape.mjs'

// 'code': the names come from the plan file, and one with a markup sign in it is shown as it is
const reward = { reward: 'code', amount: 'number', proof: 'code' }
const won = { wins: 'number', of: 'number' }
const parts = {
  'claim?': { rewards: 'number', pays: 'code' },
  'now?': {
    items: [{ kind: oneOf('buy', 'resonance', 'play'), name: 'code', 'from?': 'number', 'to?': 'number', 'cost?': 'code', 'pays?': 'code', why: 'code',
      'icon?': 'text', costs: [{ name: 'code', amount: 'text' }] }],
    'set_back?': { name: 'code', from: 'number', to: 'number', need: 'number', material: 'code', short: 'number', without: 'number' },
  },
  'trade?': [{
    family: oneOf('Phantom', 'artifact'), why: 'code', count: 'number', can: 'number', any: 'bool', 'level?': 'number', names: ['code'], pick: ['code'],
    'trade?': {
      material: 'code', left: 'number', short: 'number', need: 'number', 'name?': 'code', level: 'number', before: 'number', 'next?': { ...reward, covers: 'bool' },
      also: [{ material: 'code', need: 'number', have: 'number', 'later?': 'number' }],
    },
  }],
  'what_if?': {
    rows: [{
      stage: 'number', name: 'code', upgrade: 'code', said: 'code', 'with?': won, 'without?': won,
      verdict: oneOf('confirmed', 'weak', 'not the upgrade', 'no flip', 'not established', 'not played', 'out of date', 'not known'),
    }],
    whole: [{ name: 'code', to: 'number', why: 'code' }],
  },
  'held?': { items: [{ name: 'code', 'icon?': 'text', from: 'number', to: 'number', skill: 'bool', cost: 'code' }], command: 'code' },
  'blocked?': {
    items: [{ name: 'code', 'icon?': 'text', from: 'number', to: 'number', 'short?': 'code', 'why?': 'code', next: [{ material: 'code', 'reward?': reward }] }],
    ends: [{ name: 'code', why: 'code' }], idle: [{ names: ['code'], for: ['code'] }], no_levels: [['code']],
  },
  'income?': [{ name: 'code', pays: 'code' }],
  'holds?': [{ name: 'code', left: 'number' }],
  'records?': [{
    where: 'code', family: oneOf('Phantom', 'artifact'),
    teams: [{ source: 'code', fresh: 'bool', uses: [{ 'name?': 'code', teams: 'number', of: 'number' }] }],
    records: [{ name: 'code', teams: 'number', of: 'number', levels: ['number'], 'own?': 'number' }],
  }],
  'days?': { 'left?': 'number', date: when },
}
export const shape = {
  account: 'text', label: 'text', command: 'text', state: oneOf('shown', 'none', 'unreadable'),
  refresh: { state: oneOf('running', 'failed', 'none'), 'text?': 'code', 'seconds?': 'number' },
  'plan?': {
    fresh, login: 'text', follow: 'bool',
    lost: [oneOf(...Object.keys(parts).map(k => k.slice(0, -1)))], ...parts,
  },
}

const number = n => n.toLocaleString('en-US')
const and = names => names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`
const step = x => `${x.name}: level ${x.from} to ${x.to}`
/** The picture of an upgrade in a row; without one its place stays, so that the names stand under each other. */
const Icon = ({ src }) => <span className="relic">{src && <img src={src} alt="" loading="lazy" />}</span>

function Claim({ rewards, pays }) {
  const one = rewards === 1
  return <p className="glass claim"><strong>{pays}</strong> <span>from {rewards} season stage reward{one ? '' : 's'} you have reached and not claimed. The list below counts on {one ? 'it' : 'them'}.</span></p>
}

const Costs = ({ costs }) => costs.length > 0 && <dl>{costs.map((c, i) => <div key={i}><dt>{c.name}</dt><dd>{c.amount}</dd></div>)}</dl>
const Stop = ({ kind, to, pays }) => (kind === 'buy' || pays) && <p>{kind === 'buy' && `Stop at level ${to}.`}{pays && ` Pays ${pays}.`}</p>

/** The first purchase, as Home has it. */
const First = x => <li className={x.icon ? 'buy' : 'buy plainly'}>
  {x.icon && <img src={x.icon} alt="" width="253" height="342" />}
  <div className="what"><h3>{x.name}</h3><p className="figure">Level {x.from} <b>to</b> {x.to}</p>{x.why && <p>Why: {x.why}.</p>}</div>
  <div className="pay"><Costs costs={x.costs} /><Stop {...x} /></div>
</li>

const Next = x => <li className="after">
  <Icon src={x.icon} />
  {x.kind === 'play' ? <div><h3>Play {x.name}</h3><p>You have saved wins with the account of this plan.</p></div> :
    <div><h3>{x.name}</h3><p className="levels">Level {x.from} to {x.to}</p>{x.why && <p>Why: {x.why}.</p>}</div>}
  <div className="pay"><Costs costs={x.costs} /><Stop {...x} /></div>
</li>

function Now({ items, set_back: b }) {
  const first = items.findIndex(x => x.kind !== 'play')
  return <>
    {items.length ? <ol className="order">{items.map((x, i) => i === first ? <First key={i} {...x} /> : <Next key={i} {...x} />)}</ol> : <p>Nothing to buy now.</p>}
    {b && <p className="muted">This puts one other upgrade further off: {b.name} level {b.from} to {b.to} (its next skill level) needs {number(b.need)} {b.material}. After this list you
      are {number(b.short)} short, {b.without ? `instead of ${number(b.without)}` : 'and you could pay it now'}.</p>}
  </>
}

function Undecided({ family, why, count: n, can, any, level, names, pick, trade: t }) {
  const to = level == null ? 'the level before their next skill' : `level ${level}`
  return <>
    <p>Which {family} to raise furthest is not decided{why && `: ${why}`}.</p>
    {n > 0 && <p>{
      can === n ? `${and(names)}: all of them can go to ${to} now.` :
      can === 0 ? `${and(names)}: none of them can go to ${to} now without giving something up.` :
      `${any ? 'Any ' : ''}${can} of these ${n} can go to ${to} now: ${and(names)}. The list above takes ${and(pick)}.`}</p>}
    {n > 0 && t && <>
      <p>Buying all {n} now would {t.left >= 0 ? `leave ${number(t.left)} ${t.material}` : `cost ${number(-t.left)} ${t.material} more than you have`}, {number(t.short)} short
        of the {number(t.need)} that then takes {t.name ?? `one ${family}`} to level {t.level}. {t.before ? `You are ${number(t.before)} short of that before buying any.` :
        `With ${can || 'none'} of them every ${family} can still reach its last level.`}</p>
      <ul>
        <li>{t.next ? `${t.next.covers ? 'The next reward that would cover it' : 'No single reward covers it. The largest next one'}: ${t.next.reward}, ${number(t.next.amount)} ${t.material}; ${t.next.proof}.` :
          `No reward with ${t.material} is left this season.`}</li>
        {t.also.map((a, i) => <li key={i}>Level {t.level} also needs {number(a.need)} {a.material}: after the list above you have {number(a.have)}.
          {a.later != null && ` Stages and floors you won with an earlier login would pay ${number(a.later)}, not counted.`}</li>)}
      </ul>
    </>}
  </>
}

function WhatIf({ rows, whole }) {
  const count = n => n ? `${n.wins} of ${n.of}` : '-'
  return <>
    <p>These battles are played with upgrades you do not have. They are not results of your account. A result holds up when the team wins at least half the time
      with the upgrade, and no team does without it.</p>
    <DataTable head={[{ label: 'Stage' }, { label: 'With this upgrade' }, { label: 'Answer' }, { label: 'Won with it', number: true }, { label: 'Won without', number: true }]}
      rows={rows.map(r => [<a href={`/stage/${r.stage}`}>{r.name}</a>, r.upgrade, r.said, count(r.with), count(r.without)])} />
    {whole.length > 0 && <>
      <p>These hold up, but only as a whole: a part of one is not proven. They are not in the list for this reason:</p>
      <ul>{whole.map((p, i) => <li key={i}>{p.name} to level {p.to}: {p.why}</li>)}</ul>
    </>}
  </>
}

function Held({ items }) {
  return <>
    <p>Do not buy these yet. You could pay each one, but it takes material that another upgrade may need more. What-if battles can settle it.</p>
    <ul className="rows waiting">{items.map((h, i) => <li key={i}><Icon src={h.icon} /><span>{step(h)}{h.skill && ' (skill level)'}</span><p>Costs {h.cost}.</p></li>)}</ul>
  </>
}

function Blocked({ items, ends, idle, no_levels }) {
  return <>
    {items.length + ends.length > 0 ? <ul className="rows waiting">
      {items.map((b, i) => <li key={i}>
        <Icon src={b.icon} />
        <strong>{step(b)}</strong>
        <div><p>{b.short ? `${b.short} short.` : `${b.why[0].toUpperCase()}${b.why.slice(1)}.`}</p>
          {b.next.map((k, j) => <p key={j} className="muted">{k.reward ? `Next reward with ${k.material}: ${k.reward.reward}, ${number(k.reward.amount)}; ${k.reward.proof}.` :
            `No reward with ${k.material} is left this season.`}</p>)}</div>
      </li>)}
      {ends.map((t, i) => <li key={`end-${i}`}><Icon /><strong>{t.name}</strong><p>It cannot reach its last level: {t.why}.</p></li>)}
    </ul> : <p>Nothing.</p>}
    {idle.map((x, i) => <p key={i}>Left alone: {and(x.names)}. None of your saved teams use them most, so their material is kept for {and(x.for)}.</p>)}
    {no_levels.map((names, i) => <p key={i}>Your teams use {and(names)}, which has no levels to buy this season.</p>)}
  </>
}

const Income = ({ rows }) => <>
  <p>Your saved wins here are from an earlier login or game version. Search these stages again with the account of your newest login before you rely on them.</p>
  <DataTable head={[{ label: 'Where' }, { label: 'Pays' }]} rows={rows.map(p => [p.name, p.pays])} />
</>

const Holds = ({ rows, login }) => <>
  <p>What is left of the season's materials after every step above, counted from {login ? `your login of ${login}` : 'a login that is not known'}.</p>
  <dl className="rest-of">{rows.map((h, i) => <div key={i}><dt>{h.name}</dt><dd>{number(h.left)}</dd></div>)}</dl>
</>

function Records({ rows }) {
  if (!rows.length) return <p>Not read yet.</p>
  const uses = f => f.teams.map((s, i) => <div key={i}>{s.source}{!s.fresh && ' (earlier login)'}: {and(s.uses.map(u => `${u.name ?? `no ${f.family}`} ${number(u.teams)} of ${number(u.of)}`))}</div>)
  const others = f => f.records.map((r, i) => <div key={i}>{r.name}: {number(r.teams)} of {number(r.of)}, level {r.levels.join(' / ') || 'not known'}
    {r.own != null && <>, <strong>yours {r.own}</strong></>}</div>)
  return <>
    <p>What your saved teams use, and what the stored records of other players use. The three levels are those a quarter, half and three quarters of them are at or
      below. Records show what others use, not what helps you most, so they do not decide.</p>
    <DataTable head={[{ label: 'Where' }, { label: 'What' }, { label: 'Your teams use' }, { label: 'Records use' }]}
      rows={rows.map(f => [f.where, f.family[0].toUpperCase() + f.family.slice(1), f.teams.length ? uses(f) : '-', f.records.length ? others(f) : '-'])} />
  </>
}

/** The sections of a plan in the order of the page: the key, the id, the heading and what draws it. */
const SECTIONS = [
  ['claim', 'claim', 'Claim first', p => <Claim {...p.claim} />],
  ['now', 'now', 'Buy now, in this order', p => <Now {...p.now} />],
  ['trade', 'trade', 'Not decided', p => p.trade.map((x, i) => <Undecided key={i} {...x} />)],
  ['what_if', 'whatif', 'What if', p => <WhatIf {...p.what_if} />],
  ['held', 'wait', 'Wait with these', p => <Held {...p.held} />],
  ['blocked', 'blocked', 'Not possible yet', p => <Blocked {...p.blocked} />],
  ['income', 'notcounted', 'Rewards not counted', p => <Income rows={p.income} />],
  ['holds', 'holds', 'Left after these steps', p => <Holds rows={p.holds} login={p.fresh.sources[0].login} />],
]
const LOST = <p>This part could not be shown.</p>

/** How long the materials last: a number on the site, a date on a copy. */
const Days = ({ left, date }) => <div className="days">
  {left == null ? <p><strong>The season ends on <When pieces={date} /></strong>.</p> : <Figure value={left} unit={`day${left === 1 ? '' : 's'} left in the season`} />}
  <p>{left != null && <>Until <When pieces={date} />. </>}We assume that materials you have not used by then are lost.</p>
</div>

function Plan({ plan }) {
  const shown = SECTIONS.filter(([key]) => plan[key] || plan.lost.includes(key))
  const lost = key => plan.lost.includes(key)
  const sections = <>
    {shown.map(([key, id, title, draw]) => <section className="sec" key={id} id={id}><h2>{title}</h2>{lost(key) ? LOST : draw(plan)}</section>)}
    <section className="sec" id="records"><Fold className="fold" data-key="records" summary={<h2>Your teams and the records</h2>}>{lost('records') ? LOST : <Records rows={plan.records} />}</Fold></section>
  </>
  return <>
    {plan.follow ? <><Jumps to={[...shown.map(([, id, title]) => [id, title.split(',')[0]]), ['records', 'Your teams and the records']]} />{sections}</> : <>
      <p className="unfollowed"><strong>No purchase to follow until a new plan is made.</strong></p>
      <Fold className="fold" data-key="plan" summary="The plan as it was made. Do not buy from it.">{sections}</Fold>
    </>}
  </>
}

export default function Upgrades({ account, label, command, refresh, state, plan }) {
  const note = refresh.text && <p className={refresh.state === 'failed' ? 'failed' : 'muted'}>{refresh.text}</p>
  const failed = plan && refresh.state === 'failed'  // the line on age has its warning, so the reason stands in the fold
  return <Live seconds={refresh.seconds}>
    <PageHead title="Upgrades" account={label}>
      {plan ? <Fresh {...plan.fresh}>{failed && note}</Fresh> : <p>{state === 'none' ? 'No upgrade plan yet. It is made on the computer after a login.' : 'The upgrade plan could not be read, so no purchase is shown.'}</p>}
      {!failed && note}
      {plan?.days && <Days {...plan.days} />}
      {plan?.lost.includes('days') && <p>The days left in the season could not be shown.</p>}
    </PageHead>
    {plan && <Plan plan={plan} />}
    <Fold className="fold details" data-key="details" summary="Details">
      {plan && <p>The plan is of the login of {plan.login}{account && `, account ${account}`}.</p>}
      <p>Make a new plan: <code>{command}</code></p>
      {plan?.held && <p>How many what-if battles would settle what waits: <code>{plan.held.command}</code></p>}
    </Fold>
  </Live>
}
