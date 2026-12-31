import { oneOf } from '../shape.mjs'

const disc = <circle cx="10" cy="10" r="8" fill="currentColor" />
const ring = <circle cx="10" cy="10" r="7" />
// word, colour, the mark on a field of 20 by 20. `ground` lines are cut out of a filled disc.
const STATES = {
  ready: ['Ready', 'good', <>{disc}<path className="ground" d="M6 10.5l2.7 2.7L14 7.5" /></>],
  sweep: ['No battle needed', 'good', <>{disc}<path className="ground" d="M6 6.5l3.5 3.5L6 13.5M10.5 6.5L14 10l-3.5 3.5" /></>],
  blocked: ['No winning team yet', 'bad', <path d="M5 5l10 10M15 5L5 15" />],
  missing: ['No team yet', '', <circle cx="10" cy="10" r="7" strokeDasharray="3.4 3" />],
  unfinished: ['Search not finished', 'warn', <>{ring}<path d="M10 3a7 7 0 0 1 0 14z" fill="currentColor" /></>],
  stale: ['Older team', 'warn', <>{ring}<path d="M10 6v4l3 2" /></>],
  done: ['Done', '', <path d="M4 10.5l4 4L16 6" />],
  unresolved: ['Not known', '', <>{ring}<path d="M8 8.2a2 2 0 1 1 2.6 1.9c-.5.2-.6.5-.6 1.1M10 13.4v.4" /></>],
  closed: ['Closed today', 'shut', <path d="M10 3a5 5 0 0 0 7 7 7 7 0 1 1-7-7z" strokeLinejoin="round" />],
}
export const states = Object.keys(STATES)
export const shape = oneOf(...states)

/** The mark alone, where the word stands beside it or in the label of the link. `tone` replaces the state's own colour. */
export function Mark({ state, tone = STATES[state][1] }) {
  return <svg className={`mark ${tone}`.trim()} viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">{STATES[state][2]}</svg>
}

/** The mark of a state and its word: a shape of its own for each, periwinkle for done, apricot for what waits, rose for no. `word` replaces the word, `count` stands before it. */
export function State({ state, word, count }) {
  const [said, tone, mark] = STATES[state]
  return <span className={`state ${tone}`.trim()} data-state={state}>
    <svg viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">{mark}</svg><span>{count != null && `${count} `}{word ?? said}</span>
  </span>
}
