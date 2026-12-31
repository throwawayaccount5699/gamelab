// Conversations: a page of a list of them, or one alone (then its name is the page's heading).
import { shape as back } from '../parts/Back.jsx'
import { Conversation, shape as conversation } from '../parts/Conversation.jsx'
import { Details } from '../parts/Details.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Pager, shape as pager } from '../parts/Pager.jsx'
import { shape as toggle, Toggle } from '../parts/Toggle.jsx'

export const shape = {
  heading: 'text', back, 'toggle?': toggle, notes: ['text'], 'pager?': pager, conversations: [conversation], 'details?': ['text'],
}

export default function LoreTalk({ heading, back, toggle, notes, pager, conversations, details }) {
  return <main className="lore">
    <PageHead back={back} title={heading} />
    {toggle && <Toggle {...toggle} />}
    {notes.map((n, i) => <p key={i} className="muted">{n}</p>)}
    {pager && <Pager {...pager} />}
    {conversations.map(c => <Conversation key={c.id} level="h2" {...c} />)}
    {pager && <Pager {...pager} />}
    {details && <Details>{details.map((d, i) => <p key={i}>{d}</p>)}</Details>}
  </main>
}
