// Times in a player's words. All are UTC, as the game's days are.
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** `5 Oct` of a time in seconds, or of an ISO date. */
export function day(at) {
  const d = new Date(typeof at === 'number' ? at * 1000 : at)
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`
}

/** `00:00 UTC` */
export const clock = at => `${new Date(at * 1000).toISOString().slice(11, 16)} UTC`

/** `5 Oct, 00:00 UTC`: for an end, which a date alone would put a day too late. */
export const moment = at => `${day(at)}, ${clock(at)}`
