// The one navigation of a page. It opens and closes without a script; ui.css puts it at the bottom of a phone.
const BAR = [['/', 'Home'], ['/today', 'Today'], ['/upgrades', 'Upgrades'], ['/account', 'My roster']]
const PLAY = [['/modes', 'Modes'], ['/lines', 'Stage lines']]
const LOOK_UP = [['/heroes', 'Heroes'], ['/stats', 'Compare heroes'], ['/synergy', 'Hero synergy'], ['/guide', 'Formation guide'],
  ['/glossary', 'Glossary'], ['/lore', 'Lore']]
const PUBLIC = [['/lore', 'Lore'], ['/glossary', 'Glossary'], ['/', 'Sign in']]  // export.PUBLIC_LINKS is the same list

function Search({ hosted }) {
  return <form className="search" method="get" action="/search" role="search">
    <input type="search" name="q" maxLength={200} placeholder={hosted ? 'Search titles' : 'Search'}
      aria-label={hosted ? 'Search the titles of the pages' : "Search the site's text"} />
  </form>
}

export function Nav({ audience, hosted, current, section }) {
  // `href` comes first: the export compares a visitor's bar as text
  const links = list => list.map(([href, label]) =>
    <a key={href} href={href} aria-current={href !== section ? undefined : href === current ? 'page' : 'true'}>{label}</a>)
  if (audience === 'public') return <nav data-nav="public">{links(PUBLIC)}</nav>
  const group = (name, list) => <div role="group" aria-label={name}><span aria-hidden="true">{name}</span>{links(list)}</div>
  return <nav data-nav="site">
    {links(BAR)}
    <details><summary>More</summary><div className="more">
      <Search hosted={hosted} />
      {group('Play', PLAY)}
      {group('Look up', LOOK_UP)}
      {hosted && <a href="/auth/device">This device</a>}
    </div></details>
    <Search hosted={hosted} />
  </nav>
}
