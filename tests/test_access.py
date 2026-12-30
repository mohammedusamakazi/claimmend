"""Sign-in and user management: failed sign-ins stay in the audit log, repeated failures wait,
passwords can be changed (ending other sessions), users can be disabled, and the operator role
sees no clinical data."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from claimmend.api import main
from claimmend.api.deps import LoginThrottle, get_db, get_services, passwords
from claimmend.config import Settings
from claimmend.models import AuditEntry, User
from claimmend.services import Services
from tests.conftest import make_case

PASSWORD = "correct horse battery"


@pytest.fixture
def app(svc: Services, session: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    session.add(User(username="ivan", password_hash="-", role="operator"))
    for row in session.query(User):
        row.password_hash = passwords.hash(PASSWORD)
    session.flush()
    monkeypatch.setattr(main, "throttle", LoginThrottle(limit=3))

    def db() -> Iterator[Session]:
        yield session

    main.app.dependency_overrides[get_db] = db
    main.app.dependency_overrides[get_services] = lambda: svc
    yield
    main.app.dependency_overrides.clear()


def _client(username: str | None = None, password: str = PASSWORD) -> TestClient:
    client = TestClient(main.app)
    if username:
        reply = client.post("/api/auth/login", json={"username": username, "password": password})
        assert reply.status_code == 200, reply.text
    return client


def test_session_cookie_is_https_only_unless_turned_off() -> None:
    assert Settings.model_fields["cookie_secure"].default is True


def test_a_failed_sign_in_is_kept_in_the_audit_log(app: None, session: Session) -> None:
    client = _client()
    assert client.post("/api/auth/login", json={"username": "bea", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "x" * 20, "password": "y"}).status_code == 401
    failed = session.query(AuditEntry).filter_by(event="login_failed").all()
    assert [e.entity_id for e in failed] == ["bea", "(unknown user)"]


def test_repeated_failures_make_the_user_wait(app: None) -> None:
    client = _client()
    for _ in range(3):
        client.post("/api/auth/login", json={"username": "cody", "password": "wrong"})
    reply = client.post("/api/auth/login", json={"username": "cody", "password": PASSWORD})
    assert reply.status_code == 429


def test_changing_a_password_ends_other_sessions(app: None) -> None:
    laptop, phone = _client("bea"), _client("bea")
    new = "a much longer passphrase"
    changed = laptop.post("/api/users/bea/password", json={"password": new, "current_password": PASSWORD})
    assert changed.status_code == 200
    assert laptop.get("/api/auth/me").status_code == 200, "the session that changed it stays"
    assert phone.get("/api/auth/me").status_code == 401
    assert (
        _client().post("/api/auth/login", json={"username": "bea", "password": PASSWORD}).status_code == 401
    )
    _client("bea", new)


def test_own_password_needs_the_current_one(app: None) -> None:
    client = _client("bea")
    reply = client.post("/api/users/bea/password", json={"password": "x" * 14, "current_password": "no"})
    assert reply.status_code == 403


def test_only_the_owner_sets_another_users_password(app: None) -> None:
    assert _client("cody").post("/api/users/bea/password", json={"password": "x" * 14}).status_code == 403
    assert _client("olga").post("/api/users/bea/password", json={"password": "x" * 14}).status_code == 200


def test_a_disabled_user_is_signed_out_and_cannot_sign_in(app: None) -> None:
    bea = _client("bea")
    owner = _client("olga")
    assert owner.post("/api/users/bea/disable", json={"disabled": True}).json() == {"disabled": True}
    assert bea.get("/api/auth/me").status_code == 401
    assert (
        _client().post("/api/auth/login", json={"username": "bea", "password": PASSWORD}).status_code == 401
    )
    assert owner.post("/api/users/olga/disable", json={"disabled": True}).status_code == 400
    names = {u["username"]: u["disabled"] for u in owner.get("/api/users").json()}
    assert names["bea"] is True and names["olga"] is False


def test_the_operator_sees_no_clinical_data(app: None, svc: Services, visits) -> None:
    case = make_case(svc, visits[0])
    case.note_text = "Chief complaint: cough"
    svc.session.flush()
    detail = _client("ivan").get(f"/api/cases/{case.id}").json()
    assert detail["restricted"] is True
    assert not {"note", "claim", "drafts", "messages", "proposals", "audit"} & detail.keys()
    full = _client("bea").get(f"/api/cases/{case.id}").json()
    assert full["note"] == "Chief complaint: cough"


def test_ready_checks_the_database(app: None) -> None:
    assert _client().get("/ready").json() == {"status": "ready"}
