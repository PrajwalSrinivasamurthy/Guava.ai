"""Wording and fields for the call flow, where the agent answers questions itself and
connects callers to our team, extracted from __main__.py so the call flow reads without
noise."""

import guava

import settings

TRANSFER = "Transfer to a person"
VOICEMAIL = "Leave a voicemail"
# A text goes out as soon as one of these is recorded, so the agent asks whether the caller
# is a current student first: students get the service portal, others the information form.
TEXT_STUDENT = "Text the service portal link"
TEXT_NOT_STUDENT = "Text the information form link"
DONE = "No more questions"


def greeting(open_now: bool, holiday: str | None, offer_text: bool, reopens: str | None = None) -> str:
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
    after_hours_options = "leave a voicemail for the team"
    if offer_text:
        after_hours_options += " or receive a text message with the link to submit a ticket"
    return text + f" I can answer your questions, and you can also {after_hours_options}. How can I help you today?"


def holiday_break_notice(reopens: str) -> str:
    return (
        "Our offices are currently closed for the holiday break, and we'll be back to normal "
        f"business hours on {reopens}. In the meantime, I'm here to help. Feel free to stay on "
        "the line and ask me any general questions. Or, if you'd prefer to leave a message for "
        "our team, just let me know and I'll be happy to transfer you to leave a voicemail."
    )


def outcome_field(open_now: bool, offer_text: bool) -> guava.Field:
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
                f"the team or a representative. Record '{DONE}' only when they say "
                "they are finished, such as 'that's all' or 'goodbye'. Don't offer these as a menu."
            ),
        )

    choices = [VOICEMAIL, DONE]
    wants = f"Record '{VOICEMAIL}' only if they want to leave a message or speak with a person"
    if offer_text:
        choices[1:1] = [TEXT_STUDENT, TEXT_NOT_STUDENT]
        wants += (
            ". If they ask for a link by text, first ask whether they're currently a student "
            f"with {settings.ORGANIZATION_NAME}, then record '{TEXT_STUDENT}' if they are or "
            f"'{TEXT_NOT_STUDENT}' if they aren't"
        )
    return guava.Field(
        key="outcome",
        field_type="multiple_choice",
        choices=choices,
        required=False,
        description=(
            "Never ask the caller for this. Our live team isn't available right now. They may "
            "ask any number of questions: answer each one and let them lead, without asking "
            f"whether they have more questions afterwards. {wants}. Record '{DONE}' only when "
            "they say they are finished, such as 'that's all' or 'goodbye'. Don't offer these as a menu."
        ),
    )
