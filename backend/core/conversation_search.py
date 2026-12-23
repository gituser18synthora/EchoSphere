"""One meaning of "search" for conversations, shared by the list and the export.

The Conversation Review page pages through the list on the server and exports
with the same search box, so both must match the same rows: the call (its id,
telephony call id or masked caller), the bot's name, its intents, or the
escalation reason.
"""

from sqlalchemy import String, cast, or_, select

from shared.models import ConversationSession, VoiceBot


def search_pattern(value: str) -> str:
    """A LIKE pattern that matches ``value`` literally (ids contain ``_``)."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def conversation_search_clause(tenant_id: str, search: str):
    pattern = search_pattern(search.strip())
    bots_named = select(VoiceBot.id).where(
        VoiceBot.tenant_id == tenant_id, VoiceBot.name.like(pattern, escape="\\")
    )
    return or_(
        ConversationSession.id.like(pattern, escape="\\"),
        ConversationSession.call_id.like(pattern, escape="\\"),
        ConversationSession.caller_masked.like(pattern, escape="\\"),
        ConversationSession.escalation_reason.like(pattern, escape="\\"),
        ConversationSession.bot_id.in_(bots_named),
        cast(ConversationSession.intents, String).like(pattern, escape="\\"),
    )
