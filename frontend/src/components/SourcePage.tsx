import { useEffect, useRef, useState } from "react";
import { getSourcePage, type Passage, type SourcePageData } from "../api";

interface Props {
  passage: Passage;
  onClose: () => void;
}

export function SourcePage({ passage, onClose }: Props) {
  const [page, setPage] = useState<SourcePageData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const highlight = useRef<HTMLElement>(null);
  const panel = useRef<HTMLElement>(null);

  // Move keyboard focus into the panel, and back to the citation when it closes.
  useEffect(() => {
    const before = document.activeElement;
    panel.current?.focus({ preventScroll: true });
    return () => {
      if (before instanceof HTMLElement) before.focus();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError(null);
    getSourcePage(passage.id, controller.signal)
      .then(setPage)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : String(reason));
        }
      });
    return () => controller.abort();
  }, [passage.id]);

  useEffect(() => {
    highlight.current?.scrollIntoView({ block: "center" });
  }, [page]);

  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  return (
    <section className="source" aria-label="Source page" tabIndex={-1} ref={panel}>
      <header className="source__header">
        <div>
          <h2>{passage.filename}</h2>
          {passage.kind === "pdf" && (
            <p>
              Page {passage.page_number}
              {page && ` of ${page.page_count}`}
            </p>
          )}
        </div>
        <button type="button" className="text-button" onClick={onClose}>
          Close
        </button>
      </header>
      {error && (
        <p className="note note--warning" role="alert">
          {error}
        </p>
      )}
      {page && (
        <div className="sheet">
          {page.page_content.slice(0, page.start_char)}
          <mark ref={highlight} className={`highlight-${passage.number}`}>
            {page.page_content.slice(page.start_char, page.end_char)}
          </mark>
          {page.page_content.slice(page.end_char)}
        </div>
      )}
    </section>
  );
}
