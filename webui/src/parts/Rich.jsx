// The client's rich text: the nodes of gamelab/web/richtext.py `to_nodes`.
import { Fragment } from 'react'

const KINDS = { highlight: ['b', 'hl'], stress: ['b', 'st'], highlight_dark: ['b', 'hl dk'], bold: ['b'], struck: ['s'],
  enhanced: ['span', 'enh'], player: ['span', 'ours'], muted: ['span', 'muted'] }

const lines = text => text.split('\n').map((line, i) => <Fragment key={i}>{i > 0 && <br />}{line}</Fragment>)

export function Rich({ nodes }) {
  return nodes.map((node, i) => {
    if (typeof node === 'string') return <Fragment key={i}>{lines(node)}</Fragment>
    const inner = <Rich nodes={node.nodes} />
    if (node.kind === 'link') return <a key={i} className="kw" href={`/glossary#k-${node.key}`}>{inner}</a>
    if (!Object.hasOwn(KINDS, node.kind)) throw new Error(`rich text has no kind ${JSON.stringify(node.kind)}`)
    const [Tag, name] = KINDS[node.kind]
    return <Tag key={i} className={name}>{inner}</Tag>
  })
}

/** The words of the nodes, without their marks: for a link of one line. */
export const words = nodes => nodes.map(n => typeof n === 'string' ? n : words(n.nodes)).join('')
