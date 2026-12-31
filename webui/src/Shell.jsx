// The document around every page: head and navigation; the page's head draws the line on old data. Which navigation is drawn follows from the audience alone.
import { Nav } from './parts/Nav.jsx'
import { Banners } from './parts/PageHead.jsx'
import { oneOf } from './shape.mjs'

/** What gamelab/web/ui.py adds to each document. `current` is the address asked for and a banner
 * quotes a value of the cache, so both may hold anything: they are escaped, and markup in them is no reason to refuse every page. */
export const shape = { audience: oneOf('site', 'public'), hosted: 'bool', current: 'code', section: 'text', banners: ['code'] }

// Astryx's own two, then the site's values over them. Its reset sheet is left out.
const SHEETS = ['astryx', 'astryx-theme', 'ui']

// Which place of the painted country each section of the site is (DESIGN.md, section 9), and which are calm: long tables and long text. Any
// other page is `open`: it shows a dusk of our own and never loads scene.css, which names the game's pictures. The lore is `open` on every copy.
const PLACES = { '/': 'home', '/today': 'plain', '/upgrades': 'cloud', '/account': 'meadow', '/modes': 'camp', '/lines': 'shore', '/heroes': 'meadow',
  '/stats': 'shore', '/synergy': 'shore', '/guide': 'shore' }
const CALM = ['/stats', '/synergy', '/guide']

export function Shell({ shell, title, children }) {
  const place = shell.audience === 'site' && Object.hasOwn(PLACES, shell.section) ? PLACES[shell.section] : 'open'
  const sheets = place === 'open' ? SHEETS : [...SHEETS, 'scene']
  return <html lang="en" data-astryx-theme="neutral" data-theme="dark">
    <head>
      <meta charSet="utf-8" />
      <meta name="viewport" content="width=device-width, initial-scale=1" />
      <title>{`${title} - Stage browser`}</title>
      {sheets.map(name => <link key={name} rel="stylesheet" href={`/static/${name}.css`} />)}
    </head>
    <body data-place={place} data-calm={place === 'open' || CALM.includes(shell.section) ? '' : undefined}><Nav {...shell} /><Banners.Provider value={shell.banners}>{children}</Banners.Provider></body>
  </html>
}
