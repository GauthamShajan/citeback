import { useEffect, useRef, useState } from "react";
import {
  ask,
  deleteDocument,
  getHealth,
  listDocuments,
  uploadDocument,
  type DocumentInfo,
  type Health,
} from "./api";
import { Conversation, type OpenSource, type Turn } from "./components/Conversation";
import { Library, type UploadProblem } from "./components/Library";
import { SourcePage } from "./components/SourcePage";

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [documents, setDocuments] = useState<DocumentInfo[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [uploading, setUploading] = useState<string | null>(null);
  const [problems, setProblems] = useState<UploadProblem[]>([]);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [source, setSource] = useState<OpenSource | null>(null);
  const running = useRef<AbortController | null>(null);

  async function load() {
    setLoadError(null);
    try {
      const [healthNow, documentsNow] = await Promise.all([getHealth(), listDocuments()]);
      setHealth(healthNow);
      setDocuments(documentsNow);
    } catch (error) {
      setLoadError(messageOf(error));
    }
  }

  useEffect(() => {
    void load();
    return () => running.current?.abort();
  }, []);

  async function upload(files: File[]) {
    setProblems([]);
    // One at a time: embedding uses the CPU, so parallel uploads would not be faster.
    for (const file of files) {
      setUploading(file.name);
      try {
        const added = await uploadDocument(file);
        setDocuments((current) => [added, ...(current ?? [])]);
      } catch (error) {
        setProblems((current) => [...current, { filename: file.name, message: messageOf(error) }]);
      }
    }
    setUploading(null);
  }

  async function remove(document: DocumentInfo) {
    try {
      await deleteDocument(document.id);
      setDocuments((current) => current?.filter((d) => d.id !== document.id) ?? null);
      setSource((current) => (current?.passage.document_id === document.id ? null : current));
    } catch (error) {
      setProblems([{ filename: document.filename, message: messageOf(error) }]);
    }
  }

  async function submit(question: string) {
    const controller = new AbortController();
    running.current = controller;
    const id = crypto.randomUUID();
    const update = (change: (turn: Turn) => Partial<Turn>) =>
      setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, ...change(turn) } : turn)));

    setTurns((all) => [
      ...all,
      { id, question, answer: "", passages: [], cited: [], status: "working", error: null },
    ]);
    try {
      for await (const event of ask(question, controller.signal)) {
        if (event.name === "passages") update(() => ({ passages: event.data.passages }));
        if (event.name === "token") update((turn) => ({ answer: turn.answer + event.data.text }));
        if (event.name === "done") update(() => event.data);
        if (event.name === "error") update(() => ({ status: "failed", error: event.data.message }));
      }
      // A dropped connection ends the stream without a "done" event.
      update((turn) =>
        turn.status === "working"
          ? { status: "failed", error: "The connection was lost before the answer was finished." }
          : {},
      );
    } catch (error) {
      update(() =>
        controller.signal.aborted
          ? { status: "stopped" }
          : { status: "failed", error: messageOf(error) },
      );
    } finally {
      if (running.current === controller) running.current = null;
    }
  }

  return (
    <div className={source ? "app app--source-open" : "app"}>
      <Library
        documents={documents}
        openDocumentId={source?.passage.document_id ?? null}
        loadError={loadError}
        onRetry={load}
        maxUploadMb={health?.max_upload_mb ?? null}
        uploading={uploading}
        problems={problems}
        onUpload={upload}
        onDelete={remove}
      />
      <Conversation
        turns={turns}
        documentCount={documents?.length ?? 0}
        canAnswer={health?.can_answer ?? true}
        open={source}
        onAsk={submit}
        onStop={() => running.current?.abort()}
        onOpen={setSource}
      />
      {source && <SourcePage passage={source.passage} claim={source.claim} onClose={() => setSource(null)} />}
    </div>
  );
}
