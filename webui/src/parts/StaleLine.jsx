import { Fold } from './Fold.jsx'

/** One plain line for the reader; the maker's sentences are in the fold. */
export function StaleLine({ reasons }) {
  if (!reasons.length) return null
  return <Fold className="stale" summary={<>Some of this may be out of date. <u>Why?</u></>}>{reasons.map((r, i) => <p key={i}>{r}</p>)}</Fold>
}
