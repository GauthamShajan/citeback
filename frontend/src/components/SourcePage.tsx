import { useEffect, useRef, useState } from "react";
import { getSourcePage, type Passage, type SourcePageData } from "../api";
import { supportingSentence } from "../support";

interface Props {
  passage: Passage;
  /** What the answer says with this passage as its source. Null if it was not cited. */
  claim: string | null;
  onClose: () => void;
}

export function SourcePage({ passage, claim, onClose }: Props) {
  const [page, setPage] = useState<SourcePageData | null>(null);
  const [error, setError] = useState<string | null>(null);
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
        <button type="button" className="outline-button" onClick={onClose}>
          Close
        </button>
      </header>
      {error && (
        <p className="note note--warning" role="alert">
          {error}
        </p>
      )}
      {page && (
        <Sheet page={page} number={passage.number} claim={claim} />
      )}
    </section>
  );
}

interface SheetProps {
  page: SourcePageData;
  number: number;
  claim: string | null;
}

/** The page's text, with a line beside the passage and its closest sentence highlighted. */
function Sheet({ page, number, claim }: SheetProps) {
  const target = useRef<HTMLElement>(null);
  const text = page.page_content.slice(page.start_char, page.end_char);
  const sentence = claim ? supportingSentence(text, claim) : null;

  useEffect(() => {
    target.current?.scrollIntoView({ block: sentence ? "center" : "start" });
  }, [page, sentence?.start]);

  return (
    <div className="sheet">
      {/* The passage is a block of its own, so the line breaks around it are not needed. */}
      {page.page_content.slice(0, page.start_char).trimEnd()}
      <div className="passage" ref={sentence ? undefined : (node) => void (target.current = node)}>
        <div className="passage__side" aria-hidden="true">
          <span className="number number--open">{number}</span>
        </div>
        {sentence ? (
          <>
            {text.slice(0, sentence.start)}
            <mark ref={target}>{text.slice(sentence.start, sentence.end)}</mark>
            {text.slice(sentence.end)}
          </>
        ) : (
          text
        )}
      </div>
      {page.page_content.slice(page.end_char).trimStart()}
    </div>
  );
}
