/** `previous`, `next` and each `href` of `jumps` (the numbered pages) come from Python: they carry the page's other choices. */
export const shape = { page: 'number', last: 'number', 'previous?': 'text', 'next?': 'text', jumps: [{ page: 'number', href: 'text' }] }

export function Pager({ page, last, previous, next, jumps }) {
  return <div className="pager" role="group" aria-label="Pages">
    {previous && <a href={previous}>Previous</a>}
    <span>{`Page ${page} of ${last}`}</span>
    {next && <a href={next}>Next</a>}
    <span className="numbers">{jumps.map(j => <a key={j.page} href={j.href} aria-label={`Page ${j.page}`} aria-current={j.page === page ? 'page' : undefined}>{j.page}</a>)}</span>
  </div>
}
