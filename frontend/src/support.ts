/** Words that appear everywhere and say nothing about what a sentence is about. */
const COMMON = new Set(
  (
    "a an and any are as at be because been before both but by can cannot could did do does each for " +
    "from had has have how if in into is it its may might must no not of on only or other our should " +
    "so some such than that the their them then there these they this those to until use used uses " +
    "using was were what when where which while who why will with would you your"
  ).split(" "),
);

/** At least this share of the answer's words, by weight, must be in the sentence. */
const ENOUGH = 0.35;

export interface Range {
  start: number;
  end: number;
}

/** The words that carry meaning, with plural endings removed so "indexes" matches "index". */
function keyWords(text: string): Set<string> {
  const words = text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
  return new Set(
    words
      .filter((word) => !COMMON.has(word))
      .map((word) => (word.length > 3 ? word.replace(/(?<=x|ch|sh|ss)es$|(?<!s)s$/, "") : word)),
  );
}

/** Where each sentence, list item, heading or paragraph of a text starts and ends. */
function sentencesOf(text: string): Range[] {
  const ranges: Range[] = [];
  const add = (from: number, to: number) => {
    const piece = text.slice(from, to);
    const start = from + piece.length - piece.trimStart().length;
    const end = from + piece.trimEnd().length;
    if (end > start) ranges.push({ start, end });
  };
  let start = 0;
  // A sentence ends at a stop before a capital letter, or at a blank line, list item or heading.
  for (const gap of text.matchAll(
    /(?<=[.!?]["'”’)\]*_]*)\s+(?=["'“‘(\[*_`]*[\p{Lu}\p{N}])|\n\s*\n|\n(?=\s*(?:[-*+•]|\d+[.)]|#+)\s)/gu,
  )) {
    add(start, gap.index);
    start = gap.index + gap[0].length;
  }
  add(start, text.length);
  return ranges;
}

/**
 * The sentence of a passage that shares the most words with what the answer says.
 *
 * This compares words, not meaning, so it can miss. It returns null when no sentence is a
 * clear match, because marking the wrong sentence would be worse than marking none.
 */
export function supportingSentence(passage: string, claim: string): Range | null {
  const claimWords = keyWords(claim);
  const sentences = sentencesOf(passage).map((range) => ({
    range,
    words: keyWords(passage.slice(range.start, range.end)),
  }));

  // A word found in many sentences of the passage says little about which one is meant.
  const weights = new Map<string, number>();
  for (const word of claimWords) {
    const found = sentences.filter((sentence) => sentence.words.has(word)).length;
    weights.set(word, 1 / Math.max(1, found));
  }
  const total = [...weights.values()].reduce((sum, weight) => sum + weight, 0);

  let best: { range: Range; score: number; length: number } | null = null;
  for (const { range, words } of sentences) {
    const shared = [...weights].filter(([word]) => words.has(word));
    if (shared.length < 2) continue;
    const score = shared.reduce((sum, [, weight]) => sum + weight, 0) / total;
    if (!best || score > best.score || (score === best.score && words.size < best.length)) {
      best = { range, score, length: words.size };
    }
  }
  return best && best.score >= ENOUGH ? best.range : null;
}
