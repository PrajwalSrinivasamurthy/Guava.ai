# inbound-10k

Texas Tech's 10K Degree Completion Program (DFW / Fort Worth / El Paso) inbound line.
Greets the caller, answers their questions itself, and connects them to the 10K team
(`LIVE_NUMBER`) when they ask for a person. After hours it offers a voicemail (same
number) or an enrollment lead-capture funnel instead (name, phone, email, program timing,
credits, location, travel willingness — always ends in a hangup with a promised callback,
never a transfer). It replaces legacy Grace's single combined "10K (DFW & El Paso) + EL"
playbook (day and after-hours logic live in one file there, unlike Online/Grad/K12), which
handed callers to the ElevenLabs virtual assistant (Ava); that hand-off is gone. See
`SCENARIOS.md`.

## Answering questions

With `KB_SERVICE_URL` and `KB_API_KEY` set (see `.env.example`), questions go to
`kb-service`, which answers from 10K's own knowledge base. Without them, or with
`KB_ENABLED=false`, they're answered from the FAQ sheet below. If there's no answer, or the
service can't be reached within `KB_TIMEOUT_SECONDS`, the caller hears
`settings.KB_FALLBACK_MESSAGE` (`KB_FALLBACK_MESSAGE_AFTER_HOURS` after hours, which offers
a voicemail instead of a transfer).

## Setup

```bash
cp .env.example .env   # fill in GUAVA_AGENT_NUMBER, GUAVA_LOCAL_API_KEY
uv sync
```

FAQ content (`on_question`) loads from a Google Sheet via `config_sheet.py` — see
`.env.example` for `FAQ_SPREADSHEET_ID`/`FAQ_SHEET_TAB` ("10K FAQs" tab). No committed seed exists yet — until
`FAQ_SPREADSHEET_ID` is set and a Sheet exists (or the knowledge service is configured),
`on_question` falls back to the fixed message above.

Refresh the committed seed cache (`config_cache.json`) from the live sheet:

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
./scripts/prepare-deploy.sh inbound-10k
```

Re-run it any time before `guava deploy up` — it's idempotent and regenerates
`deploy/` from scratch each time (preserving only `guava.toml`/`.guava`).

If it fails with `Failed to initialize cache at ~/.cache/uv` (seen when running from a
sandboxed shell, e.g. Claude Code — the sandbox denies writes outside allow-listed
dirs), point uv at a writable cache instead:

```bash
UV_CACHE_DIR="$TMPDIR/uv-cache" ./scripts/prepare-deploy.sh inbound-10k
```
