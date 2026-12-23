"""Paging of the conversation list against the real database.

The Conversation Review page shows one page at a time, so everything it used to
do in the browser over a single fetched page has to hold on the server: every
call is reachable through the pages, the tab counts describe the whole scope
(not the fetched page), outcome filters and search select from all calls, and a
sorted column is sorted across pages.

All rows are uniquely suffixed and deleted in teardown; existing data is never
mutated.
"""

import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy import text as sa_text

from backend.core.security import create_access_token
from backend.main import app
from shared.db.mysql import get_engine, get_sessionmaker

pytestmark = pytest.mark.integration

API = "/api/v1"
_SUFFIX = uuid.uuid4().hex[:8]
TENANT = "tn-001"
BOT = "bot-101"
# A day no real call falls on, so the date range alone scopes these rows.
DAY = "2019-03-05"

# (contained, flagged, sentiment, caller) for seven calls one minute apart.
CALLS = [
    (1, 0, "neutral", "+91 •••• 0007"),
    (0, 0, "negative", "+91 •••• 0003"),
    (1, 1, "positive", "+91 •••• 0005"),
    (0, 1, "negative", "+91 •••• 0001"),
    (1, 0, "neutral", "+91 •••• 0006"),
    (0, 0, "neutral", "+91 •••• 0002"),
    (1, 0, "negative", "+91 •••• 0004"),
]
IDS = [f"cv_page_{_SUFFIX}_{index}" for index in range(len(CALLS))]


def _bearer(email: str) -> dict:
    from shared.models import User

    session = get_sessionmaker()()
    try:
        user = session.execute(select(User).where(User.email == email)).scalar_one()
        return {
            "Authorization": f"Bearer {create_access_token(
                user_id=user.id, role=user.role.code, tenant_id=user.tenant_id
            )}"
        }
    finally:
        session.close()


@pytest.fixture(scope="module")
def client():
    with get_engine().begin() as conn:
        for index, (contained, flagged, sentiment, caller) in enumerate(CALLS):
            conn.execute(
                sa_text(
                    "INSERT INTO conversation_sessions "
                    "(id, tenant_id, bot_id, channel, caller_masked, started_at, duration_sec, "
                    " sentiment, contained, cost_usd, language, flagged, status, is_deleted, "
                    " created_at, updated_at) "
                    "VALUES (:id, :t, :b, 'voice', :caller, :st, 60, :sentiment, :contained, 0, "
                    " 'hi-IN', :flagged, 'completed', 0, NOW(), NOW())"
                ),
                {
                    "id": IDS[index], "t": TENANT, "b": BOT, "caller": caller,
                    "st": datetime(2019, 3, 5, 10, index, 0), "sentiment": sentiment,
                    "contained": contained, "flagged": flagged,
                },
            )
    with TestClient(app) as test_client:
        yield test_client
    with get_engine().begin() as conn:
        conn.execute(
            sa_text("DELETE FROM conversation_sessions WHERE id LIKE :pattern"),
            {"pattern": f"cv\\_page\\_{_SUFFIX}\\_%"},
        )


@pytest.fixture(scope="module")
def tenant_admin():
    return _bearer("priya.sharma@meridianhealth.com")


def _page(client, tenant_admin, **params) -> dict:
    response = client.get(
        f"{API}/conversations",
        params={"dateFrom": DAY, "dateTo": DAY, **params},
        headers=tenant_admin,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    return body


def test_every_call_is_reachable_through_the_pages(client, tenant_admin):
    seen: list[str] = []
    for page in (1, 2, 3):
        body = _page(client, tenant_admin, pageSize=3, page=page)
        assert body["meta"]["total"] == len(CALLS)
        assert body["meta"]["totalPages"] == 3
        seen += [item["id"] for item in body["data"]]
    # Newest first, each call exactly once: nothing hidden, nothing repeated.
    assert seen == list(reversed(IDS))


def test_tab_counts_describe_the_scope_not_the_page(client, tenant_admin):
    expected = {"all": 7, "escalated": 3, "flagged": 2, "negative": 3}
    assert _page(client, tenant_admin, pageSize=2)["meta"]["counts"] == expected
    # An open tab narrows the rows but the other tabs keep their numbers.
    escalated = _page(client, tenant_admin, pageSize=2, contained="false")
    assert escalated["meta"]["total"] == 3
    assert escalated["meta"]["totalPages"] == 2
    assert escalated["meta"]["counts"] == expected
    assert all(item["contained"] is False for item in escalated["data"])


def test_outcome_filters_select_from_every_call(client, tenant_admin):
    flagged = _page(client, tenant_admin, pageSize=50, flagged="true")
    assert {item["id"] for item in flagged["data"]} == {IDS[2], IDS[3]}
    negative = _page(client, tenant_admin, pageSize=50, sentiment="negative")
    assert {item["id"] for item in negative["data"]} == {IDS[1], IDS[3], IDS[6]}


def test_search_narrows_the_counts_and_matches_ids_literally(client, tenant_admin):
    one = _page(client, tenant_admin, search=IDS[3])
    assert [item["id"] for item in one["data"]] == [IDS[3]]
    assert one["meta"]["counts"] == {"all": 1, "escalated": 1, "flagged": 1, "negative": 1}
    # "_" is part of an id, not a wildcard: a different separator matches nothing.
    assert _page(client, tenant_admin, search=IDS[3].replace("_", "x"))["meta"]["total"] == 0


def test_search_matches_the_bot_name(client, tenant_admin):
    bot_name = _page(client, tenant_admin, pageSize=1)["data"][0]["bot"]
    assert _page(client, tenant_admin, search=bot_name)["meta"]["total"] == len(CALLS)


def test_a_sorted_column_is_sorted_across_pages(client, tenant_admin):
    callers: list[str] = []
    for page in (1, 2, 3):
        body = _page(client, tenant_admin, pageSize=3, page=page, sortBy="caller", sortDir="asc")
        callers += [item["caller"] for item in body["data"]]
    assert callers == sorted(caller for _, _, _, caller in CALLS)
    by_bot = _page(client, tenant_admin, pageSize=50, sortBy="bot", sortDir="asc")
    assert by_bot["meta"]["total"] == len(CALLS)
    outcome = _page(client, tenant_admin, pageSize=50, sortBy="contained", sortDir="asc")
    assert [item["contained"] for item in outcome["data"]] == [False] * 3 + [True] * 4
