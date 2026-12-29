"""API: roles, queues, the approval path and the payer-skip log, on SQLite in memory."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from claimmend.api import main
from claimmend.api.deps import get_db, get_services, passwords
from claimmend.fhir.build import claim_bundle
from claimmend.models import User
from claimmend.services import Services

PASSWORD = "correct horse battery"


@pytest.fixture
def client(svc: Services, session: Session) -> Iterator[TestClient]:
    for row in session.query(User):
        row.password_hash = passwords.hash(PASSWORD)
    session.flush()

    def db() -> Iterator[Session]:
        yield session

    main.app.dependency_overrides[get_db] = db
    main.app.dependency_overrides[get_services] = lambda: svc
    with TestClient(main.app) as c:
        yield c
    main.app.dependency_overrides.clear()


def _login(client: TestClient, username: str) -> None:
    assert (
        client.post("/api/auth/login", json={"username": username, "password": PASSWORD}).status_code == 200
    )


def _drop(svc: Services, visit) -> None:
    folder = svc.settings.his_inbox / "claims"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{visit.claim.id}.json").write_text(json.dumps(claim_bundle(visit.claim)), encoding="utf-8")


def test_sign_in_is_required(client: TestClient) -> None:
    assert client.get("/api/queue").status_code == 401
    assert client.post("/api/auth/login", json={"username": "bea", "password": "wrong"}).status_code == 401


def test_poll_queue_approve_and_mark_sent(client: TestClient, svc: Services, visits) -> None:
    listed = [v for v in visits if v.clinic == "family" and v.claim.coverage.payer_license != "DEMO-INS-X"][
        :3
    ]
    unlisted = next(v for v in visits if v.claim.coverage.payer_license == "DEMO-INS-X")
    for visit in [*listed, unlisted]:
        _drop(svc, visit)
    _login(client, "bea")
    polled = client.post("/api/his/poll").json()
    assert polled == {"read": 4, "processed": 4, "waiting": 0, "failed": 0}
    queue = client.get("/api/queue").json()
    assert len(queue["cases"]) == 3, "skipped cases are not work"
    assert queue["counts"]["skipped_payer"] == 1
    skipped = client.get("/api/skipped").json()["cases"]
    assert skipped[0]["payer"] == "DEMO-INS-X"
    detail = client.get(f"/api/cases/{skipped[0]['id']}").json()
    assert set(detail) == {"case", "skip_reason"}, "no clinical data for skipped payers"

    case_id = queue["cases"][0]["id"]
    assert client.post(f"/api/cases/{case_id}/sent").status_code == 409, "not ready yet"
    ready = next(p for p in client.get("/api/proposals").json() if p["case_id"] == case_id)
    assert ready["action"] == "mark_ready"
    decided = client.post(f"/api/proposals/{ready['id']}/decide", json={"approve": True}).json()
    assert decided["status"] == "executed"
    assert client.post(f"/api/cases/{case_id}/sent").json()["state"] == "sent"
    trail = [a["event"] for a in client.get(f"/api/cases/{case_id}").json()["audit"]]
    assert trail[0] == "case_received" and "case_state" in trail


def test_owner_settings_are_owner_only(client: TestClient) -> None:
    _login(client, "bea")
    assert client.post("/api/settings/kill-switch", json={"on": True}).status_code == 403
    _login(client, "olga")
    assert client.post("/api/settings/kill-switch", json={"on": True}).json() == {"kill_switch": True}
    changed = client.post("/api/settings/autonomy", json={"action": "apply_claim_fix", "level": 2}).json()
    assert changed["applied"] == 1, "claim changes are capped at suggest whatever the owner asks"
    assert client.get("/api/audit/verify").json()["ok"] is True
    assert client.get("/api/settings").json()["kill_switch"] is True
