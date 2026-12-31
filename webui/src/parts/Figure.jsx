/** The one number of a row or a card, large, and its unit small behind it. */
export function Figure({ value, unit }) {
  return <p className="figure">{value}{unit && <small> {unit}</small>}</p>
}
