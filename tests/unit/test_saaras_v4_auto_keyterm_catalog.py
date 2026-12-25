"""The automatic key-term settings of saaras:v4 reach the catalog.

Found 2026-12-25: the runtime reads ``keyterms_auto``, ``keyterms_auto_scope``
and ``keyterms_auto_yes_no``, but only the seed's schema named them, and the
seed writes a schema when it creates a row, never afterwards. Every existing
database (and every one built through the migrations) had ``keyterms`` alone,
so the API refused the switch and a bot that carried it could not save its
voice settings. Migration 82db4f6a8c13 adds the three specifications.

- the migration's specifications equal the seed's, so a database made by the
  seed and one brought forward by the migration end the same;
- it only ADDS: a key already there (operator-edited or seeded) is untouched,
  a second run changes nothing, a schema without key terms is left alone;
- the API's validator treats the three switches as the BOT's preference:
  one rule for every model, whether or not its schema lists them, so a bot
  moved to a model without key terms keeps its choice (2026-12-25: such a
  bot lost an "off" and got the automatic list back);
- a save that does not mention a switch keeps the stored one; null forgets;
- a new bot starts with the automatic list off.
"""

import copy
import importlib.util
from pathlib import Path

import pytest

from backend.core.provider_catalog import (
    AUTO_KEYTERM_SETTINGS,
    auto_keyterm_setting_problems,
    carry_auto_keyterm_settings,
    new_bot_stt_settings,
    validate_stt_settings,
)
from backend.seeds.provider_catalog_seed import _SAARAS_V3_SCHEMA, _SAARAS_V4_SCHEMA
from shared.providers.stt.sarvam_keyterms import (
    KEYTERMS_AUTO_SCOPE_SETTING,
    KEYTERMS_AUTO_SETTING,
    KEYTERMS_AUTO_YES_NO_SETTING,
    KEYTERMS_SETTING,
)

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "backend/alembic/versions/82db4f6a8c13_sarvam_saaras_v4_auto_keyterm_settings.py"
)
_SWITCHES = (KEYTERMS_AUTO_SETTING, KEYTERMS_AUTO_SCOPE_SETTING, KEYTERMS_AUTO_YES_NO_SETTING)


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("m_82db4f6a8c13", _MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _shipped_before(migration) -> dict:
    """The saaras:v4 schema as every existing database holds it: what
    migration a9c1e3b5d7f9 (or the seed of that time) wrote."""
    schema = {
        key: copy.deepcopy(spec) for key, spec in _SAARAS_V4_SCHEMA.items()
        if key not in _SWITCHES
    }
    schema[KEYTERMS_SETTING]["help"] = migration._KEYTERMS_HELP_SHIPPED
    return schema


def test_runtime_reads_exactly_the_three_switches_the_migration_adds(migration):
    assert set(migration._AUTO_KEYTERM_SPECS) == set(_SWITCHES)


def test_migration_and_seed_describe_the_same_switches(migration):
    for key in _SWITCHES:
        assert migration._AUTO_KEYTERM_SPECS[key] == _SAARAS_V4_SCHEMA[key], key


def test_a_migrated_database_ends_like_a_freshly_seeded_one(migration):
    assert migration.schema_with_auto_keyterms(_shipped_before(migration)) == _SAARAS_V4_SCHEMA


def test_absent_stays_the_default_the_runtime_applies(migration):
    # The catalog default is what the Voice tab shows for a bot that never
    # chose; it must say what the runtime does for an absent key.
    specs = migration._AUTO_KEYTERM_SPECS
    assert specs[KEYTERMS_AUTO_SETTING]["default"] is True
    assert specs[KEYTERMS_AUTO_YES_NO_SETTING]["default"] is False
    assert specs[KEYTERMS_AUTO_SCOPE_SETTING]["default"] == "vocabulary"
    assert specs[KEYTERMS_AUTO_SCOPE_SETTING]["values"] == ["vocabulary", "names"]


def test_the_seeds_earlier_help_text_is_corrected_too(migration):
    # A database first seeded between 2026-10-23 and this migration has all
    # three switches and a help text saying the vocabulary "is used
    # automatically", which is untrue once the switch is off.
    seeded = copy.deepcopy(_SAARAS_V4_SCHEMA)
    seeded[KEYTERMS_SETTING]["help"] = migration._KEYTERMS_HELP_SEEDED
    assert migration.schema_with_auto_keyterms(seeded) == _SAARAS_V4_SCHEMA
    assert "is used automatically" not in _SAARAS_V4_SCHEMA[KEYTERMS_SETTING]["help"]


def test_second_run_changes_nothing(migration):
    once = migration.schema_with_auto_keyterms(_shipped_before(migration))
    assert migration.schema_with_auto_keyterms(once) is None
    # A database the seed wrote in full is already there.
    assert migration.schema_with_auto_keyterms(copy.deepcopy(_SAARAS_V4_SCHEMA)) is None


def test_existing_keys_are_never_rewritten(migration):
    before = _shipped_before(migration)
    before["mode"]["help"] = "Operator wording."
    before[KEYTERMS_SETTING]["help"] = "Operator wording for key terms."
    before[KEYTERMS_AUTO_SETTING] = {"type": "boolean", "default": True, "label": "Ours"}
    after = migration.schema_with_auto_keyterms(before)
    assert after["mode"]["help"] == "Operator wording."
    assert after[KEYTERMS_SETTING]["help"] == "Operator wording for key terms."
    assert after[KEYTERMS_AUTO_SETTING] == {"type": "boolean", "default": True, "label": "Ours"}
    assert after[KEYTERMS_AUTO_SCOPE_SETTING] == _SAARAS_V4_SCHEMA[KEYTERMS_AUTO_SCOPE_SETTING]
    assert set(after) == set(before) | {KEYTERMS_AUTO_SCOPE_SETTING, KEYTERMS_AUTO_YES_NO_SETTING}


def test_input_is_not_changed_in_place(migration):
    before = _shipped_before(migration)
    snapshot = copy.deepcopy(before)
    migration.schema_with_auto_keyterms(before)
    assert before == snapshot


@pytest.mark.parametrize("schema", [{}, None, "not a schema", copy.deepcopy(_SAARAS_V3_SCHEMA)])
def test_a_schema_without_key_terms_is_left_alone(migration, schema):
    # The switches control the key-term list; a model without one gets none.
    assert migration.schema_with_auto_keyterms(schema) is None


def test_rollback_restores_the_shipped_schema_and_keeps_operator_edits(migration):
    shipped = _shipped_before(migration)
    assert migration.schema_without_auto_keyterms(copy.deepcopy(_SAARAS_V4_SCHEMA)) == shipped
    assert migration.schema_without_auto_keyterms(shipped) is None
    edited = copy.deepcopy(_SAARAS_V4_SCHEMA)
    edited[KEYTERMS_AUTO_SETTING]["label"] = "Operator label"
    after = migration.schema_without_auto_keyterms(edited)
    assert KEYTERMS_AUTO_SETTING in after and KEYTERMS_AUTO_SCOPE_SETTING not in after


class TestValidatorWithTheCatalogSchema:
    BASE = {"mode": "transcribe", "vad_signals": True}

    def test_the_switch_is_accepted_where_the_catalog_does_not_list_it(self, migration):
        # The first defect (2026-12-25): this answered "unknown parameter
        # 'keyterms_auto'" on every database, and a bot that carried the
        # switch could not save its voice settings.
        assert validate_stt_settings(
            _shipped_before(migration), {**self.BASE, KEYTERMS_AUTO_SETTING: False}) == []

    @pytest.mark.parametrize("settings", [
        {KEYTERMS_AUTO_SETTING: False},
        {KEYTERMS_AUTO_SETTING: True},
        {KEYTERMS_AUTO_SETTING: True, KEYTERMS_AUTO_SCOPE_SETTING: "names"},
        {KEYTERMS_AUTO_SETTING: True, KEYTERMS_AUTO_YES_NO_SETTING: True},
        {KEYTERMS_AUTO_SETTING: False, KEYTERMS_SETTING: ["Pristyn Care", "piles"]},
        {},
    ])
    def test_with_the_keys_every_valid_choice_is_accepted(self, migration, settings):
        schema = migration.schema_with_auto_keyterms(_shipped_before(migration))
        assert validate_stt_settings(schema, {**self.BASE, **settings}) == []

    @pytest.mark.parametrize("settings, fragment", [
        ({KEYTERMS_AUTO_SETTING: "off"}, "'keyterms_auto' must be true or false"),
        ({KEYTERMS_AUTO_SETTING: 0}, "'keyterms_auto' must be true or false"),
        ({KEYTERMS_AUTO_YES_NO_SETTING: "yes"}, "'keyterms_auto_yes_no' must be true or false"),
        ({KEYTERMS_AUTO_SCOPE_SETTING: "everything"}, "'keyterms_auto_scope' must be one of vocabulary, names"),
    ])
    def test_a_wrong_value_is_still_refused(self, migration, settings, fragment):
        schema = migration.schema_with_auto_keyterms(_shipped_before(migration))
        errors = validate_stt_settings(schema, {**self.BASE, **settings})
        assert len(errors) == 1 and fragment in errors[0], errors

    @pytest.mark.parametrize("settings", [
        {KEYTERMS_AUTO_SETTING: False},
        {KEYTERMS_AUTO_SETTING: True, KEYTERMS_AUTO_SCOPE_SETTING: "names",
         KEYTERMS_AUTO_YES_NO_SETTING: False},
        {KEYTERMS_AUTO_SETTING: None},
    ])
    def test_a_model_without_key_terms_keeps_the_bots_switches(self, settings):
        # The second defect: saaras:v3 refused the switch, so a bot saved on
        # v3 lost its "off" and was back on the automatic list on v4.
        assert validate_stt_settings(_SAARAS_V3_SCHEMA, {**self.BASE, **settings}) == []
        assert validate_stt_settings({}, settings) == []

    def test_a_wrong_value_is_refused_on_every_model(self):
        for schema in (_SAARAS_V3_SCHEMA, _SAARAS_V4_SCHEMA, {}):
            errors = validate_stt_settings(schema, {KEYTERMS_AUTO_SETTING: "off"})
            assert errors == ["STT: 'keyterms_auto' must be true or false."]

    def test_the_own_list_stays_a_parameter_of_the_model(self):
        # Only the switches are the bot's. The list itself is sent to the
        # recognizer and exists for a key-term model alone.
        errors = validate_stt_settings(
            _SAARAS_V3_SCHEMA, {**self.BASE, KEYTERMS_SETTING: ["Zepto"]})
        assert errors == ["STT: unknown parameter 'keyterms'."]

    def test_other_unknown_parameters_are_still_refused(self):
        errors = validate_stt_settings(_SAARAS_V4_SCHEMA, {**self.BASE, "keyterms_automatic": False})
        assert errors == ["STT: unknown parameter 'keyterms_automatic'."]


class TestTheBotsSwitchesSurviveASave:
    STORED = {"mode": "transcribe", KEYTERMS_AUTO_SETTING: False, KEYTERMS_AUTO_SCOPE_SETTING: "names"}

    def test_switch_names_match_the_runtime(self):
        assert set(AUTO_KEYTERM_SETTINGS) == set(_SWITCHES)

    def test_a_save_that_does_not_mention_them_keeps_them(self):
        # Another model's parameters, an older page, a script.
        assert carry_auto_keyterm_settings({"mode": "verbatim"}, self.STORED) == {
            "mode": "verbatim", KEYTERMS_AUTO_SETTING: False, KEYTERMS_AUTO_SCOPE_SETTING: "names",
        }

    def test_a_value_that_is_sent_wins(self):
        assert carry_auto_keyterm_settings(
            {"mode": "transcribe", KEYTERMS_AUTO_SETTING: True}, self.STORED,
        ) == {"mode": "transcribe", KEYTERMS_AUTO_SETTING: True, KEYTERMS_AUTO_SCOPE_SETTING: "names"}

    def test_null_forgets_the_choice(self):
        assert carry_auto_keyterm_settings(
            {"mode": "transcribe", KEYTERMS_AUTO_SETTING: None}, self.STORED,
        ) == {"mode": "transcribe", KEYTERMS_AUTO_SCOPE_SETTING: "names"}

    @pytest.mark.parametrize("stored", [None, {}, {"mode": "transcribe"}, "not a dict"])
    def test_a_bot_that_never_chose_gets_nothing_written(self, stored):
        # An existing bot keeps having no stored choice: for it the runtime
        # keeps the automatic list on, as before.
        assert carry_auto_keyterm_settings({"mode": "transcribe"}, stored) == {"mode": "transcribe"}

    def test_nothing_else_is_carried_and_inputs_are_not_changed(self):
        incoming = {"mode": "transcribe"}
        stored = {**self.STORED, KEYTERMS_SETTING: ["Zepto"], "vad_signals": False}
        out = carry_auto_keyterm_settings(incoming, stored)
        assert KEYTERMS_SETTING not in out and "vad_signals" not in out
        assert incoming == {"mode": "transcribe"}

    def test_problems_reads_null_as_not_chosen(self):
        assert auto_keyterm_setting_problems({KEYTERMS_AUTO_SETTING: None}) == []
        assert auto_keyterm_setting_problems(None) == []


def test_a_new_bot_starts_with_the_automatic_list_off():
    settings = new_bot_stt_settings()
    assert settings == {KEYTERMS_AUTO_SETTING: False}
    # Valid for any model the bot is given later, and a fresh dict each time.
    assert validate_stt_settings(_SAARAS_V3_SCHEMA, settings) == []
    assert new_bot_stt_settings() is not settings
