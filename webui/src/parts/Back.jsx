/** The ways back, above the heading: each opens the page it names, at the place this page belongs to. `name` is rich text. */
import { Rich } from './Rich.jsx'

export const shape = [{ href: 'text', name: 'rich' }]

export function Back({ to }) {
  return <p className="back">{to.map(b => <a key={b.href} className="go" href={b.href}>Back to <Rich nodes={b.name} /></a>)}</p>
}
