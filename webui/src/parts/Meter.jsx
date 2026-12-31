/** `reach`: how far a sweep or the teams go, `done` at least. Its numbers stand beside it as text, so the drawing is hidden from a reader. */
export const shape = { done: 'number', cap: 'number', 'reach?': 'number' }

/** The parts of 100 up to `done` and up to `reach`, or null when there is nothing to measure. */
export function parts({ done, cap, reach }) {
  if (!(cap > 0)) return null
  const part = n => Math.round(Math.min(Math.max(n / cap, 0), 1) * 10000) / 100
  return [part(done), part(Math.max(done, reach ?? done))]
}

export function Meter(meter) {
  const at = parts(meter)
  return at && <svg className="track" viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true">
    <rect className="reach" width={at[1]} height="10" /><rect className="done" width={at[0]} height="10" />
  </svg>
}
