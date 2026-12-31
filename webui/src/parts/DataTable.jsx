/** `head`: [{ label, number, href, order }], `rows`: lists of cells (texts or elements). Up to four columns a row restacks on a phone and
 * each value keeps its column's name; a larger table scrolls in a box of its own, where head row and first column stay. A head with an
 * `href` sorts by its column; `order` is `ascending` or `descending` on the sorted one. */
export function DataTable({ head, rows }) {
  const small = head.length <= 4
  const name = column => column.number ? 'n' : undefined
  const table = <table className={small ? 'data small' : 'data'}>
    <thead><tr>{head.map((c, i) => <th key={i} scope="col" className={name(c)} aria-sort={c.order ?? undefined}>{c.href ? <a href={c.href}>{c.label}</a> : c.label}</th>)}</tr></thead>
    <tbody>{rows.map((cells, r) => <tr key={r}>{cells.map((cell, i) => <td key={i} className={name(head[i])} data-label={head[i].label}>{cell}</td>)}</tr>)}</tbody>
  </table>
  return small ? table : <div className="wide">{table}</div>
}
