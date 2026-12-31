import { oneOf } from '../shape.mjs'
import { shape as when, When } from './When.jsx'

const link = { number: 'number', href: 'text' }
export const run = { first: link, 'last?': link }
/** `least`: the chance a battle that the extra battles prove, as text. */
export const held = { won: 'number', of: 'number', least: 'text' }
/** What every page says of a plan or a copied team: its login, whether that is the newest, and how many test battles a stage has. */
export const about = { 'stale?': oneOf('login', 'behind', 'pack'), 'login?': when, 'newest?': when, battles: 'number' }

export const Stage = ({ to }) => <a className="tap" href={to.href}>{to.number}</a>

/** `stage 5, stages 8 to 9`, with a link for each end. */
export const Runs = ({ runs }) => runs.map((r, i) => <span key={i}>{i > 0 && ', '}{r.last ? <>stages <Stage to={r.first} /> to <Stage to={r.last} /></> : <>stage <Stage to={r.first} /></>}</span>)

export const Held = ({ won, of, least }) => `Extra battles: won ${won} of ${of}, so with 95% certainty it wins at least ${least} of its battles.`

export const Lost = ({ stages }) => <>It lost an extra battle on {stages.map((s, i) => <span key={i}>{i > 0 && ', '}stage <Stage to={s} /></span>)}.</>

const OLD = {
  login: at => <>They were not played again after your newest login{at && <> on <When pieces={at} /></>}.</>,
  behind: () => 'You have passed this stage, so they are not played again.',
  pack: () => 'Out of date: they were played before the last change of the game.',
}
/** Whose heroes played, from which login, and why that may be old. */
export const Played = ({ login, stale, newest }) => <>Played with your heroes {login ? <>of <When pieces={login} /></> : 'of an unknown date'}.{stale && <> <span data-stale={stale}>{OLD[stale](newest)}</span></>}</>
