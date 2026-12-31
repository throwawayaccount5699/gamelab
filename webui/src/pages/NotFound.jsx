import { Text } from '../astryx.js'
import { PageHead } from '../parts/PageHead.jsx'

/** Any address that shows no page: one that does not exist, and one whose page failed. `links`: where to go from here. */
export const shape = { 'heading?': 'text', message: 'text', 'links?': [{ href: 'code', name: 'text' }] }

export default function NotFound({ heading = 'Not found', message, links = [] }) {
  return <main>
    <PageHead title={heading}><Text as="p">{message}</Text></PageHead>
    {links.length > 0 && <ul className="ways">{links.map(l => <li key={l.href}><a href={l.href}>{l.name}</a></li>)}</ul>}
  </main>
}
