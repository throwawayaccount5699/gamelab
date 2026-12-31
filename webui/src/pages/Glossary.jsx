// The glossary: a word and its meaning. The game stores no name for an entry, so those without a word stand apart, as texts alone.
import { Details } from '../parts/Details.jsx'
import { Jumps } from '../parts/Jumps.jsx'
import { PageHead } from '../parts/PageHead.jsx'
import { Rich } from '../parts/Rich.jsx'

/** `key` is the entry's address (`#k-KEY`, `/pic/KEY`), never its name. `missing`: the entry has a picture that is not stored here. */
const entry = { 'key?': 'text', 'text?': 'rich', 'picture?': { width: 'number', height: 'number' }, 'missing?': 'bool' }
export const shape = { 'note?': 'text', 'command?': 'text', words: [{ ...entry, word: 'text' }], nameless: [entry] }

const at = key => key ? `k-${key}` : undefined

function Meaning({ entry: { key, text, picture, missing, word } }) {
  return <>
    {text && <p><Rich nodes={text} /></p>}
    {picture && <img src={`/pic/${key}`} alt={word ?? 'Picture of this rule'} width={picture.width} height={picture.height} loading="lazy" />}
    {missing && <p className="muted">Its picture is not stored here.</p>}
  </>
}

export default function Glossary({ note, command, words, nameless }) {
  const letters = new Map(words.filter(w => w.key).map(w => [w.word[0], `k-${w.key}`]).reverse())  // reversed: the first word of a letter is the one that stays
  return <main className="lore">
    <PageHead title="Glossary"><p>{note ?? 'What the words in skill texts mean.'}</p></PageHead>
    {letters.size > 1 && <Jumps to={[...letters].reverse().map(([letter, id]) => [id, letter])} />}
    {words.length > 0 && <dl className="meanings">{words.map((w, i) => <div key={i} id={at(w.key)}><dt>{w.word}</dt><dd><Meaning entry={w} /></dd></div>)}</dl>}
    {nameless.length > 0 && <section className="sec nameless">
      <h2>Without a name in the game</h2>
      <ul className="meanings">{nameless.map((n, i) => <li key={i} id={at(n.key)}><Meaning entry={n} /></li>)}</ul>
    </section>}
    {command && <Details><p>To store it: <code>{command}</code></p></Details>}
  </main>
}
