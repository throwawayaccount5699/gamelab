/** An odd-r cell (column, row): x grows to the right, y up the screen (gamelab/web/board.py `world`). */
export const cell = ['number']

const at = ([column, row]) => [Math.sqrt(3) * (column + 0.5 * (row & 1)), -1.5 * row]
const hexagon = (x, y) => [0, 1, 2, 3, 4, 5].map(i => [x + 0.94 * Math.sin(i * Math.PI / 3), y + 0.94 * Math.cos(i * Math.PI / 3)].map(v => v.toFixed(3)).join(',')).join(' ')
const list = units => units.map(u => `${u.number ?? u.mark} ${u.name}`).join(', ')
// how large the portrait is drawn, and which point of it (parts of its width and height) stands on the middle of the cell: the face. Of two
// units that share a portrait each shows its own side. ui.css cuts the picture to the cell, so its numbers go with these.
const FACE = { whole: [1.9, 0.5, 0.42], l: [3, 0.31, 0.47], r: [3, 0.69, 0.47] }
const TALL = 248 / 180

/** A taken cell with the face of its unit. */
function Token({ unit: { cell, face, half }, kind }) {
  const [x, y] = at(cell), [wide, over, down] = FACE[half ?? 'whole'], high = wide * TALL
  return <>
    <polygon className={kind} points={hexagon(x, y)} />
    {face && <image className={half ?? undefined} href={face} x={(x - over * wide).toFixed(3)} y={(y - down * high).toFixed(3)} width={wide} height={high.toFixed(3)} preserveAspectRatio="xMidYMin slice" />}
  </>
}

/** Its mark: on the lower corner of the cell, or large in the middle where there is no portrait. */
function Label({ unit: { cell, face, number, mark }, kind }) {
  const [x, y] = at(cell)
  return <g className={`mark-${kind}`}>
    {face && <circle cx={x.toFixed(3)} cy={(y + 0.84).toFixed(3)} r="0.33" />}
    <text className={face ? 'on' : undefined} x={x.toFixed(3)} y={(y + (face ? 1.01 : 0.27)).toFixed(3)}>{number ?? mark}</text>
  </g>
}

/** The squares of a field, and on each that is taken its unit: a number for an own one, a letter for an enemy (`foes`). The list beside it
 * has the names and the links. */
export function Board({ squares, units, foes = [] }) {
  const placed = units.filter(u => u.cell)
  const all = [...squares, ...[...placed, ...foes].map(u => u.cell)].map(at)
  if (!all.length) return <p className="muted">No board is saved for this stage.</p>
  const xs = all.map(p => p[0]), ys = all.map(p => p[1])
  const left = Math.min(...xs) - 1, top = Math.min(...ys) - 1.1
  const taken = [...foes.map(unit => ({ unit, kind: 'foe' })), ...placed.map(unit => ({ unit, kind: 'taken' }))]
  const box = [left, top, Math.max(...xs) + 1 - left, Math.max(...ys) + 1.25 - top].map(v => v.toFixed(3)).join(' ')
  const said = [placed.length > 0 && `The formation: ${list(placed)}`, foes.length > 0 && `The enemies: ${list(foes)}`].filter(Boolean).join('. ')
  return <svg className="board" viewBox={box} role="img" aria-label={said || 'The squares of the board'}>
    {squares.map((c, i) => <polygon key={i} points={hexagon(...at(c))} />)}
    {taken.map((t, i) => <Token key={i} {...t} />)}
    {taken.map((t, i) => <Label key={i} {...t} />)}
  </svg>
}
