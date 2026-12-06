"""Named call destinations for this program.

Numbers are passed in from live_config.get().numbers, not read from settings directly —
settings.py stays the source of truth for the hardcoded defaults, but the live value
(refreshed from the sheet every settings.CONFIG_POLL_SECONDS) lives on the LiveConfig
snapshot.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Destination:
    grace_outcome: str  # Grace's own outcome_name, for traceability
    number: str
    label: str  # log-facing label
    spoken: str  # how the agent names the destination aloud while transferring


def _routes(numbers: dict[str, str]) -> dict[str, Destination]:
    return {
        "Transfer to a person": Destination(
            "End - Route to CLA", numbers["LIVE_NUMBER"], "CLA live queue", "our support center"
        ),
        "Leave a voicemail": Destination(
            "End - Route to CLA (voicemail)", numbers["LIVE_NUMBER"], "CLA live queue", "our support center"
        ),
    }


def fallback(numbers: dict[str, str]) -> Destination:
    """The outcome didn't match any known choice, or was missing — e.g. garbled
    speech-to-text or an unexpected value the model returned outside the field's fixed
    choices. Default to the live queue (a human) rather than raising or guessing at the
    caller's intent."""
    return Destination(
        "End - Route to CLA (fallback)", numbers["LIVE_NUMBER"], "CLA live queue", "our support center"
    )


def resolve(numbers: dict[str, str], outcome: str | None) -> Destination:
    """Returns the Destination for the assist task's outcome, falling back to the live
    queue for anything unrecognized rather than returning None (the "Receive a text
    message" and "No more questions" outcomes never reach here — __main__.py handles them
    before calling resolve())."""
    return _routes(numbers).get(outcome, fallback(numbers))
