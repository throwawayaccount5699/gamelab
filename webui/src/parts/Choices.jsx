/** A row of links of which one is on. An option without `href` leads nowhere: the one that is on, or one with a count of 0. */
export const shape = { name: 'text', options: [{ label: 'code', on: 'bool', 'href?': 'text', 'count?': 'text', 'icon?': 'text' }] }

export function Choices({ name, options }) {
  return <div className="choices" role="group" aria-label={name}><span>{name}</span>
    {options.map((o, i) => {
      const inner = <>{o.icon && <img src={o.icon} alt="" width="20" height="20" />}{o.label}{o.count != null && <> <small>{o.count}</small></>}</>
      return o.href ? <a key={i} className={o.on ? 'on' : undefined} href={o.href} aria-current={o.on ? 'true' : undefined}>{inner}</a> :
        o.on ? <b key={i} aria-current="true">{inner}</b> : <span key={i}>{inner}</span>
    })}
  </div>
}
