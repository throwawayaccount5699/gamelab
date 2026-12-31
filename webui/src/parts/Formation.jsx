import { oneOf } from '../shape.mjs'
import { cell } from './Board.jsx'
import { Fold } from './Fold.jsx'
import { Face } from './Team.jsx'

// `level`, `tier` and `charm` are what the drawn picture says under a hero
export const unit = {
  id: 'number', kind: oneOf('hero', 'sub', 'pet', 'extra'), name: 'code', 'face?': 'text', 'href?': 'text', 'half?': oneOf('l', 'r'),
  'number?': 'number', 'square?': 'number', 'cell?': cell, 'level?': 'number', 'frame?': 'text', 'faction?': 'text', 'tier?': 'code', 'charm?': 'code',
}
export const picture = { state: oneOf('ready', 'drawing'), 'url?': 'text' }
export const artifact = { text: 'code', 'icon?': 'text' }
/** A result in the pieces that have sizes of their own; joined they are its text. */
export const score = { 'before?': 'code', value: 'code', 'unit?': 'code', 'note?': 'code' }

/** What a team did, its number large. Without `score` the text as it is. */
export function Score({ text, score: s, ...more }) {
  return <p className={s ? 'score' : 'score plain'} {...more}>{s ? <>{s.before}<b>{s.value}</b>{s.unit}{s.note && <small>{s.note}</small>}</> : text}</p>
}

/** The drawn picture of a team, in a fold: the board and the list on the page say the same in letters that can be read. */
export function Picture({ picture, title, id, children }) {
  if (picture.state === 'drawing') return <p className="muted" data-drawing="1">Drawing the picture</p>
  return <Fold className="full" data-key={`${id}-full`} summary="Show the picture in full size">
    <div><img className="card" src={picture.url} alt={`The formation: ${title}`} loading="lazy" /></div>
    {children}
  </Fold>
}

/** A row of a list of units: its mark on the board, its portrait, its name and what is said of it. */
export function Unit({ mark, face, half, frame, faction, name, href, children }) {
  const inner = <>{mark != null && <b>{mark}</b>}<Face src={face} half={half} frame={frame} />
    <span><u>{name}</u><small>{faction && <img src={faction} alt="" width="16" height="16" loading="lazy" />}{children}</small></span></>
  return href ? <a href={href}>{inner}</a> : <div>{inner}</div>
}

export function Units({ units, artifact, numbered }) {
  return <ul className="units">
    {units.map((u, i) => <li key={i}><Unit {...u} mark={numbered ? u.number ?? '' : null}>
      {[u.square == null && 'Square not saved', u.level && `Level ${u.level}`, u.tier, u.charm].filter(Boolean).join(', ')}</Unit></li>)}
    {artifact && <li><div>{numbered && <b />}<Face src={artifact.icon} /><span>{artifact.text}</span></div></li>}
  </ul>
}
