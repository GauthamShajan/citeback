import { useEffect, useRef, useState, type FormEvent } from "react";
import type { AnswerStatus, Passage } from "../api";
import { claimAt, placeOf, splitAnswer } from "../citations";

export interface Turn {
  id: string;
  question: string;
  answer: string;
  passages: Passage[];
  cited: number[];
  status: "working" | "stopped" | "failed" | AnswerStatus;
  error: string | null;
}

/** The passage shown in the source panel, and what the answer says about it, if anything. */
export interface OpenSource {
  turnId: string;
  passage: Passage;
  claim: string | null;
}

interface Props {
  turns: Turn[];
  documentCount: number;
  canAnswer: boolean;
  open: OpenSource | null;
  onAsk: (question: string) => void;
  onStop: () => void;
  onOpen: (source: OpenSource) => void;
}

export function Conversation(props: Props) {
  const { turns, documentCount, canAnswer, open } = props;
  const hasDocuments = documentCount > 0;
  const [question, setQuestion] = useState("");
  const latest = useRef<HTMLElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const working = turns.at(-1)?.status === "working";

  useEffect(() => {
    latest.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [turns.length]);

  // The source panel takes some of the room, so keep the citation it belongs to in view.
  useEffect(() => {
    if (!open) return;
    scroller.current
      ?.querySelector('.citation[aria-pressed="true"]')
      ?.scrollIntoView({ block: "nearest" });
  }, [open]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text || working || !hasDocuments) return;
    setQuestion("");
    props.onAsk(text);
  }

  return (
    <main className="conversation">
      <div className="turns" ref={scroller}>
        {turns.length === 0 && (
          <div className="welcome">
            <h2>
              {hasDocuments
                ? "Ask something your documents can answer"
                : "Add a document, then ask it a question"}
            </h2>
            <p>
              Every answer comes from your files. The number after each statement opens the page it
              came from, at the passage that supports it.
            </p>
          </div>
        )}
        {turns.map((turn, index) => (
          <article
            key={turn.id}
            className="turn"
            ref={index === turns.length - 1 ? latest : undefined}
          >
            <h2 className="turn__question">{turn.question}</h2>
            <Answer turn={turn} open={open} onOpen={props.onOpen} />
          </article>
        ))}
      </div>

      <form className="ask" onSubmit={submit}>
        {!canAnswer && (
          <p className="ask__notice">
            No Groq key is set, so questions list the closest passages without a written answer.
          </p>
        )}
        <label htmlFor="question" className="visually-hidden">
          Your question
        </label>
        <textarea
          id="question"
          rows={2}
          maxLength={2000}
          value={question}
          disabled={!hasDocuments}
          placeholder={hasDocuments ? "Ask about your documents" : "Add a document first"}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              submit(event);
            }
          }}
        />
        <span className="ask__scope">
          {documentCount === 1 && "Searches your document"}
          {documentCount > 1 && `Searches all ${documentCount} documents`}
        </span>
        {working ? (
          <button type="button" className="button" onClick={props.onStop}>
            Stop
          </button>
        ) : (
          <button type="submit" className="button" disabled={!hasDocuments || !question.trim()}>
            Ask
          </button>
        )}
      </form>
    </main>
  );
}

interface AnswerProps {
  turn: Turn;
  open: OpenSource | null;
  onOpen: (source: OpenSource) => void;
}

function Answer({ turn, open, onOpen }: AnswerProps) {
  const byNumber = new Map(turn.passages.map((passage) => [passage.number, passage]));
  const cited = turn.passages.filter((passage) => turn.cited.includes(passage.number));
  const others = turn.passages.filter((passage) => !turn.cited.includes(passage.number));
  const finished = turn.status !== "working";
  const parts = splitAnswer(turn.answer, new Set(byNumber.keys()));
  const openPassageId = open?.turnId === turn.id ? open.passage.id : null;

  function openAt(passage: Passage, index: number) {
    onOpen({ turnId: turn.id, passage, claim: index < 0 ? null : claimAt(parts, index) });
  }

  // From the list, a passage opens as it would from the first place the answer cites it.
  const openFromList = (passage: Passage) =>
    openAt(
      passage,
      parts.findIndex((part) => part.type === "citation" && part.number === passage.number),
    );

  return (
    <>
      {turn.answer && (
        <p className="answer">
          {parts.map((part, index) => {
            if (part.type === "text") return <span key={index}>{part.text}</span>;
            const passage = byNumber.get(part.number)!;
            return (
              <button
                key={index}
                type="button"
                className="number citation"
                aria-label={`Passage ${part.number}: ${placeOf(passage)}`}
                aria-pressed={passage.id === openPassageId}
                onClick={() => openAt(passage, index)}
              >
                {part.number}
              </button>
            );
          })}
        </p>
      )}

      <div role="status">
        {turn.status === "working" && !turn.answer && (
          <p className="note">
            {turn.passages.length ? "Writing an answer" : "Searching your documents"}
          </p>
        )}
        {turn.status === "not_found" && (
          <p className="note">Your documents do not contain an answer to this.</p>
        )}
        {turn.status === "uncited" && (
          <p className="note note--warning">
            This answer does not cite any passage. Check it against your documents.
          </p>
        )}
        {turn.status === "stopped" && <p className="note">Stopped.</p>}
      </div>
      {turn.error && (
        <p className="note note--warning" role="alert">
          {turn.error}
        </p>
      )}

      {finished && cited.length > 0 && (
        <PassageList passages={cited} openPassageId={openPassageId} onOpen={openFromList} />
      )}
      {finished && others.length > 0 && (
        <details className="others" open={turn.status === "failed"}>
          <summary>
            {cited.length ? "Other passages found" : "Closest passages found"} ({others.length})
          </summary>
          <PassageList passages={others} openPassageId={openPassageId} onOpen={openFromList} />
        </details>
      )}
    </>
  );
}

interface PassageListProps {
  passages: Passage[];
  openPassageId: number | null;
  onOpen: (passage: Passage) => void;
}

function PassageList({ passages, openPassageId, onOpen }: PassageListProps) {
  return (
    <ul className="passages">
      {passages.map((passage) => (
        <li key={passage.id}>
          <button
            type="button"
            aria-pressed={passage.id === openPassageId}
            onClick={() => onOpen(passage)}
          >
            <span className="number">{passage.number}</span>
            <span className="passages__place">{placeOf(passage)}</span>
            <span className="passages__text">{passage.content}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
