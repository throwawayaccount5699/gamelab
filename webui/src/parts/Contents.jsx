import { Fold } from './Fold.jsx'
import { Jumps } from './Jumps.jsx'

/** The jump links of a long text. More than two lines of them would stand before the text, so they go into a fold. */
export const Contents = ({ to }) => to.length > 24 ? <Fold className="fold contents" summary={`On this page (${to.length})`}><Jumps to={to} /></Fold> : <Jumps to={to} />
