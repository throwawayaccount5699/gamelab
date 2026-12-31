import { oneOf } from '../shape.mjs'
import { State } from './State.jsx'

export const shape = [{ 'id?': 'number', name: 'code', 'face?': 'text', 'href?': 'text' }]

const SOFT = '\u00ad'

/** A word of nine letters or more may break near its middle, after a vowel: a browser may not know how to hyphen these names. */
const soft = name => name.replace(/[\p{L}']{9,}/gu, word => {
  const at = [...word.matchAll(/[aeiouy]/gi)].map(m => m.index + 1).filter(i => i > 2 && i < word.length - 2)
  if (!at.length) return word
  const best = at.reduce((a, b) => Math.abs(b - word.length / 2) < Math.abs(a - word.length / 2) ? b : a)
  return word.slice(0, best) + SOFT + word.slice(best)
})

/** The heroes of a team in equal cells: the portrait, the full name under it, and a link to the hero's page.
    `listed`: a comma that is not seen after each name, so that the text of the page holds the names as the search has them. */
export function Team({ heroes, listed }) {
  return <ul className="team">{heroes.map((h, i) => {
    const inner = <>{h.face ? <img src={h.face} alt="" width="56" height="56" loading="lazy" /> : <span className="blank" />}<span>{soft(h.name)}</span></>
    return <li key={i}>{h.href ? <a href={h.href}>{inner}</a> : <span>{inner}</span>}{listed && i < heroes.length - 1 && <span className="unseen">,</span>}</li>
  })}</ul>
}

/** The same heroes large, standing in the picture of the page: one to five. */
export function Party({ heroes }) {
  return <ul className="party">{heroes.map((h, i) => {
    const inner = <>{h.face ? <img src={h.face} alt="" width="180" height="248" /> : <span className="blank" />}<b>{soft(h.name)}</b></>
    return <li key={i}>{h.href ? <a href={h.href}>{inner}</a> : <span>{inner}</span>}</li>
  })}</ul>
}

/** The same small and without a name to read, where the names stand elsewhere: heads over a meter or a rule. */
export function Crew({ heroes }) {
  return <ul className="crew">{heroes.map((h, i) => <li key={i}>
    {h.face ? <img src={h.face} alt={h.name} width="180" height="248" loading="lazy" /> : <span className="blank" role="img" aria-label={h.name} />}</li>)}</ul>
}

/** A portrait alone. `half`: the one of two units that share a portrait; each shows its own side. `frame`: the mark of its quality, behind it. */
export function Face({ src, half, frame }) {
  return <span className="face">{frame && <img className="frame" src={frame} alt="" loading="lazy" />}{src && <img className={half ?? undefined} src={src} alt="" loading="lazy" />}</span>
}

/** Whether what a team takes into a battle has changed since its test (gamelab/web/modes_pages.py FRESH), or that no team won. */
export const age = oneOf('current', 'older', 'unknown')

export function TeamState({ state }) {
  if (state === 'older') return <State state="stale" />
  if (state === 'nowin') return <State state="blocked" />
  if (state === 'unknown') return <State state="unresolved" word="Not known if it is still current" />
  return <span className="state">Current team</span>
}
