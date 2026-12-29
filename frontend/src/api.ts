import { readEvents } from "./sse";

export type Kind = "pdf" | "markdown" | "text";

export interface DocumentInfo {
  id: string;
  filename: string;
  kind: Kind;
  size_bytes: number;
  page_count: number;
  chunk_count: number;
  created_at: string;
}

export interface Passage {
  number: number;
  id: number;
  document_id: string;
  filename: string;
  kind: Kind;
  page_number: number;
  content: string;
  similarity: number;
}

export interface SourcePageData {
  id: number;
  filename: string;
  kind: Kind;
  page_count: number;
  page_number: number;
  page_content: string;
  start_char: number;
  end_char: number;
}

export interface Health {
  can_answer: boolean;
  model: string;
  max_upload_mb: number;
}

export type AnswerStatus = "answered" | "uncited" | "not_found";

export type AskEvent =
  | { name: "passages"; data: { passages: Passage[] } }
  | { name: "token"; data: { text: string } }
  | { name: "done"; data: { status: AnswerStatus; cited: number[] } }
  | { name: "error"; data: { message: string } };

const UNREACHABLE = "The server is not responding. Check that the back end is running.";

/** Like fetch, but failures become an Error whose message can be shown as it is. */
async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new Error(UNREACHABLE);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : null;
    // nginx turns away very large files itself, with an HTML page instead of a message.
    if (!detail && response.status === 413) throw new Error("This file is too large.");
    throw new Error(detail ?? (response.status >= 500 ? UNREACHABLE : "The request failed."));
  }
  return response;
}

export const getHealth = async (): Promise<Health> => (await request("/api/health")).json();

export const listDocuments = async (): Promise<DocumentInfo[]> =>
  (await request("/api/documents")).json();

export async function uploadDocument(file: File): Promise<DocumentInfo> {
  const body = new FormData();
  body.append("file", file);
  return (await request("/api/documents", { method: "POST", body })).json();
}

export async function deleteDocument(id: string): Promise<void> {
  await request(`/api/documents/${id}`, { method: "DELETE" });
}

export const getSourcePage = async (id: number, signal: AbortSignal): Promise<SourcePageData> =>
  (await request(`/api/passages/${id}`, { signal })).json();

/** Ask a question and receive the answer piece by piece as it is written. */
export async function* ask(question: string, signal: AbortSignal): AsyncGenerator<AskEvent> {
  const response = await request("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
    signal,
  });
  for await (const event of readEvents(response.body!)) {
    yield { name: event.name, data: JSON.parse(event.data) } as AskEvent;
  }
}
