import { Bust } from '../parts/Bust.jsx'
import { Choices, shape as choices } from '../parts/Choices.jsx'
import { Details } from '../parts/Details.jsx'
import { Fresh, shape as fresh } from '../parts/Fresh.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Pager, shape as pager } from '../parts/Pager.jsx'
import { oneOf } from '../shape.mjs'

export const shape = {
  // `account` is null while no heroes of an account are known; its `own` then stands on no row
  'account?': { label: 'text', fresh }, filters: [choices], count: 'number', of: 'number', 'clear?': 'text', 'pager?': pager,
  heroes: [{ id: 'number', name: 'code', 'face?': 'text', 'icon?': 'text', faction: 'code', job: 'code', 'own?': { state: oneOf('owned', 'hired', 'not'), text: 'text' } }],
}

// One hero of the gallery: heads and shoulders on a rule. `away`: not on the account, which the words under it say too.
function Hero({ id, name, face, icon, faction, job, own }) {
  return <li className={own?.state === 'not' ? 'away' : undefined}>
    <Bust src={face} />
    <a className="cover" href={`/hero/${id}`}>{name}</a>
    <span className="kind">{icon ? <><img src={icon} alt={faction} width="18" height="18" loading="lazy" /> {job}</> : `${faction}, ${job}`}</span>
    {own && <span className="own">{own.text}</span>}
  </li>
}

export default function Heroes({ account, filters, count, of, clear, pager, heroes }) {
  return <main className="heroes">
    <PageHead title="Heroes" account={account?.label}>
      {account ? <Fresh {...account.fresh} /> :
        <p>Which of them you own is not known yet. It appears after a login has been read.</p>}
    </PageHead>
    <div className="sift">{filters.map(f => <Choices key={f.name} {...f} />)}</div>
    <p className="tally"><strong>{`${count} of ${of} heroes`}</strong>{clear && <> <a href={clear}>Clear the filters</a></>}</p>
    {count === 0 && <p className="empty">No hero matches these filters.</p>}
    {pager && <Pager {...pager} />}
    {count > 0 && <ul className="gallery">{heroes.map(h => <Hero key={h.id} {...h} />)}</ul>}
    {pager && <Pager {...pager} />}
    <Details><p>The number of each hero on this page: {heroes.map(h => `${h.name} ${h.id}`).join(', ')}.</p></Details>
  </main>
}
