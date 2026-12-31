import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";

const DOCUMENT = {
  id: "d1",
  filename: "policy.pdf",
  kind: "pdf",
  size_bytes: 10,
  page_count: 3,
  chunk_count: 4,
  created_at: "2026-12-30T00:00:00Z",
};

const passage = (number: number, content: string) => ({
  number,
  id: number + 100,
  document_id: "d1",
  filename: "policy.pdf",
  kind: "pdf",
  page_number: number,
  content,
  similarity: 0.8,
});

const PASSAGES = [passage(1, "Refunds take ten days."), passage(2, "Bring a receipt.")];

type Events = [string, unknown][];

/** Stand in for the back end. Routes are matched as "METHOD /path". */
function serve(routes: Record<string, () => Response>) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const route = `${init?.method ?? "GET"} ${path}`;
    calls.push(route);
    const respond = routes[route];
    if (!respond) throw new Error(`Unexpected request: ${route}`);
    return respond();
  });
  return calls;
}

const json = (body: unknown, status = 200) => () => Response.json(body, { status });

const stream = (events: Events) => () =>
  new Response(events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(""));

const base = (documents: unknown[] = [DOCUMENT], canAnswer = true) => ({
  "GET /api/health": json({ can_answer: canAnswer, model: "m", max_upload_mb: 20 }),
  "GET /api/documents": json(documents),
});

async function askQuestion(text = "How long do refunds take?") {
  await screen.findByText("policy.pdf");
  await userEvent.type(screen.getByLabelText("Your question"), `${text}{Enter}`);
}

afterEach(() => vi.unstubAllGlobals());

test("a citation opens its page with the supporting sentence highlighted", async () => {
  serve({
    ...base(),
    "POST /api/ask": stream([
      ["passages", { passages: PASSAGES }],
      ["token", { text: "Ten days " }],
      ["token", { text: "[1]." }],
      ["done", { status: "answered", cited: [1] }],
    ]),
    "GET /api/passages/101": json({
      ...PASSAGES[0],
      page_count: 3,
      page_content: "Terms. Refunds take ten days. Thanks.",
      start_char: 7,
      end_char: 29,
    }),
  });
  render(<App />);
  await askQuestion();

  const citation = await screen.findByRole("button", { name: "Passage 1: policy.pdf, page 1" });
  await userEvent.click(citation);

  const source = await screen.findByRole("region", { name: "Source page" });
  const highlight = await within(source).findByText("Refunds take ten days.");
  expect(highlight.tagName).toBe("MARK");
  expect(within(source).getByText("Page 1 of 3")).toBeVisible();
  expect(screen.getByText("Other passages found (1)")).toBeVisible();

  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("region", { name: "Source page" })).not.toBeInTheDocument();
  expect(citation).toHaveFocus();
});

test("a passage the answer did not cite opens without a highlighted sentence", async () => {
  serve({
    ...base(),
    "POST /api/ask": stream([
      ["passages", { passages: PASSAGES }],
      ["token", { text: "Ten days [1]." }],
      ["done", { status: "answered", cited: [1] }],
    ]),
    "GET /api/passages/102": json({
      ...PASSAGES[1],
      page_count: 3,
      page_content: "Before you come: Bring a receipt. Thanks.",
      start_char: 17,
      end_char: 33,
    }),
  });
  render(<App />);
  await askQuestion();
  await userEvent.click(await screen.findByText("Other passages found (1)"));
  await userEvent.click(screen.getByRole("button", { name: /Bring a receipt/ }));

  const source = await screen.findByRole("region", { name: "Source page" });
  expect(await within(source).findByText("Bring a receipt.")).toBeVisible();
  expect(source.querySelector("mark")).toBeNull();
  expect(screen.getByRole("list", { name: "Documents" })).toHaveTextContent("3 pages, open");
});

test("says so when the documents do not contain the answer", async () => {
  serve({
    ...base(),
    "POST /api/ask": stream([
      ["passages", { passages: PASSAGES }],
      ["done", { status: "not_found", cited: [] }],
    ]),
  });
  render(<App />);
  await askQuestion();
  expect(await screen.findByText("Your documents do not contain an answer to this.")).toBeVisible();
  expect(screen.getByText("Closest passages found (2)")).toBeVisible();
});

test("shows a server error and keeps the passages", async () => {
  serve({
    ...base([DOCUMENT], false),
    "POST /api/ask": stream([
      ["passages", { passages: PASSAGES }],
      ["error", { message: "GROQ_API_KEY is not set." }],
    ]),
  });
  render(<App />);
  await askQuestion();
  expect(await screen.findByRole("alert")).toHaveTextContent("GROQ_API_KEY is not set.");
  expect(screen.getByText("Bring a receipt.")).toBeVisible();
  expect(screen.getByText(/No Groq key is set/)).toBeVisible();
});

test("reports a connection that drops in the middle of an answer", async () => {
  serve({
    ...base(),
    "POST /api/ask": stream([
      ["passages", { passages: PASSAGES }],
      ["token", { text: "Ten" }],
    ]),
  });
  render(<App />);
  await askQuestion();
  expect(await screen.findByRole("alert")).toHaveTextContent("The connection was lost");
});

test("uploads files and explains the ones that were rejected", async () => {
  const replies = [json(DOCUMENT, 201), json({ detail: "This file is empty." }, 422)];
  serve({ ...base([]), "POST /api/documents": () => replies.shift()!() });
  render(<App />);
  expect(await screen.findByText("Add a document, then ask it a question")).toBeVisible();
  expect(screen.getByLabelText("Your question")).toBeDisabled();

  await userEvent.upload(screen.getByLabelText(/Add documents/), [
    new File(["a"], "policy.pdf"),
    new File([""], "empty.txt"),
  ]);

  expect(await screen.findByRole("alert")).toHaveTextContent("empty.txt This file is empty.");
  expect(screen.getByRole("list", { name: "Documents" })).toHaveTextContent("policy.pdf");
  expect(screen.getByLabelText("Your question")).toBeEnabled();
});

test("deleting asks first", async () => {
  const calls = serve({
    ...base(),
    "DELETE /api/documents/d1": () => new Response(null, { status: 204 }),
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Delete policy.pdf" }));
  expect(calls).not.toContain("DELETE /api/documents/d1");
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(screen.queryByText("policy.pdf")).not.toBeInTheDocument());
});

test("offers a retry when the back end is not running", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("Failed to fetch");
  });
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The server is not responding");
  serve(base());
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("policy.pdf")).toBeVisible();
});
