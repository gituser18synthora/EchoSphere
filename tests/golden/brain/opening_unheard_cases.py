"""Opening confirmations and intervening replies after an unheard question."""
from .reask_before_entry_cases import entry_case


QUESTION = "Shall we begin the survey?"
GREETING = "Welcome to the survey desk. " + QUESTION
OTHER_REPLY = "This is the survey desk. Which survey do you mean?"


def unheard_case(name, text, *, last_reply=GREETING, state=None, **kwargs):
    state = {"opening_unheard": GREETING, "last_bot_reply": last_reply, "opening_spoken": 0, **(state or {})}
    return entry_case(name, text, enabled=False, state=state, **kwargs)


CASES = [
    unheard_case("unheard_leading_affirm", "ji haan boliye", engine="failed"),
    unheard_case("unheard_confirmation_sample", "haan", engine="failed"),
    unheard_case("unheard_model_affirm", "I am on the line"),
    unheard_case("unheard_model_confirmed", "I am on the line", decision="confirmed", action="continue_workflow"),
    unheard_case("unheard_reask_rewound", "haan", state={"opening_reasked": True}),
    unheard_case("unheard_reask_rewound_after_reply", "haan", last_reply=OTHER_REPLY,
                 state={"opening_reasked": True}),
    unheard_case("unheard_wrong_number", "wrong number", signal="wrong_person", decision="denied", action="end_call"),
    unheard_case("unheard_reask_spoken", "haan", last_reply=QUESTION,
                 state={"opening_reasked": True, "opening_spoken": None}),
    unheard_case("unheard_reask_spoken_in_greeting_words", "haan",
                 state={"opening_reasked": True, "opening_spoken": None}),
    unheard_case("unheard_question_in_reply", "haan", last_reply="Thank you for waiting. " + QUESTION,
                 state={"opening_spoken": None}),
    unheard_case("unheard_after_workflow", "I am on the line", state={"workflow_ever_routed": True}),
]
