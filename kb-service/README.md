# kb-service

Knowledge-base search and answering for the CLA voice agent. Runs on the TTU server next
to its own Postgres (pgvector); `inbound-cla` calls it over HTTPS when a caller asks a
question. Built in phases — what exists so far is listed below.

## Layout

| File | Job |
|---|---|
| `kb_service/settings.py` | Reads and validates configuration from environment variables |
| `kb_service/domain.py` | `KnowledgeDocument` and `Answer`, the types every module shares |
| `kb_service/interfaces.py` | `DocumentSource`, `Embedder`, `VectorIndex`, `Retriever` and `Answerer`, the seams between parts |
| `kb_service/chunker.py` | Splits a document into passages on paragraph boundaries, with overlap |
| `kb_service/embedding.py` | `OpenAIEmbedder`: text to vectors, in batches |
| `kb_service/pgvector_index.py` | `PgVectorIndex`: stores passages and finds the closest to a vector in Postgres |
| `kb_service/sources.py` | `DirectoryDocumentSource`: reads `.md` and `.txt` files from a folder |
| `kb_service/ingest.py` | Keeps the index in step with the documents; also the `ingest` command |
| `kb_service/retrieval.py` | `IndexRetriever`: question to the closest passages |
| `kb_service/generation.py` | `OpenAIGenerator`: writes a short spoken answer from the passages |
| `kb_service/answering.py` | `RagAnswerer`: search, then generate; turns the model's `NO_ANSWER` into `found=false` |
| `kb_service/auth.py` | Checks the bearer key against stored SHA-256 hashes (several allowed, for rotation) |
| `kb_service/ratelimit.py` | Caps requests per minute so a leaked key can't run up the OpenAI bill |
| `kb_service/keys.py` | `python -m kb_service.keys --key-file F` makes a key, writes it privately, prints only its hash |
| `kb_service/app.py` | The HTTP interface: `POST /answer` and `GET /health`; question text is never logged |
| `kb_service/server.py` | Entry point that builds everything from the environment |
| `kb_service/wiring.py` | The only place that builds the real OpenAI and Postgres implementations |
| `Dockerfile` | Builds the service image |
| `infra/docker-compose.yml` | The database (`127.0.0.1:55440`) and the service (`127.0.0.1:8120`) for the server |
| `infra/service.env.example` | Names the settings the service container needs |
| `kb_service/evals/` | `python -m kb_service.evals`: scores the answers to `evals/questions.json` (see Evals below) |
| `tests/fakes.py` | In-memory stand-ins so tests need no OpenAI key or database |

## Setup

```bash
cp .env.example .env
uv sync
```

## Tests

```bash
uv run pytest tests/ -q
```

Tests against a real Postgres are skipped unless `KB_TEST_DATABASE_URL` is set; each uses
its own throwaway table.

## Loading documents

```bash
uv run --env-file .env python -m kb_service.ingest path/to/documents --dry-run   # preview
uv run --env-file .env python -m kb_service.ingest path/to/documents
```

Safe to repeat: unchanged documents are skipped and not re-embedded, changed ones are
replaced, and documents no longer in the folder are removed. An empty folder is refused
unless `--allow-empty` is passed, so a wrong path can't wipe the index. With several
knowledge bases configured, name the one to sync with `--kb grad`.

## Several knowledge bases

One service can answer for several agents, each from its own knowledge base. The API key a
caller presents decides which one answers, so an agent can only read its own. Each knowledge
base has its own table, organization name (used in the answering prompt) and rate limit.

```bash
KB_NAMES=cla,grad
KB_CLA_ORGANIZATION="Career Learning Academy"
KB_CLA_TABLE=kb_chunks              # optional, default kb_<name>
KB_CLA_KEY_HASHES=<sha256>,<sha256>
KB_GRAD_ORGANIZATION="Texas Tech Graduate School"
KB_GRAD_KEY_HASHES=<sha256>
```

Quote values that contain spaces, as `uv run --env-file` drops them otherwise.

Without `KB_NAMES` the service has one knowledge base, set by `ORGANIZATION_NAME`,
`KB_API_KEY_HASHES` and the `kb_chunks` table, as before. To move an existing setup over,
keep its data and key by naming it with `KB_<NAME>_TABLE=kb_chunks` and its current hashes.
Make a key for a knowledge base with `python -m kb_service.keys --key-file F --kb grad`,
which prints the line to add. The service won't start while a knowledge base has no key
hashes, and it logs a warning at startup for any knowledge base whose table is still empty.

## Running the service

On the server, from `~/cla-kb/` (see `infra/docker-compose.yml` for the file layout):

```bash
docker compose --env-file ~/cla-kb/.env -f ~/cla-kb/kb-service/infra/docker-compose.yml up -d --build
```

The service listens on `127.0.0.1:8120` only; nginx forwards a path to it. To ask a question:

```bash
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"question": "Do I need a textbook?"}' http://127.0.0.1:8120/answer
```

## Evals

`evals/questions.json` lists questions a caller might ask, each with whether the service
should answer it and the facts the answer must contain: direct questions, rewordings,
answers the content implies, near misses it doesn't cover (MBA, financial aid), unrelated
questions, prompt injection, Spanish and likely speech-to-text mishearings. Run it before
and after changing the content, the model or the prompt, and compare.

```bash
# The answerer built here, against the database in DATABASE_URL; also shows the cosine
# distance of each passage it searched.
uv run --env-file .env python -m kb_service.evals

# The deployed service, as the voice agent sees it (no distances).
KB_SERVICE_URL=https://tosmonline0001.ttu.edu/cla-kb KB_API_KEY=... uv run python -m kb_service.evals --live

# Each question three times, to see which answers pass only some of the time.
uv run --env-file .env python -m kb_service.evals --repeat 3
```

The questions are about CLA, so with several knowledge bases configured, run the first two
with `--kb cla` (or the CLA key for `--live`). Another knowledge base needs its own question
file, passed with `--questions`.

To run the first against the server's database, open a tunnel
(`ssh -N -L 55441:127.0.0.1:55440 <server>`) and point `DATABASE_URL` at port 55441.

Facts are matched as whole words, ignoring case and punctuation, so `75` doesn't pass on
"$175" (the last word may be plural: `badge` matches "badges"). An answer that takes longer
than `--time-limit` (default 8 seconds, how long the voice agents wait) fails as `too slow`,
since the caller would have heard the fallback instead.

Each question prints as `ok` or `FAIL` with the reason, followed by totals: how many covered
questions were answered, how many uncovered ones were declined, wrong answers (an answer to a
question the content doesn't cover, the costly mistake), facts present, and median and p95
latency. The `closest passage` lines compare the nearest passage's distance for covered and
uncovered questions, to show whether a distance cut-off before the model would help.

Answers are generated, so a single run can pass or fail a question by chance. With
`--repeat N` the whole set runs N times; only the failed answers are listed, followed by how
many questions passed every run, which were flaky (passed some runs) and which failed every
run.

It exits with status 1 when fewer than `--min-pass-rate` (default 0.9) of the answers across
every run pass, or there are more than `--max-wrong-answers` (default 0). `--category` runs one kind of
question, `--show-answers` prints every answer and `--json FILE` saves the results. A live run
waits a second between questions, so it stays well under the service's rate limit. The evals
call OpenAI, so they aren't part of `pytest`; the scoring itself is tested in
`tests/test_evals.py`.
