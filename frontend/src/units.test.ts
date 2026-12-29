import { expect, test } from "vitest";
import { splitAnswer } from "./citations";
import { readEvents } from "./sse";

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
