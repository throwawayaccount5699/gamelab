import { createContext, use } from 'react'
import { Back } from './Back.jsx'
import { StaleLine } from './StaleLine.jsx'

/** The shell's reasons why a page without a line of its own on age may be old: they stand where that line stands. */
export const Banners = createContext([])

/** The first thing in `<main>`: the ways back, the heading, whose account it is, then the line on age and in `children` a sentence. `others`: the
 * same page of the other accounts. The page's place is painted behind it (ui.css, `data-place`), so nothing else stands in it. */
export function PageHead({ back, title, account, others = [], children }) {
  return <header className="pagehead">{back?.length > 0 && <Back to={back} />}<h1>{title}</h1>
    {account && <p className="account">{account}{others.map(a => <a key={a.href} className="go" href={a.href}>{a.label}</a>)}</p>}
    <StaleLine reasons={use(Banners)} />{children}</header>
}
