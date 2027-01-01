import { Button, Heading } from '../astryx.js'
import { Board, cell } from '../parts/Board.jsx'
import { DataTable } from '../parts/DataTable.jsx'
import { Fold } from '../parts/Fold.jsx'
import { artifact, Picture, picture, Unit, unit, Units } from '../parts/Formation.jsx'
import { FreshLine, shape as fresh } from '../parts/FreshLine.jsx'
import { Live } from '../parts/Live.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { about, Held, held, Lost, Played, run, Runs } from '../parts/Plan.jsx'
import { shape as heroes, Team } from '../parts/Team.jsx'
import { oneOf } from '../shape.mjs'

const RULE = 'Best wins most test battles, then wins fastest, then does the most damage.'
// what a card is: the best team, with or without another search's under it (`same`: saved by another file too), a saved one, or that other search's
const TITLE = { alone: 'Best team', updated: 'Best team', best: 'Best team', same: 'Best team', saved: 'Saved team', earlier: 'Earlier formation', later: 'Later search' }
const AGAIN = {
  hosted: 'Running a team again works only on the site at home, not on this copy.',
  off: 'Running a team again is switched off at the moment.',
  unstored: 'This team cannot be run again: its test battles were not kept.',
  differs: 'This team cannot be run again: it is not sure which of the kept battles are its own.',
}
const NOTHING = { none: 'Not searched yet.', nowinner: 'Searched, and no team wins a test battle yet.' }
const BARE = { open: 'No team tried here wins every test battle.', unknown: 'Not searched yet, and no team reaches across.' }

const result = { won: 'number', of: 'number', 'checked?': 'number', 'secs?': 'text', damage: 'text', 'part?': 'text' }
const played = { won: 'number', of: 'number', 'secs?': 'text', units: [unit], artifact }
const card = {
  tag: oneOf(...Object.keys(TITLE)), 'searched?': 'text', token: 'text', ...result, 'played?': 'text', 'picture?': picture, units: [unit], artifact, 'records?': 'code',
  no_pet: 'bool', template: 'bool', 'board_href?': 'text', 'picture_href?': 'text', href: 'text',
}
const foe = {
  mark: 'text', id: 'number', name: 'code', 'face?': 'text', 'half?': oneOf('l', 'r'), 'faction?': 'text', 'href?': 'text', cell, level: 'text', health: 'text',
  attack: 'text', stats: [{ name: 'code', value: 'text' }], zeros: ['code'], hidden: 'number',
}
const date = { text: 'text', iso: 'text' }
const side = { href: 'text', title: 'text' }
const errors = { n: 'number', of: 'number' }

export const shape = {
  hosted: 'bool', account: 'text', 'refresh?': 'number', stage: 'number', heading: 'text', season: { id: 'number', 'name?': 'code', 'opens?': date, 'closes?': date },
  nav: { 'prev?': side, 'next?': side, up: { name: 'text', 'number?': 'number', of: 'number', href: 'text' } }, fresh,
  state: oneOf('every', 'some', 'nowinner', 'none'), 'part?': 'text', squares: [cell], 'foes?': [foe], cards: [card],
  battles: [{ won: 'bool', damage: 'text', secs: 'text' }], 'again?': oneOf('ready', ...Object.keys(AGAIN)), 'best_href?': 'text',
  teams: [{ token: 'text', drawn: 'bool', href: 'text', heroes, ...result }],
  'plan?': { ...about, state: oneOf('covered', 'open', 'unknown'), href: 'text', 'team?': {
    ...played, run, others: [run], 'one?': 'text', carried: 'bool', 'errors?': errors, 'held?': held, lost: [{ number: 'number', href: 'text' }] } },
  'copied?': { ...about, state: oneOf('won', 'none', 'unplayed', 'errors'), stored: 'number', 'pick?': played, why: [{ text: 'text', count: 'number' }], 'errors?': errors,
    rows: [{ heroes, won: 'number', of: 'number', 'secs?': 'text', 'others_won?': 'number', 'others_of?': 'number', exact: 'bool', 'hire?': oneOf('hired', 'ended'), errors: 'number' }] },
  results: [{ battles: 'number', teams: 'number', 'searched?': 'text' }],
  about: { 'zone?': { id: 'number', state: oneOf('same', 'other', 'unknown') }, lines: ['code'], 'levels?': { source: 'text', text: 'code' }, 'picture?': 'code',
    'other_picture?': 'code', files: [{ file: 'code', seeds: 'number', winners: 'number', phase1: 'text' }] },
}

/** What a team did, in one sentence; `on` stands before it. */
const said = ({ won, of, part, secs, damage, played }, on) => `${on ? `${on}: won` : 'Won'} ${won} of ${of} test battles${part ? `, in a search with ${part}` : ''}${secs ? `, ${secs} s a win` : ''}${damage ? `, ${damage} damage in all` : ''}${played ? `, with your heroes of ${played}` : ''}.`

/** The marks of a board in words: the own units, then the enemies, each a link where it has a page. */
function Side({ units, artifact, foes, numbered }) {
  return <div>
    <Units units={units} artifact={artifact} numbered={numbered} />
    {numbered && foes?.length > 0 && <><Heading level={3}>Enemies</Heading>
      <ul className="units foes">{foes.map(f => <li key={f.mark}><Unit {...f}>{`Level ${f.level}`}</Unit></li>)}</ul></>}
  </div>
}

function About({ tag, searched, best_href, href }) {
  const when = searched ? `Searched on ${searched}.` : 'Saved before searches had a date.'
  if (tag === 'saved') return <p>Not the best one. <a className="go" href={best_href}>Show the best team</a></p>
  if (tag === 'updated' || tag === 'best') return <p className="muted">{when}</p>
  if (tag === 'earlier') return <p>{when} <a className="go" href={href}>Show this team alone</a></p>
  if (tag === 'later') return <p>{when} Not better than the team above. <a className="go" href={href}>Show this team alone</a></p>
  return null
}

function Card({ card, squares, foes, best_href, first }) {
  const { tag, picture, units, board_href, picture_href } = card
  const names = units.filter(u => u.kind === 'hero').map(u => u.name).join(', ')
  return <section className="stagecard formation" data-tag={tag} data-team={card.token}>
    <Heading level={2}>{TITLE[tag]}</Heading>
    <div className="said">
      <p className="sub">{said(card)}{!first && card.checked != null && ` Checked again on the newest game version: won ${card.checked} of ${card.of}.`}</p>
      <About {...card} best_href={best_href} />
    </div>
    <div>
      <div className="field"><Board squares={squares} units={units} foes={foes ?? []} /></div>
      {first && tag !== 'saved' && <p className="muted">{RULE}</p>}
      {picture?.state === 'ready' && <Picture picture={picture} title={names} id={first ? 'best' : 'other'}>
        {board_href && <p><a className="tap" href={board_href}>Show the board</a></p>}
      </Picture>}
      {picture?.state === 'drawing' && <p className="muted" data-drawing="1">Drawing the picture. It appears here in a moment.</p>}
      {card.template && <p className="muted">This result saved no squares: in the picture the team stands on the formation the search started from.</p>}
      {picture_href && <p><a className="tap" href={picture_href}>Show the picture</a></p>}
    </div>
    <div>
      <Side units={units} artifact={card.artifact} foes={foes} numbered />
      {card.records && <p className="muted">{card.records}.</p>}
      {card.no_pet && <p className="muted" data-pet="unknown">It is not known which pet this team had, so none is shown.</p>}
    </div>
  </section>
}

/** The formation of a plan or of a copied team, inside its fold. */
const Placed = ({ units, artifact, squares, foes }) => <div className="formation">
  <div>{squares.length > 0 && <div className="field"><Board squares={squares} units={units} foes={foes ?? []} /></div>}</div>
  <Side units={units} artifact={artifact} foes={foes} numbered={squares.length > 0} />
</div>

function Battles({ battles }) {
  if (!battles.length) return null
  const table = <DataTable head={[{ label: 'Test battle' }, { label: 'Result' }, { label: 'Damage', number: true }, { label: 'Seconds', number: true }]}
    rows={battles.map((b, i) => [i + 1, b.won ? 'Won' : 'Not won', b.damage, b.secs])} />
  return battles.length > 6 ? <Fold data-key="battles" summary={`${battles.length} test battles`}>{table}</Fold> : table
}

function Again({ state, stage, token }) {
  if (state !== 'ready') return <p className="muted">{AGAIN[state]}</p>
  return <>
    <p><Button id="replay" type="button" label="Run this team again" variant="secondary" size="lg" data-stage={stage} data-team={token} /></p>
    <noscript><p>Running a team needs JavaScript.</p></noscript>
    <div id="replay-out" className="muted" aria-live="polite" />
  </>
}

function Teams({ teams }) {
  return <Fold className="sheet" id="teams" data-key="teams" summary={`Saved teams (${teams.length})`}>
    <p>{RULE}</p>
    <DataTable head={[{ label: 'Team' }, { label: 'Won', number: true }, { label: 'Seconds a win', number: true }, { label: 'Damage', number: true }]} rows={teams.map(t => [
      <><Team heroes={t.heroes} />{t.drawn ? <b data-drawn={t.token}>Shown above</b> : <a className="tap" href={t.href}>Show this team</a>}</>,
      `${t.won} of ${t.of}${t.checked != null ? `, checked: ${t.checked} of ${t.of}` : ''}${t.part ? `, ${t.part}` : ''}`, t.secs ?? 'Not saved', t.damage])} />
  </Fold>
}

function Copied({ copied, squares, foes }) {
  const { rows, pick, state, stored, why, errors, battles, ...age } = copied
  return <Fold className="sheet" id="copied" data-key="copied" summary={`Copied teams (${rows.length})`}>
    <p>Teams that other players passed this stage with: copied, not searched. <Played {...age} /> The heroes and their squares are the other player's; the builds of the
      heroes, the pets and the artifact's level are not copied. Each team had {battles} test battles.</p>
    {pick && <><p className="sub">{said(pick)}</p><Placed {...pick} squares={squares} foes={foes} /></>}
    {rows.length > 0 && <DataTable head={[{ label: 'Team' }, { label: 'Won', number: true }, { label: 'Seconds a win', number: true }, { label: 'Won for others', number: true }]} rows={rows.map(r => [
      <><Team heroes={r.heroes} />{!r.exact && <p>Not an exact copy.</p>}{r.hire && <p>{r.hire === 'ended' ? 'With a hired hero, and the hire has ended.' : 'With a hired hero.'}</p>}
        {r.errors > 0 && <p>{r.errors} of {r.of} battles did not finish.</p>}</>,
      `${r.won} of ${r.of}`, r.secs ?? 'No win', `${r.others_won ?? '–'} of ${r.others_of ?? '–'}`])} />}
    {state === 'none' && <p>None of the {rows.length} teams won a test battle.</p>}
    {state === 'unplayed' && <p>None of the {stored} teams can be fielded: {why.map(w => `${w.text} (${w.count})`).join(', ')}.</p>}
    {errors && <p>{errors.n} of {errors.of} battles did not finish, so this result is incomplete.</p>}
  </Fold>
}

function Plan({ plan, squares, foes }) {
  const { state, href, team, battles, ...age } = plan
  return <Fold className="sheet" id="push" data-key="push" summary="Plan for the stages ahead">
    <p>The fewest of your own teams that win the stages ahead. <Played {...age} /> <a className="go" href={href}>Show the whole plan</a></p>
    {!team ? <p>{BARE[state]}</p> : <>
      <p>This team is for <Runs runs={[team.run]} />.{team.others.length > 0 && <> The plan also has it for <Runs runs={team.others} />.</>}</p>
      <p>{team.one ?? (team.of > 0 ? said(team, 'On this stage') : 'Not played on this stage yet.')}
        {team.carried && !team.one && ' Taken over from other stages; no search was made here with your own heroes.'}{team.errors && ` ${team.errors.n} of ${team.errors.of} battles did not finish.`}</p>
      {team.held && <p><Held {...team.held} />{team.lost.length > 0 && <> <Lost stages={team.lost} /></>} An extra battle is one that no search used.</p>}
      <Placed units={team.units} artifact={team.artifact} squares={squares} foes={foes} />
    </>}
  </Fold>
}

function Enemies({ foes }) {
  if (!foes) return <Fold className="sheet" id="enemies" data-key="enemies" summary="Enemies"><p>The enemies of this stage are not known. They appear when the site is built again.</p></Fold>
  return <Fold className="sheet" id="enemies" data-key="enemies" summary={`Enemies (${foes.length})`}>
    <ul className="units">{foes.map(f => <li key={f.mark}>
      <Unit {...f}>{`Level ${f.level}, health ${f.health}, attack ${f.attack}`}</Unit>
      <Fold data-key={`foe-${f.mark}`} summary={`All stats of ${f.mark}`}>
        <dl className="stats">{f.stats.map(s => <div key={s.name}><dt>{s.name}</dt><dd>{s.value}</dd></div>)}</dl>
        {f.zeros.length > 0 && <p>These are 0: {f.zeros.join('; ')}.</p>}
        {f.hidden > 0 && <p className="muted">{f.hidden} more values have no name in the game.</p>}
      </Fold></li>)}</ul>
  </Fold>
}

const Results = ({ results, part }) => <Fold className="sheet" id="results" data-key="results" summary={`Saved results (${results.length})`}>
  {results.length ? <DataTable head={[{ label: 'Searched' }, { label: 'Test battles a team', number: true }, { label: 'Winning teams', number: true }]}
    rows={results.map(r => [r.searched ?? 'Before searches had a date', r.battles, r.teams])} /> : <p>{part ? 'No complete search of this stage is saved.' : 'No search of this stage is saved.'}</p>}
</Fold>

const Tech = ({ zone, lines, levels, picture, other_picture, files }) => <Fold className="sheet about" id="about" data-key="about" summary="Details">
  {lines.map((x, i) => <p key={i} data-zone={i === 0 && zone ? zone.id : undefined}>{x}</p>)}
  {levels && <p data-levels={levels.source}>{levels.text}</p>}
  {picture && <p>{picture}</p>}{other_picture && <p>{other_picture}</p>}
  {files.length > 0 && <DataTable head={[{ label: 'File' }, { label: 'Seeds', number: true }, { label: 'Winning teams', number: true }, { label: 'Phase 1' }]}
    rows={files.map(f => [f.file, f.seeds, f.winners, f.phase1])} />}
</Fold>

const Dates = ({ opens, closes }) => <span className="dates">{!closes && 'from '}<time dateTime={opens.iso}>{opens.text}</time>{closes && <> to <time dateTime={closes.iso}>{closes.text}</time></>}</span>

export default function Stage({ hosted, account, refresh, stage, heading, season, nav, fresh, state, part, squares, foes, cards, battles, again, best_href, teams, plan, copied, results, about }) {
  const [top, other] = cards, { prev, next, up } = nav
  return <><Live seconds={refresh}>
    <PageHead back={[{ href: up.href, name: [up.name] }]} title={heading} account={account}>
      <FreshLine {...fresh} changed="The account may have changed since." />
    </PageHead>
    <div className="stagenav" role="group" aria-label="Stages of this line">
      {prev ? <a className="tap prev" rel="prev" href={prev.href} title={prev.title}>Previous</a> : <span className="tap muted">First stage</span>}
      <span>{up.number == null ? `One of ${up.of} stages` : `Stage ${up.number} of ${up.of}`}</span>
      {next ? <a className="tap next" rel="next" href={next.href} title={next.title}>Next</a> : <span className="tap muted">Last stage</span>}
      <span className="muted desk">Arrow keys: previous and next stage</span>
    </div>
    {top ? <Card card={top} squares={squares} foes={foes} best_href={best_href} first /> : <section className="stagecard formation">
      <Heading level={2}>{state === 'none' ? 'No team yet' : 'No winning team yet'}</Heading>
      <div className="said"><p className="sub">{part ? `Searched in part: ${part}. No team that wins every test battle was found among them.` : NOTHING[state]}</p></div>
      <div><div className="field"><Board squares={squares} units={[]} foes={foes ?? []} /></div></div>
      <Side units={[]} foes={foes} numbered />
    </section>}
    {(season.name || season.opens) && <p className="muted">{season.name}{season.name && season.opens && ', '}{season.opens && <Dates {...season} />}</p>}
    {top && <section className="again" id="team">
      <Heading level={2}>Its test battles</Heading>
      <div className="facts"><p>{top.checked == null ? 'Not checked on the newest game version yet.' : `Checked on the newest game version: won ${top.checked} of ${top.of}.`}{top.part && ` From a search with ${top.part}.`}</p></div>
      <Battles battles={battles} />
      <Again state={again} stage={stage} token={top.token} />
    </section>}
    {other && <Card card={other} squares={squares} foes={foes} />}
    {teams.length > 0 && <Teams teams={teams} />}
    {copied && <Copied copied={copied} squares={squares} foes={foes} />}
    {plan && <Plan plan={plan} squares={squares} foes={foes} />}
    <Enemies foes={foes} />
    <Results results={results} part={part} />
    <Tech {...about} />
  </Live>
  <script src="/static/stage.js" defer />
  {!hosted && <script src="/static/site.js" defer />}
  {hosted && <script src="/static/when.js" defer />}</>
}
