"""Wires settings, clinic profile, code lists, payer allow-list, model, HIS adapter and channels for
one unit of work. Everything comes from configuration, and tests pass fakes for any part."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from claimmend import runtime
from claimmend.adapters.base import HisAdapter
from claimmend.ai import ModelRouter, OllamaProvider
from claimmend.channels import Channel, EmailChannel, InAppChannel, WhatsAppChannel
from claimmend.codes import CodeList, load_codes
from claimmend.config import ClinicProfile, Settings, get_settings, load_profile
from claimmend.payers import PayerAllowList, load_allow_list


@dataclass
class Services:
    session: Session
    settings: Settings
    profile: ClinicProfile
    now: datetime
    codes: CodeList
    allow_list: PayerAllowList
    router: ModelRouter | None = None
    his: HisAdapter | None = None
    channels: dict[str, Channel] = field(default_factory=dict)

    def channel(self, name: str) -> Channel:
        if name not in self.channels:
            if name == "inapp":
                self.channels[name] = InAppChannel()
            elif name == "whatsapp":
                self.channels[name] = WhatsAppChannel(self.settings)
            elif name == "email":
                self.channels[name] = EmailChannel(self.settings)
            else:
                raise KeyError(name)
        return self.channels[name]


def build_services(
    session: Session,
    *,
    settings: Settings | None = None,
    profile: ClinicProfile | None = None,
    router: ModelRouter | None = None,
    his: HisAdapter | None = None,
    channels: dict[str, Channel] | None = None,
    now: datetime | None = None,
) -> Services:
    settings = settings or get_settings()
    profile = profile or load_profile(settings.profile, settings.config_dir)
    moment = now or runtime.now(session)
    if router is None:
        router = ModelRouter(
            OllamaProvider(settings.ollama_url, settings.local_seconds_per_note),
            settings.text_model,
            session=session,
            now=moment,
        )
    if his is None:
        from claimmend.adapters import build_adapter

        his = build_adapter(settings)
    return Services(
        session=session,
        settings=settings,
        profile=profile,
        now=moment,
        codes=load_codes(settings.config_dir / "codes" / f"{profile.code_list}.yaml"),
        allow_list=load_allow_list(settings.config_dir / "payers" / f"{profile.payer_allow_list}.yaml"),
        router=router,
        his=his,
        channels=dict(channels or {}),
    )
