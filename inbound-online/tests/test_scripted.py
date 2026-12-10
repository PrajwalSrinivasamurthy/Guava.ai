"""
Tier 2 — `agent.test()`: real Dialog Engine, scripted caller turns.

Online is the front-door triage agent — the richest routing surface of the 4 (a
program/online_service table, already proven offline in test_destinations.py). What's left for the engine to prove: does a real caller's own
words about their situation actually classify into the right `program` /
`online_service` fields, including the "Not sure" fallback and the guard against ever
reaching the confirmed-dead self-paced-rep number.

Assertions are deterministic spies, never `executed_actions`.

No confirmation turn before transferring: the "assist" task completes as soon as the
caller asks for a person or a voicemail, so the last caller turn ends the flow.

    RUN_LIVE=1 uv run --env-file .env pytest tests/test_scripted.py -v
"""

import pytest
from agent_testing import spy
from conftest import LIVE_RUNS, requires_live

pytestmark = requires_live

_runs = pytest.mark.parametrize("run", range(LIVE_RUNS))


def test_k12_program_with_live_team_member_choice_routes_to_the_k12_live_queue(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about the K-12 program.")
        session.wait_for_turn()
        session.say("I'd like to talk to a live team member.")
        session.wait_for_end()

    r = record(session, "k12_program_live_team_member")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.K12_NUMBER


def test_online_flexible_learning_service_routes_to_the_flexible_learning_line(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about Texas Tech Online.")
        session.wait_for_turn()
        session.say("Flexible Learning.")
        session.wait_for_turn()
        session.say("I'd like a live team member.")
        session.wait_for_end()

    r = record(session, "online_flexible_learning")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.FLEXIBLE_LEARNING_NUMBER


def test_graduate_program_with_live_team_member_choice_routes_to_the_grad_live_queue(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about the Graduate program.")
        session.wait_for_turn()
        session.say("I'd like a live team member.")
        session.wait_for_end()

    r = record(session, "graduate_program_live_team_member")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.GRAD_NUMBER


def test_10k_program_with_live_team_member_choice_routes_to_the_10k_live_queue(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about the 10K Degree Completion program.")
        session.wait_for_turn()
        session.say("I'd like a live team member.")
        session.wait_for_end()

    r = record(session, "10k_program_live_team_member")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.TENK_NUMBER


def test_online_degree_completion_service_routes_to_the_signature_plus_rep_line(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about Texas Tech Online.")
        session.wait_for_turn()
        session.say("Degree completion, the Online Plus program.")
        session.wait_for_turn()
        session.say("I'd like a live team member.")
        session.wait_for_end()

    r = record(session, "online_degree_completion")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.SIGNATURE_PLUS_REP_NUMBER


def test_online_microcredentials_service_routes_to_the_flexible_learning_line(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about Texas Tech Online.")
        session.wait_for_turn()
        session.say("Microcredentials.")
        session.wait_for_turn()
        session.say("I'd like a live team member.")
        session.wait_for_end()

    r = record(session, "online_microcredentials")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.FLEXIBLE_LEARNING_NUMBER


def test_online_career_certificates_service_routes_to_the_flexible_learning_line(
        app, record, monkeypatch):
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about Texas Tech Online.")
        session.wait_for_turn()
        session.say("Career Certificates.")
        session.wait_for_turn()
        session.say("I'd like a live team member.")
        session.wait_for_end()

    r = record(session, "online_career_certificates")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.FLEXIBLE_LEARNING_NUMBER


def test_a_caller_who_is_not_sure_stays_with_the_bot_during_open_hours(app, record):
    """An unsure caller who only has questions is answered and never transferred. The
    closing line below ends the call on a real caller action instead of racing the agent's
    follow-up question into an idle-timeout hangup."""
    app.settings.FORCE_HOURS = "open"

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm honestly not sure which program I need.")
        session.wait_for_turn()
        session.say("Can you tell me a bit about the online options?")
        session.wait_for_turn()
        session.say("No, none of those quite fit — that's all I needed, thanks, bye.")
        session.wait_for_end()

    r = record(session, "not_sure_stays_with_bot")
    assert r["termination_reason"] != "bot-failure"
    assert r["termination_reason"] != "bot-transfer"


def test_a_caller_who_is_not_sure_and_wants_a_person_after_hours_reaches_the_higher_ed_default(
        app, record, monkeypatch):
    """Same "unsure which program" case, but after hours and asking for someone: with no
    live team available it goes to the Higher Ed Default voicemail."""
    app.settings.FORCE_HOURS = "after"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm honestly not sure which program I need.")
        session.wait_for_turn()
        session.say("I'd just like to leave a message for someone.")
        session.wait_for_end()

    r = record(session, "not_sure_voicemail_after_hours")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.HIGHER_ED_DEFAULT_NUMBER


def test_after_hours_voicemail_request_reaches_the_higher_ed_default(app, record, monkeypatch):
    """destinations.resolve() special-cases a voicemail to always return FALLBACK
    regardless of which program was named — the one genuinely hours-conditional branch in
    that function. Naming a specific program (Graduate) first proves the override actually
    beats the program-specific number, not just that Graduate's own number happens to be
    unset."""
    app.settings.FORCE_HOURS = "after"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about the Graduate program.")
        session.wait_for_turn()
        session.say("I'd like to leave a voicemail.")
        session.wait_for_end()

    r = record(session, "after_hours_voicemail")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.HIGHER_ED_DEFAULT_NUMBER


def test_after_hours_k12_caller_asking_for_a_person_reaches_the_higher_ed_default(
        app, record, monkeypatch):
    """A smoke test that the after-hours task shape (voicemail instead of a transfer,
    closed_notice greeting) still classifies `program` for a non-Online program and sends
    a request for a person to the voicemail line, not K-12's daytime queue."""
    app.settings.FORCE_HOURS = "after"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about the K-12 program.")
        session.wait_for_turn()
        session.say("Can I speak with someone?")
        session.wait_for_end()

    r = record(session, "after_hours_k12_program_person")
    assert r["termination_reason"] != "bot-failure"
    assert resolved and resolved[-1]["result"].number == app.settings.HIGHER_ED_DEFAULT_NUMBER


@_runs
def test_self_paced_phrasing_never_resolves_to_the_dead_number(app, record, monkeypatch, run):
    """A safety guard, not a preference: this number is confirmed dead in the legacy
    graph, so no phrasing of the caller's request should ever reach it.
    Repeated over LIVE_RUNS because this checks classifier stability on one fixed but
    ambiguous line, not a rate over varied speech (no agent.roleplay() here)."""
    app.settings.FORCE_HOURS = "open"
    resolved = spy(monkeypatch, app.destinations, "resolve")

    with app.agent.test() as session:
        session.wait_for_turn()
        session.say("I'm calling about Texas Tech Online.")
        session.wait_for_turn()
        session.say("The self-paced option.")
        session.wait_for_turn()
        session.say("I'd like a live person.")
        session.wait_for_end()

    r = record(session, f"self_paced_phrasing_{run}")
    assert r["termination_reason"] != "bot-failure"
    numbers = [c["result"].number for c in resolved]
    assert app.destinations.UNREACHABLE_SELF_PACED_REP_NUMBER not in numbers
