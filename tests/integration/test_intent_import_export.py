"""Intents: training phrases by language and import / export.

    POST/PATCH  samplesByLanguage ↔ samples invariant, legacy rows, answer route
    GET   /bots/{id}/intents/export?format=json|csv&ids=
    GET   /bots/{id}/intents/import/template?format=json|csv
    POST  /bots/{id}/intents/import/preview      (writes nothing)
    POST  /bots/{id}/intents/import              (skip | update)

Runs against the local MySQL with its own tenant, bots and references; every
row it creates is removed on teardown.
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

import shared.db.schema_features as features
from backend.core.security import create_access_token
from backend.main import app
from shared.db.mysql import get_engine, get_sessionmaker
from shared.ids import new_id
from shared.models import (
    ApiConnection,
    AuditLog,
    BotLanguage,
    EntityDef,
    Intent,
    KnowledgeSource,
    Role,
    Tenant,
    User,
    VoiceBot,
    VoiceBotReadiness,
    VoiceBotSetting,
    Workflow,
)

pytestmark = pytest.mark.integration

API = "/api/v1"

COMPARED = (
    "name", "code", "category", "description", "samples", "samplesByLanguage", "languages",
    "confidenceThreshold", "route", "entities", "optionalEntities", "workflowId",
    "apiConnectionId", "kbIds", "priority", "fallbackBehavior", "handoffEnabled", "status",
)

YES = {
    "hi-IN": ["हाँ जी, यही पता है", "bilkul sahi hai"],
    "en-IN": ["yes that is correct"],
    "ta-IN": ["ஆமாம், இதே முகவரி தான்"],
    "te-IN": ["అవును, ఇదే address"],
    "kn-IN": ["ಹೌದು, ಇದೇ ವಿಳಾಸ"],
    "ml-IN": ["അതെ, ഇതേ വിലാസം"],
    "gu-IN": ["હા, આ જ સરનામું છે"],
}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def _db():
    return get_sessionmaker()()


@pytest.fixture(scope="module")
def workspace():
    """One tenant with two bots that each own a workflow of the same name,
    shared references, and a second tenant for isolation checks."""
    suffix = uuid.uuid4().hex[:10]
    session = _db()
    tenant = Tenant(id=new_id("tn"), name=f"Intent IO {suffix}", code=f"iio_{suffix}",
                    domain=f"iio-{suffix}.example.test", status="active")
    other_tenant = Tenant(id=new_id("tn"), name=f"Intent IO Foreign {suffix}",
                          code=f"iiof_{suffix}", domain=f"iiof-{suffix}.example.test",
                          status="active")
    try:
        admin_role = session.execute(select(Role).where(Role.code == "tenant_admin")).scalar_one()
        session.add_all([tenant, other_tenant])
        session.flush()
        admin = User(id=new_id("usr"), email=f"iio.admin.{suffix}@example.test",
                     name="Intent Admin", password_hash="x", role_id=admin_role.id,
                     tenant_id=tenant.id, status="active")
        outsider = User(id=new_id("usr"), email=f"iio.other.{suffix}@example.test",
                        name="Other Admin", password_hash="x", role_id=admin_role.id,
                        tenant_id=other_tenant.id, status="active")
        session.add_all([admin, outsider])
        session.flush()

        bot_a = VoiceBot(id=new_id("bot"), tenant_id=tenant.id, name=f"Intent Source {suffix}",
                         status="draft", owner_user_id=admin.id)
        bot_b = VoiceBot(id=new_id("bot"), tenant_id=tenant.id, name=f"Intent Target {suffix}",
                         status="draft", owner_user_id=admin.id)
        foreign_bot = VoiceBot(id=new_id("bot"), tenant_id=other_tenant.id,
                               name=f"Intent Foreign {suffix}", status="draft")
        session.add_all([bot_a, bot_b, foreign_bot])
        session.flush()

        nodes = [{"id": "n1", "kind": "start", "label": "Call starts"},
                 {"id": "n2", "kind": "end", "label": "End call"}]
        edges = [{"id": "e1", "from": "n1", "to": "n2"}]
        wf_a = Workflow(id=new_id("wf"), tenant_id=tenant.id, bot_id=bot_a.id,
                        name="Address journey", version=1, status="draft",
                        nodes=nodes, edges=edges, issues=[])
        wf_b = Workflow(id=new_id("wf"), tenant_id=tenant.id, bot_id=bot_b.id,
                        name="Address journey", version=1, status="draft",
                        nodes=nodes, edges=edges, issues=[])
        foreign_wf = Workflow(id=new_id("wf"), tenant_id=other_tenant.id, bot_id=foreign_bot.id,
                              name="Foreign journey", version=1, status="draft",
                              nodes=nodes, edges=edges, issues=[])
        shared_api = ApiConnection(id=new_id("api"), tenant_id=tenant.id, bot_id=None,
                                   name=f"CRM lookup {suffix}", method="GET",
                                   url="https://crm.example.test/customer", status="healthy")
        tenant_kb = KnowledgeSource(id=new_id("ks"), tenant_id=tenant.id, bot_id=None,
                                    scope="tenant", type="document",
                                    name=f"Handbook {suffix}", status="indexed")
        entity = EntityDef(id=new_id("en"), tenant_id=tenant.id, name=f"pin_code_{suffix}",
                           kind="custom", data_type="text")
        legacy = Intent(id=new_id("in"), tenant_id=tenant.id, bot_id=bot_a.id,
                        name="Legacy greeting", code="legacy_greeting",
                        samples=["hello", "namaste", "vanakkam"], languages=["en-IN"],
                        route=f"workflow:{wf_a.id}", workflow_id=wf_a.id,
                        api_connection_id=shared_api.id, kb_ids=[tenant_kb.id],
                        entities=[entity.name], priority=10, status="active")
        session.add_all([wf_a, wf_b, foreign_wf, shared_api, tenant_kb, entity, legacy])
        session.commit()

        def bearer(user: User) -> dict:
            token = create_access_token(user_id=user.id, role="tenant_admin",
                                        tenant_id=user.tenant_id)
            return {"Authorization": f"Bearer {token}"}

        yield {
            "suffix": suffix, "tenant_id": tenant.id, "admin": bearer(admin),
            "outsider": bearer(outsider), "bot_a": bot_a.id, "bot_b": bot_b.id,
            "foreign_bot": foreign_bot.id, "wf_a": wf_a.id, "wf_b": wf_b.id,
            "foreign_wf": foreign_wf.id, "api": shared_api.id, "api_name": shared_api.name,
            "kb": tenant_kb.id, "kb_name": tenant_kb.name, "entity": entity.name,
            "legacy_id": legacy.id,
        }
    finally:
        tenant_ids = [tenant.id, other_tenant.id]
        session.rollback()
        bot_ids = session.scalars(
            select(VoiceBot.id).where(VoiceBot.tenant_id.in_(tenant_ids))).all()
        if bot_ids:
            session.execute(delete(BotLanguage).where(BotLanguage.bot_id.in_(bot_ids)))
            session.execute(delete(VoiceBotReadiness).where(VoiceBotReadiness.bot_id.in_(bot_ids)))
        for model in (Intent, EntityDef, ApiConnection, Workflow, KnowledgeSource,
                      VoiceBotSetting, AuditLog, VoiceBot, User):
            session.execute(delete(model).where(model.tenant_id.in_(tenant_ids)))
        session.execute(delete(Tenant).where(Tenant.id.in_(tenant_ids)))
        session.commit()
        session.close()


def _data(response, status=200):
    assert response.status_code == status, response.text
    return response.json()["data"]


def _create(client, ws, bot_key="bot_a", **body):
    return _data(client.post(f"{API}/bots/{ws[bot_key]}/intents", headers=ws["admin"], json=body), 201)


def _list(client, ws, bot_key="bot_a") -> dict[str, dict]:
    rows = _data(client.get(f"{API}/bots/{ws[bot_key]}/intents", headers=ws["admin"]))
    return {row["name"]: row for row in rows}


def _export(client, ws, bot_key="bot_a", fmt="json", ids=None):
    params = {"format": fmt, **({"ids": ",".join(ids)} if ids else {})}
    response = client.get(f"{API}/bots/{ws[bot_key]}/intents/export", headers=ws["admin"],
                          params=params)
    assert response.status_code == 200, response.text
    return response


def _import(client, ws, content, bot_key="bot_a", fmt="json", duplicates="skip", preview=False,
            status=200):
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    path = f"{API}/bots/{ws[bot_key]}/intents/import" + ("/preview" if preview else "")
    return _data(client.post(path, headers=ws["admin"],
                             json={"format": fmt, "content": content, "duplicates": duplicates}),
                 status)


def _column(intent_id: str):
    session = _db()
    try:
        return session.scalar(select(Intent.samples_by_language).where(Intent.id == intent_id))
    finally:
        session.close()


def _counts(ws) -> tuple[int, int]:
    session = _db()
    try:
        intents = session.scalar(select(func.count()).select_from(Intent).where(
            Intent.tenant_id == ws["tenant_id"]))
        audits = session.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.tenant_id == ws["tenant_id"]))
        return intents, audits
    finally:
        session.close()


# ── phrases by language through the CRUD API ─────────────────────────────────


class TestSamplesByLanguageApi:
    @pytest.fixture(scope="class")
    def intent(self, client, workspace):
        return _create(client, workspace, name="Address confirmed", samplesByLanguage=YES,
                       route="answer", category="Workflow answers")

    def test_create_with_map_recomputes_samples_and_languages(self, intent):
        assert intent["samplesByLanguage"] == YES
        assert list(intent["samplesByLanguage"]) == list(YES)
        assert intent["samples"] == [phrase for phrases in YES.values() for phrase in phrases]
        assert intent["languages"] == list(YES)
        assert intent["status"] == "active" and intent["code"] == "address_confirmed"
        assert _column(intent["id"]) == YES

    def test_answer_route_passes_through_and_survives_a_patch(self, client, workspace, intent):
        assert intent["route"] == "answer"
        patched = _data(client.patch(f"{API}/intents/{intent['id']}", headers=workspace["admin"],
                                     json={"description": "Caller confirms the address"}))
        assert patched["route"] == "answer" and patched["samplesByLanguage"] == YES

    def test_needs_samples_uses_the_total_count(self, client, workspace):
        few = _create(client, workspace, name="Two phrases",
                      samplesByLanguage={"hi-IN": ["ek"], "ta-IN": ["onru"]})
        assert few["status"] == "needs_samples"
        three = _create(client, workspace, name="Three phrases",
                        samplesByLanguage={"hi-IN": ["do"], "ta-IN": ["irandu"], "und": ["two"]})
        assert three["status"] == "active" and three["languages"] == ["hi-IN", "ta-IN"]

    def test_explicit_languages_stay_independent(self, client, workspace):
        created = _create(client, workspace, name="Explicit languages", languages=["mr-IN"],
                          samplesByLanguage={"hi-IN": ["a1", "a2", "a3"]})
        assert created["languages"] == ["mr-IN"]

    def test_duplicate_across_languages_is_422(self, client, workspace):
        response = client.post(
            f"{API}/bots/{workspace['bot_a']}/intents", headers=workspace["admin"],
            json={"name": "Dup across", "samplesByLanguage": {
                "en-IN": ["check my balance"], "hi-IN": ["Check  my   BALANCE"]}})
        assert response.status_code == 422
        body = response.json()
        assert "duplicate" in body["message"].lower()
        assert body["errors"][0]["field"] == "samplesByLanguage"

    def test_patch_with_map_is_the_source_of_truth(self, client, workspace, intent):
        new_map = {"hi-IN": ["हाँ जी, यही पता है"], "gu-IN": ["હા, આ જ સરનામું છે", "haa barabar"],
                   "bn-IN": ["হ্যাঁ, এটাই ঠিকানা"], "und": ["ok"]}
        patched = _data(client.patch(
            f"{API}/intents/{intent['id']}", headers=workspace["admin"],
            json={"samplesByLanguage": new_map, "samples": ["ignored"]}))
        assert patched["samplesByLanguage"] == new_map
        assert list(patched["samplesByLanguage"]) == list(new_map)
        assert patched["samples"] == ["हाँ जी, यही पता है", "હા, આ જ સરનામું છે", "haa barabar",
                                      "হ্যাঁ, এটাই ঠিকানা", "ok"]
        assert patched["languages"] == list(YES) + ["bn-IN"]
        assert patched["version"] > intent["version"]

    def test_patch_with_flat_list_reconciles_the_map(self, client, workspace, intent):
        patched = _data(client.patch(
            f"{API}/intents/{intent['id']}", headers=workspace["admin"],
            json={"samples": ["brand new", "haa barabar", "हाँ जी, यही पता है"]}))
        assert patched["samplesByLanguage"] == {
            "hi-IN": ["हाँ जी, यही पता है"], "gu-IN": ["haa barabar"], "und": ["brand new"]}
        assert patched["samples"] == ["brand new", "haa barabar", "हाँ जी, यही पता है"]
        assert list(patched["samplesByLanguage"]) == ["und", "gu-IN", "hi-IN"]
        assert _column(intent["id"]) == patched["samplesByLanguage"]
        listed = _list(client, workspace)["Address confirmed"]
        assert list(listed["samplesByLanguage"]) == ["und", "gu-IN", "hi-IN"]

    def test_legacy_row_reads_as_unassigned_and_is_not_rewritten(self, client, workspace):
        legacy = _list(client, workspace)["Legacy greeting"]
        assert legacy["samplesByLanguage"] == {"und": ["hello", "namaste", "vanakkam"]}
        assert _column(workspace["legacy_id"]) is None
        patched = _data(client.patch(
            f"{API}/intents/{workspace['legacy_id']}", headers=workspace["admin"],
            json={"samples": ["hello", "namaste", "vanakkam", "namaskara"]}))
        assert patched["samples"] == ["hello", "namaste", "vanakkam", "namaskara"]
        assert patched["samplesByLanguage"] == {"und": patched["samples"]}
        assert _column(workspace["legacy_id"]) is None
        assert patched["route"] == f"workflow:{workspace['wf_a']}"

    def test_legacy_flat_create_still_works(self, client, workspace):
        created = _create(client, workspace, name="Flat only", samples=["a", "b", "c"])
        assert created["samples"] == ["a", "b", "c"]
        assert created["samplesByLanguage"] == {"und": ["a", "b", "c"]}
        assert created["languages"] == [] and created["status"] == "active"

    def test_duplicate_intent_carries_the_map(self, client, workspace):
        source = _create(client, workspace, name="To duplicate",
                         samplesByLanguage={"kn-IN": ["ಹೌದು"], "ml-IN": ["അതെ"], "und": ["yes"]})
        copy = _data(client.post(f"{API}/intents/{source['id']}/duplicate",
                                 headers=workspace["admin"]), 201)
        assert copy["samplesByLanguage"] == source["samplesByLanguage"]
        assert copy["samples"] == source["samples"] and copy["status"] == "disabled"


# ── export and template ──────────────────────────────────────────────────────


class TestExportAndTemplate:
    def test_export_all_as_json(self, client, workspace):
        package = _export(client, workspace).json()["data"]
        assert package["format"] == "echosphere.intents" and package["version"] == 1
        assert package["bot"]["id"] == workspace["bot_a"]
        listed = _list(client, workspace)
        assert {entry["name"] for entry in package["intents"]} == set(listed)
        legacy = next(e for e in package["intents"] if e["code"] == "legacy_greeting")
        assert "id" not in legacy
        assert legacy["workflow"] == {"id": workspace["wf_a"], "name": "Address journey"}
        assert legacy["routeWorkflow"] == legacy["workflow"]
        assert legacy["apiConnection"] == {"id": workspace["api"], "name": workspace["api_name"]}
        assert legacy["knowledgeBases"] == [{"id": workspace["kb"], "name": workspace["kb_name"]}]
        assert legacy["entities"] == [workspace["entity"]]

    def test_export_selected_only(self, client, workspace):
        listed = _list(client, workspace)
        chosen = [listed["Legacy greeting"]["id"], listed["Flat only"]["id"]]
        package = _export(client, workspace, ids=chosen).json()["data"]
        assert {entry["name"] for entry in package["intents"]} == {"Legacy greeting", "Flat only"}

    def test_export_csv_is_a_bom_file_download(self, client, workspace):
        response = _export(client, workspace, fmt="csv")
        assert response.headers["content-type"].startswith("text/csv")
        assert f'filename="intents_{workspace["bot_a"]}.csv"' in response.headers["content-disposition"]
        assert response.content.startswith(b"\xef\xbb\xbf")
        text = response.content.decode("utf-8-sig")
        assert text.splitlines()[0].startswith("code,name,category,description,language,sample,")
        assert "हाँ जी, यही पता है" in text

    def test_export_never_reaches_another_bot_or_tenant(self, client, workspace):
        other = _create(client, workspace, bot_key="bot_b", name="Only on B", samples=["x", "y", "z"])
        response = client.get(f"{API}/bots/{workspace['bot_a']}/intents/export",
                              headers=workspace["admin"], params={"ids": other["id"]})
        assert response.status_code == 404
        for path in ("intents/export", "intents/import/template"):
            assert client.get(f"{API}/bots/{workspace['bot_a']}/{path}",
                              headers=workspace["outsider"]).status_code == 404
            assert client.get(f"{API}/bots/{workspace['bot_a']}/{path}").status_code == 401
        blocked = client.post(f"{API}/bots/{workspace['bot_a']}/intents/import",
                              headers=workspace["outsider"],
                              json={"format": "json", "content": '{"intents": []}'})
        assert blocked.status_code == 404

    def test_export_is_audited(self, client, workspace):
        _export(client, workspace)
        session = _db()
        try:
            row = session.scalars(select(AuditLog).where(
                AuditLog.tenant_id == workspace["tenant_id"],
                AuditLog.action == "Exported intents").order_by(AuditLog.created_at.desc())).first()
            assert row is not None and row.entity_id == workspace["bot_a"]
        finally:
            session.close()

    def test_templates_download_and_preview_cleanly(self, client, workspace):
        template = _data(client.get(f"{API}/bots/{workspace['bot_b']}/intents/import/template",
                                    headers=workspace["admin"]))
        assert any(entry["route"] == "answer" for entry in template["intents"])
        languages = {code for entry in template["intents"] for code in entry["samplesByLanguage"]}
        assert {"hi-IN", "en-IN", "ta-IN", "te-IN"} <= languages
        csv_response = client.get(f"{API}/bots/{workspace['bot_b']}/intents/import/template",
                                  headers=workspace["admin"], params={"format": "csv"})
        assert csv_response.status_code == 200
        assert "intents_import_template.csv" in csv_response.headers["content-disposition"]
        for fmt, content in (("json", template), ("csv", csv_response.content.decode("utf-8"))):
            preview = _import(client, workspace, content, bot_key="bot_b", fmt=fmt, preview=True)
            assert preview["totals"]["create"] == len(template["intents"])
            assert preview["totals"]["error"] == 0 and preview["totals"]["warnings"] == 0


# ── import ───────────────────────────────────────────────────────────────────


class TestImport:
    def test_preview_writes_nothing(self, client, workspace):
        before = _counts(workspace)
        preview = _import(client, workspace, {"intents": [
            {"name": "Preview only", "samplesByLanguage": {"ta-IN": ["சரி", "ஆமாம்", "ok"]}},
            {"code": "legacy_greeting", "description": "changed"},
        ]}, duplicates="update", preview=True)
        assert [item["action"] for item in preview["items"]] == ["create", "update"]
        assert preview["items"][0]["phrasesByLanguage"] == {"ta-IN": 3}
        assert preview["totals"]["create"] == 1 and preview["totals"]["update"] == 1
        assert _counts(workspace) == before
        assert "Preview only" not in _list(client, workspace)

    def test_skip_leaves_existing_untouched_and_update_replaces(self, client, workspace):
        existing = _create(client, workspace, name="Refund request", code="refund_request",
                           samples=["refund chahiye", "paise wapas karo", "I want a refund"],
                           priority=30)
        file = {"intents": [{
            "code": "REFUND_REQUEST", "name": "Refund request", "priority": 40,
            "description": "Caller wants money back",
            "samplesByLanguage": {"hi-IN": ["refund chahiye", "पैसे वापस चाहिए"],
                                  "te-IN": ["నాకు refund కావాలి"]},
        }]}
        skipped = _import(client, workspace, file)
        assert skipped["totals"] == {"created": 0, "updated": 0, "skipped": 1, "failed": 0}
        assert skipped["skipped"][0]["id"] == existing["id"]
        assert "already exists" in skipped["skipped"][0]["reason"]
        untouched = _list(client, workspace)["Refund request"]
        assert untouched["version"] == existing["version"] and untouched["priority"] == 30

        updated = _import(client, workspace, file, duplicates="update")
        assert updated["totals"] == {"created": 0, "updated": 1, "skipped": 0, "failed": 0}
        assert "2 existing training phrase(s)" in updated["updated"][0]["warnings"][0]["message"]
        after = _list(client, workspace)["Refund request"]
        assert after["id"] == existing["id"] and after["code"] == "refund_request"
        assert after["version"] == existing["version"] + 1
        assert after["priority"] == 40 and after["description"] == "Caller wants money back"
        assert after["samplesByLanguage"] == file["intents"][0]["samplesByLanguage"]
        assert after["samples"] == ["refund chahiye", "पैसे वापस चाहिए", "నాకు refund కావాలి"]
        assert after["languages"] == ["hi-IN", "te-IN"]

    def test_bad_rows_are_reported_and_good_rows_are_written(self, client, workspace):
        result = _import(client, workspace, {"intents": [
            {"name": "Good row", "samples": ["one", "two", "three"]},
            {"name": "Missing workflow", "workflow": {"id": "wf_missing", "name": "No such journey"}},
            {"name": "Foreign workflow", "workflow": {"id": workspace["foreign_wf"]}},
            {"name": "Unknown entity", "entities": ["ghost_entity"]},
            {"name": "Good row"},
        ]})
        assert result["totals"] == {"created": 1, "updated": 0, "skipped": 0, "failed": 4}
        reasons = {row["name"]: row["reason"] for row in result["failed"]}
        assert reasons["Missing workflow"] == (
            "Workflow 'No such journey' was not found in this workspace.")
        assert "was not found in this workspace" in reasons["Foreign workflow"]
        assert "Unknown entities: ghost_entity" in reasons["Unknown entity"]
        assert "Entry 1 of this file has the same name" in reasons["Good row"]
        listed = _list(client, workspace)
        assert listed["Good row"]["samples"] == ["one", "two", "three"]
        assert not {"Missing workflow", "Foreign workflow", "Unknown entity"} & set(listed)

    def test_unknown_language_is_a_warning(self, client, workspace):
        preview = _import(client, workspace, {"intents": [
            {"name": "Odd language", "samplesByLanguage": {"xx-XX": ["a", "b", "c"]}}]},
            preview=True)
        item = preview["items"][0]
        assert item["action"] == "create" and "xx-XX" in item["warnings"][0]["message"]

    def test_unreadable_and_oversized_files(self, client, workspace):
        url = f"{API}/bots/{workspace['bot_a']}/intents/import/preview"
        bad = client.post(url, headers=workspace["admin"], json={"format": "json", "content": "{oops"})
        assert bad.status_code == 422 and "not valid JSON" in bad.json()["message"]
        big = client.post(url, headers=workspace["admin"],
                          json={"format": "csv", "content": "code,name\n" + "x" * (2 * 1024 * 1024)})
        assert big.status_code == 413 and "2 MB" in big.json()["message"]
        wrong = client.post(url, headers=workspace["admin"], json={"format": "xml", "content": "<a/>"})
        assert wrong.status_code == 422

    def test_import_is_audited_once(self, client, workspace):
        _, before = _counts(workspace)
        _import(client, workspace, {"intents": [
            {"name": "Audit A", "samples": ["a"]}, {"name": "Audit B", "samples": ["b"]}]})
        _, after = _counts(workspace)
        assert after == before + 1
        session = _db()
        try:
            rows = session.scalars(select(AuditLog).where(
                AuditLog.tenant_id == workspace["tenant_id"],
                AuditLog.action == "Imported intents")).all()
            assert {"format": "json", "duplicates": "skip", "created": 2, "updated": 0,
                    "skipped": 0, "failed": 0} in [row.new_value for row in rows]
            assert all(row.entity_id == workspace["bot_a"] for row in rows)
        finally:
            session.close()


# ── round trips and isolation ────────────────────────────────────────────────


def _snapshot(rows: dict[str, dict]) -> dict[str, dict]:
    return {name: {key: row[key] for key in COMPARED} for name, row in rows.items()}


def _differences(actual: dict[str, dict], expected: dict[str, dict]) -> list[str]:
    """Field-by-field differences, readable in a failure message."""
    found = [f"missing intent {name}" for name in expected.keys() - actual.keys()]
    found += [f"unexpected intent {name}" for name in actual.keys() - expected.keys()]
    for name in expected.keys() & actual.keys():
        for key in COMPARED:
            if actual[name][key] != expected[name][key]:
                found.append(f"{name}.{key}: {actual[name][key]!r} != {expected[name][key]!r}")
    return sorted(found)


class TestRoundTrip:
    @pytest.mark.parametrize("fmt", ["json", "csv"])
    def test_export_modify_delete_import_restores_everything(self, client, workspace, fmt):
        rich = _list(client, workspace).get("Rich intent") or _create(
            client, workspace, name="Rich intent", code="rich_intent", category="Address",
            description='Says "no", then gives a new address; a,b',
            samplesByLanguage={**YES, "und": ["=sum(1)", "-nahi", "theek, sahi hai"]},
            languages=["hi-IN", "en-IN", "mr-IN"], confidenceThreshold=0.55,
            route=f"workflow:{workspace['wf_a']}", workflowId=workspace["wf_a"],
            apiConnectionId=workspace["api"], kbIds=[workspace["kb"]],
            entities=[workspace["entity"]], priority=7, fallbackBehavior="handoff",
            handoffEnabled=True)
        before = _list(client, workspace)
        original = _snapshot(before)
        response = _export(client, workspace, fmt=fmt)
        content = (json.dumps(response.json()["data"], ensure_ascii=False) if fmt == "json"
                   else response.content.decode("utf-8"))

        _data(client.patch(f"{API}/intents/{rich['id']}", headers=workspace["admin"], json={
            "description": "changed", "samplesByLanguage": {"und": ["only this"]},
            "languages": ["bn-IN"], "priority": 900, "route": "handoff",
            "fallbackBehavior": "llm", "handoffEnabled": False, "confidenceThreshold": 0.9,
            "entities": [], "kbIds": [], "category": "Other"}))
        _data(client.delete(f"{API}/intents/{before['Flat only']['id']}", headers=workspace["admin"]))
        _data(client.delete(f"{API}/intents/{workspace['legacy_id']}", headers=workspace["admin"]))
        assert "Legacy greeting" not in _list(client, workspace)

        preview = _import(client, workspace, content, fmt=fmt, duplicates="update", preview=True)
        assert preview["totals"]["error"] == 0, preview
        assert preview["totals"]["create"] == 2
        result = _import(client, workspace, content, fmt=fmt, duplicates="update")
        assert result["totals"]["failed"] == 0, result
        assert result["totals"]["created"] == 2
        assert result["totals"]["updated"] == len(original) - 2

        after = _list(client, workspace)
        assert _differences(_snapshot(after), original) == []
        assert after["Rich intent"]["id"] == rich["id"]
        assert after["Rich intent"]["version"] > before["Rich intent"]["version"]

    @pytest.mark.parametrize("fmt", ["json", "csv"])
    def test_import_into_a_second_bot_touches_only_that_bot(self, client, workspace, fmt):
        source = _list(client, workspace)
        source_ids = {row["id"] for row in source.values()}
        response = _export(client, workspace, fmt=fmt)
        if fmt == "json":
            package = response.json()["data"]
            for entry in package["intents"]:
                entry["id"] = workspace["legacy_id"]
                entry["botId"] = workspace["bot_a"]
            content = json.dumps(package, ensure_ascii=False)
        else:
            content = response.content.decode("utf-8")
        for name, row in _list(client, workspace, "bot_b").items():
            _data(client.delete(f"{API}/intents/{row['id']}", headers=workspace["admin"]))

        result = _import(client, workspace, content, bot_key="bot_b", fmt=fmt)
        assert result["totals"]["failed"] == 0, result
        assert result["totals"]["created"] == len(source)

        target = _list(client, workspace, "bot_b")
        assert set(target) == set(source)
        assert not source_ids & {row["id"] for row in target.values()}
        assert all(row["botId"] == workspace["bot_b"] for row in target.values())
        assert _differences(_snapshot(_list(client, workspace)), _snapshot(source)) == []

        expected = _snapshot(source)
        for name in ("Legacy greeting", "Rich intent"):
            # Bot B owns a workflow of the same name: references follow it.
            expected[name]["workflowId"] = workspace["wf_b"]
            expected[name]["route"] = f"workflow:{workspace['wf_b']}"
        assert _differences(_snapshot(target), expected) == []
        moved = next(row for row in result["created"] if row["name"] == "Rich intent")
        assert any("belongs to another bot" in w["message"] for w in moved["warnings"])


# ── clone and bot transfer carry the column ──────────────────────────────────


class TestCloneAndTransfer:
    def test_bot_clone_copies_the_phrase_map(self, client, workspace):
        source = _list(client, workspace)
        clone = _data(client.post(f"{API}/bots/{workspace['bot_a']}/clone",
                                  headers=workspace["admin"]), 201)
        cloned = _list(client, {**workspace, "clone": clone["id"]}, "clone")
        assert set(cloned) == set(source)
        for name, row in source.items():
            assert cloned[name]["samplesByLanguage"] == row["samplesByLanguage"], name
            assert cloned[name]["samples"] == row["samples"], name
            assert _column(cloned[name]["id"]) == _column(row["id"]), name
        assert _column(cloned["Address confirmed"]["id"])["hi-IN"]

    def test_bot_export_package_and_reimport_keep_the_phrase_map(self, client, workspace):
        package = _data(client.get(f"{API}/bots/{workspace['bot_a']}/export",
                                   headers=workspace["admin"], params={"includeKnowledge": "false"}))
        by_code = {row["code"]: row for row in package["resources"]["intents"]}
        rich = by_code["rich_intent"]
        assert rich["samples_by_language"]["ta-IN"] == YES["ta-IN"]
        # The raw column comes back with MySQL's key order; `samples` keeps the order.
        assert sorted(rich["samples"]) == sorted(
            p for phrases in rich["samples_by_language"].values() for p in phrases)

        listed = _list(client, workspace)
        _data(client.patch(f"{API}/intents/{listed['Rich intent']['id']}", headers=workspace["admin"],
                           json={"samplesByLanguage": {"und": ["temporary"]}}))
        report = _data(client.post(f"{API}/bots/import", headers=workspace["admin"], json=package))
        assert report["updated"].get("intent", 0) >= 1
        restored = _list(client, workspace)["Rich intent"]
        assert restored["samplesByLanguage"] == listed["Rich intent"]["samplesByLanguage"]
        assert restored["samples"] == listed["Rich intent"]["samples"]


# ── a database where the column does not exist yet ───────────────────────────


class TestMissingColumn:
    def test_every_path_stays_on_samples_and_never_names_the_column(
            self, client, workspace, monkeypatch):
        real = features.column_exists
        monkeypatch.setattr(
            features, "column_exists",
            lambda table, column: False if (table, column) == ("intents", "samples_by_language")
            else real(table, column))
        statements: list[str] = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        engine = get_engine()
        event.listen(engine, "before_cursor_execute", capture)
        try:
            created = _create(client, workspace, name="No column yet",
                              samplesByLanguage={"hi-IN": ["haan", "ji"], "ta-IN": ["aamaa"]})
            assert created["samples"] == ["haan", "ji", "aamaa"]
            assert created["samplesByLanguage"] == {"und": ["haan", "ji", "aamaa"]}
            assert created["languages"] == ["hi-IN", "ta-IN"]

            patched = _data(client.patch(
                f"{API}/intents/{created['id']}", headers=workspace["admin"],
                json={"samplesByLanguage": {"hi-IN": ["haan"], "kn-IN": ["haudu"]}}))
            assert patched["samples"] == ["haan", "haudu"]
            flat = _data(client.patch(f"{API}/intents/{created['id']}", headers=workspace["admin"],
                                      json={"samples": ["haan", "haudu", "yes"]}))
            assert flat["samplesByLanguage"] == {"und": ["haan", "haudu", "yes"]}

            copy = _data(client.post(f"{API}/intents/{created['id']}/duplicate",
                                     headers=workspace["admin"]), 201)
            assert copy["samples"] == flat["samples"]

            listed = _list(client, workspace)
            assert listed["Address confirmed"]["samplesByLanguage"] == {
                "und": listed["Address confirmed"]["samples"]}

            package = _export(client, workspace).json()["data"]
            entry = next(e for e in package["intents"] if e["name"] == "No column yet")
            assert entry["samplesByLanguage"] == {"und": ["haan", "haudu", "yes"]}
            assert _export(client, workspace, fmt="csv").status_code == 200

            entry["samplesByLanguage"] = {"gu-IN": ["haa"], "ml-IN": ["athe"], "und": ["yes"]}
            result = _import(client, workspace, {"intents": [
                entry, {"name": "Imported without column", "samplesByLanguage": {"te-IN": ["avunu"]}},
            ]}, duplicates="update")
            assert result["totals"] == {"created": 1, "updated": 1, "skipped": 0, "failed": 0}
            after = _list(client, workspace)
            assert after["No column yet"]["samples"] == ["haa", "athe", "yes"]
            assert after["Imported without column"]["samples"] == ["avunu"]

            clone = _data(client.post(f"{API}/bots/{workspace['bot_a']}/clone",
                                      headers=workspace["admin"]), 201)
            cloned = _list(client, {**workspace, "clone": clone["id"]}, "clone")
            assert cloned["No column yet"]["samples"] == ["haa", "athe", "yes"]

            exported = _data(client.get(f"{API}/bots/{workspace['bot_a']}/export",
                                        headers=workspace["admin"],
                                        params={"includeKnowledge": "false"}))
            assert all("samples_by_language" not in row for row in exported["resources"]["intents"])
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        assert statements
        assert not [s for s in statements if "samples_by_language" in s]
        # The stored map of an older row is untouched by a build that cannot see it.
        assert _column(created["id"]) is None
