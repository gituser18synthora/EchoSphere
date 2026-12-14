"""Local replay assembly. The production resolver has no selector for this builder."""

from functools import partial
from unittest.mock import patch

from voice_runtime import pipeline
from voice_runtime.turn_enforce import EnforceConversationBrain, EnforceUserTurnProcessor, TurnPort


def build_enforce_pipeline(*, port_factory=TurnPort, **kwargs):
    port = port_factory()
    with (
        patch.object(pipeline, "ConversationBrain", partial(EnforceConversationBrain, port=port)),
        patch.object(pipeline, "UserTurnProcessor", partial(EnforceUserTurnProcessor, port=port)),
    ):
        return pipeline.build_voice_pipeline(**kwargs)
