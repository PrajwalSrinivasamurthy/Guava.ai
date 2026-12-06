"""Named call destinations, one row per reachable outcome in Grace's legacy page graph.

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


# Keyed by the (program, online_service) pair that reaches it. online_service only matters
# when program == "Texas Tech Online"; every other program uses online_service=None.
def _routes(numbers: dict[str, str]) -> dict[tuple[str, str | None], Destination]:
    return {
        ("Graduate", None): Destination(
            "End - Route to Grad", numbers["GRAD_NUMBER"], "Graduate live queue", "the Graduate team"
        ),
        ("K-12", None): Destination(
            "End - Route to K12", numbers["K12_NUMBER"], "K-12 live queue", "the K-12 team"
        ),
        ("10K Degree Completion", None): Destination(
            "End - Route to 10K", numbers["TENK_NUMBER"], "10K Degree Completion live queue",
            "the 10K Degree Completion team",
        ),
        ("Texas Tech Online", "Degree completion / Online Plus"): Destination(
            "End - Route to Online Signature Plus Rep", numbers["SIGNATURE_PLUS_REP_NUMBER"],
            "Signature Plus Rep line", "our Online Plus team",
        ),
        ("Texas Tech Online", "Flexible Learning"): Destination(
            "End - Route to Flexible Learning", numbers["FLEXIBLE_LEARNING_NUMBER"],
            "Flexible Learning line", "our Flexible Learning team",
        ),
        ("Texas Tech Online", "Microcredentials"): Destination(
            "End - Route to Flexible Learning", numbers["FLEXIBLE_LEARNING_NUMBER"],
            "Flexible Learning line", "our Flexible Learning team",
        ),
        ("Texas Tech Online", "Career Certificates"): Destination(
            "End - Route to Flexible Learning", numbers["FLEXIBLE_LEARNING_NUMBER"],
            "Flexible Learning line", "our Flexible Learning team",
        ),
    }


def fallback(numbers: dict[str, str]) -> Destination:
    """No recognizable program (e.g. "Not sure", or Texas Tech Online without a service), or
    a voicemail. Matches Grace's "no program named" exit."""
    return Destination(
        "End - Route to Higher Ed Default", numbers["HIGHER_ED_DEFAULT_NUMBER"],
        "Higher Ed Default line", "our support center",
    )


# Confirmed dead in the legacy graph ("provably unreachable") — kept here, never in
# ROUTES/settings.py, purely so a test can assert it stays that way.
UNREACHABLE_SELF_PACED_REP_NUMBER = "+18067424035"


def resolve(numbers: dict[str, str], program: str | None, online_service: str | None, voicemail: bool = False) -> Destination:
    """Returns the person to transfer the caller to for their program and service.

    A voicemail is only offered after hours, and per SCENARIOS.md no live-queue or rep-line
    number is reachable after hours in the legacy playbook, only Higher Ed Default — so it
    goes to fallback() instead of the program's daytime line."""
    if voicemail:
        return fallback(numbers)
    service = online_service if program == "Texas Tech Online" else None
    return _routes(numbers).get((program, service), fallback(numbers))
