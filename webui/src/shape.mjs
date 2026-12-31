// The contract between the data that Python sends and a page: every page exports a `shape`, and `check` compares before anything
// is drawn. A missing key, an unknown key or a wrong type throws an error that names the path, like `props.steps[2].href`.
//
// A shape is one of
//   'text'    a string without markup      'code'    a string that may hold markup and is shown as it is
//   'number'  'bool'                       'rich'    a list of texts and nodes { kind, nodes, 'key?' }
//   oneOf('a', 'b')  a word of a fixed list (a state: Python decides which, the page only draws it)
//   [shape]   a list                       { key: shape, 'key?': shape }  an object; with `?` the key may be missing or null
const MARKUP = /<\/?[a-z][^<>]*>|<!--/i

export const oneOf = (...words) => ({ [WORDS]: words })
const WORDS = Symbol('words')

const NAMES = { text: 'text', code: 'text', number: 'a number', bool: 'true or false' }
const TYPES = { text: 'string', code: 'string', number: 'number', bool: 'boolean' }

function found(value) {
  if (value === null) return 'null'
  if (Array.isArray(value)) return 'a list'
  return { string: 'text', number: 'a number', boolean: 'true or false', object: 'an object' }[typeof value] ?? typeof value
}

function list(value, path) {
  if (!Array.isArray(value)) throw new Error(`${path}: expected a list, got ${found(value)}`)
}

/** Throws an Error with the path when `value` does not fit `shape`. */
export function check(shape, value, path) {
  if (Array.isArray(shape)) {
    list(value, path)
    value.forEach((item, i) => check(shape[0], item, `${path}[${i}]`))
  } else if (shape === 'rich') {
    list(value, path)
    value.forEach((item, i) => check(typeof item === 'string' ? 'text' : { kind: 'text', nodes: 'rich', 'key?': 'text' }, item, `${path}[${i}]`))
  } else if (shape?.[WORDS]) {
    if (!shape[WORDS].includes(value)) throw new Error(`${path}: expected one of ${shape[WORDS].join(', ')}, got ${JSON.stringify(value)}`)
  } else if (shape && typeof shape === 'object') {
    object(shape, value, path)
  } else {
    if (!Object.hasOwn(TYPES, shape)) throw new Error(`${path}: the shape names no known type: ${JSON.stringify(shape)}`)
    if (typeof value !== TYPES[shape]) throw new Error(`${path}: expected ${NAMES[shape]}, got ${found(value)}`)
    if (typeof value === 'string' && !value.isWellFormed()) throw new Error(`${path}: not valid Unicode`)
    if (shape === 'text' && MARKUP.test(value)) throw new Error(`${path}: markup in a text`)
    if (Number.isInteger(value) && !Number.isSafeInteger(value)) throw new Error(`${path}: too large for an exact number, send it as text`)
  }
}

function object(shape, value, path) {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) throw new Error(`${path}: expected an object, got ${found(value)}`)
  const known = new Set()
  for (const [name, inner] of Object.entries(shape)) {
    const optional = name.endsWith('?')
    const key = optional ? name.slice(0, -1) : name
    known.add(key)
    if (optional && (!Object.hasOwn(value, key) || value[key] === null)) continue
    if (!Object.hasOwn(value, key)) throw new Error(`${path}.${key} is missing`)
    check(inner, value[key], `${path}.${key}`)
  }
  for (const key of Object.keys(value)) if (!known.has(key)) throw new Error(`${path}.${key} is not in the shape`)
}
