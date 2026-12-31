import { Choices } from './Choices.jsx'
import { oneOf } from '../shape.mjs'

/** `path` is the page itself, `page` its number in a list past the first, `shown` the text it shows now: m(ale) or f(emale). */
export const shape = { path: 'text', 'page?': 'number', shown: oneOf('m', 'f') }

export function Toggle({ path, page, shown }) {
  return <Choices name="Text shown for" options={[['m', 'male'], ['f', 'female']].map(([code, label]) => (
    { label, on: shown === code, href: `${path}?${page ? `page=${page}&` : ''}g=${code}` }))} />
}
