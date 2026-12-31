import { useState, type DragEvent } from "react";
import type { DocumentInfo } from "../api";

export interface UploadProblem {
  filename: string;
  message: string;
}

interface Props {
  documents: DocumentInfo[] | null;
  openDocumentId: string | null;
  loadError: string | null;
  onRetry: () => void;
  maxUploadMb: number | null;
  uploading: string | null;
  problems: UploadProblem[];
  onUpload: (files: File[]) => void;
  onDelete: (document: DocumentInfo) => void;
}

const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

export function Library(props: Props) {
  const { documents, uploading, problems } = props;
  const [dragging, setDragging] = useState(false);
  // Only small screens use this: there, the list stays folded until it is asked for.
  const [unfolded, setUnfolded] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    const files = [...event.dataTransfer.files];
    if (files.length && !uploading) props.onUpload(files);
  }

  // With nothing to fold away, or something to report, a small screen shows everything.
  const showAll = unfolded || !documents?.length || Boolean(uploading || problems.length);

  return (
    <aside className={showAll ? "library library--unfolded" : "library"}>
      <h1 className="brand">Citeback</h1>
      {documents && documents.length > 0 && (
        <button
          type="button"
          className="outline-button library__toggle"
          aria-expanded={showAll}
          onClick={() => setUnfolded(!unfolded)}
        >
          {count(documents.length, "document")}
        </button>
      )}

      {props.loadError && (
        <div className="problems" role="alert">
          <p>{props.loadError}</p>
          <button type="button" className="text-button" onClick={props.onRetry}>
            Try again
          </button>
        </div>
      )}

      {documents && documents.length > 0 && (
        <ul className="documents" aria-label="Documents">
          {documents.map((document) => {
            const open = document.id === props.openDocumentId;
            return (
              <li key={document.id} className={open ? "documents__open" : undefined}>
                <span className="documents__name">{document.filename}</span>
                <span className="documents__detail">
                  {document.kind === "pdf"
                    ? count(document.page_count, "page")
                    : count(document.chunk_count, "passage")}
                  {open && ", open"}
                </span>
                {confirming === document.id ? (
                  <span className="documents__actions documents__actions--shown">
                    <button
                      type="button"
                      className="text-button text-button--danger"
                      onClick={() => {
                        setConfirming(null);
                        props.onDelete(document);
                      }}
                    >
                      Delete
                    </button>
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => setConfirming(null)}
                    >
                      Keep
                    </button>
                  </span>
                ) : (
                  <span className="documents__actions">
                    <button
                      type="button"
                      className="text-button"
                      aria-label={`Delete ${document.filename}`}
                      onClick={() => setConfirming(document.id)}
                    >
                      Delete
                    </button>
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <div className="add">
        <div role="status">{uploading && <p className="uploading">Reading {uploading}</p>}</div>

        {problems.length > 0 && (
          <ul className="problems" role="alert">
            {problems.map((problem) => (
              <li key={problem.filename}>
                <strong>{problem.filename}</strong> {problem.message}
              </li>
            ))}
          </ul>
        )}

        <label
          className={`add-files${dragging ? " add-files--over" : ""}`}
          aria-disabled={uploading !== null}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={drop}
        >
          <input
            type="file"
            multiple
            accept=".pdf,.md,.markdown,.txt"
            disabled={uploading !== null}
            onChange={(event) => {
              const files = [...(event.target.files ?? [])];
              event.target.value = "";
              if (files.length) props.onUpload(files);
            }}
          />
          <span className="add-files__label">Add documents</span>
          <span className="add-files__hint">
            PDF, Markdown or text{props.maxUploadMb ? `, up to ${props.maxUploadMb} MB` : ""}
          </span>
        </label>
      </div>
    </aside>
  );
}
