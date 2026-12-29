"""Measure how often retrieval finds the passage that answers a question.

    python evals/evaluate.py            the app's current settings (about 2 minutes)
    python evals/evaluate.py --sweep    other chunk sizes and another model (slower)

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

import pixeltable_pgserver
import psycopg

from app.config import Settings
from app.db import migrate, open_pool
from app.embeddings import LocalEmbeddings, LocalReranker
from app.ingest import ingest
from app.retrieval import PassageRetriever

HERE = Path(__file__).parent
# Name in the report, search mode, and whether results are re-ranked.
SETUPS = [
    ("vector", "vector", False),
    ("keyword", "keyword", False),
    ("hybrid", "hybrid", False),
    ("hybrid + re-rank", "hybrid", True),
]
APP_SETUP = SETUPS[-1]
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


def evaluate(url: str, settings: Settings, questions: dict, setups: list) -> dict:
    with psycopg.connect(url) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, pages, documents, app_meta")
    migrate(url, settings)
    embeddings = LocalEmbeddings(settings)
    reranker = LocalReranker(settings)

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
        result = {"ingest_seconds": time.perf_counter() - started, "setups": {}}

        pages: dict[str, list[dict]] = {}
        with pool.connection() as conn:
            result["chunks"] = conn.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"]
            for row in conn.execute(
                "SELECT filename, page_number, content FROM pages "
                "JOIN documents ON id = document_id"
            ):
                pages.setdefault(row["filename"], []).append(row)

        for name, mode, use_reranker in setups:
            retriever = PassageRetriever(
                pool=pool,
                embeddings=embeddings,
                mode=mode,
                k=DEPTH,
                rerank=reranker if use_reranker else None,
            )
            ranks, times, relevance = [], [], []
            for question in questions["answerable"]:
                place = find_quote(pages[question["file"]], question["evidence"])
                started = time.perf_counter()
                found = [p.metadata for p in retriever.invoke(question["question"])]
                times.append(time.perf_counter() - started)
                hits = (
                    rank
                    for rank, passage in enumerate(found, start=1)
                    if contains_quote(passage, question["file"], place)
                )
                ranks.append(next(hits, None))
                if use_reranker:
                    relevance.append(found[0]["relevance"])
            result["setups"][name] = {
                "ranks": ranks,
                "ms": statistics.median(times) * 1000,
                "relevance": relevance,
            }

        if any(use_reranker for _, _, use_reranker in setups):
            result["unanswerable"] = [
                retriever.invoke(q["question"])[0].metadata["relevance"]
                for q in questions["unanswerable"]
            ]
    return result


def scores(ranks: list[int | None]) -> str:
    def hit(k: int) -> str:
        return f"{sum(r is not None and r <= k for r in ranks) / len(ranks):4.0%}"

    mrr = sum(1 / r for r in ranks if r) / len(ranks)
    return f"{hit(1)} | {hit(3)} | {hit(5)} | {mrr:.2f}"


def print_retrieval(result: dict, questions: dict) -> None:
    styles = [q["style"] for q in questions["answerable"]]
    print("| Search | Questions | Hit@1 | Hit@3 | Hit@5 | MRR@10 | Median time |")
    print("|---|---|---|---|---|---|---|")
    for half, offset in (("tune", 0), ("test", 1)):
        for name, setup in result["setups"].items():
            ranks = setup["ranks"][offset::2]
            print(f"| {name} | {half}, all {len(ranks)} | {scores(ranks)} | {setup['ms']:.0f} ms |")
    for style in ("paraphrase", "exact"):
        for name, setup in result["setups"].items():
            pairs = zip(setup["ranks"], styles, strict=True)
            ranks = [r for r, s in list(pairs)[1::2] if s == style]
            print(f"| {name} | test, {style} {len(ranks)} | {scores(ranks)} | |")


def print_gate(result: dict, questions: dict, limit: float) -> None:
    topics = [q["topic"] for q in questions["unanswerable"]]
    print(f"\nQuestions refused before the language model is called (relevance below {limit}):\n")
    print("| Questions | Answerable (should be 0) | Off-topic | PostgreSQL, but not in corpus |")
    print("|---|---|---|---|")
    for half, offset in (("tune", 0), ("test", 1)):
        groups = [result["setups"][APP_SETUP[0]]["relevance"][offset::2]]
        for topic in ("other", "postgres"):
            pairs = zip(topics, result["unanswerable"], strict=True)
            groups.append([score for t, score in pairs if t == topic][offset::2])
        cells = [f"{sum(score < limit for score in group)} of {len(group)}" for group in groups]
        print(f"| {half} | {' | '.join(cells)} |")


def print_sweep(url: str, settings: Settings, questions: dict) -> None:
    tune = {"answerable": questions["answerable"][::2], "unanswerable": []}
    bge = {"embedding_model": settings.embedding_model}
    minilm = {"embedding_model": "sentence-transformers/all-MiniLM-L6-v2", "query_prefix": ""}
    print("\nOther settings, tune questions only, hybrid + re-rank:\n")
    print("| Embedding model | Chunk size / overlap | Chunks | Hit@1 | Hit@3 | Hit@5 | MRR@10 |")
    print("|---|---|---|---|---|---|---|")
    for model, size, overlap in [
        (bge, 500, 100),
        (bge, 1000, 200),
        (bge, 1500, 300),
        (minilm, 500, 100),
        (minilm, 1000, 200),
    ]:
        changed = settings.model_copy(
            update={**model, "chunk_size": size, "chunk_overlap": overlap}
        )
        result = evaluate(url, changed, tune, [APP_SETUP])
        name = model["embedding_model"].split("/")[1]
        ranks = result["setups"][APP_SETUP[0]]["ranks"]
        print(f"| {name} | {size} / {overlap} | {result['chunks']} | {scores(ranks)} |", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sweep", action="store_true", help="compare other settings instead")
    args = parser.parse_args()

    questions = json.loads((HERE / "questions.json").read_text("utf-8"))
    settings = Settings()

    # A throwaway database, so evaluation never touches uploaded documents.
    # "delete" stops the server and removes its files when this script exits.
    folder = tempfile.mkdtemp(prefix="citeback-eval-")
    url = pixeltable_pgserver.get_server(folder, cleanup_mode="delete").get_uri()
    if args.sweep:
        print_sweep(url, settings, questions)
        return
    result = evaluate(url, settings, questions, SETUPS)
    print(
        f"\n{settings.embedding_model}, chunks of {settings.chunk_size} with "
        f"{settings.chunk_overlap} overlap: {result['chunks']} chunks, "
        f"ingested in {result['ingest_seconds']:.0f} s\n"
    )
    print_retrieval(result, questions)
    print_gate(result, questions, settings.min_relevance)


if __name__ == "__main__":
    main()
