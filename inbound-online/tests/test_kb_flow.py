"""The call flow: the front door answers Texas Tech Online questions itself, from the
knowledge service (app.kb set) or, without it, from the FAQ sheet, and connects callers to
a person on the right program's line. Offline: the knowledge service is a fake."""

import logging
import threading

import pytest
from guava.testing import MockCall
from kb_client import KbAnswer, KbUnavailable

import assist

_QUESTION = "my very private question 8675309"


class _FakeKb:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.questions = answer, error, []
        self.warmed = threading.Event()

    def warm(self):
        self.warmed.set()

    def ask(self, question):
        self.questions.append(question)
        if self.error:
            raise self.error
        return self.answer


@pytest.fixture
def kb(app, monkeypatch):
    fake = _FakeKb(KbAnswer(found=True, text="Online Plus courses run in 8-week terms."))
    monkeypatch.setattr(app, "kb", fake)
    return fake


def _commands(call, kind):
    return [c for c in call._command_queue if type(c).__name__ == kind]


def _task(call):
    return _commands(call, "SetTaskCommand")[-1]


def _start(app, hours):
    app.settings.FORCE_HOURS = hours
    call = MockCall()
    app.on_call_start(call)
    return call


def _field(call, key):
    return next(item for item in _task(call).action_items if getattr(item, "key", None) == key)


def _number(app, key):
    return app.live_config.get().numbers[key]


def _complete(app, outcome=None, program=None, online_service=None):
    call = MockCall()
    for key, value in (("outcome", outcome), ("program", program), ("online_service", online_service)):
        if value is not None:
            call.set_field(key, value)
    app.on_assist_complete(call)
    return call


def test_call_start_sets_the_assist_task_and_warms_the_connection(app, kb):
    call = _start(app, "open")

    assert _task(call).task_id == "assist"
    assert kb.warmed.wait(2)


def test_the_assist_task_still_asks_which_program_and_service(app, kb):
    call = _start(app, "open")

    assert _field(call, "program").choices == ["Texas Tech Online", "Graduate", "K-12", "10K Degree Completion", "Not sure"]
    assert _field(call, "online_service").required is False


def test_open_hours_offers_a_person_or_no_more_questions(app, kb):
    assert _field(_start(app, "open"), "outcome").choices == [assist.TRANSFER, assist.DONE]


def test_after_hours_offers_a_voicemail_or_no_more_questions(app, kb):
    call = _start(app, "after")

    assert _field(call, "outcome").choices == [assist.VOICEMAIL, assist.DONE]
    assert "currently closed" in _field(call, "greeting").statement
    assert "voicemail" in _field(call, "greeting").statement


def test_the_outcome_is_optional_and_the_agent_is_told_not_to_ask_for_it(app, kb):
    for hours in ("open", "after"):
        field = _field(_start(app, hours), "outcome")

        assert field.required is False
        assert "Never ask the caller for this" in field.description


def test_no_virtual_assistant_is_offered(app, kb):
    for hours in ("open", "after"):
        call = _start(app, hours)

        assert not any("assistant" in choice.lower() for choice in _field(call, "outcome").choices)
        assert "connect you with our virtual assistant" not in _field(call, "greeting").statement


@pytest.mark.parametrize("program, online_service, number_key", [
    ("Graduate", None, "GRAD_NUMBER"),
    ("K-12", None, "K12_NUMBER"),
    ("10K Degree Completion", None, "TENK_NUMBER"),
    ("Texas Tech Online", "Flexible Learning", "FLEXIBLE_LEARNING_NUMBER"),
    ("Texas Tech Online", "Degree completion / Online Plus", "SIGNATURE_PLUS_REP_NUMBER"),
    ("Not sure", None, "HIGHER_ED_DEFAULT_NUMBER"),
])
def test_asking_for_a_person_goes_to_that_programs_line(app, kb, program, online_service, number_key):
    call = _complete(app, assist.TRANSFER, program, online_service)

    transfer = _commands(call, "TransferCommand")[-1]
    assert transfer.to_number == _number(app, number_key)
    assert "ElevenLabs" not in transfer.transfer_message


def test_a_voicemail_goes_to_the_general_support_line(app, kb):
    call = _complete(app, assist.VOICEMAIL, "Graduate")

    assert _commands(call, "TransferCommand")[-1].to_number == _number(app, "HIGHER_ED_DEFAULT_NUMBER")


def test_no_more_questions_says_goodbye_without_transferring(app, kb):
    call = _complete(app, assist.DONE, "Texas Tech Online")

    assert _commands(call, "TransferCommand") == []
    assert _commands(call, "SendInstructionCommand")


@pytest.mark.parametrize("hours, number_key", [("open", "GRAD_NUMBER"), ("after", "HIGHER_ED_DEFAULT_NUMBER")])
def test_a_missing_outcome_goes_to_a_person_and_is_logged(app, kb, caplog, hours, number_key):
    app.settings.FORCE_HOURS = hours

    with caplog.at_level(logging.WARNING):
        call = _complete(app, program="Graduate")

    assert _commands(call, "TransferCommand")[-1].to_number == _number(app, number_key)
    assert "without an outcome" in caplog.text


def test_a_found_answer_is_spoken(app, kb):
    assert app.on_question(MockCall(), "How long are terms?") == "Online Plus courses run in 8-week terms."
    assert kb.questions == ["How long are terms?"]


@pytest.mark.parametrize("failing", [False, True])
def test_no_answer_gives_the_fallback_message(app, kb, failing):
    if failing:
        kb.error = KbUnavailable("Timeout")
    else:
        kb.answer = KbAnswer(found=False)

    assert app.on_question(MockCall(), "Unrelated?") == app.settings.KB_FALLBACK_MESSAGE


@pytest.mark.parametrize("failing", [False, True])
def test_after_hours_the_fallback_offers_a_voicemail_not_a_transfer(app, kb, failing):
    app.settings.FORCE_HOURS = "after"
    if failing:
        kb.error = KbUnavailable("Timeout")
    else:
        kb.answer = KbAnswer(found=False)

    message = app.on_question(MockCall(), "Unrelated?")

    assert message == app.settings.KB_FALLBACK_MESSAGE_AFTER_HOURS
    assert "voicemail" in message and "transfer" not in message


@pytest.mark.parametrize("failing", [False, True])
def test_the_question_text_is_never_logged(app, kb, caplog, failing):
    if failing:
        kb.error = KbUnavailable("Timeout")

    with caplog.at_level(logging.DEBUG):
        app.on_question(MockCall(), _QUESTION)

    assert "8675309" not in caplog.text


def test_without_the_knowledge_service_the_call_still_starts_the_assist_task(app):
    assert app.kb is None
    call = _start(app, "open")

    assert _task(call).task_id == "assist"
    assert _field(call, "outcome").choices == [assist.TRANSFER, assist.DONE]


def test_without_the_knowledge_service_questions_are_answered_from_the_faq_sheet(app):
    assert app.on_question(MockCall(), "How long are terms?") == "fake answer"


@pytest.mark.parametrize("hours", ["open", "after"])
def test_without_any_knowledge_the_fallback_message_is_said(app, monkeypatch, hours):
    app.settings.FORCE_HOURS = hours
    numbers = app.live_config.get().numbers
    monkeypatch.setattr(app.live_config, "_current", app.live_config.LiveConfig(document_qa=None, numbers=numbers))

    expected = app.settings.KB_FALLBACK_MESSAGE if hours == "open" else app.settings.KB_FALLBACK_MESSAGE_AFTER_HOURS
    assert app.on_question(MockCall(), "How long are terms?") == expected


def test_the_question_text_is_never_logged_without_the_knowledge_service(app, caplog):
    with caplog.at_level(logging.DEBUG):
        app.on_question(MockCall(), _QUESTION)

    assert "8675309" not in caplog.text
