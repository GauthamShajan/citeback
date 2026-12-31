export type AnswerPart = { type: "text"; text: string } | { type: "citation"; number: number };

/**
 * Split an answer into text and citations, so "[1, 2]" becomes two citations.
 * The pattern matches the one in backend/app/answering.py.
 * Numbers with no matching passage stay as plain text: they must not look clickable.
 */
export function splitAnswer(answer: string, passageNumbers: Set<number>): AnswerPart[] {
  const parts: AnswerPart[] = [];
  let position = 0;
  for (const match of answer.matchAll(/\[(\d+(?:\s*,\s*\d+)*)(?:†[^\]]*)?\]/g)) {
    const numbers = match[1]!.split(",").map(Number);
    if (!numbers.every((number) => passageNumbers.has(number))) continue;
    if (match.index > position) {
      parts.push({ type: "text", text: answer.slice(position, match.index) });
    }
    parts.push(...numbers.map((number) => ({ type: "citation" as const, number })));
    position = match.index + match[0].length;
  }
  if (position < answer.length) parts.push({ type: "text", text: answer.slice(position) });
  return parts;
}

/** What the answer says just before the citation at this position: its sentence, without markers. */
export function claimAt(parts: AnswerPart[], index: number): string {
  let before = "";
  for (const part of parts.slice(0, index)) before += part.type === "text" ? part.text : " ";
  // The stop may come before the citation, as in "Ten days. [1]", so drop it before looking back.
  const written = before.replace(/[\s.!?]+$/, "");
  return written.split(/(?<=[.!?])\s+(?=\S*\p{Lu})|\n+/u).at(-1)!.replace(/^[\s.]+/, "");
}

/** "policy.pdf, page 2". Text files have no pages, so only the name is shown. */
export function placeOf(source: { filename: string; kind: string; page_number: number }): string {
  return source.kind === "pdf" ? `${source.filename}, page ${source.page_number}` : source.filename;
}
