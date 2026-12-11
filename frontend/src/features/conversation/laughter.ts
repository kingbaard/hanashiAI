/**
 * Laughter in a reply: written out (あはは) or as a mark (（笑）, 笑, w). The marks match
 * `backend/app/domain/laughter.py`, which turns them into a spoken laugh: change both together.
 */
const LAUGHTER =
  /[あわが]はは|ははは|ふふ|へへへ|えへへ|[（(]\s*(?:笑+|爆笑|苦笑|わら|ワラ|[wｗ]+)\s*[）)]|(?<![爆苦微失談冷嘲大])笑+(?=[\s。、！？!?…」』）)]|$)|(?<![A-Za-z0-9.])[wｗ]+(?=[\s。、！？!?…」』）)]|$)|[😂🤣]/u;

/** How far into the text the first laugh is (0 to 1), or null when nobody laughs. */
export function laughterAt(text: string): number | null {
  const index = text.search(LAUGHTER);
  return index < 0 ? null : index / text.length;
}
