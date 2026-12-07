"""Read-only, per-observation view of the conversation state."""

from dataclasses import dataclass, replace

from shared.orchestration.deterministic_answers import ASK_KIND_HUB
from voice_runtime.turn_decisions import refined_short_word_class


ASK_KINDS = frozenset({"yes_no", "choice", ASK_KIND_HUB, "number", "date", "time", "free_text", "none"})


@dataclass(frozen=True)
class TurnContextSnapshot:
    closing: bool | None
    bot_speaking: bool | None
    reply_audio_started: bool | None
    identifier_capture_active: bool | None
    ask_kind: str | None
    ask_presented: bool | None
    reply_marker: int | None
    open_turn_has_text: bool | None
    workflow_side_effects: bool | None
    short_word_class: str | None
    unknown: tuple[str, ...]
    ask_options: tuple[str, ...] = ()
    identifier_hold_delay: float | None = None

    def without_options(self):
        """Only the exact-match result can travel with a ledger observation."""
        return replace(self, ask_options=()) if self.ask_options else self


class BrainTurnContext:
    def __init__(self, brain):
        self._brain = brain

    def snapshot(self, text: str | None = None) -> TurnContextSnapshot:
        brain = self._brain
        unknown = []

        def read(name, getter):
            try:
                return getter()
            except Exception:
                unknown.append(name)
                return None

        try:
            ask = brain._pending_ask()
        except Exception:
            ask = None

        def ask_kind():
            if ask.question and brain._pending_hub_options:
                return ASK_KIND_HUB
            return ask.kind if ask.kind in ASK_KINDS else "none"

        def ask_options():
            if ask is None:
                raise ValueError("pending ask unavailable")
            return tuple(getattr(ask, "options", ()))

        def identifier_hold_delay():
            capture = brain._identifier_capture
            return capture.hold_delay(text) if capture is not None else None

        def short_word_class():
            raw = brain._short_barge_in_context(text)
            return refined_short_word_class(
                text, raw, hearing_probe_pending=getattr(brain, "_hearing_probe_pending", None) is not None,
                presence_check_only=getattr(brain, "_presence_check_only", None),
                attention_only_turn=getattr(brain, "_attention_only_turn", None),
            )

        return TurnContextSnapshot(
            closing=read("closing", lambda: brain._closing),
            bot_speaking=read("bot_speaking", lambda: brain._bot_speaking),
            reply_audio_started=read("reply_audio_started", lambda: brain._reply_audio_started),
            identifier_capture_active=read("identifier_capture_active", lambda: brain._identifier_capture is not None),
            ask_kind=read("ask_kind", ask_kind),
            ask_presented=read("ask_presented", lambda: bool(ask.question)),
            reply_marker=read("reply_marker", lambda: brain._reply_marker),
            open_turn_has_text=read("open_turn_has_text", lambda: brain._open_turn.text is not None),
            workflow_side_effects=read("workflow_side_effects", lambda: brain._open_turn.workflow_side_effects),
            short_word_class=read("short_word_class", short_word_class) if text is not None else None,
            ask_options=read("ask_options", ask_options) or (),
            identifier_hold_delay=read("identifier_hold_delay", identifier_hold_delay) if text is not None else None,
            unknown=tuple(unknown),
        )
