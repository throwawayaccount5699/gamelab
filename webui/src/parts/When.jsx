/** Text in pieces. One with `at` (seconds) is a date on a hosted copy: static/when.js adds how long ago it is by the reader's clock. */
export const shape = [{ text: 'text', 'at?': 'number' }]

export function When({ pieces }) {
  return pieces.map((p, i) => p.at == null ? p.text : <span key={i} data-when="age" data-at={p.at}>{p.text}</span>)
}

/** A sentence of a hosted copy that when.js shows from the day after `at`, the copy's day. */
export const Later = ({ at, says }) => at != null && <span data-when="later" data-at={at} hidden> {says}</span>
