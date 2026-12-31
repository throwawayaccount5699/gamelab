/** A number in the game's short form; `full` is the whole one, where they differ. */
export const shape = { text: 'text', 'full?': 'text' }

export function Num({ text, full }) {
  return full ? <span title={full}>{text}</span> : text
}
