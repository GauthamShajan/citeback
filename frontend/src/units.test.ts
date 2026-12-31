import { expect, test } from "vitest";
import { claimAt, splitAnswer } from "./citations";
import { readEvents } from "./sse";
import { supportingSentence } from "./support";

test("events survive being cut at any byte", async () => {
  const bytes = new TextEncoder().encode(
    'event: token\ndata: {"text":"café 日本"}\n\nevent: done\ndata: {}\n\n',
  );
  for (let size = 1; size <= bytes.length; size++) {
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size));
        controller.close();
      },
    });
    const events = [];
    for await (const event of readEvents(body)) events.push(event);
    expect(events).toEqual([
      { name: "token", data: '{"text":"café 日本"}' },
      { name: "done", data: "{}" },
    ]);
  }
});

test("citations become parts, and unknown numbers stay text", () => {
  expect(splitAnswer("Yes [1, 2]. No [9].", new Set([1, 2]))).toEqual([
    { type: "text", text: "Yes " },
    { type: "citation", number: 1 },
    { type: "citation", number: 2 },
    { type: "text", text: ". No [9]." },
  ]);
  expect(splitAnswer("[2†L1-L4]", new Set([2]))).toEqual([{ type: "citation", number: 2 }]);
});

test("a claim is the sentence its citation belongs to", () => {
  const claims = (answer: string) => {
    const parts = splitAnswer(answer, new Set([1, 2]));
    return parts.flatMap((part, i) => (part.type === "citation" ? [claimAt(parts, i)] : []));
  };
  expect(claims("Refunds take 2.5 days [1]. Bring a receipt. [2]")).toEqual([
    "Refunds take 2.5 days",
    "Bring a receipt",
  ]);
  expect(claims("Bring a receipt [1][2].")).toEqual(["Bring a receipt", "Bring a receipt"]);
  expect(claims("[1]")).toEqual([""]);
});

const PASSAGE = `Index access can be slow. To solve this, use index-only scans.

- The type must support them. As a counterexample, GIN indexes cannot,
  because each entry holds only part of the value.
- The query must reference only stored columns.`;

const support = (claim: string, passage = PASSAGE) => {
  const range = supportingSentence(passage, claim);
  return range && passage.slice(range.start, range.end);
};

test("finds the sentence that supports a claim, across line breaks", () => {
  expect(support("A GIN index entry stores only part of the original value")).toBe(
    "As a counterexample, GIN indexes cannot,\n  because each entry holds only part of the value.",
  );
  expect(support("Every column the query references must be stored")).toBe(
    "- The query must reference only stored columns.",
  );
});

test("marks nothing when no sentence is a clear match", () => {
  expect(support("Vacuum returns disk space to the operating system")).toBeNull();
  expect(support("Slow queries need more memory, faster disks and newer hardware")).toBeNull();
  expect(support("")).toBeNull();
  expect(support("Refunds take ten days", "")).toBeNull();
});
