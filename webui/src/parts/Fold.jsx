/** A closed fold. `more` goes to the element: `data-key` keeps it as the reader left it over a refresh (static/live.js), `id` is for a link. */
export function Fold({ summary, children, ...more }) {
  return <details {...more}><summary>{summary}</summary>{children}</details>
}
