export interface ServerEvent {
  name: string;
  data: string;
}

/**
 * Read server-sent events from a response body.
 *
 * The browser's EventSource only supports GET, and questions are sent with POST.
 * A network chunk can end anywhere, even inside a character, so text is buffered
 * until a blank line shows that an event is complete.
 */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ServerEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop()!;
      for (const block of blocks) {
        const event: ServerEvent = { name: "message", data: "" };
        for (const line of block.split("\n")) {
          if (line.startsWith("event: ")) event.name = line.slice(7);
          if (line.startsWith("data: ")) event.data += line.slice(6);
        }
        yield event;
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}
