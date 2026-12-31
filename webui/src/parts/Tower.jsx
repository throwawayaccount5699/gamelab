import { Figure } from './Figure.jsx'
import { parts } from './Meter.jsx'
import { State } from './State.jsx'

/** A meter that stands, with its number on top: a `<li>` of a `<ul className="towers">`. `closed`: the word of a closed one. */
export function Tower({ name, href, state, closed, meter, reach, icon }) {
  const at = meter && parts(meter), rest = at && Math.round((100 - at[1]) * 100) / 100
  return <li className={state === 'closed' ? 'tower shut' : 'tower'}>
    {at ? <Figure value={meter.done} unit={`of ${meter.cap}`} /> : <p className="figure" />}
    <svg className="shaft" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <rect className="void" width="100" height={at ? rest : 100} />
      {at && at[1] > at[0] && <rect className="reach" y={rest} width="100" height={Math.round((at[1] - at[0]) * 100) / 100} />}
    </svg>
    <h4>{icon && <img src={icon} alt="" width="20" height="20" loading="lazy" />}<a className="cover" href={href}>{name}</a></h4>
    <State state={state} word={state === 'closed' ? closed : undefined} />
    {reach && <p>{reach}</p>}
  </li>
}
