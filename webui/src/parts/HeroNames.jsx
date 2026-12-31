import { Face, Team } from './Team.jsx'

/** One hero or a pair by name in a line, each a link where it has a page, and their portraits before them. More of them are a team, drawn as one. */
export const shape = [{ name: 'code', 'href?': 'text', 'face?': 'text' }]

export function HeroNames({ heroes, join = ', ' }) {
  if (heroes.length > 2) return <Team heroes={heroes} listed />
  return <span className="folk"><span className="faces">{heroes.map((h, i) => <Face key={i} src={h.face} />)}</span>
    <span>{heroes.map((h, i) => <span key={i}>{i > 0 && join}{h.href ? <a href={h.href}>{h.name}</a> : h.name}</span>)}</span></span>
}
