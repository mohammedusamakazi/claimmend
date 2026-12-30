"""Shared fixtures. Unit tests use SQLite in memory; `-m db` tests use PostgreSQL in CI."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from claimmend.adapters.folder import FolderAdapter
from claimmend.ai import ModelError, ModelRequest, ModelResult, ModelRouter
from claimmend.codes import load_codes
from claimmend.config import ROOT, Settings, load_profile
from claimmend.fhir.build import claim_bundle
from claimmend.models import Base, ClaimCase, Doctor, User
from claimmend.payers import load_allow_list
from claimmend.services import Services
from synth.visits import Visit, generate

NOW = datetime(2026, 11, 20, 11, 0, tzinfo=UTC)  # 14:00 in Riyadh: outside sessions and quiet hours


class FakeProvider:
    """Returns queued answers; records prompts."""

    name = "fake"

    def __init__(self, answers: list[dict] | None = None) -> None:
        self.answers = list(answers or [])
        self.prompts: list[str] = []

    fail = False

    def generate_json(self, request: ModelRequest, model: str) -> ModelResult:
        self.prompts.append(request.prompt)
        if self.fail:
            raise ModelError("model is down")
        return ModelResult(data=self.answers.pop(0) if self.answers else {}, model=model)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("CLAIMMEND_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="needs CLAIMMEND_DATABASE_URL (PostgreSQL)")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def session() -> Iterator[Session]:
    # One shared connection, usable from the API's worker threads in the API tests.
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        yield s


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def svc(session: Session, tmp_path: Path, provider: FakeProvider) -> Services:
    settings = Settings(
        config_dir=ROOT / "config", his_inbox=tmp_path / "outbox", his_staging=tmp_path / "staging"
    )
    profile = load_profile("muk-family", settings.config_dir)
    session.add_all(
        [
            User(username="bea", password_hash="-", role="billing"),
            User(username="cody", password_hash="-", role="coder"),
            User(username="olga", password_hash="-", role="owner"),
            User(username="ben", password_hash="-", role="billing"),
        ]
    )
    session.flush()
    return Services(
        session=session,
        settings=settings,
        profile=profile,
        now=NOW,
        codes=load_codes(),
        allow_list=load_allow_list(settings.config_dir / "payers" / "sa-demo.yaml"),
        router=ModelRouter(provider, "test-model", session=session, now=NOW),
        his=FolderAdapter(settings.his_inbox, settings.his_staging),
    )


@pytest.fixture(scope="session")
def visits() -> list[Visit]:
    return generate(80)


def make_case(svc: Services, visit: Visit, state: str = "checked") -> ClaimCase:
    claim = visit.claim
    bundle = claim_bundle(claim)
    case = ClaimCase(
        claim_identifier=claim.identifier,
        encounter=claim.encounter.identifier,
        patient_ref=claim.patient.id,
        payer_license=claim.coverage.payer_license,
        doctor_license=claim.practitioner.license,
        service_date=claim.service_date(),
        state=state,
        original_bundle=bundle,
        bundle=bundle,
        note_text=visit.note.text,
        note_language=visit.language,
        total=claim.total,
    )
    svc.session.add(case)
    if svc.session.query(Doctor).filter_by(license=claim.practitioner.license).first() is None:
        svc.session.add(
            Doctor(license=claim.practitioner.license, name=claim.practitioner.family, language="en")
        )
    svc.session.flush()
    return case


def user(svc: Services, name: str) -> User:
    return svc.session.query(User).filter_by(username=name).one()


def pytest_configure(config: pytest.Config) -> None:
    # The test client speaks plain HTTP: a Secure cookie would never come back.
    os.environ.setdefault("CLAIMMEND_COOKIE_SECURE", "false")
