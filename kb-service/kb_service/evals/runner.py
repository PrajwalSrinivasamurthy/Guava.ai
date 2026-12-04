"""Runs the question set and prints a scorecard; exits 1 when it falls below the thresholds.

    uv run --env-file .env python -m kb_service.evals          # answerer built here, with distances
    uv run python -m kb_service.evals --live                    # the deployed service
"""

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable

from kb_service.evals.scoring import WRONG_ANSWER, Case, Result, format_report, load_cases, score, summarize
from kb_service.evals.targets import Target

QUESTIONS = Path(__file__).resolve().parents[2] / "evals" / "questions.json"

# The service allows 60 requests a minute across every caller, so a live run leaves room.
_LIVE_PAUSE_SECONDS = 1.0


def run(
    cases: list[Case], target: Target, pause: float = 0.0, sleep: Callable[[float], None] = time.sleep
) -> list[Result]:
    results = []
    for number, case in enumerate(cases):
        if pause and number:
            sleep(pause)
        results.append(score(case, target(case.question)))
    return results


def meets_thresholds(results: list[Result], min_pass_rate: float, max_wrong_answers: int) -> bool:
    wrong = sum(result.verdict == WRONG_ANSWER for result in results)
    return summarize(results).pass_rate >= min_pass_rate and wrong <= max_wrong_answers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score the knowledge service against a set of questions.")
    parser.add_argument("--live", action="store_true", help="ask the service at KB_SERVICE_URL with KB_API_KEY")
    parser.add_argument("--questions", type=Path, default=QUESTIONS)
    parser.add_argument("--category", action="append", help="only run this category (repeatable)")
    parser.add_argument("--min-pass-rate", type=float, default=0.9)
    parser.add_argument(
        "--max-wrong-answers", type=int, default=0, help="answers allowed to questions the content doesn't cover"
    )
    parser.add_argument("--show-answers", action="store_true", help="print every answer, not only failures")
    parser.add_argument("--json", type=Path, help="also write every result to this file")
    args = parser.parse_args(argv)

    cases = load_cases(args.questions)
    if args.category:
        cases = [case for case in cases if case.category in args.category]
    if not cases:
        print("no questions to run", file=sys.stderr)
        return 2

    if args.live:
        url, key = os.environ.get("KB_SERVICE_URL", ""), os.environ.get("KB_API_KEY", "")
        if not url or not key:
            print("--live needs KB_SERVICE_URL and KB_API_KEY", file=sys.stderr)
            return 2
        if len(key.split()) != 1:
            # Caught here because the HTTP library's own error would print the key.
            print("KB_API_KEY must be a single key with no spaces or line breaks", file=sys.stderr)
            return 2
        from kb_service.evals.targets import HttpTarget

        results = run(cases, HttpTarget(url, key), pause=_LIVE_PAUSE_SECONDS)
    else:
        results = _run_direct(cases)
        if results is None:
            return 2

    summary = summarize(results)
    print(format_report(results, summary, show_answers=args.show_answers))
    if args.json:
        payload = {"summary": asdict(summary), "results": [asdict(result) for result in results]}
        args.json.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if meets_thresholds(results, args.min_pass_rate, args.max_wrong_answers) else 1


def _run_direct(cases: list[Case]) -> list[Result] | None:
    from kb_service import wiring
    from kb_service.evals.targets import DirectTarget, RecordingIndex
    from kb_service.settings import ConfigError, Settings

    try:
        settings = Settings.from_env()
    except ConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return None
    with wiring.open_pool(settings) as pool:
        index = RecordingIndex(wiring.build_index(pool, settings))
        return run(cases, DirectTarget(wiring.build_answerer(pool, settings, index=index), index))
