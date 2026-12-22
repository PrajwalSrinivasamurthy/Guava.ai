"""Wording and fields for the call flow, where the agent answers questions itself and
connects callers to the right team, extracted from __main__.py so the call flow reads
without noise."""

import guava

TRANSFER = "Transfer to a person"
VOICEMAIL = "Leave a voicemail"
DONE = "No more questions"


def program_questions() -> list:
    """Which program the caller is asking about and, for Texas Tech Online, which service."""
    return [
        "If the caller already mentioned what the program they are asking about, fill in program directly.",
        guava.Field(
            key="program",
            field_type="multiple_choice",
            choices=["Texas Tech Online", "Graduate", "K-12", "10K Degree Completion", "Not sure"],
            description="Ask which program the caller is calling about.",
        ),
        guava.Field(
            key="online_service",
            field_type="multiple_choice",
            choices=["Degree completion / Online Plus", "Flexible Learning", "Microcredentials", "Career Certificates"],
            description=(
                "Only ask this when the caller selected Texas Tech Online above. Ask "
                "which of these services they need."
            ),
            required=False,
        ),
    ]


def closed_notice(holiday: str | None, reopens: str | None = None) -> str:
    if reopens:
        return holiday_break_notice(reopens)
    if holiday:
        text = f"Our offices are currently closed in observance of {holiday}."
    else:
        text = "Our offices are currently closed. Representatives will be available during business hours."
    return text + " I can answer your questions, or take you to our support center to leave a voicemail."


def holiday_break_notice(reopens: str) -> str:
    return (
        "Our offices are currently closed for the holiday break, and we'll be back to normal "
        f"business hours on {reopens}. In the meantime, I'm here to help. Feel free to stay on "
        "the line and ask me any general questions. Or, if you'd prefer to leave a message for "
        "our team, just let me know and I'll be happy to transfer you to leave a voicemail."
    )


def outcome_field(open_now: bool) -> guava.Field:
    if open_now:
        return guava.Field(
            key="outcome",
            field_type="multiple_choice",
            choices=[TRANSFER, DONE],
            required=False,
            description=(
                "Never ask the caller for this. They may ask any number of questions: answer "
                "each one and let them lead, without asking whether they have more questions "
                f"afterwards. Record '{TRANSFER}' when they ask to speak with a person or a "
                "representative, or when their questions are about the Graduate, K-12 or 10K "
                "programs, which that program's team handles; tell them you'll connect them. "
                f"Record '{DONE}' only when they say they are finished, such as 'that's all' "
                "or 'goodbye'. Don't offer these as a menu."
            ),
        )

    return guava.Field(
        key="outcome",
        field_type="multiple_choice",
        choices=[VOICEMAIL, DONE],
        required=False,
        description=(
            "Never ask the caller for this. Our live team isn't available right now. They may "
            "ask any number of questions: answer each one and let them lead, without asking "
            f"whether they have more questions afterwards. Record '{VOICEMAIL}' only if they "
            "want to leave a message or speak with a person. Record "
            f"'{DONE}' only when they say they are finished, such as 'that's all' or "
            "'goodbye'. Don't offer these as a menu."
        ),
    )
