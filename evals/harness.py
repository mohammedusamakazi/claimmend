"""A throwaway installation for evals: SQLite in memory, a folder HIS in a temp directory."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from claimmend.adapters.folder import FolderAdapter
from claimmend.ai import ModelProvider, ModelRouter
from claimmend.codes import load_codes
from claimmend.config import ROOT, Settings, load_profile
from claimmend.models import Base, User
from claimmend.payers import load_allow_list
from claimmend.services import Services


def eval_services(
    profile: str, workdir: Path, now: datetime, provider: ModelProvider | None = None, model: str = ""
) -> Services:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    settings = Settings(
        config_dir=ROOT / "config", his_inbox=workdir / "outbox", his_staging=workdir / "staging"
    )
    clinic = load_profile(profile, settings.config_dir)
    session.add_all(
        [
            User(username="billing", password_hash="-", role="billing"),
            User(username="coder", password_hash="-", role="coder"),
            User(username="owner", password_hash="-", role="owner"),
        ]
    )
    session.flush()
    return Services(
        session=session,
        settings=settings,
        profile=clinic,
        now=now if now.tzinfo else now.replace(tzinfo=UTC),
        codes=load_codes(settings.config_dir / "codes" / f"{clinic.code_list}.yaml"),
        allow_list=load_allow_list(settings.config_dir / "payers" / f"{clinic.payer_allow_list}.yaml"),
        router=ModelRouter(provider, model, session=session, now=now) if provider else None,
        his=FolderAdapter(settings.his_inbox, settings.his_staging),
    )
