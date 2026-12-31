/** Heads and shoulders of one hero, cut off at the rule of its row: for a gallery, where the name stands under it. */
export function Bust({ src }) {
  return <span className="bust">{src ? <img src={src} alt="" width="180" height="248" loading="lazy" /> : <span className="blank" />}</span>
}
