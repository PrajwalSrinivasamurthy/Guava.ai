"""One test per named Grace destination, plus the guardrails around it.

See destinations.py — the parametrization below iterates destinations._routes() directly
so this list can never drift from the routing table itself.
"""

import pytest

import destinations
import live_config
import settings

_NUMBERS = {attr: getattr(settings, attr) for attr in live_config._NUMBER_MAPPING}
_ROUTES = destinations._routes(_NUMBERS)
_FALLBACK = destinations.fallback(_NUMBERS)


def _set_answers(call, program, online_service, outcome="Transfer to a person"):
    call.set_field("program", program)
    if online_service is not None:
        call.set_field("online_service", online_service)
    call.set_field("outcome", outcome)


def _transfers(call):
    return [c for c in call._command_queue if type(c).__name__ == "TransferCommand"]


def _transfer_numbers(call):
    return [c.to_number for c in _transfers(call)]


_TRANSFER_DIRECTIVE_CUES = ("then transfer", "right away", "one moment", "just a moment", "moment, please", "hold for")


def _ends_with_transfer_directive(message):
    """A custom transfer message must end on an immediacy directive, or the Dialog
    Engine may offer to transfer instead of doing it and stall on silence waiting
    for a confirmation that was never asked for."""
    tail = message.strip().rstrip(".").lower()
    return any(tail.endswith(cue) for cue in _TRANSFER_DIRECTIVE_CUES)


@pytest.mark.parametrize(
    "program,online_service,expected",
    [(*key, dest) for key, dest in _ROUTES.items()],
    ids=[f"{dest.grace_outcome} ({key[1] or key[0]})" for key, dest in _ROUTES.items()],
)
def test_route_reaches_its_grace_destination(app, call, program, online_service, expected):
    _set_answers(call, program, online_service)

    app.on_assist_complete(call)

    assert _transfer_numbers(call)[-1] == expected.number


@pytest.mark.parametrize(
    "program,online_service,expected",
    [(*key, dest) for key, dest in _ROUTES.items()],
    ids=[f"{dest.grace_outcome} ({key[1] or key[0]})" for key, dest in _ROUTES.items()],
)
def test_transfer_message_carries_an_immediacy_directive(app, call, program, online_service, expected):
    _set_answers(call, program, online_service)

    app.on_assist_complete(call)

    xfer = _transfers(call)[-1]
    assert xfer.soft_transfer is True
    assert _ends_with_transfer_directive(xfer.transfer_message), xfer.transfer_message
    assert expected.spoken in xfer.transfer_message


def test_no_route_reaches_a_virtual_assistant():
    """Every transfer goes to a person: no destination is one of the old ElevenLabs lines."""
    destinations_ = [*_ROUTES.values(), _FALLBACK]
    assert all("assistant" not in d.spoken and "ElevenLabs" not in d.grace_outcome for d in destinations_)
    assert not any("ELEVENLABS" in attr for attr in _NUMBERS)


@pytest.mark.parametrize("program,online_service", [("Not sure", None), ("Texas Tech Online", None), (None, None)])
def test_an_unknown_program_or_service_falls_back_to_higher_ed_default(app, call, program, online_service):
    if program is not None:
        call.set_field("program", program)
    call.set_field("outcome", "Transfer to a person")

    app.on_assist_complete(call)

    assert _transfer_numbers(call)[-1] == _FALLBACK.number


def test_fallback_transfer_message_carries_an_immediacy_directive(app, call):
    _set_answers(call, "Not sure", None)

    app.on_assist_complete(call)

    xfer = _transfers(call)[-1]
    assert xfer.soft_transfer is True
    assert _ends_with_transfer_directive(xfer.transfer_message), xfer.transfer_message
    assert _FALLBACK.spoken in xfer.transfer_message


@pytest.mark.parametrize("program,online_service", list(_ROUTES))
def test_after_hours_voicemail_reaches_higher_ed_default(program, online_service):
    """SCENARIOS.md: no live-queue/rep-line number is reachable after hours in the
    legacy AH playbook, only Higher Ed Default. A voicemail (only offered when closed)
    must not fall through to a program's live queue."""
    assert destinations.resolve(_NUMBERS, program, online_service, voicemail=True) == _FALLBACK


def test_self_paced_rep_stays_unreachable():
    """This legacy number has no reachable path — guard against ever accidentally
    re-wiring it."""
    live_numbers = {dest.number for dest in _ROUTES.values()} | {_FALLBACK.number}
    assert destinations.UNREACHABLE_SELF_PACED_REP_NUMBER not in live_numbers


def test_escalate_transfers_to_live_queue_when_open(app, call):
    call.set_field("program", "Graduate")

    app.on_escalate_handler(call)

    assert _transfer_numbers(call)[-1] == _ROUTES[("Graduate", None)].number


def test_escalate_after_hours_reaches_higher_ed_default(app):
    from guava.testing import MockCall

    app.settings.FORCE_HOURS = "after"
    mock = MockCall()
    app.on_call_start(mock)
    mock.set_field("program", "Graduate")

    app.on_escalate_handler(mock)

    assert _transfer_numbers(mock)[-1] == _FALLBACK.number


def test_a_missing_number_hangs_up_instead_of_transferring(app, call, monkeypatch):
    empty = {attr: "" for attr in app.live_config._NUMBER_MAPPING}
    monkeypatch.setattr(app.live_config, "_current", app.live_config.LiveConfig(document_qa=None, numbers=empty))
    _set_answers(call, "Graduate", None)

    app.on_assist_complete(call)

    assert _transfers(call) == []
    assert any(type(c).__name__ == "SendInstructionCommand" for c in call._command_queue)


def test_greeting_is_the_first_checklist_item(call):
    task = next(c for c in call._command_queue if type(c).__name__ == "SetTaskCommand")
    assert task.action_items[0].item_type == "say"
    assert task.action_items[0].key == "greeting"


def _greeting_say(call):
    task = next(c for c in call._command_queue if type(c).__name__ == "SetTaskCommand")
    return next(item for item in task.action_items if getattr(item, "key", None) == "greeting")


def test_holiday_after_hours_names_the_holiday(app):
    from guava.testing import MockCall

    app.settings.FORCE_HOURS = "after"
    app.settings.FORCE_HOLIDAY_NAME = "Winter Break"
    try:
        mock = MockCall()
        app.on_call_start(mock)
        assert "in observance of Winter Break" in _greeting_say(mock).statement
    finally:
        app.settings.FORCE_HOLIDAY_NAME = ""


def test_plain_after_hours_has_no_holiday_wording(app, monkeypatch):
    app.settings.FORCE_HOURS = "after"
    monkeypatch.setattr(app.settings, "HOLIDAYS", {})  # independent of today's real date

    from guava.testing import MockCall
    mock = MockCall()
    app.on_call_start(mock)
    say = _greeting_say(mock)

    assert "in observance of" not in say.statement
    assert "currently closed" in say.statement


def test_checklist_never_has_two_consecutive_says(app):
    """Regression guard: a second back-to-back Say item creates a seam a live call can slip
    an off-script turn into — closed/holiday wording must fold into the single greeting Say."""
    from guava.testing import MockCall

    for hours, holiday in (("open", ""), ("after", ""), ("after", "Winter Break")):
        app.settings.FORCE_HOURS = hours
        app.settings.FORCE_HOLIDAY_NAME = holiday
        try:
            mock = MockCall()
            app.on_call_start(mock)
            task = next(c for c in mock._command_queue if type(c).__name__ == "SetTaskCommand")
            says = [item for item in task.action_items if getattr(item, "item_type", None) == "say"]
            assert len(says) == 1, f"expected exactly one Say (hours={hours!r}, holiday={holiday!r}), got {says}"
        finally:
            app.settings.FORCE_HOLIDAY_NAME = ""


def test_routes_reread_numbers_after_a_live_config_refresh(app, call, monkeypatch):
    """Regression guard: destinations._routes() must read numbers from
    live_config.get().numbers fresh on every resolve() call — the poller replaces
    live_config._current wholesale on every refresh cycle, and a routing table that
    captured a stale numbers dict at process start would silently ignore that."""
    current = app.live_config.get()
    changed_numbers = {**current.numbers, "GRAD_NUMBER": "+19995550100"}
    monkeypatch.setattr(
        app.live_config, "_current",
        app.live_config.LiveConfig(document_qa=current.document_qa, numbers=changed_numbers),
    )
    _set_answers(call, "Graduate", None)

    app.on_assist_complete(call)

    assert _transfer_numbers(call)[-1] == "+19995550100"


def test_fallback_rereads_numbers_after_a_live_config_refresh(app, call, monkeypatch):
    """Same guard as above, for fallback() — it reads live_config.get().numbers fresh
    per call too, not frozen at import alongside _ROUTES."""
    current = app.live_config.get()
    changed_numbers = {**current.numbers, "HIGHER_ED_DEFAULT_NUMBER": "+19995550100"}
    monkeypatch.setattr(
        app.live_config, "_current",
        app.live_config.LiveConfig(document_qa=current.document_qa, numbers=changed_numbers),
    )
    _set_answers(call, "Not sure", None)

    app.on_assist_complete(call)

    assert _transfer_numbers(call)[-1] == "+19995550100"
