import json
import logging
import os
import sys
import threading
import time
from datetime import datetime

import guava
import websockets
from guava import logging_utils
from guava.events import BotSessionEnded

sys.path.insert(0, os.path.dirname(__file__))
import live_config
import settings

# Builds the first FAQ + phone-number snapshot (cache-only — never blocks startup on
# a Sheets outage) BEFORE destinations.py builds its routing table below, so it has
# settings.LIVE_NUMBER applied on the first read too.
# live_config.start_poller() (below, in __main__) re-runs this every
# settings.CONFIG_POLL_SECONDS so later sheet edits show up without a redeploy.
live_config.init()

import assist
import destinations
import kb_client
import privacy
import sms
from utils import holiday_name, is_open, reopening_day

logger = logging.getLogger("texas_tech.inbound_grad")
privacy.install()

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
        f"You are the phone assistant for {settings.ORGANIZATION_NAME}. Answer callers' "
        "questions about it, and connect them to our team when they ask for a person."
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
        "Lookups cover general Texas Tech graduate program topics — admissions, courses, "
        "and related questions.",
    )

    if kb is not None:
        # Open the connection to the knowledge service while the greeting plays.
        threading.Thread(target=kb.warm, name="kb-warm", daemon=True).start()
    _start_assist_task(call)


def _start_assist_task(call: guava.Call):
    open_now = is_open()
    offer_text = bool(settings.GRAD_AH_TEXT_URL)

    call.set_task(
        "assist",
        objective=(
            f"Answer the caller's questions about {settings.ORGANIZATION_NAME}. If they want "
            "a person, hand off; if they have no more questions, wrap up."
        ),
        checklist=[
            guava.Say(
                assist.greeting(open_now, None if open_now else holiday_name(), offer_text, reopening_day()),
                key="greeting",
            ),
            assist.outcome_field(open_now, offer_text),
            "Keep answering questions. This task is complete only once the caller asks for a person "
            "or says they're finished; don't ask whether they have more questions after each answer.",
        ],
        completion_criteria="Complete once the caller has said they want a person or are finished.",
    )


@agent.on_task_complete("assist")
def on_assist_complete(call: guava.Call):
    outcome = call.get_field("outcome")
    logger.info("Assist task complete (session: %s) outcome=%r", call.id, outcome)

    if outcome == assist.TEXT_MESSAGE:
        _send_text_and_hang_up(call)
    elif outcome == assist.DONE:
        call.hangup(final_instructions=f"Thank them for calling {settings.ORGANIZATION_NAME} and say goodbye.")
    else:
        # A task completed without a recorded choice goes to a person rather than ending the
        # call; the warning shows how often that happens.
        if not outcome:
            logger.warning("Assist task completed without an outcome (session: %s); transferring.", call.id)
        _transfer(call, outcome)


def _send_text_and_hang_up(call: guava.Call):
    from_number = getattr(call.call_info, "from_number", None)
    sent = sms.send_link(
        from_number, settings.GRAD_AH_TEXT_URL,
        f"{settings.ORGANIZATION_NAME} — explore our programs:",
    )
    logger.info("Text-message hand-off (session: %s) sent=%s", call.id, sent)
    call.hangup(final_instructions=(
        "Let them know you've sent the text with the link to our programs page, then "
        "say goodbye."
        if sent else
        "Apologize that the text couldn't be sent right now, let them know someone will "
        "follow up, then say goodbye."
    ))


def _transfer(call: guava.Call, choice: str | None):
    dest = destinations.resolve(live_config.get().numbers, choice)
    if not dest.number:
        logger.warning("No number configured for %s (session: %s); not transferring.", dest.label, call.id)
        call.hangup(final_instructions=(
            "Apologize that you can't connect them right now, let them know someone will "
            "follow up, then say goodbye."
        ))
        return

    logger.info(
        "Routing call (session: %s) choice=%r -> %s (%s)",
        call.id, choice, dest.number, dest.grace_outcome,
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
    choice = call.get_field("outcome")
    dest = destinations.resolve(live_config.get().numbers, choice) if transferred else None

    result = {
        "timestamp": datetime.now().isoformat(),
        "session_id": call.id,
        "termination_reason": event.termination_reason,
        "dnc": event.dnc,
        "choice": choice,
        "transfer_number": dest.number if dest else None,
        "transfer_destination": dest.label if dest else None,
    }

    print(json.dumps(result, indent=2, default=str))

    logger.info(
        "Routing complete (session: %s) — choice=%r termination=%s "
        "transfer_destination=%r",
        call.id, choice, event.termination_reason,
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
