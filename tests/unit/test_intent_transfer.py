"""Intent phrases by language and the import / export file logic
(backend/core/intent_transfer.py): pure functions, plus the helpers that keep
working on a database where the ``samples_by_language`` column is missing."""

import json

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

import shared.db.schema_features as features
from backend.core import intent_transfer as it
from shared.models import Intent

LANGUAGES = {"hi-IN", "en-IN", "ta-IN", "te-IN", "kn-IN", "ml-IN", "gu-IN"}


def catalog(**extra) -> it.ReferenceCatalog:
    base = dict(
        bot_id="bot_b",
        workflows=[
            {"id": "wf_a1", "name": "Billing journey", "botId": "bot_a"},
            {"id": "wf_b1", "name": "Billing journey", "botId": "bot_b"},
            {"id": "wf_b2", "name": "Address update", "botId": "bot_b"},
        ],
        api_connections=[
            {"id": "api_shared", "name": "CRM lookup", "botId": None},
            {"id": "api_b", "name": "Fetch invoice", "botId": "bot_b"},
        ],
        knowledge_bases=[
            {"id": "ks_t", "name": "Handbook", "botId": None, "scope": "tenant"},
            {"id": "ks_b", "name": "Billing FAQ", "botId": "bot_b", "scope": "bot"},
        ],
        entity_names={"invoice_number", "city"},
        language_codes=set(LANGUAGES),
    )
    base.update(extra)
    return it.ReferenceCatalog(**base)


def api_intent(**extra) -> dict:
    """An intent as the API serializes it."""
    base = {
        "id": "in_source", "botId": "bot_b", "name": "Address rejected",
        "code": "address_rejected", "category": "Workflow answers",
        "description": "Caller says the address is wrong",
        "samples": ["no that is wrong", "नहीं, यह पता गलत है", "இல்லை, இந்த முகவரி தவறு", "galat hai"],
        "samplesByLanguage": {
            "en-IN": ["no that is wrong"],
            "hi-IN": ["नहीं, यह पता गलत है"],
            "ta-IN": ["இல்லை, இந்த முகவரி தவறு"],
            "und": ["galat hai"],
        },
        "languages": ["en-IN", "hi-IN", "ta-IN"],
        "confidenceThreshold": 0.65, "route": "workflow:wf_b2",
        "workflowId": "wf_b2", "apiConnectionId": "api_shared", "kbIds": ["ks_b", "ks_t"],
        "entities": ["city"], "optionalEntities": ["invoice_number"], "priority": 20,
        "fallbackBehavior": "clarify", "handoffEnabled": True, "status": "active",
    }
    base.update(extra)
    return base


def plan_one(entry_or_parsed, existing=(), duplicates="skip", cat=None):
    parsed = entry_or_parsed
    if isinstance(entry_or_parsed, dict):
        parsed = it.parse_file("json", json.dumps({"intents": [entry_or_parsed]}))
    return it.plan_import(parsed, list(existing), cat or catalog(), duplicates)[0]


# ── phrases by language ──────────────────────────────────────────────────────


class TestSamplesByLanguage:
    def test_clean_strips_drops_empties_and_empty_languages(self):
        cleaned = it.clean_samples_by_language(
            {"hi-IN": ["  हाँ जी  ", "", "   "], "ta-IN": [], "UND": ["ok"]})
        assert cleaned == {"hi-IN": ["हाँ जी"], "und": ["ok"]}

    def test_duplicate_across_languages_is_rejected(self):
        with pytest.raises(it.SamplesError) as error:
            it.clean_samples_by_language({"en-IN": ["Check my balance"], "hi-IN": ["check  my BALANCE"]})
        assert error.value.phrase == "check  my BALANCE"
        assert "Duplicate training phrase" in error.value.message

    @pytest.mark.parametrize("raw", [["a"], {"en-IN": "a"}, {"en-IN": [1]}, {"": ["a"]},
                                     {"x" * 16: ["a"]}])
    def test_wrong_shapes_are_rejected(self, raw):
        with pytest.raises(it.SamplesError):
            it.clean_samples_by_language(raw)

    def test_flatten_is_the_union_in_language_then_phrase_order(self):
        assert it.flatten_samples({"hi-IN": ["a", "b"], "en-IN": ["c", "A"], "und": ["d"]}) == [
            "a", "b", "c", "d"]

    def test_reconcile_removes_missing_and_puts_new_under_und(self):
        stored = {"hi-IN": ["haan", "ji haan"], "ta-IN": ["aamaa"]}
        result = it.reconcile_samples_by_language(stored, ["ji haan", "yes", "aamaa", "sure"])
        assert result == {"hi-IN": ["ji haan"], "ta-IN": ["aamaa"], "und": ["yes", "sure"]}
        assert list(result) == ["hi-IN", "und", "ta-IN"]

    def test_language_order_follows_samples_not_the_stored_key_order(self):
        # MySQL returns the keys of a JSON object sorted, not as written.
        stored = {"und": ["ok"], "en-IN": ["yes"], "hi-IN": ["haan", "ji"], "ta-IN": ["aamaa"]}
        samples = ["aamaa", "haan", "ji", "yes", "ok"]
        result = it.reconcile_samples_by_language(stored, samples)
        assert list(result) == ["ta-IN", "hi-IN", "en-IN", "und"]
        assert it.flatten_samples(result) == samples

    def test_reconcile_without_a_map_is_all_unassigned(self):
        assert it.reconcile_samples_by_language(None, ["a", "b"]) == {"und": ["a", "b"]}
        assert it.reconcile_samples_by_language({}, []) == {}

    def test_merge_languages_keeps_existing_and_adds_real_languages(self):
        assert it.merge_languages(["en-IN"], {"und": ["x"], "ta-IN": ["y"], "en-IN": ["z"]}) == [
            "en-IN", "ta-IN"]


# ── export / parse round trips ───────────────────────────────────────────────


class TestExport:
    def test_entry_carries_references_by_id_and_name(self):
        entry = it.export_entry(api_intent(), catalog())
        assert entry["workflow"] == {"id": "wf_b2", "name": "Address update"}
        assert entry["routeWorkflow"] == {"id": "wf_b2", "name": "Address update"}
        assert entry["apiConnection"] == {"id": "api_shared", "name": "CRM lookup"}
        assert entry["knowledgeBases"] == [
            {"id": "ks_b", "name": "Billing FAQ"}, {"id": "ks_t", "name": "Handbook"}]
        assert "id" not in entry and "botId" not in entry

    def test_legacy_intent_exports_unassigned_phrases(self):
        intent = api_intent()
        del intent["samplesByLanguage"]
        assert it.export_entry(intent, catalog())["samplesByLanguage"] == {"und": intent["samples"]}

    def test_slug_route_has_no_route_workflow(self):
        entry = it.export_entry(api_intent(route="workflow:billing_journey", workflowId=None), catalog())
        assert entry["route"] == "workflow:billing_journey"
        assert entry["workflow"] is None and entry["routeWorkflow"] is None

    def test_package_header(self):
        package = it.build_package("bot_b", "Bot B", [])
        assert package["format"] == "echosphere.intents" and package["version"] == 1
        assert package["bot"] == {"id": "bot_b", "name": "Bot B"}
        assert package["exportedAt"].endswith("Z")

    def test_template_imports_cleanly_and_is_multilingual(self):
        entries = it.template_entries()
        assert 2 <= len(entries) <= 3
        assert any(entry["route"] == "answer" for entry in entries)
        covered = {language for entry in entries for language in entry["samplesByLanguage"]}
        assert covered == LANGUAGES
        for text in (json.dumps(it.build_package("b", "B", entries)), it.to_csv(entries)):
            fmt = "json" if text.startswith("{") else "csv"
            plan = it.plan_import(it.parse_file(fmt, text), [], catalog())
            assert [p.action for p in plan] == ["create"] * len(entries)
            assert not any(p.errors or p.warnings for p in plan)


def _written(planned: it.PlannedIntent) -> dict:
    return dict(planned.values)


class TestRoundTrip:
    def _expected(self) -> dict:
        intent = api_intent()
        return {
            "name": intent["name"], "code": intent["code"], "category": intent["category"],
            "description": intent["description"],
            "samples_by_language": intent["samplesByLanguage"], "samples": intent["samples"],
            "languages": intent["languages"], "confidence_threshold": 0.65,
            "route": "workflow:wf_b2", "workflow_id": "wf_b2",
            "api_connection_id": "api_shared", "kb_ids": ["ks_b", "ks_t"],
            "entities": ["city"], "optional_entities": ["invoice_number"], "priority": 20,
            "fallback_behavior": "clarify", "handoff_enabled": True, "status": "active",
        }

    def test_json_round_trip_loses_nothing(self):
        package = it.build_package("bot_b", "B", [it.export_entry(api_intent(), catalog())])
        planned = plan_one(it.parse_file("json", json.dumps(package, ensure_ascii=False)))
        assert planned.action == "create" and not planned.errors and not planned.warnings
        assert _written(planned) == self._expected()

    def test_csv_round_trip_loses_nothing(self):
        text = it.to_csv([it.export_entry(api_intent(), catalog())], catalog())
        planned = plan_one(it.parse_file("csv", "\ufeff" + text))
        assert planned.action == "create" and not planned.errors and not planned.warnings
        assert _written(planned) == self._expected()

    def test_csv_and_json_agree_for_awkward_text(self):
        intent = api_intent(
            description='Says "no", then a new\naddress; a,b',
            samples=["=cmd()", "-5 days", "@home", "'quoted", "a,b \"c\"", "line one\nline two"],
            samplesByLanguage={"und": ["=cmd()", "-5 days", "@home", "'quoted", "a,b \"c\"",
                                       "line one\nline two"]},
            languages=[], kbIds=[], route="", workflowId=None, apiConnectionId=None,
            fallbackBehavior="", handoffEnabled=False, status="disabled", category="",
        )
        entry = it.export_entry(intent, catalog())
        from_json = plan_one(it.parse_file("json", json.dumps({"intents": [entry]})))
        text = it.to_csv([entry], catalog())
        assert "'=cmd()" in text and "'-5 days" in text and "''quoted" in text
        from_csv = plan_one(it.parse_file("csv", text))
        assert from_csv.values["samples"] == intent["samples"]
        assert from_csv.values["description"] == intent["description"]
        assert _written(from_csv) == _written(from_json)

    def test_csv_intent_without_phrases_is_one_row(self):
        entry = it.export_entry(api_intent(samples=[], samplesByLanguage={}), catalog())
        text = it.to_csv([entry], catalog())
        assert len(text.strip().splitlines()) == 2
        planned = plan_one(it.parse_file("csv", text))
        assert planned.values["samples"] == [] and planned.values["samples_by_language"] == {}
        assert planned.values["status"] == "active"

    def test_csv_writes_a_name_only_when_it_identifies_the_record(self):
        mine = it.export_entry(api_intent(), catalog())
        row = it.to_csv([mine], catalog()).splitlines()[1]
        assert "Address update" in row and "CRM lookup" in row and "Billing FAQ|Handbook" in row
        twins = catalog(workflows=[
            {"id": "wf_b2", "name": "Address update", "botId": "bot_b"},
            {"id": "wf_b3", "name": "Address update", "botId": "bot_b"},
        ])
        row = it.to_csv([it.export_entry(api_intent(), twins)], twins).splitlines()[1]
        assert "wf_b2" in row.split("workflow:wf_b2", 1)[1]


# ── parsing ──────────────────────────────────────────────────────────────────


class TestParse:
    def test_json_accepts_api_envelope_bare_list_and_flat_samples(self):
        body = {"success": True, "data": {"format": "echosphere.intents", "version": 1,
                                          "intents": [{"name": "A", "samples": ["x", "y"]}]}}
        parsed = it.parse_file("json", json.dumps(body))
        assert parsed.intents[0].fields["samplesByLanguage"] == {"und": ["x", "y"]}
        assert len(it.parse_file("json", json.dumps([{"name": "A"}])).intents) == 1

    @pytest.mark.parametrize("content, text", [
        ("{not json", "not valid JSON"),
        ('{"format": "echosphere.bot.export", "intents": []}', "not an intents file"),
        ('{"hello": 1}', "not an intents file"),
        ('{"format": "echosphere.intents", "version": 2, "intents": []}', "version 2"),
        ("   ", "empty"),
    ])
    def test_unusable_json_is_a_file_error(self, content, text):
        with pytest.raises(it.IntentFileError) as error:
            it.parse_file("json", content)
        assert text in error.value.message and error.value.status_code == 422

    def test_field_limits_match_the_api(self):
        item = it.parse_file("json", json.dumps({"intents": [{
            "name": "n" * 101, "code": "c" * 81, "category": "g" * 81,
            "description": "d" * 501, "route": "r" * 201, "confidenceThreshold": 1.5,
            "priority": 1001, "fallbackBehavior": "shout", "handoffEnabled": "yes",
            "status": "live", "entities": "city",
            "samplesByLanguage": {"en-IN": ["same", "Same "]},
        }]})).intents[0]
        assert {error["field"] for error in item.errors} == {
            "name", "code", "category", "description", "route", "confidenceThreshold",
            "priority", "fallbackBehavior", "handoffEnabled", "status", "entities",
            "samplesByLanguage"}

    def test_too_large_file_is_413(self):
        with pytest.raises(it.IntentFileError) as error:
            it.parse_file("csv", "code,name\n" + "x" * (it.MAX_FILE_BYTES + 1))
        assert error.value.status_code == 413 and "2 MB" in error.value.message

    def test_too_many_intents_and_phrases(self, monkeypatch):
        monkeypatch.setattr(it, "MAX_INTENTS", 2)
        with pytest.raises(it.IntentFileError) as error:
            it.parse_file("json", json.dumps({"intents": [{"name": f"i{n}"} for n in range(3)]}))
        assert "at most 2" in error.value.message and error.value.status_code == 422
        with pytest.raises(it.IntentFileError):
            it.parse_file("csv", "code,name\na,A\nb,B\nc,C\n")
        monkeypatch.setattr(it, "MAX_PHRASES", 2)
        with pytest.raises(it.IntentFileError) as error:
            it.parse_file("csv", "code,name,language,sample\na,A,en-IN,x\na,A,en-IN,y\na,A,hi-IN,z\n")
        assert "training phrases" in error.value.message

    def test_csv_groups_rows_by_code_and_warns_on_conflicts(self):
        text = (
            "Code;Name;Language;Sample;Priority;Handoff Enabled;Notes\n"
            "yes;Affirm;hi-IN;हाँ जी;5;TRUE;x\n"
            "YES;Affirm;;theek hai;;;\n"
            "yes;Affirmation;ta-IN;ஆமாம்;7;;\n"
            "\n"
            "no;Deny;en-IN;no;;;\n"
        )
        parsed = it.parse_file("csv", "\ufeff" + text)
        assert parsed.warnings == ["Ignored unknown column(s): Notes."]
        yes, no = parsed.intents
        assert yes.line == 2 and no.line == 6
        assert yes.fields["samplesByLanguage"] == {
            "hi-IN": ["हाँ जी"], "und": ["theek hai"], "ta-IN": ["ஆமாம்"]}
        assert yes.fields["priority"] == 5 and yes.fields["handoffEnabled"] is True
        assert yes.fields["name"] == "Affirm"
        assert {warning["field"] for warning in yes.warnings} == {"name", "priority"}
        assert "category" not in yes.fields and "route" not in yes.fields

    def test_csv_bad_cells_and_orphan_rows(self):
        text = (
            "code,name,sample,confidence_threshold,priority,handoff_enabled\n"
            "a,A,x,high,1.5,maybe\n"
            ",,lonely phrase,,,\n"
        )
        first, orphan = it.parse_file("csv", text).intents
        assert {error["field"] for error in first.errors} == {
            "confidenceThreshold", "priority", "handoffEnabled"}
        assert "Line 3 has neither a code nor a name" in orphan.errors[0]["message"]

    def test_csv_without_key_columns_is_a_file_error(self):
        with pytest.raises(it.IntentFileError) as error:
            it.parse_file("csv", "phrase,lang\nhello,en\n")
        assert "no 'code' or 'name' column" in error.value.message


# ── planning ─────────────────────────────────────────────────────────────────


EXISTING = [
    {"id": "in_1", "code": "address_rejected", "name": "Address rejected", "isDeleted": False,
     "samples": ["old phrase", "no that is wrong"], "languages": ["mr-IN"]},
    {"id": "in_2", "code": "greeting", "name": "Greeting", "isDeleted": False,
     "samples": [], "languages": []},
    {"id": "in_3", "code": "old_one", "name": "Retired", "isDeleted": True,
     "samples": [], "languages": []},
]


class TestPlan:
    def test_existing_is_skipped_by_default(self):
        planned = plan_one({"code": "ADDRESS_REJECTED", "name": "Something else"}, EXISTING)
        assert planned.action == "skip" and planned.existing["id"] == "in_1"
        assert "already exists" in planned.reason and planned.values == {}

    def test_match_by_name_when_code_is_new(self):
        planned = plan_one({"code": "greet", "name": "greeting"}, EXISTING, "update")
        assert planned.action == "update" and planned.existing["id"] == "in_2"
        assert "code" not in planned.values and "name" in planned.values
        assert "existing code 'greeting' is kept" in planned.warnings[0]["message"]

    def test_update_replaces_listed_fields_only_and_never_the_code(self):
        planned = plan_one(
            {"code": "address_rejected", "description": "new",
             "samplesByLanguage": {"gu-IN": ["ના, આ સરનામું ખોટું છે"], "en-IN": ["no that is wrong"]}},
            EXISTING, "update")
        assert planned.action == "update"
        assert set(planned.values) == {"description", "samples_by_language", "samples", "languages"}
        assert planned.values["languages"] == ["mr-IN", "gu-IN", "en-IN"]
        assert "1 existing training phrase(s)" in planned.warnings[0]["message"]

    def test_update_cannot_rename_onto_another_intent(self):
        planned = plan_one({"code": "address_rejected", "name": "Greeting"}, EXISTING, "update")
        assert planned.action == "error"
        assert "another intent of this bot already has that name" in planned.errors[0]["message"]
        planned = plan_one({"code": "address_rejected", "name": "Retired"}, EXISTING, "update")
        assert "an archived intent" in planned.errors[0]["message"]

    def test_create_derives_code_and_status(self):
        planned = plan_one({"name": "Talk to agent!", "samplesByLanguage": {"en-IN": ["a", "b"]}}, EXISTING)
        assert planned.action == "create"
        assert planned.values["code"] == "talk_to_agent"
        assert planned.values["status"] == "needs_samples"
        assert planned.values["languages"] == ["en-IN"]
        assert planned.values["confidence_threshold"] == 0.7 and planned.values["priority"] == 100
        kept = plan_one({"name": "Short", "status": "active", "samples": ["a"]}, EXISTING)
        assert kept.values["status"] == "active"

    def test_create_restores_an_archived_intent_of_that_name(self):
        planned = plan_one({"name": "Retired", "code": "retired"}, EXISTING)
        assert planned.action == "create" and planned.restore_id == "in_3"
        assert "is restored" in planned.warnings[0]["message"]

    def test_derived_code_clash_needs_an_explicit_code(self):
        planned = plan_one({"name": "Greeting!!"}, EXISTING)
        assert planned.action == "error" and planned.errors[0]["field"] == "code"

    def test_duplicates_inside_the_file_fail_the_later_entry(self):
        parsed = it.parse_file("json", json.dumps({"intents": [
            {"code": "a", "name": "Alpha"}, {"code": "A", "name": "Other"},
            {"code": "b", "name": "alpha"}, {"name": "Greeting"}, {"code": "greeting"},
        ]}))
        plan = it.plan_import(parsed, EXISTING, catalog(), "update")
        assert [p.action for p in plan] == ["create", "error", "error", "update", "error"]
        assert "Entry 1 of this file has the same code" in plan[1].errors[0]["message"]
        assert "Entry 1 of this file has the same name" in plan[2].errors[0]["message"]
        assert "Entry 4 of this file already targets" in plan[4].errors[0]["message"]

    def test_missing_code_and_name(self):
        assert plan_one({"description": "x"}).errors[0]["message"] == "A code or a name is required."

    def test_unknown_language_is_a_warning_not_an_error(self):
        planned = plan_one({"name": "A", "languages": ["xx-XX"],
                            "samplesByLanguage": {"zz-ZZ": ["a"], "und": ["b"]}})
        assert planned.action == "create"
        assert [warning["field"] for warning in planned.warnings] == ["samplesByLanguage", "languages"]

    def test_unknown_entities_are_an_error(self):
        planned = plan_one({"name": "A", "entities": ["city", "ghost"], "optionalEntities": ["phantom"]})
        assert planned.action == "error"
        assert planned.errors[0] == {
            "field": "entities", "message": "Unknown entities: ghost, phantom. Create them first."}


class TestReferences:
    def test_resolves_by_id_then_by_name_in_the_target_bot(self):
        planned = plan_one({"name": "A", "workflow": {"id": "wf_gone", "name": "Address update"},
                            "apiConnection": "Fetch invoice",
                            "knowledgeBases": [{"id": "ks_t"}, "Billing FAQ"]})
        assert planned.action == "create" and not planned.warnings
        assert planned.values["workflow_id"] == "wf_b2"
        assert planned.values["api_connection_id"] == "api_b"
        assert planned.values["kb_ids"] == ["ks_t", "ks_b"]

    def test_unresolvable_reference_names_what_is_missing(self):
        planned = plan_one({"name": "A", "workflow": {"id": "wf_x", "name": "Refund journey"},
                            "apiConnection": {"id": "api_x"}, "knowledgeBases": ["Nope"]})
        assert planned.action == "error" and planned.values == {}
        messages = {error["field"]: error["message"] for error in planned.errors}
        assert messages["workflow"] == "Workflow 'Refund journey' was not found in this workspace."
        assert "api_x" in messages["apiConnection"] and "Nope" in messages["knowledgeBases"]

    def test_another_bots_workflow_is_swapped_for_this_bots_twin(self):
        planned = plan_one({"name": "A", "route": "workflow:wf_a1",
                            "workflow": {"id": "wf_a1", "name": "Billing journey"},
                            "routeWorkflow": {"id": "wf_a1", "name": "Billing journey"}})
        assert planned.action == "create"
        assert planned.values["workflow_id"] == "wf_b1"
        assert planned.values["route"] == "workflow:wf_b1"
        assert all("belongs to another bot" in warning["message"] for warning in planned.warnings)

    def test_another_bots_workflow_without_a_twin_is_kept_with_a_warning(self):
        cat = catalog(workflows=[{"id": "wf_a9", "name": "Only in A", "botId": "bot_a"}])
        planned = plan_one({"name": "A", "workflow": {"id": "wf_a9", "name": "Only in A"}}, cat=cat)
        assert planned.action == "create" and planned.values["workflow_id"] == "wf_a9"
        assert "may not find it" in planned.warnings[0]["message"]

    def test_ambiguous_name_is_an_error(self):
        cat = catalog(workflows=[{"id": "wf_1", "name": "Twin", "botId": "bot_b"},
                                 {"id": "wf_2", "name": "Twin", "botId": "bot_b"}])
        planned = plan_one({"name": "A", "workflow": "Twin"}, cat=cat)
        assert planned.action == "error" and "ambiguous" in planned.errors[0]["message"]

    def test_route_follows_the_workflow_reference_without_route_workflow(self):
        planned = plan_one({"name": "A", "route": "workflow:wf_old",
                            "workflow": {"id": "wf_old", "name": "Address update"}})
        assert planned.values["route"] == "workflow:wf_b2"

    def test_id_route_to_another_bots_workflow_follows_this_bots_twin(self):
        planned = plan_one({"name": "A", "route": "workflow:wf_a1", "workflow": "Billing journey"})
        assert planned.values["workflow_id"] == "wf_b1"
        assert planned.values["route"] == "workflow:wf_b1"
        assert "belongs to another bot" in planned.warnings[0]["message"]
        own = plan_one({"name": "A", "route": "workflow:wf_b2"})
        assert own.values["route"] == "workflow:wf_b2" and not own.warnings

    def test_slug_and_plain_routes_are_kept_as_written(self):
        for route in ("workflow:address_update", "workflow:Address update", "handoff", "answer", ""):
            planned = plan_one({"name": "A", "route": route})
            assert planned.values["route"] == route and not planned.warnings, route
        planned = plan_one({"name": "A", "route": "workflow:built_in_flow"})
        assert planned.action == "create" and planned.values["route"] == "workflow:built_in_flow"
        assert "does not match a saved workflow" in planned.warnings[0]["message"]

    def test_clearing_references(self):
        planned = plan_one({"code": "address_rejected", "workflow": None, "apiConnection": "",
                            "knowledgeBases": []}, EXISTING, "update")
        assert planned.values == {"workflow_id": None, "api_connection_id": None, "kb_ids": []}


class TestPreview:
    def test_totals_and_rows(self):
        parsed = it.parse_file("json", json.dumps({"intents": [
            {"name": "New", "samplesByLanguage": {"hi-IN": ["a", "b"], "ta-IN": ["c"]}},
            {"code": "greeting"}, {"name": "Bad", "priority": -1},
        ]}))
        preview = it.describe_plan(parsed, it.plan_import(parsed, EXISTING, catalog()), "skip")
        assert preview["totals"] == {"intents": 3, "phrases": 3, "create": 1, "update": 0,
                                     "skip": 1, "error": 1, "warnings": 0}
        new, skipped, bad = preview["items"]
        assert new["phrasesByLanguage"] == {"hi-IN": 2, "ta-IN": 1} and new["phraseCount"] == 3
        assert new["intent"]["samplesByLanguage"] == {"hi-IN": ["a", "b"], "ta-IN": ["c"]}
        assert skipped["action"] == "skip" and skipped["existing"]["id"] == "in_2"
        assert skipped["name"] == "Greeting"
        assert bad["action"] == "error" and bad["errors"][0]["field"] == "priority"


# ── a database where the column does not exist yet ───────────────────────────


@pytest.fixture()
def plane_without_column(monkeypatch):
    """SQLite control plane whose ``intents`` table predates the migration."""
    import shared.db.mysql as mysql
    from shared.models.base import Base

    engine = sa.create_engine("sqlite://", connect_args={"check_same_thread": False},
                              poolclass=sa.pool.StaticPool)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(sa.text("ALTER TABLE intents DROP COLUMN samples_by_language"))
    maker = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(mysql, "get_engine", lambda: engine)
    monkeypatch.setattr(mysql, "get_sessionmaker", lambda: maker)
    monkeypatch.setattr(features, "get_engine", lambda: engine)
    features.reset()
    yield maker
    features.reset()


def _legacy_intent(**extra) -> Intent:
    values = dict(id="in_old", tenant_id="tn_p", bot_id="bot_p", name="Old", code="old",
                  samples=["haan", "yes"], languages=["hi-IN"], version=1)
    values.update(extra)
    return Intent(**values)


class TestMissingColumn:
    def test_reads_like_a_legacy_row_and_writes_samples_only(self, plane_without_column):
        from backend.serializers import serialize_intent

        assert it.samples_by_language_available() is False
        assert it.intent_load_options() == []
        with plane_without_column() as session:
            session.add(_legacy_intent(**it.sample_columns(["haan", "yes"], {"hi-IN": ["haan", "yes"]})))
            session.commit()
        with plane_without_column() as session:
            row = session.scalars(sa.select(Intent)).one()
            assert it.read_samples_by_language(row) == {"und": ["haan", "yes"]}
            assert it.stored_samples_by_language(row) is None
            assert serialize_intent(row)["samplesByLanguage"] == {"und": ["haan", "yes"]}
            it.write_samples(row, ["haan"], {"hi-IN": ["haan"]})
            session.commit()
        with plane_without_column() as session:
            assert session.scalars(sa.select(Intent)).one().samples == ["haan"]

    def test_clone_and_transfer_skip_the_column(self, plane_without_column):
        from backend.core.bot_clone import clone_row
        from backend.core.tenant_transfer import _coerce_values, dump_row

        with plane_without_column() as session:
            session.add(_legacy_intent())
            session.commit()
        with plane_without_column() as session:
            row = session.scalars(sa.select(Intent)).one()
            dumped = dump_row(row)
            assert "samples_by_language" not in dumped and dumped["samples"] == ["haan", "yes"]
            session.add(clone_row(Intent, row, id="in_copy", name="Copy"))
            values = _coerce_values(Intent, {**dumped, "id": "in_new", "name": "Imported",
                                             "samples_by_language": {"hi-IN": ["haan", "yes"]}})
            assert "samples_by_language" not in values
            session.add(Intent(id="in_new", **{k: v for k, v in values.items() if k != "id"}))
            session.commit()
            assert session.scalar(sa.select(sa.func.count()).select_from(Intent)) == 3


class TestTransferValues:
    def test_package_map_follows_package_samples(self, monkeypatch):
        monkeypatch.setattr(features, "column_exists", lambda table, column: True)
        aligned = it.align_transfer_values(Intent, {"samples": ["a", "b"]})
        assert aligned == {"samples": ["a", "b"], "samples_by_language": None}
        same = {"samples": ["a", "b"], "samples_by_language": {"hi-IN": ["a"], "und": ["b"]}}
        assert it.align_transfer_values(Intent, dict(same)) == same
        drifted = it.align_transfer_values(
            Intent, {"samples": ["b", "c"], "samples_by_language": {"hi-IN": ["a", "b"]}})
        assert drifted["samples_by_language"] == {"hi-IN": ["b"], "und": ["c"]}
        assert drifted["samples"] == ["b", "c"]
        mixed = it.align_transfer_values(
            Intent, {"samples": ["h1", "e1", "h2"],
                     "samples_by_language": {"en-IN": ["e1"], "hi-IN": ["h1", "h2"]}})
        assert mixed["samples"] == ["h1", "h2", "e1"]
        assert list(mixed["samples_by_language"]) == ["hi-IN", "en-IN"]
        assert it.align_transfer_values(object, {"samples": ["x"]}) == {"samples": ["x"]}

    def test_read_reconciles_a_drifted_map_without_writing(self, monkeypatch):
        monkeypatch.setattr(features, "column_exists", lambda table, column: True)
        row = Intent(id="in_x", samples=["b", "c"], samples_by_language={"hi-IN": ["a", "b"]})
        assert it.read_samples_by_language(row) == {"hi-IN": ["b"], "und": ["c"]}
        assert row.samples_by_language == {"hi-IN": ["a", "b"]}
        assert it.read_samples_by_language(Intent(id="in_y", samples=["a"])) == {"und": ["a"]}
        assert it.read_samples_by_language(Intent(id="in_z", samples=None)) == {}
