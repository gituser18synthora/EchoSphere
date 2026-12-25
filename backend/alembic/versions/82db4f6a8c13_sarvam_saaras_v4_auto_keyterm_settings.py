"""Sarvam saaras:v4: the automatic key-term settings reach the catalog.

Revision ID: 82db4f6a8c13
Revises: 71ca3e5f7b92
Create Date: 2026-12-25

The runtime has read three bot STT settings since 2026-10-23 / 2026-12-23
(shared.bot_config._derived_stt_keyterms):

- ``keyterms_auto``         boolean, absent = on. With no key terms entered,
                            the bot's own vocabulary is sent as key terms.
- ``keyterms_auto_scope``   ``vocabulary`` (absent) or ``names``: what the
                            automatic list may hold.
- ``keyterms_auto_yes_no``  boolean, absent = off: the yes/no words.

They were added to the seed's saaras:v4 schema only. The seed writes a
model's schema when it CREATES the row and never afterwards, and the
saaras:v4 row is created by migration ``a9c1e3b5d7f9`` (or was created by an
earlier seed) with ``keyterms`` alone. So no existing database, and no fresh
one built through the migrations, ever got the three keys: the API answered
"unknown parameter 'keyterms_auto'", the Voice tab had no control for it, and
a bot that carried the setting could not save its voice settings at all
(found 2026-12-25, the same on LOCAL, DEMO and PRODUCTION).

This migration adds the three specifications to ``sarvam/stt/saaras:v4``:

- ADD ONLY. A key the row already has is left exactly as it is, so a schema
  an operator edited, or one a fresh seed already wrote in full, is not
  rewritten. Running it again changes nothing.
- The ``keyterms`` help text gains a sentence that points at the switch,
  only while it is still one of the two texts that were ever shipped: the
  one from ``a9c1e3b5d7f9``, or the seed's later one, which said the bot's
  vocabulary "is used automatically": untrue once the switch is off.
- No bot setting is read or written. A bot without the keys keeps behaving
  as before: absent still means automatic on, scope ``vocabulary``, no
  yes/no words.

Rollback takes away the keys this migration added (only while unchanged)
and restores the help text of ``a9c1e3b5d7f9``. A bot that stores one of the keys then fails
voice-settings validation until the key is removed from the bot: the same
policy as the other catalog migrations.
"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "82db4f6a8c13"
down_revision: Union[str, None] = "71ca3e5f7b92"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MODEL = "saaras:v4"

# Inlined on purpose: a migration keeps describing the world as it was when
# it ran. tests/unit/test_saaras_v4_auto_keyterm_catalog.py holds these equal
# to the seed's schema, so a fresh seed and a migrated database end the same.
_AUTO_KEYTERM_SPECS: dict[str, dict] = {
    "keyterms_auto": {
        "type": "boolean", "default": True, "advanced": True,
        "label": "Automatic key terms",
        "help": "With no key terms entered, bias recognition toward the bot's own "
                "vocabulary (workflow options, synonyms, slot names, intent samples). "
                "Not applied to a bot whose languages use more than one script: there "
                "the list pulls recognition toward the language the content was written in.",
    },
    "keyterms_auto_yes_no": {
        "type": "boolean", "default": False, "advanced": True,
        "label": "Include yes/no words in automatic key terms",
        "help": "Off by default: biasing toward 'haan'/'yes' turned hums and noise "
                "into false yes transcripts on replayed calls.",
    },
    "keyterms_auto_scope": {
        "type": "enum", "values": ["vocabulary", "names"], "default": "vocabulary",
        "advanced": True,
        "label": "Automatic key terms: what to include",
        "help": "'vocabulary' uses the words that recur most in the bot's workflow "
                "options and intent samples. 'names' uses only names and values "
                "(capitalised options such as New Delhi, entity values and synonyms) "
                "and never the words of ordinary answers. Choose 'names' when short "
                "answer words start appearing in transcripts that callers did not say.",
    },
}

_KEYTERMS_HELP_SHIPPED = (
    "Up to 50 names, places, brands or technical terms (64 characters "
    "each) that recognition is biased toward — one term or phrase per "
    "line, e.g. Zepto / New Delhi. Biasing only: a term is not "
    "guaranteed to appear in the transcript."
)
# The seed's text between 2026-10-23 and this migration (a database first
# seeded in that time holds it).
_KEYTERMS_HELP_SEEDED = (
    _KEYTERMS_HELP_SHIPPED
    + " Left empty, the bot's own vocabulary is used automatically (see the "
      "two switches below)."
)
_KEYTERMS_HELP_WITH_AUTO = (
    _KEYTERMS_HELP_SHIPPED
    + " With no terms entered, the Automatic key terms switch decides whether "
      "the bot's own vocabulary is sent instead."
)


def schema_with_auto_keyterms(current: dict) -> dict | None:
    """The schema with the missing keys added, or None when nothing changes."""
    if not isinstance(current, dict) or "keyterms" not in current:
        # Not a key-term schema (or not a schema at all): the switches would
        # control nothing there.
        return None
    out = dict(current)
    changed = False
    for key, spec in _AUTO_KEYTERM_SPECS.items():
        if key not in out:
            out[key] = json.loads(json.dumps(spec))
            changed = True
    keyterms = out.get("keyterms")
    if isinstance(keyterms, dict) and keyterms.get("help") in (
        _KEYTERMS_HELP_SHIPPED, _KEYTERMS_HELP_SEEDED,
    ):
        out["keyterms"] = {**keyterms, "help": _KEYTERMS_HELP_WITH_AUTO}
        changed = True
    return out if changed else None


def schema_without_auto_keyterms(current: dict) -> dict | None:
    """Undo of :func:`schema_with_auto_keyterms`, for untouched keys only."""
    if not isinstance(current, dict):
        return None
    out = dict(current)
    changed = False
    for key, spec in _AUTO_KEYTERM_SPECS.items():
        if key in out and out[key] == spec:
            del out[key]
            changed = True
    keyterms = out.get("keyterms")
    if isinstance(keyterms, dict) and keyterms.get("help") == _KEYTERMS_HELP_WITH_AUTO:
        out["keyterms"] = {**keyterms, "help": _KEYTERMS_HELP_SHIPPED}
        changed = True
    return out if changed else None


def _apply(change) -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, params_schema FROM provider_models WHERE "
            "provider_code='sarvam' AND capability='stt' AND code=:c"
        ),
        {"c": _MODEL},
    ).fetchall()
    for row in rows:
        current = row.params_schema
        if not isinstance(current, dict):
            try:
                current = json.loads(current or "{}")
            except (TypeError, ValueError):
                continue  # unreadable schema: an operator's to repair, not ours
        wanted = change(current)
        if wanted is None:
            continue
        bind.execute(
            sa.text("UPDATE provider_models SET params_schema=:s WHERE id=:id"),
            {"s": json.dumps(wanted), "id": row.id},
        )


def upgrade() -> None:
    _apply(schema_with_auto_keyterms)


def downgrade() -> None:
    _apply(schema_without_auto_keyterms)
