"""State retained for the dispatched caller turn until it can no longer be rewound."""
from dataclasses import dataclass, field

from voice_runtime.recording import TurnRecord


@dataclass(slots=True)
class OpenTurn:
    # Workflow question to restore on rewind.
    pending_question: str = ""
    # Whether the paused ask was confirming an identifier.
    pending_identifier_confirmation: bool = False
    # Answer kind and options of the paused ask.
    pending_ask_shape: dict | None = None
    # Signals accepted by the paused hub.
    pending_hub_signals: frozenset[str] | None = None
    # Token and signal edges of the paused hub.
    pending_hub_edges: list[dict] | None = None
    # Semantic answer options offered to the caller.
    pending_hub_options: list[dict] | None = None
    # How the paused hub interprets a plain yes.
    pending_hub_plain_yes: str | None = None
    # Whether exact wording can follow the paused step.
    pending_exact_ahead: bool = False
    # The workflow turn the open (rewindable) user turn ran, if any:
    # (workflow name, previous active workflow) — restored on rollback.
    # (workflow name, previously active workflow, the turn's text) for the
    # dispatched turn that reached the workflow this turn — None otherwise.
    workflow: tuple[str, str | None, str] | None = None
    # Whether the open turn's workflow step has COMMITTED (the engine
    # returned): until then the caller's answer lives only in the turn
    # text, and a newer utterance must merge with it, never supersede it.
    workflow_committed: bool = False
    # Audio onset associated with this specific dispatched utterance.
    audio_start: float | None = None
    # Speaker evidence from the segments that made up this turn.
    audio: list[dict] = field(default_factory=list)
    # Time the turn finished with its reply still unheard.
    completed_at: float | None = None
    # Caller level samples saved when this turn was dispatched.
    level_samples: list[dict] = field(default_factory=list)
    # The user turn the in-flight generation is answering — a late STT
    # final for the same utterance rolls it back and re-runs combined.
    text: str | None = None
    record: TurnRecord | None = None
    # Semantic state captured before the turn, for restoration upon rewind.
    semantic_snapshot: dict | None = None
    # Whether this workflow turn reported side effects.
    workflow_side_effects: bool = False
    # The speech episode count when the open turn was dispatched: a later
    # episode is speech the turn did not contain.
    vad_episode: int = 0
