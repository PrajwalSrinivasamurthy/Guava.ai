"""Wording and fields for the call flow, where the agent answers questions itself, connects
callers to our team and, after hours, offers the enrollment funnel; extracted from
__main__.py so the call flow reads without noise."""

import guava

import settings

TRANSFER = "Transfer to a person"
VOICEMAIL = "Leave a voicemail"
ENROLL = "Enroll in the program"
DONE = "No more questions"


def greeting(open_now: bool, holiday: str | None, reopens: str | None = None) -> str:
    text = (
        f"Thank you for calling {settings.ORGANIZATION_NAME}! My name is "
        f"{settings.AGENT_NAME}, your virtual assistant. Please note that this "
        "call may be recorded."
    )
    if open_now:
        return text + " I can answer your questions, or connect you with our team. How can I help you today?"

    if reopens:
        return f"{text} {holiday_break_notice(reopens)}"
    if holiday:
        text += f" Our offices are currently closed in observance of {holiday}."
    else:
        text += " Our offices are currently closed. Representatives will be available during business hours."
    return (
        text + " I can answer your questions, help you enroll in the program, or take a voicemail "
        "for the team. How can I help you today?"
    )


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
                f"afterwards. Record '{TRANSFER}' only when they ask to speak with a person, "
                "the team or a representative, or want to enroll or apply, which the team "
                f"handles; tell them you'll connect them. Record '{DONE}' only when they say "
                "they are finished, such as 'that's all' or 'goodbye'. Don't offer these as a menu."
            ),
        )

    return guava.Field(
        key="outcome",
        field_type="multiple_choice",
        choices=[VOICEMAIL, ENROLL, DONE],
        required=False,
        description=(
            "Never ask the caller for this. Our live team isn't available right now. They may "
            "ask any number of questions: answer each one and let them lead, without asking "
            f"whether they have more questions afterwards. Record '{VOICEMAIL}' only if they "
            f"want to leave a message or speak with a person, and '{ENROLL}' only if they want "
            f"to enroll, apply or have the team follow up about joining. Record '{DONE}' only "
            "when they say they are finished, such as 'that's all' or 'goodbye'. Don't offer "
            "these as a menu."
        ),
    )
