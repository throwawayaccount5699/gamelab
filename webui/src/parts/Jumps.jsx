/** Links to the sections of a long page: [[id, name]]. */
export function Jumps({ to }) {
  return <div className="jumps" role="group" aria-label="On this page">{to.map(([id, name]) => <a key={id} href={`#${id}`}>{name}</a>)}</div>
}
