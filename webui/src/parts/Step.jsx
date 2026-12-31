import { State } from './State.jsx'

/** One thing to do now, in glass. `children`: what stands under its title, then its button. */
export function Step({ as: Tag = 'li', number, title, state, children }) {
  return <Tag className="glass step">
    <div className="top"><span className="no">{number}</span><h3>{title}</h3><State state={state} /></div>
    {children}
  </Tag>
}
