// The contract between a page's data and its `shape`: each mistake is an error that names the path of the wrong key.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { check, oneOf } from '../src/shape.mjs'

const shape = { title: 'text', steps: [{ href: 'text', state: oneOf('done', 'open'), 'note?': 'text' }] }
const good = { title: 'Today', steps: [{ href: '/a', state: 'open' }] }
const wrong = (value, message, s = shape) => assert.throws(() => check(s, value, 'props'), { message })

test('data that fits passes, and an optional key may be missing or null', () => {
  check(shape, good, 'props')
  check(shape, { ...good, steps: [{ href: '/a', state: 'done', note: null }, { href: '/b', state: 'open', note: 'n' }] }, 'props')
  check({ n: 'number', on: 'bool' }, { n: 1.5, on: false }, 'props')
})

test('a missing key names its path', () => {
  wrong({ ...good, steps: [good.steps[0], { state: 'open' }] }, 'props.steps[1].href is missing')
  wrong({ ...good, title: null }, 'props.title: expected text, got null')
})

test('an unknown key names its path', () => {
  wrong({ ...good, steps: [{ ...good.steps[0], colour: 'red' }] }, 'props.steps[0].colour is not in the shape')
  wrong(JSON.parse('{"__proto__": 1}'), 'props.__proto__ is not in the shape', {})
  wrong({}, 'props.constructor is missing', { constructor: 'text' })
})

test('a wrong type names its path', () => {
  wrong({ ...good, title: 7 }, 'props.title: expected text, got a number')
  wrong({ ...good, steps: {} }, 'props.steps: expected a list, got an object')
  wrong({ ...good, steps: ['x'] }, 'props.steps[0]: expected an object, got text')
  wrong([], 'props: expected an object, got a list')
  wrong({ ...good, steps: [{ href: '/a', state: 'lost' }] }, 'props.steps[0].state: expected one of done, open, got "lost"')
  wrong({ on: 1 }, 'props.on: expected true or false, got a number', { on: 'bool' })
})

test('a whole number that JavaScript would round is refused', () => {
  check({ n: 'number' }, { n: 2 ** 53 - 1 }, 'props')
  wrong({ n: 2 ** 53 }, 'props.n: too large for an exact number, send it as text', { n: 'number' })
})

test('a text that is not valid Unicode is refused', () => {
  for (const type of ['text', 'code']) wrong({ a: 'x\ud800' }, 'props.a: not valid Unicode', { a: type })
})

test('markup in a text is refused, and allowed in code', () => {
  for (const text of ['a <b>word</b>', '</p>', '<img src=x>', '<!-- x -->'])
    wrong({ ...good, title: text }, 'props.title: markup in a text')
  for (const text of ['HP < 50% and ATK > 3', 'a <- b', '1<2>1']) check(shape, { ...good, title: text }, 'props')
  check({ source: 'code' }, { source: '<b>word</b>' }, 'props')
})

test('rich is a list of texts and nodes, and each text in it is checked', () => {
  const rich = { body: 'rich' }
  check(rich, { body: ['a', { kind: 'link', key: 'k', nodes: ['b', { kind: 'br', nodes: [] }] }] }, 'props')
  wrong({ body: ['a', { kind: 'hl', nodes: ['<b>x</b>'] }] }, 'props.body[1].nodes[0]: markup in a text', rich)
  wrong({ body: [{ nodes: [] }] }, 'props.body[0].kind is missing', rich)
  wrong({ body: 'a' }, 'props.body: expected a list, got text', rich)
})

test('a shape that names an unknown type is an error, not a pass', () => {
  wrong({ a: 1 }, 'props.a: the shape names no known type: "txet"', { a: 'txet' })
})
