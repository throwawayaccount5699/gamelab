/** The body of a page that asks for itself again every `seconds` (static/live.js); without them, as on a hosted copy, a plain one. */
export function Live({ seconds, children }) {
  if (!seconds) return <main>{children}</main>
  return <><main id="live" data-refresh={seconds}>{children}</main><script src="/static/live.js" defer /></>
}
