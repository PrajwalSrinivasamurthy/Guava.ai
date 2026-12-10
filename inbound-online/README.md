# inbound-online

Texas Tech Online's front-door line. Greets the caller, answers their Texas Tech Online
questions itself, finds out which program they need (Online / Graduate / K-12 / 10K Degree
Completion / unsure), and connects them to a person on that program's line when they ask
for one. After hours it offers a voicemail on the Higher Ed Default line instead. It
replaces legacy Grace's "Initial Bot"/"AH bot", which handed callers to the programs'
ElevenLabs virtual assistants (Ava); that hand-off is gone. See `SCENARIOS.md`.

## Answering questions

With `KB_SERVICE_URL` and `KB_API_KEY` set (see `.env.example`), questions go to
`kb-service`, which answers from the Online knowledge base. Without them, or with
`KB_ENABLED=false`, they're answered from the FAQ sheet below. Questions about Graduate,
K-12 or 10K are handed to that program's team. If there's no answer, or the service can't
be reached within `KB_TIMEOUT_SECONDS`, the caller hears `settings.KB_FALLBACK_MESSAGE`
(`KB_FALLBACK_MESSAGE_AFTER_HOURS` after hours, which offers a voicemail instead of a
transfer).

## Setup

```bash
cp .env.example .env   # fill in GUAVA_AGENT_NUMBER, GUAVA_LOCAL_API_KEY
uv sync
```

FAQ content (`on_question`) loads from a Google Sheet via `config_sheet.py` — see
`.env.example` for `FAQ_SPREADSHEET_ID`/`FAQ_SHEET_TAB`. Falls back to the committed
`config_cache.json` seed if unset.

Refresh the committed seed cache from the live sheet:

```bash
uv run --env-file .env python config_sheet.py
```

## Running

```bash
uv run --env-file .env python __main__.py
```

Force business-hours state instead of the real clock (test only — not the production
mechanism):

```bash
HOURS=open uv run --env-file .env python __main__.py
HOURS=after uv run --env-file .env python __main__.py
```

## Tests

```bash
uv run --env-file .env python -m pytest tests/ -q
```

Live, scripted turn-by-turn tests against the real Dialog Engine (`tests/test_scripted.py`)
are skipped by default. Run them with a real `GUAVA_LOCAL_API_KEY`:

```bash
RUN_LIVE=1 uv run --env-file .env python -m pytest tests/test_scripted.py -v
```

## Deploy

Build the `deploy/` snapshot this project ships from (run from the repo root):

```bash
./scripts/prepare-deploy.sh inbound-online
```

Re-run it any time before `guava deploy up` — it's idempotent and regenerates
`deploy/` from scratch each time (preserving only `guava.toml`/`.guava`).

If it fails with `Failed to initialize cache at ~/.cache/uv` (seen when running from a
sandboxed shell, e.g. Claude Code — the sandbox denies writes outside allow-listed
dirs), point uv at a writable cache instead:

```bash
UV_CACHE_DIR="$TMPDIR/uv-cache" ./scripts/prepare-deploy.sh inbound-online
```
