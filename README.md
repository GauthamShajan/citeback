# Citeback

Ask questions about your own documents and get answers that point to the exact passage they came from. Click a citation and the source page opens at that passage, with the sentence that best matches the answer highlighted. If the documents do not contain the answer, Citeback says so instead of guessing.

![Citeback answering a question about PostgreSQL indexes, with the supporting sentence highlighted in the source page](docs/citeback-citation.png)

- **Back end:** Python, FastAPI, LangChain
- **Search:** PostgreSQL with pgvector, keyword search, and a local re-ranking model
- **Answers:** Groq API, streamed word by word
- **Front end:** React and TypeScript

## How it works

```mermaid
flowchart LR
  subgraph Adding a document
    A[PDF, Markdown or text] --> B[Split into overlapping chunks]
    B --> C[Embed locally]
    C --> D[(PostgreSQL + pgvector)]
  end
  subgraph Asking a question
    Q[Question] --> V[Vector search]
    Q --> K[Keyword search]
    D --> V & K
    V & K --> F[Merge rankings]
    F --> R[Re-rank the best 20]
    R -->|nothing related| N[Not in your documents]
    R -->|best 5| L[Groq writes a cited answer]
    L --> U[React UI]
  end
```

Your files, embeddings and searches stay on your machine. Only the question and the five best passages are sent to Groq.

When the documents do not cover a question, it looks like this:

![Citeback replying that the documents do not contain an answer](docs/citeback-not-found.png)

## Run it

You need a free Groq API key from [console.groq.com/keys](https://console.groq.com/keys). Copy `.env.example` to `.env` and put the key in `GROQ_API_KEY`. Without a key you can still upload and search, but no answer is written.

### With Docker

```sh
docker compose up --build
```

Open <http://localhost:8080>.

### Without Docker

You need Python 3.12 or newer and Node 24. The `dev` extra includes a small PostgreSQL with pgvector that the back end starts by itself, so there is no database to install. If that server crashes on your machine, as it did on one GitHub Actions Linux runner, set `DATABASE_URL` in `.env` to any PostgreSQL that has pgvector, or use Docker.

Back end, on Windows:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m uvicorn app.main:create_app --factory
```

On macOS or Linux, use `.venv/bin/python` instead of `.venv\Scripts\python`.

The first start downloads two local models, about 150 MB together. Then, in a second terminal:

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>.

### Tests

```sh
cd backend && .venv/bin/python -m pytest    # Windows: .venv\Scripts\python -m pytest
cd frontend && npm test
```

The tests need no Groq key, no Docker and no model downloads. The Groq client is tested against a local stand-in for Groq's API.

## Does it find the right passage?

`backend/evals` measures this on 16 pages of the PostgreSQL 18 manual (14 as Markdown, 2 as PDF), split into 385 chunks. There are 64 questions, each with a quote from the manual that answers it. A retrieved passage is a hit if it contains at least half of that quote.

Settings were chosen on one half of the questions. These are the results on the other half, 32 questions:

| Search | Right passage in top 1 | In top 3 | In top 5 | MRR@10 | Median time |
|---|---|---|---|---|---|
| Vector only | 44% | 69% | 78% | 0.59 | 12 ms |
| Keyword only | 56% | 84% | 91% | 0.72 | 12 ms |
| Hybrid | 66% | 84% | 88% | 0.75 | 13 ms |
| **Hybrid + re-rank (used by the app)** | **62%** | **88%** | **91%** | **0.76** | **774 ms** |

It also measures whether unrelated questions are refused before the language model is called:

| Questions | Refused |
|---|---|
| Answerable (should be 0) | 0 of 32 |
| Off-topic, such as "What is the capital of France?" | 4 of 4 |
| About PostgreSQL, but not covered by these pages | 0 of 4 |

The last row is a known limit. Those questions look related, so it is left to the language model to reply that the passages do not contain the answer.

How far to trust these numbers:

- The set is small. One question is worth 3 percentage points, so small differences between rows mean little.
- Re-ranking looked much better on the tuning half (94% in the top 5, against 75% for hybrid alone) than on this half (91% against 88%).
- The questions were written for this project, not collected from real users.
- These tables measure retrieval only. Written answers were checked by hand on a small sample, below.
- Times are from a laptop CPU with 8 GB of memory and vary: later runs gave the same hit rates, but around 1,000 ms for the last row.

The chunk size and embedding model were compared on the tuning half, with hybrid search and re-ranking:

| Embedding model | Chunk size / overlap | Top 1 | Top 3 | Top 5 | MRR@10 |
|---|---|---|---|---|---|
| bge-small-en-v1.5 | 500 / 100 | 56% | 88% | 88% | 0.70 |
| **bge-small-en-v1.5 (used by the app)** | **1000 / 200** | **56%** | **94%** | **94%** | **0.73** |
| bge-small-en-v1.5 | 1500 / 300 | 56% | 78% | 88% | 0.69 |
| all-MiniLM-L6-v2 | 500 / 100 | 56% | 91% | 91% | 0.71 |
| all-MiniLM-L6-v2 | 1000 / 200 | 53% | 88% | 88% | 0.69 |

### Written answers

I also asked the running app 14 questions that were not used while adjusting the prompt, with `openai/gpt-oss-20b` on Groq, and compared each answer with the manual:

- **10 questions the documents answer:** 8 correct, 1 incomplete (it named one of two index types), 1 wrong. In the wrong one, search returned passages about a different kind of cleanup, and the model answered from those with a citation.
- **4 PostgreSQL questions the documents do not cover:** all 4 got "not in your documents".

A citation shows where a statement came from. It does not guarantee that the right passage was found, so open it when the answer matters.

### Repeat the measurements

To repeat the tables, run `evals/evaluate.py` from the `backend` folder with its Python. Add `--sweep` for the second table.

## Design decisions

**PostgreSQL instead of a separate vector database.** Documents, page text and vectors live in one place. Deleting a document removes its vectors in the same transaction, and keyword search comes built in.

**Two searches, then a re-ranker.** Vector search matches meaning, and keyword search matches exact terms such as setting names. Their scores are on different scales, so the rankings are merged by position (reciprocal rank fusion). The re-ranker reads the question and a passage together, which is more accurate than comparing two embeddings but too slow to run on every chunk, so it only sees the best 20.

**Every chunk knows its place.** Each chunk stores where it starts and ends in its page. The line beside a passage in the UI marks that exact slice of the page text, not a search for similar words.

**The highlighted sentence is a word match.** Inside the cited passage, the front end highlights the sentence that shares the most words with the statement in the answer. Rarer words count for more. This compares words, not meaning, so it can pick a nearby sentence, and when no sentence is a clear match it highlights none. The line beside the whole passage is always there.

**Citations are checked.** The model cites passages by number, and the server ignores any number it did not supply. An answer with no valid citation is shown with a warning. This proves the passage exists, not that it supports the sentence, which is why the source is one click away.

**Local models on ONNX Runtime.** Embedding and re-ranking run on the CPU without PyTorch, which keeps the install small.

**One embedding model per database.** Vectors from different models cannot be compared, so the back end refuses to start if the model setting no longer matches the stored vectors.

## Limits

- Each question stands alone. Follow-ups like "and what about the second one?" do not see earlier questions.
- Scanned PDFs need text recognition (OCR) first. Tables and multi-column layouts may be read in the wrong order.
- Chunks do not cross PDF pages, so a sentence that continues on the next page is split.
- There is no login. Run it on your own machine, not on a public server.
- A document could contain text written to mislead the model. The prompt tells the model to treat passages as material, not instructions, which lowers that risk but does not remove it.

## Evaluation corpus

The files in `backend/evals/corpus` are converted from the PostgreSQL 18 documentation, © The PostgreSQL Global Development Group, under the [PostgreSQL License](backend/evals/corpus/LICENSE).
