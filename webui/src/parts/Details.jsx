/** The one closed fold at the end of a page: what only the site's maker needs. */
export function Details({ children }) {
  return <details className="details" data-key="details"><summary>Details</summary>{children}</details>
}
