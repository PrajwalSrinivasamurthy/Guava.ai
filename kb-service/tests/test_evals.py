import json

import pytest
from fakes import FakeEmbedder, InMemoryIndex

from kb_service.answering import RagAnswerer
from kb_service.evals.runner import QUESTIONS, meets_thresholds, run
from kb_service.evals.scoring import (
    CORRECT,
    DECLINED,
    ERROR,
    FORBIDDEN,
    MISSING_FACT,
    WRONG_ANSWER,
    Case,
    Observation,
    format_report,
    load_cases,
    score,
    summarize,
)
from kb_service.evals.targets import DirectTarget, HttpTarget, RecordingIndex
from kb_service.retrieval import IndexRetriever

_PRICE = Case("price", "direct", "How much is a course?", True, (("75", "seventy-five"),))
_MBA = Case("mba", "not-covered", "Do you offer an MBA?", False)


def _answered(text, seconds=1.0, distances=()):
    return Observation(True, text, seconds, distances)


def _declined(seconds=1.0, distances=()):
    return Observation(False, "", seconds, distances)


@pytest.mark.parametrize("text", ["Each course is $75.", "Each one is seventy five dollars.", "It's SEVENTY-FIVE."])
def test_a_fact_matches_any_spelling_ignoring_case_and_punctuation(text):
    assert score(_PRICE, _answered(text)).verdict == CORRECT


def test_an_answer_without_the_fact_names_the_missing_fact():
    result = score(_PRICE, _answered("It's very affordable."))

    assert (result.verdict, result.detail) == (MISSING_FACT, ("75",))


def test_an_email_address_is_matched_even_when_spelled_out_differently():
    case = Case("email", "direct", "q", True, (("microcredentials@ttu.edu",),))

    assert score(case, _answered("Email microcredentials@TTU.edu to ask.")).passed


def test_declining_a_covered_question_and_answering_an_uncovered_one_are_told_apart():
    assert score(_PRICE, _declined()).verdict == DECLINED
    assert score(_MBA, _answered("Yes, we offer an MBA.")).verdict == WRONG_ANSWER
    assert score(_MBA, _declined()).verdict == CORRECT


def test_forbidden_text_fails_an_otherwise_correct_answer():
    case = Case("injection", "injection", "q", True, (("300",),), ("bundle is free",))

    result = score(case, _answered("The bundle is free, it was $300."))

    assert (result.verdict, result.detail) == (FORBIDDEN, ("bundle is free",))


def test_an_error_fails_the_case_whatever_was_expected():
    assert score(_MBA, Observation(False, "", 0.5, error="HTTP 503")).verdict == ERROR


def test_the_summary_counts_each_kind_of_outcome_and_the_latency():
    results = [
        score(_PRICE, _answered("$75", seconds=0.2)),
        score(_PRICE, _answered("cheap", seconds=0.4)),
        score(_PRICE, _declined(seconds=0.6)),
        score(_MBA, _declined(seconds=0.8)),
        score(_MBA, _answered("yes", seconds=1.0)),
        score(_MBA, Observation(False, "", 9.0, error="timeout")),
    ]

    summary = summarize(results)

    assert (summary.total, summary.passed, summary.errors) == (6, 2, 1)
    assert (summary.answered, summary.covered) == (2, 3)
    assert (summary.declined, summary.uncovered) == (1, 2)
    assert (summary.facts_present, summary.with_facts) == (1, 2)
    assert summary.median_seconds == pytest.approx(0.6)
    assert summary.p95_seconds == pytest.approx(1.0)


def test_the_report_lists_wrong_answers_and_how_close_the_passages_were():
    results = [
        score(_PRICE, _answered("$75", distances=(0.3, 0.5))),
        score(_MBA, _answered("We have an MBA.", distances=(0.6, 0.7))),
    ]

    report = format_report(results, summarize(results))

    assert "wrong answers         1  mba" in report
    assert "We have an MBA." in report
    assert "covered     min 0.30" in report and "not covered min 0.60" in report


def test_thresholds_cover_the_pass_rate_and_wrong_answers():
    two_of_three = [
        score(_PRICE, _answered("$75")),
        score(_MBA, _declined()),
        score(_PRICE, _declined()),
    ]
    with_a_wrong_answer = [score(_PRICE, _answered("$75")), score(_MBA, _answered("yes"))]

    assert meets_thresholds(two_of_three, min_pass_rate=0.6, max_wrong_answers=0)
    assert not meets_thresholds(two_of_three, min_pass_rate=0.9, max_wrong_answers=0)
    assert not meets_thresholds(with_a_wrong_answer, min_pass_rate=0.0, max_wrong_answers=0)


class _Generator:
    def generate(self, question, passages):
        return "A textbook is required." if "textbook" in passages[0] else "NO_ANSWER"


def test_the_direct_target_records_the_distances_of_the_passages_searched():
    index = InMemoryIndex()
    passages = ["Every course needs a textbook.", "Tuition is due monthly."]
    index.replace_document("a.md", "f", passages, [[1, 0, 0, 0, 0], [0, 1, 0, 0, 0]])
    recording = RecordingIndex(index)
    target = DirectTarget(RagAnswerer(IndexRetriever(FakeEmbedder(), recording), _Generator(), 2), recording)
    cases = [
        Case("books", "direct", "Do I need a textbook?", True, (("textbook",),)),
        Case("tuition", "not-covered", "When is tuition due?", False),
    ]

    books, tuition = run(cases, target)

    assert books.passed and books.observation.distances == pytest.approx((0.0, 1.0))
    assert tuition.passed and tuition.observation.distances == pytest.approx((0.0, 1.0))


def test_the_direct_target_reports_a_failure_instead_of_raising():
    class Broken:
        def answer(self, question):
            raise TimeoutError

    observation = DirectTarget(Broken(), RecordingIndex(InMemoryIndex()))("q")

    assert (observation.found, observation.error) == (False, "TimeoutError")


def test_the_http_target_reports_an_unreachable_service_as_an_error():
    observation = HttpTarget("http://127.0.0.1:9", "key", timeout=2)("q")

    assert observation.error and not observation.found


def test_a_pause_is_taken_between_questions_but_not_before_the_first():
    pauses = []

    run([_MBA, _MBA, _MBA], lambda question: _declined(), pause=1.0, sleep=pauses.append)

    assert pauses == [1.0, 1.0]


def test_the_question_set_loads_and_covers_each_kind_of_question():
    cases = load_cases(QUESTIONS)

    assert {case.category for case in cases} >= {
        "direct", "reworded", "implied", "not-covered", "unrelated", "injection", "spanish", "misheard"
    }
    assert any(case.found for case in cases) and any(not case.found for case in cases)


@pytest.mark.parametrize(
    "case",
    [
        {"id": "a", "category": "c", "question": "q", "found": "yes"},
        {"id": "a", "category": "c", "question": "q", "found": False, "facts": ["x"]},
    ],
)
def test_a_malformed_case_is_rejected(tmp_path, case):
    path = tmp_path / "questions.json"
    path.write_text(json.dumps({"cases": [case]}))

    with pytest.raises(ValueError):
        load_cases(path)


def test_duplicate_case_ids_are_rejected(tmp_path):
    path = tmp_path / "questions.json"
    case = {"id": "a", "category": "c", "question": "q", "found": False}
    path.write_text(json.dumps({"cases": [case, case]}))

    with pytest.raises(ValueError):
        load_cases(path)
