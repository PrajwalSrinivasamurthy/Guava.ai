import json
import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import guava
import websockets
from guava import logging_utils
from guava.events import BotSessionEnded

sys.path.insert(0, os.path.dirname(__file__))
import live_config
import settings

# Builds the first FAQ + phone-number snapshot (cache-only — never blocks startup on
# a Sheets outage) BEFORE destinations.py builds its routing table below, so it has
# every *_NUMBER setting applied on the first read too. Online is the one program that
# consumes every key, since it's the front door for all 4 programs' destinations.
# live_config.start_poller() (below, in __main__) re-runs this every
# settings.CONFIG_POLL_SECONDS so later sheet edits show up without a redeploy.
live_config.init()

import assist
import destinations
import kb_client
import privacy
from utils import holiday_name, is_open, reopening_day

logger = logging.getLogger("texas_tech.inbound_online")
privacy.install()

CURRENT_DIR = Path(__file__).resolve().parent

# .env/.env.example name this GUAVA_LOCAL_API_KEY; the SDK's Client (constructed below,
# inside guava.Agent.__init__) only ever reads GUAVA_API_KEY — mirror it across first.
if os.environ.get("GUAVA_LOCAL_API_KEY") and not os.environ.get("GUAVA_API_KEY"):
    os.environ["GUAVA_API_KEY"] = os.environ["GUAVA_LOCAL_API_KEY"]

# Present when the knowledge service is configured. Without it, questions are answered
# from the FAQ sheet (live_config's DocumentQA) instead.
kb = (
    kb_client.KbClient(settings.KB_SERVICE_URL, settings.KB_API_KEY, settings.KB_TIMEOUT_SECONDS)
    if settings.KB_ENABLED and settings.KB_SERVICE_URL and settings.KB_API_KEY
    else None
)

agent = guava.Agent(
    name=settings.AGENT_NAME,
    organization=settings.ORGANIZATION_NAME,
    purpose=(
        "You are the front-door phone assistant for Texas Tech Online. Answer callers' "
        "questions about Texas Tech Online, and connect them to the right team (Texas Tech "
        "Online's own services, or the Graduate, K-12 or 10K Degree Completion programs) "
        "when they ask for a person."
    ),
    voice=settings.AGENT_VOICE,
    pronunciations=settings.PRONUNCIATIONS,
)


@agent.on_call_start
def on_call_start(call: guava.Call):
    logger.info("Call started (session: %s)", call.id)
    call.set_language_mode(primary=settings.AGENT_LANGUAGE, secondary=settings.AGENT_SECONDARY_LANGUAGES)

    call.add_info(
        "Knowledge base scope",
        "Lookups cover general Texas Tech Online topics — programs, enrollment, courses, "
        "and costs — not Grad, K-12, or 10K specifics.",
    )

    greeting = guava.Say(
        f"Thank you for calling Texas Tech Online! My name is {settings.AGENT_NAME}, "
        "your virtual assistant. Please note that this call may be recorded.",
        key="greeting",
    )
    if kb is not None:
        # Open the connection to the knowledge service while the greeting plays.
        threading.Thread(target=kb.warm, name="kb-warm", daemon=True).start()
    _start_assist_task(call, greeting)


def _start_assist_task(call: guava.Call, greeting: guava.Say):
    open_now = is_open()
    if not open_now:
        notice = assist.closed_notice(holiday_name(), reopening_day())
        greeting = guava.Say(f"{greeting.statement} {notice}", key=greeting.key)

    call.set_task(
        "assist",
        objective=(
            "Answer the caller's questions about Texas Tech Online and find out which program "
            "they're calling about. If they want a person, hand off; if they have no more "
            "questions, wrap up."
        ),
        checklist=[
            greeting,
            *assist.program_questions(),
            assist.outcome_field(open_now),
            "Keep answering questions. This task is complete only once the caller asks for a person "
            "or says they're finished; don't ask whether they have more questions after each answer.",
        ],
        completion_criteria="Complete once the caller has said they want a person or are finished.",
    )


@agent.on_task_complete("assist")
def on_assist_complete(call: guava.Call):
    outcome = call.get_field("outcome")
    logger.info("Assist task complete (session: %s) outcome=%r program=%r", call.id, outcome, call.get_field("program"))

    if outcome == assist.DONE:
        call.hangup(final_instructions="Thank them for calling Texas Tech Online and say goodbye.")
        return

    # A task completed without a recorded choice goes to a person rather than ending the call
    # (a voicemail after hours); the warning shows how often that happens.
    if not outcome:
        logger.warning("Assist task completed without an outcome (session: %s); transferring.", call.id)
    voicemail = outcome == assist.VOICEMAIL or (not outcome and not is_open())
    _transfer(call, voicemail)


@agent.on_escalate
def on_escalate_handler(call: guava.Call) -> None:
    logger.info("Escalation triggered (session: %s)", call.id)
    _transfer(call, voicemail=not is_open())


def _transfer(call: guava.Call, voicemail: bool):
    program, online_service = call.get_field("program"), call.get_field("online_service")
    dest = destinations.resolve(live_config.get().numbers, program, online_service, voicemail)
    if not dest.number:
        logger.warning("No number configured for %s (session: %s); not transferring.", dest.label, call.id)
        call.hangup(final_instructions=(
            "Apologize that you can't connect them right now, let them know someone will "
            "follow up, then say goodbye."
        ))
        return

    logger.info(
        "Routing call (session: %s) program=%r online_service=%r voicemail=%s -> %s (%s)",
        call.id, program, online_service, voicemail, dest.number, dest.grace_outcome,
    )
    call.transfer(
        dest.number,
        instructions=f"Let the caller know you're connecting them to {dest.spoken} now, then transfer.",
    )


@agent.on_question
def on_question(call: guava.Call, question: str) -> str:
    if kb is not None:
        return _answer_from_kb(question)

    document_qa = live_config.get().document_qa
    if document_qa is not None:
        return document_qa.ask(question)
    return _fallback_message()


def _answer_from_kb(question: str) -> str:
    try:
        answer = kb.ask(question)
    except kb_client.KbUnavailable as error:
        logger.warning("Knowledge service unavailable: %s", error)
        return _fallback_message()
    logger.info("Knowledge service answered found=%s", answer.found)
    return answer.text if answer.found else _fallback_message()


def _fallback_message() -> str:
    return settings.KB_FALLBACK_MESSAGE if is_open() else settings.KB_FALLBACK_MESSAGE_AFTER_HOURS


@agent.on_session_end
def on_session_end(call: guava.Call, event: BotSessionEnded):
    transferred = event.termination_reason == "bot-transfer"
    outcome = call.get_field("outcome")
    voicemail = outcome == assist.VOICEMAIL or (outcome != assist.TRANSFER and not is_open())
    dest = (
        destinations.resolve(live_config.get().numbers, call.get_field("program"), call.get_field("online_service"), voicemail)
        if transferred
        else None
    )

    result = {
        "timestamp": datetime.now().isoformat(),
        "session_id": call.id,
        "termination_reason": event.termination_reason,
        "dnc": event.dnc,
        "program": call.get_field("program"),
        "online_service": call.get_field("online_service"),
        "outcome": outcome,
        "transfer_number": dest.number if dest else None,
        "transfer_destination": dest.label if dest else None,
    }

    # Same view a production log aggregator sees.
    print(json.dumps(result, indent=2, default=str))

    logger.info(
        "Routing complete (session: %s) — program=%r outcome=%r termination=%s "
        "transfer_destination=%r",
        call.id, result["program"], outcome, event.termination_reason,
        result["transfer_destination"],
    )


def _run_inbound():
    RETRY_DELAY = 2
    while True:
        try:
            agent.listen_phone(os.environ["GUAVA_AGENT_NUMBER"])
        except websockets.exceptions.ConnectionClosedError as e:
            logger.warning("Websocket closed: %s; reconnecting in %ss", e, RETRY_DELAY)
            time.sleep(RETRY_DELAY)
        except Exception:
            logger.exception("Listener crashed; restarting in 5s")
            time.sleep(5)


if __name__ == "__main__":
    logging_utils.configure_logging()
    live_config.start_poller(settings.CONFIG_POLL_SECONDS)
    _run_inbound()
