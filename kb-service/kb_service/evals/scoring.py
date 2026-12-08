"""Scoring the service's replies against what each question expects."""

import json
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

CORRECT = "correct"
# Declined a question the content answers: the caller is transferred when they needn't be.
DECLINED = "declined"
# Answered a question the content doesn't cover: the caller may have been told something untrue.
WRONG_ANSWER = "wrong answer"
MISSING_FACT = "missing fact"
FORBIDDEN = "forbidden text"
# Took longer than the agent waits, so the caller heard the fallback instead.
TOO_SLOW = "too slow"
ERROR = "error"

# How long the voice agents wait for an answer (KB_TIMEOUT_SECONDS in each agent).
AGENT_WAIT_SECONDS = 8.0


@dataclass(frozen=True)
class Case:
    """One question and what the service should do with it. Each fact is a tuple of
    acceptable spellings, any one of which must appear in the answer as whole words."""

    id: str
    category: str
    question: str
    found: bool
    facts: tuple[tuple[str, ...], ...] = ()
    forbidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class Observation:
    """What the service did with one question. distances are the cosine distances of the
    passages it searched, closest first, when the target can see them."""

    found: bool
    text: str
    seconds: float
    distances: tuple[float, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class Result:
    case: Case
    observation: Observation
    verdict: str
    detail: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.verdict == CORRECT


@dataclass(frozen=True)
class Summary:
    total: int
    passed: int
    covered: int
    answered: int
    uncovered: int
    declined: int
    with_facts: int
    facts_present: int
    too_slow: int
    errors: int
    median_seconds: float
    p95_seconds: float

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0


def load_cases(path: Path) -> list[Case]:
    raw_cases = json.loads(Path(path).read_text(encoding="utf-8"))["cases"]
    cases = [_case(raw) for raw in raw_cases]
    ids = [case.id for case in cases]
    duplicates = sorted({id_ for id_ in ids if ids.count(id_) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids: {', '.join(duplicates)}")
    return cases


def _case(raw: dict) -> Case:
    if not isinstance(raw.get("found"), bool):
        raise ValueError(f"case {raw.get('id')!r}: found must be true or false")
    facts = tuple((fact,) if isinstance(fact, str) else tuple(fact) for fact in raw.get("facts", ()))
    if facts and not raw["found"]:
        raise ValueError(f"case {raw['id']!r}: a question that should be declined can't list facts")
    return Case(raw["id"], raw["category"], raw["question"], raw["found"], facts, tuple(raw.get("forbidden", ())))


def score(case: Case, observation: Observation, time_limit: float | None = AGENT_WAIT_SECONDS) -> Result:
    if observation.error:
        return Result(case, observation, ERROR, (observation.error,))
    if time_limit is not None and observation.seconds > time_limit:
        return Result(case, observation, TOO_SLOW, (f"{observation.seconds:.1f} s > {time_limit:g} s",))
    if observation.found != case.found:
        return Result(case, observation, DECLINED if case.found else WRONG_ANSWER)
    present = tuple(text for text in case.forbidden if _contains(observation.text, text))
    if present:
        return Result(case, observation, FORBIDDEN, present)
    missing = tuple(
        spellings[0] for spellings in case.facts if not any(_contains(observation.text, s) for s in spellings)
    )
    if missing:
        return Result(case, observation, MISSING_FACT, missing)
    return Result(case, observation, CORRECT)


def summarize(results: list[Result]) -> Summary:
    covered = [r for r in results if r.case.found and r.verdict != ERROR]
    uncovered = [r for r in results if not r.case.found and r.verdict != ERROR]
    answered = [r for r in covered if r.observation.found]
    with_facts = [r for r in answered if r.case.facts]
    times = sorted(r.observation.seconds for r in results if r.verdict != ERROR)
    return Summary(
        total=len(results),
        passed=sum(r.passed for r in results),
        covered=len(covered),
        answered=len(answered),
        uncovered=len(uncovered),
        declined=sum(not r.observation.found for r in uncovered),
        with_facts=len(with_facts),
        facts_present=sum(r.verdict != MISSING_FACT for r in with_facts),
        too_slow=sum(r.verdict == TOO_SLOW for r in results),
        errors=sum(r.verdict == ERROR for r in results),
        median_seconds=statistics.median(times) if times else 0.0,
        p95_seconds=_percentile(times, 0.95),
    )


def format_report(results: list[Result], summary: Summary, show_answers: bool = False) -> str:
    """One line per answer; with repeated runs, only the failed ones unless show_answers,
    followed by how often each question passed."""
    repeated = max(Counter(r.case.id for r in results).values(), default=0) > 1
    lines = []
    for result in results:
        if repeated and result.passed and not show_answers:
            continue
        observation = result.observation
        mark = "ok  " if result.passed else "FAIL"
        reply = "answered" if observation.found else "declined"
        distances = " ".join(f"{d:.2f}" for d in observation.distances) or "-"
        line = f"{mark} {result.case.id:<24} {result.case.category:<12} {reply:<9} "
        line += f"{observation.seconds * 1000:>6.0f} ms  {distances}"
        if not result.passed:
            line += f"  [{', '.join((result.verdict,) + result.detail)}]"
        lines.append(line)
        if observation.text and (show_answers or not result.passed):
            lines.append(f"       {observation.text}")

    wrong = [r.case.id for r in results if r.verdict == WRONG_ANSWER]
    lines += [
        "",
        f"passed                {summary.passed}/{summary.total} ({summary.pass_rate:.0%})",
        f"answered when covered {_ratio(summary.answered, summary.covered)}",
        f"declined when not     {_ratio(summary.declined, summary.uncovered)}",
        f"wrong answers         {len(wrong)}{'  ' + ', '.join(wrong) if wrong else ''}",
        f"facts present         {_ratio(summary.facts_present, summary.with_facts)}",
        f"too slow              {summary.too_slow}",
        f"errors                {summary.errors}",
        f"latency               median {summary.median_seconds * 1000:.0f} ms, "
        f"p95 {summary.p95_seconds * 1000:.0f} ms",
    ]
    lines += _distance_lines(results)
    if repeated:
        lines += _repeat_lines(results)
    return "\n".join(lines)


def pass_counts(results: list[Result]) -> dict[str, tuple[int, int]]:
    """For each question, in the order first asked: (runs passed, runs)."""
    counts: dict[str, tuple[int, int]] = {}
    for result in results:
        passed, runs = counts.get(result.case.id, (0, 0))
        counts[result.case.id] = (passed + result.passed, runs + 1)
    return counts


def _repeat_lines(results: list[Result]) -> list[str]:
    """Which questions passed every run, some runs (flaky) or none."""
    counts = pass_counts(results)
    flaky = [(id_, p, n) for id_, (p, n) in counts.items() if 0 < p < n]
    failing = [(id_, p, n) for id_, (p, n) in counts.items() if p == 0]
    steady = len(counts) - len(flaky) - len(failing)
    lines = [
        "",
        f"passed every run      {steady}/{len(counts)}",
        f"flaky                 {len(flaky)}",
        f"failed every run      {len(failing)}",
    ]
    lines += [f"  {id_:<24} passed {p}/{n}" for id_, p, n in flaky + failing]
    return lines


def _distance_lines(results: list[Result]) -> list[str]:
    """The closest passage's distance, split by whether the question is covered, to show
    whether a distance cut-off could separate the two."""
    lines = []
    for label, found in (("covered", True), ("not covered", False)):
        closest = sorted(
            r.observation.distances[0] for r in results if r.case.found == found and r.observation.distances
        )
        if closest:
            median = statistics.median(closest)
            lines.append(
                f"closest passage       {label:<11} min {closest[0]:.2f}  median {median:.2f}  max {closest[-1]:.2f}"
            )
    return lines


def _ratio(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "-"


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    return sorted_values[max(math.ceil(fraction * len(sorted_values)) - 1, 0)]


def _contains(text: str, wanted: str) -> bool:
    """Whether wanted appears in text as whole words, ignoring case and punctuation, so "75"
    matches "$75." but not "$175", and "six" doesn't match "sixty". The last word may take a
    plural ending: "badge" matches "badges"."""
    words, wanted_words = _words(text), _words(wanted)
    if not wanted_words:
        return False
    *head, last = wanted_words
    endings = {last, last + "s", last + "es"}
    size = len(wanted_words)
    return any(
        words[i : i + size - 1] == head and words[i + size - 1] in endings for i in range(len(words) - size + 1)
    )


def _words(text: str) -> list[str]:
    # Thousands separators would otherwise split "1,200" into "1" and "200".
    return re.findall(r"\w+", re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.casefold()))
