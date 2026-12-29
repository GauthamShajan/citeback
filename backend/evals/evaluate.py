"""Measure how often retrieval finds the passage that answers a question.

    python evals/evaluate.py            the app's current settings
    python evals/evaluate.py --sweep    also other chunk sizes and another model

Every question comes with a quote from the corpus that answers it. A retrieved
passage counts as a hit when it contains at least half of that quote. Quotes, unlike
chunk numbers, stay valid when the chunk size changes.

Even-numbered questions are for choosing settings ("tune"). Odd-numbered ones are
only for reporting ("test"), so the reported numbers are not flattered by the tuning.
"""

import argparse
import json
import re
import statistics
import tempfile
import time
from pathlib import Path

import psycopg

from app.config import Settings
from app.db import local_database_url, migrate, open_pool
from app.embeddings import LocalEmbeddings
from app.ingest import ingest
from app.retrieval import PassageRetriever

HERE = Path(__file__).parent
MODES = ("vector", "keyword", "hybrid")
DEPTH = 10  # How far down the ranking to look for MRR.


def find_quote(pages: list[dict], quote: str) -> tuple[int, int, int]:
    """Return (page, start, end). PDF text wraps lines, so any whitespace matches."""
    pattern = re.compile(r"\s+".join(re.escape(word) for word in quote.split()))
    found = [
        (page["page_number"], match.start(), match.end())
        for page in pages
        for match in pattern.finditer(page["content"])
    ]
    if len(found) != 1:
        raise ValueError(f"Quote found {len(found)} times, expected once: {quote}")
    return found[0]


def contains_quote(passage: dict, file: str, place: tuple[int, int, int]) -> bool:
    page, start, end = place
    if (passage["filename"], passage["page_number"]) != (file, page):
        return False
    overlap = min(end, passage["end_char"]) - max(start, passage["start_char"])
    return overlap >= (end - start) / 2


def evaluate(url: str, settings: Settings, questions: dict) -> dict:
    with psycopg.connect(url) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, pages, documents, app_meta")
    migrate(url, settings)
    embeddings = LocalEmbeddings(settings)

    with open_pool(url) as pool:
        started = time.perf_counter()
        for path in sorted((HERE / "corpus").glob("*.*")):
            ingest(
                pool,
                embeddings,
                path.name,
                path.read_bytes(),
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )
        ingest_seconds = time.perf_counter() - started

        with pool.connection() as conn:
            chunk_count = conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"]
            pages: dict[str, list[dict]] = {}
            for row in conn.execute(
                "SELECT filename, page_number, content FROM pages "
                "JOIN documents ON id = document_id"
            ):
                pages.setdefault(row["filename"], []).append(row)

        places = [find_quote(pages[q["file"]], q["evidence"]) for q in questions["answerable"]]
        ranks: dict[str, list[int | None]] = {}
        latencies: dict[str, float] = {}
        for mode in MODES:
            retriever = PassageRetriever(pool=pool, embeddings=embeddings, mode=mode, k=DEPTH)
            ranks[mode], times = [], []
            for question, place in zip(questions["answerable"], places, strict=True):
                started = time.perf_counter()
                found = retriever.invoke(question["question"])
                times.append(time.perf_counter() - started)
                hits = (
                    rank
                    for rank, passage in enumerate(found, start=1)
                    if contains_quote(passage.metadata, question["file"], place)
                )
                ranks[mode].append(next(hits, None))
            latencies[mode] = statistics.median(times) * 1000

        # The gate sees the passages the app would show, so it uses the app's mode and k.
        retriever = PassageRetriever(
            pool=pool, embeddings=embeddings, mode=settings.retrieval_mode, k=settings.top_k
        )

        def best_similarity(question: dict) -> float:
            return max(p.metadata["similarity"] for p in retriever.invoke(question["question"]))

        return {
            "chunks": chunk_count,
            "ingest_seconds": ingest_seconds,
            "ranks": ranks,
            "latency_ms": latencies,
            "similarity": {
                kind: [best_similarity(q) for q in questions[kind]]
                for kind in ("answerable", "unanswerable")
            },
        }


def scores(ranks: list[int | None]) -> str:
    def hit(k: int) -> str:
        return f"{sum(r is not None and r <= k for r in ranks) / len(ranks):4.0%}"

    mrr = sum(1 / r for r in ranks if r) / len(ranks)
    return f"{hit(1)} | {hit(3)} | {hit(5)} | {mrr:.2f}"


def print_retrieval(result: dict) -> None:
    print("| Search | Questions | Hit@1 | Hit@3 | Hit@5 | MRR@10 | Median time |")
    print("|---|---|---|---|---|---|---|")
    for mode in MODES:
        for name, part in (("tune", slice(0, None, 2)), ("test", slice(1, None, 2))):
            ranks = result["ranks"][mode][part]
            time_ms = result["latency_ms"][mode]
            print(f"| {mode} | {name} ({len(ranks)}) | {scores(ranks)} | {time_ms:.0f} ms |")


def print_gate(result: dict, questions: dict, current: float) -> None:
    similarity = result["similarity"]
    topics = [q["topic"] for q in questions["unanswerable"]]
    print(
        "\n| Minimum similarity | Questions | Answerable wrongly refused | "
        "Off-topic refused | PostgreSQL but not in corpus, refused |"
    )
    print("|---|---|---|---|---|")
    for limit in sorted({0.50, 0.55, 0.60, 0.65, 0.70, current}):
        for name, offset in (("tune", 0), ("test", 1)):
            real = similarity["answerable"][offset::2]
            cells = [f"{sum(s < limit for s in real)} of {len(real)}"]
            for topic in ("other", "postgres"):
                pairs = zip(topics, similarity["unanswerable"], strict=True)
                fake = [s for t, s in pairs if t == topic][offset::2]
                cells.append(f"{sum(s < limit for s in fake)} of {len(fake)}")
            mark = " (current)" if limit == current else ""
            print(f"| {limit:.2f}{mark} | {name} | {' | '.join(cells)} |")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sweep", action="store_true")
    args = parser.parse_args()

    questions = json.loads((HERE / "questions.json").read_text("utf-8"))
    settings = Settings()

    # A throwaway database, so evaluation never touches uploaded documents.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        url = local_database_url(Path(folder))
        result = evaluate(url, settings, questions)
        print(
            f"\n{settings.embedding_model}, chunks of {settings.chunk_size} with "
            f"{settings.chunk_overlap} overlap: {result['chunks']} chunks, "
            f"ingested in {result['ingest_seconds']:.0f} s\n"
        )
        print_retrieval(result)
        print_gate(result, questions, settings.min_similarity)

        if args.sweep:
            print("\nTune questions only, hybrid search:\n")
            print("| Model | Chunk size / overlap | Chunks | Hit@1 | Hit@3 | Hit@5 | MRR@10 |")
            print("|---|---|---|---|---|---|---|")
            minilm = "sentence-transformers/all-MiniLM-L6-v2"
            for model, size, overlap in [
                (settings.embedding_model, 500, 100),
                (settings.embedding_model, 1000, 200),
                (settings.embedding_model, 1500, 300),
                (minilm, 500, 100),
                (minilm, 1000, 200),
            ]:
                changed = settings.model_copy(
                    update={"embedding_model": model, "chunk_size": size, "chunk_overlap": overlap}
                )
                r = evaluate(url, changed, questions)
                tune = scores(r["ranks"]["hybrid"][::2])
                print(f"| {model.split('/')[1]} | {size} / {overlap} | {r['chunks']} | {tune} |")


if __name__ == "__main__":
    main()
