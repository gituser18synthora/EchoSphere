"""Automatic key terms of saaras:v4 through the real API and DB catalog.

Found 2026-12-25: the catalog row of saaras:v4 had ``keyterms`` alone, so
``PUT /voice-settings`` answered "unknown parameter 'keyterms_auto'", and a
bot whose settings carried the switch could not be saved at all. With
migration 82db4f6a8c13:

- the catalog lists the three switches for saaras:v4 and for no other model;
- a bot that never chose keeps the automatic list, and nothing is written
  into its settings;
- "off" is accepted, comes back on reload, survives a later save that does
  not mention STT at all, and leaves both recognizer paths without a list;
- "on" brings the list back; the scope is accepted; a wrong value is refused;
- the operator's own list still wins and is stored next to the switch;
- the switch is the bot's, not the model's: a bot saved on saaras:v3 keeps
  its "off", whether the saving client mentions the switch or not, and is
  still off back on saaras:v4 (it used to come back on, unasked);
- a bot with no stored choice (one that existed before) is left as it is.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.core.security import create_access_token
from backend.main import app
from shared.bot_config import _load_config_sync
from shared.db.mysql import get_sessionmaker
from shared.ids import new_id
from shared.models import BotLanguage, ProviderModel, User, VoiceBot, VoiceBotSetting, Workflow
from voice_runtime.pipeline import _sarvam_keyterms_for_model

pytestmark = pytest.mark.integration

API = "/api/v1"
TENANT = "tn-001"
SWITCHES = ("keyterms_auto", "keyterms_auto_scope", "keyterms_auto_yes_no")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def tenant_admin():
    db = get_sessionmaker()()
    try:
        user = db.scalar(select(User).where(User.email == "priya.sharma@meridianhealth.com"))
        token = create_access_token(
            user_id=user.id, role=user.role.code, tenant_id=user.tenant_id
        )
        return {"Authorization": f"Bearer {token}"}
    finally:
        db.close()


@pytest.fixture(scope="module", autouse=True)
def _requires_migrated_catalog():
    db = get_sessionmaker()()
    try:
        row = db.scalar(select(ProviderModel).where(
            ProviderModel.provider_code == "sarvam", ProviderModel.capability == "stt",
            ProviderModel.code == "saaras:v4", ProviderModel.status == "active",
        ))
        if row is None or "keyterms_auto" not in (row.params_schema or {}):
            pytest.skip("saaras:v4 catalog row has no automatic key-term switches "
                        "(run migration 82db4f6a8c13)")
    finally:
        db.close()


@pytest.fixture()
def bot():
    """A two-language (one script) bot with a small flow, so the automatic
    list has something to hold."""
    session = get_sessionmaker()()
    row = VoiceBot(
        id=new_id("bot"), tenant_id=TENANT, name=f"Auto keyterms {uuid.uuid4().hex[:6]}",
        status="draft", version="v0.1.0", health="neutral",
    )
    session.add(row)
    session.flush()
    for code in ("hi-IN", "en-IN"):
        session.add(BotLanguage(bot_id=row.id, language_code=code))
    session.add(Workflow(
        id=new_id("wf"), tenant_id=TENANT, bot_id=row.id, name="Key-term flow",
        version=1, status="approved",
        nodes=[
            {"id": "start", "kind": "start"},
            {"id": "ask", "kind": "intent", "label": "Offer"},
            {"id": "handover", "kind": "handover"},
            {"id": "end", "kind": "end"},
        ],
        edges=[
            {"id": "e1", "from": "start", "to": "ask"},
            {"id": "e2", "from": "ask", "to": "handover",
             "label": "doctor se baat karwa do / doctor se connect karwa dijiye / consultation karwa do"},
            {"id": "e3", "from": "ask", "to": "end",
             "label": "treatment nahi karwana / consultation nahi chahiye / doctor nahi chahiye"},
        ],
    ))
    session.commit()
    yield row.id, session
    session.rollback()
    session.query(Workflow).filter(Workflow.bot_id == row.id).delete()
    session.query(BotLanguage).filter(BotLanguage.bot_id == row.id).delete()
    session.query(VoiceBotSetting).filter(VoiceBotSetting.bot_id == row.id).delete()
    session.query(VoiceBot).filter(VoiceBot.id == row.id).delete()
    session.commit()
    session.close()


def _put(client, headers, bot_id, **payload):
    return client.put(f"{API}/bots/{bot_id}/voice-settings", json=payload, headers=headers)


def _stored(client, headers, bot_id) -> dict:
    return client.get(f"{API}/bots/{bot_id}/voice-settings", headers=headers).json()["data"]["sttSettings"]


def _sent(bot_id, session) -> tuple[list[str], list[str]]:
    """Key terms the two recognizer paths would be given for the next call:
    the streaming socket and the short-segment REST retry. Both go through
    the same function with the same resolved configuration."""
    session.rollback()  # REPEATABLE READ: see the API's commit
    stt = _load_config_sync(bot_id, require_published=False).stt
    configured = (stt.get("settings") or {}).get("keyterms")
    streaming = _sarvam_keyterms_for_model(
        stt["model"], configured, derived=stt.get("derived_keyterms"))
    retry = _sarvam_keyterms_for_model(
        stt.get("model") or "", (stt.get("settings") or {}).get("keyterms"),
        derived=stt.get("derived_keyterms"))
    return streaming, retry


class TestCatalog:
    def test_only_saaras_v4_lists_the_three_switches(self, client, tenant_admin):
        response = client.get(f"{API}/providers/stt/sarvam/models", headers=tenant_admin)
        assert response.status_code == 200, response.text
        models = {m["code"]: m["paramsSchema"] for m in response.json()["data"]}
        v4 = models["saaras:v4"]
        assert v4["keyterms_auto"]["type"] == "boolean" and v4["keyterms_auto"]["default"] is True
        assert v4["keyterms_auto_yes_no"]["type"] == "boolean"
        assert v4["keyterms_auto_yes_no"]["default"] is False
        assert v4["keyterms_auto_scope"]["values"] == ["vocabulary", "names"]
        assert "keyterms" in v4
        for code, schema in models.items():
            if code != "saaras:v4":
                assert not set(SWITCHES) & set(schema), code


class TestAutomaticKeyTermsSwitch:
    V4 = {"sttProvider": "sarvam", "sttModel": "saaras:v4"}

    def test_a_bot_that_never_chose_keeps_the_automatic_list(self, client, tenant_admin, bot):
        bot_id, session = bot
        response = _put(client, tenant_admin, bot_id, **self.V4, sttSettings={"mode": "transcribe"})
        assert response.status_code == 200, response.text
        assert not set(SWITCHES) & set(_stored(client, tenant_admin, bot_id))
        streaming, retry = _sent(bot_id, session)
        assert streaming and streaming == retry
        assert "doctor" in streaming and "karwa" in streaming

    def test_off_is_accepted_persists_and_empties_both_paths(self, client, tenant_admin, bot):
        bot_id, session = bot
        response = _put(client, tenant_admin, bot_id, **self.V4,
                        sttSettings={"mode": "transcribe", "keyterms_auto": False})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["sttSettings"]["keyterms_auto"] is False
        assert _stored(client, tenant_admin, bot_id)["keyterms_auto"] is False
        assert _sent(bot_id, session) == ([], [])

    def test_off_survives_a_later_save_that_does_not_mention_stt(self, client, tenant_admin, bot):
        # The defect: the server validates the WHOLE stored configuration on
        # every save, so a stored switch the catalog did not know made every
        # later save fail with 422.
        bot_id, session = bot
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe", "keyterms_auto": False}).status_code == 200
        later = _put(client, tenant_admin, bot_id, speed=1.1)
        assert later.status_code == 200, later.text
        assert _stored(client, tenant_admin, bot_id)["keyterms_auto"] is False
        assert _sent(bot_id, session) == ([], [])

    def test_on_again_brings_the_list_back(self, client, tenant_admin, bot):
        bot_id, session = bot
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe", "keyterms_auto": False}).status_code == 200
        assert _sent(bot_id, session) == ([], [])
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe", "keyterms_auto": True}).status_code == 200
        assert _stored(client, tenant_admin, bot_id)["keyterms_auto"] is True
        streaming, retry = _sent(bot_id, session)
        assert "doctor" in streaming and streaming == retry

    def test_names_scope_is_accepted_and_keeps_answer_words_out(self, client, tenant_admin, bot):
        bot_id, session = bot
        response = _put(client, tenant_admin, bot_id, **self.V4,
                        sttSettings={"mode": "transcribe", "keyterms_auto_scope": "names"})
        assert response.status_code == 200, response.text
        assert _stored(client, tenant_admin, bot_id)["keyterms_auto_scope"] == "names"
        streaming, _ = _sent(bot_id, session)
        assert "karwa" not in streaming and "chahiye" not in streaming

    def test_own_key_terms_win_and_are_stored_next_to_the_switch(self, client, tenant_admin, bot):
        bot_id, session = bot
        response = _put(client, tenant_admin, bot_id, **self.V4, sttSettings={
            "mode": "transcribe", "keyterms_auto": False, "keyterms": ["Pristyn Care", "piles"],
        })
        assert response.status_code == 200, response.text
        stored = _stored(client, tenant_admin, bot_id)
        assert stored["keyterms"] == ["Pristyn Care", "piles"] and stored["keyterms_auto"] is False
        assert _sent(bot_id, session) == (["Pristyn Care", "piles"], ["Pristyn Care", "piles"])
        # Removing the own list while the switch is off leaves nothing to send.
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe", "keyterms_auto": False}).status_code == 200
        assert _sent(bot_id, session) == ([], [])

    @pytest.mark.parametrize("settings, fragment", [
        ({"keyterms_auto": "off"}, "'keyterms_auto' must be true or false"),
        ({"keyterms_auto_scope": "everything"}, "'keyterms_auto_scope' must be one of"),
        ({"keyterms_auto_yes_no": 1}, "'keyterms_auto_yes_no' must be true or false"),
    ])
    def test_a_wrong_value_is_refused(self, client, tenant_admin, bot, settings, fragment):
        bot_id, _ = bot
        response = _put(client, tenant_admin, bot_id, **self.V4,
                        sttSettings={"mode": "transcribe", **settings})
        assert response.status_code == 422, response.text
        assert fragment in response.text



class TestTheChoiceSurvivesAModelChange:
    """The reported defect: saaras:v4 with the automatic list off, switch to
    saaras:v3 and save, later back to saaras:v4: the list was on again."""

    V3 = {"sttProvider": "sarvam", "sttModel": "saaras:v3"}
    V4 = {"sttProvider": "sarvam", "sttModel": "saaras:v4"}

    def _off_on_v4(self, client, headers, bot_id):
        response = _put(client, headers, bot_id, **self.V4,
                        sttSettings={"mode": "transcribe", "keyterms_auto": False})
        assert response.status_code == 200, response.text

    @pytest.mark.parametrize("v3_settings", [
        {"mode": "transcribe", "keyterms_auto": False},   # the Voice tab sends the bot's switch
        {"mode": "transcribe"},                           # an older page or a script does not
    ])
    def test_off_then_v3_saved_then_v4_is_still_off(self, client, tenant_admin, bot, v3_settings):
        bot_id, session = bot
        self._off_on_v4(client, tenant_admin, bot_id)

        on_v3 = _put(client, tenant_admin, bot_id, **self.V3, sttSettings=v3_settings)
        assert on_v3.status_code == 200, on_v3.text
        assert _stored(client, tenant_admin, bot_id)["keyterms_auto"] is False
        assert _sent(bot_id, session) == ([], [])   # v3 has no key terms at all

        back = _put(client, tenant_admin, bot_id, **self.V4, sttSettings={"mode": "transcribe"})
        assert back.status_code == 200, back.text
        assert _stored(client, tenant_admin, bot_id)["keyterms_auto"] is False
        assert _sent(bot_id, session) == ([], [])

    def test_a_choice_of_on_and_its_scope_survive_too(self, client, tenant_admin, bot):
        bot_id, session = bot
        assert _put(client, tenant_admin, bot_id, **self.V4, sttSettings={
            "mode": "transcribe", "keyterms_auto": True, "keyterms_auto_scope": "names",
        }).status_code == 200
        assert _put(client, tenant_admin, bot_id, **self.V3,
                    sttSettings={"mode": "transcribe"}).status_code == 200
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe"}).status_code == 200
        stored = _stored(client, tenant_admin, bot_id)
        assert stored["keyterms_auto"] is True and stored["keyterms_auto_scope"] == "names"
        streaming, _ = _sent(bot_id, session)
        assert "karwa" not in streaming

    def test_the_own_list_is_the_models_and_does_not_follow_to_v3(self, client, tenant_admin, bot):
        # Unchanged contract: saaras:v3 refuses ``keyterms``. With the switch
        # kept off, nothing unintended is sent when the bot returns to v4.
        bot_id, session = bot
        assert _put(client, tenant_admin, bot_id, **self.V4, sttSettings={
            "mode": "transcribe", "keyterms_auto": False, "keyterms": ["Pristyn Care"],
        }).status_code == 200
        refused = _put(client, tenant_admin, bot_id, **self.V3, sttSettings={
            "mode": "transcribe", "keyterms": ["Pristyn Care"],
        })
        assert refused.status_code == 422 and "unknown parameter 'keyterms'" in refused.text
        assert _put(client, tenant_admin, bot_id, **self.V3,
                    sttSettings={"mode": "transcribe"}).status_code == 200
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe"}).status_code == 200
        assert _sent(bot_id, session) == ([], [])

    def test_a_wrong_value_is_refused_on_v3_as_well(self, client, tenant_admin, bot):
        bot_id, _ = bot
        response = _put(client, tenant_admin, bot_id, **self.V3,
                        sttSettings={"mode": "transcribe", "keyterms_auto": "off"})
        assert response.status_code == 422 and "must be true or false" in response.text

    def test_null_forgets_the_choice(self, client, tenant_admin, bot):
        bot_id, session = bot
        self._off_on_v4(client, tenant_admin, bot_id)
        response = _put(client, tenant_admin, bot_id, **self.V4,
                        sttSettings={"mode": "transcribe", "keyterms_auto": None})
        assert response.status_code == 200, response.text
        assert "keyterms_auto" not in _stored(client, tenant_admin, bot_id)

    def test_a_bot_with_no_stored_choice_is_left_as_it_is(self, client, tenant_admin, bot):
        # The fixture bot has no voice-settings row, like a bot made before
        # new bots started with the list off. Opening and saving its Voice
        # tab writes no switch, and it keeps the automatic list.
        bot_id, session = bot
        assert not set(SWITCHES) & set(_stored(client, tenant_admin, bot_id))
        assert _put(client, tenant_admin, bot_id, **self.V3,
                    sttSettings={"mode": "transcribe"}).status_code == 200
        assert _put(client, tenant_admin, bot_id, **self.V4,
                    sttSettings={"mode": "transcribe"}).status_code == 200
        assert not set(SWITCHES) & set(_stored(client, tenant_admin, bot_id))
        streaming, retry = _sent(bot_id, session)
        assert "karwa" in streaming and streaming == retry
