import { Button } from '../astryx.js'
import { DataTable } from '../parts/DataTable.jsx'
import { Details } from '../parts/Details.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { Num, shape as num } from '../parts/Num.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Face } from '../parts/Team.jsx'
import { oneOf } from '../shape.mjs'

const option = { value: 'text', label: 'code' }
const table = { head: [{ label: 'code', 'href?': 'text', 'order?': oneOf('ascending', 'descending') }], rows: [{ id: 'number', name: 'code', 'face?': 'text', cells: [num] }] }
export const shape = {
  point: 'text', asked: ['code'], quality: 'text', level: 'text', sort: 'code', desc: 'bool',
  // null on a hosted copy, which holds one level and one quality
  'choose?': { qualities: [option], levels: [option], seasons: [option] },
  heroes: table, unnamed: table, attributes: [{ 'id?': 'code', name: 'code', 'group?': 'code', 'text?': 'code' }],
  keys: [{ 'id?': 'code', key: 'code', name: 'code', shown: 'text', decimals: 'text', rule: 'code' }],
}

function Choose({ qualities, levels, seasons, quality, level, sort, desc }) {
  const options = list => list.map(o => <option key={o.value} value={o.value}>{o.label}</option>)
  return <form className="choose" method="get" action="/stats">
    <label>Quality<select name="q" defaultValue={quality}>{options(qualities)}</select></label>
    <label>Level<select name="lv" defaultValue={level}><optgroup label="Hero level">{options(levels)}</optgroup><optgroup label="Season level">{options(seasons)}</optgroup></select></label>
    <input type="hidden" name="sort" value={sort} /><input type="hidden" name="desc" value={desc ? '1' : '0'} />
    <Button type="submit" variant="secondary" label="Compare" />
  </form>
}

const Table = ({ head, rows }) => <DataTable head={[{ label: 'Hero' }, ...head.map(c => ({ ...c, number: true }))]}
  rows={rows.map(h => [<a className="who" href={`/hero/${h.id}`}><Face src={h.face} /><span>{h.name}</span></a>, ...h.cells.map((c, i) => <Num key={i} {...c} />)])} />

export default function Stats({ point, asked, quality, level, sort, desc, choose, heroes, unnamed, attributes, keys }) {
  return <main className="compare">
    <PageHead title="Compare heroes"><p>{point}. A hero that does not reach this quality shows "-".</p></PageHead>
    {choose ? <Choose {...choose} quality={quality} level={level} sort={sort} desc={desc} /> :
      <p className="muted">Other levels and qualities can be compared on the site at home.</p>}
    {asked.map((text, i) => <p key={i}><strong>{text}</strong></p>)}
    <Jumps to={[['heroes', 'Heroes'], ['attributes', 'What each attribute does']]} />
    <section id="heroes"><Table {...heroes} /></section>
    <section className="sec" id="attributes"><h2>What each attribute does</h2>
      <DataTable head={[{ label: 'Attribute' }, { label: 'Group' }, { label: 'What it does' }]} rows={attributes.map(a => [<strong id={a.id ?? undefined}>{a.name}</strong>, a.group, a.text])} />
    </section>
    <Details>
      <p>The numbers come from the game's own hero panel, at the levels that are stored. None is worked out between two of them. Large ones are in the game's short form.</p>
      {unnamed.head.length > 0 && <><h2>Attributes without a name in the game</h2><Table {...unnamed} /></>}
      <h2>How the game writes each attribute</h2>
      <DataTable head={['Key', 'Name', 'Shown in the game', 'Decimals', 'Rule'].map(label => ({ label }))}
        rows={keys.map(k => [<span id={k.id ?? undefined}>{k.key}</span>, k.name, k.shown, k.decimals, k.rule])} />
    </Details>
  </main>
}
