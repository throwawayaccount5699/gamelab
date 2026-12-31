import { Details } from '../parts/Details.jsx'
import { PageHead } from '../parts/PageHead.jsx'

export const shape = { name: 'text', says: 'text', command: 'text' }

/** A page whose part of the cache has not been made yet: what belongs here, and in the details what makes it. */
export default function NotBuilt({ name, says, command }) {
  return <main><PageHead title={name} /><p className="empty">{says}</p><Details><p>Run <code>{command}</code></p></Details></main>
}
