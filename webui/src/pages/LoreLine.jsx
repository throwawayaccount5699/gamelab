// One part of the story: its steps in order, each with its text and its conversations.
import { shape as back } from '../parts/Back.jsx'
import { Contents } from '../parts/Contents.jsx'
import { Conversation, shape as conversation } from '../parts/Conversation.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Rich } from '../parts/Rich.jsx'
import { shape as toggle, Toggle } from '../parts/Toggle.jsx'

const part = { href: 'text', name: 'rich' }
export const shape = {
  heading: 'rich', back, 'toggle?': toggle, 'note?': 'text', steps: [{ name: 'text', texts: ['rich'], conversations: [conversation] }],
  'previous?': part, 'next?': part,
}

export default function LoreLine({ heading, back, toggle, note, steps, previous, next }) {
  return <main className="lore">
    <PageHead back={back} title={<Rich nodes={heading} />} />
    {toggle && <Toggle {...toggle} />}
    {note && <p className="muted">{note}</p>}
    {steps.length > 3 && <Contents to={steps.map((s, i) => [`step-${i + 1}`, s.name])} />}
    {!steps.length && <p>This part has no text.</p>}
    {steps.map((s, i) => <section key={i} className="sec" id={`step-${i + 1}`}>
      <h2>{s.name}</h2>
      {s.texts.map((t, k) => <p key={k}><Rich nodes={t} /></p>)}
      {s.conversations.map((c, k) => <Conversation key={k} level="h3" {...c} />)}
    </section>)}
    {(previous || next) && <div className="turn" role="group" aria-label="Other parts">
      {previous && <a rel="prev" href={previous.href}><span>Previous part</span><Rich nodes={previous.name} /></a>}
      {next && <a rel="next" href={next.href}><span>Next part</span><Rich nodes={next.name} /></a>}
    </div>}
  </main>
}
