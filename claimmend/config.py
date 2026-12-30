"""Runtime settings (environment variables) and the clinic profile (YAML).

Settings say *where* things run (database, model, channels, folders). The clinic profile says *how
this clinic works*: its payer allow-list, insurer overlays, autonomy per action, doctor-query limits
and message templates. Onboarding a clinic is a profile plus environment variables, never code.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLAIMMEND_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://claimmend:claimmend@localhost:5432/claimmend"
    profile: str = "muk-family"
    config_dir: Path = ROOT / "config"
    data_dir: Path = Path("data")
    timezone: str = "Asia/Riyadh"
    demo_mode: bool = False

    owner_username: str = "owner"
    owner_password: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("change-me")
    # Send the session cookie over HTTPS only. Turn off only for the local demo on http://localhost.
    cookie_secure: bool = True

    # AI: local only (design decision D4). There is no cloud provider in this code base.
    ollama_url: str = "http://ollama:11434"
    text_model: str = "qwen3:8b"
    local_seconds_per_note: float = 120.0

    # HIS connection: FHIR REST endpoint, a watched folder of bundles, or CSV + PDF exports.
    his_mode: Literal["folder", "fhir", "csv"] = "folder"
    his_inbox: Path = Path("data/his/outbox")  # where the HIS drops claim drafts and responses
    his_staging: Path = Path("data/his/staging")  # where ClaimMend writes fixed drafts back
    his_fhir_url: str = ""
    his_fhir_token: SecretStr = SecretStr("")
    # DocumentReference type codes read as visit notes in FHIR mode (LOINC: progress, note, consult,
    # history and physical, procedure). Documents with no type are read too; others are ignored.
    his_note_types: list[str] = ["11506-3", "34109-9", "11488-4", "34117-2", "28570-0"]

    # Doctor queries
    whatsapp_base_url: str = "https://graph.facebook.com"
    whatsapp_api_version: str = "v24.0"
    whatsapp_phone_number_id: str = ""
    whatsapp_token: SecretStr = SecretStr("")
    email_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_starttls: bool = True
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    email_from: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


# ---------------------------------------------------------------- clinic profile


class InsurerOverlay(BaseModel):
    """Contract rules for one insurer, entered from the clinic's agreement with it."""

    followup_days: int = 14  # CV-1-9: consultations within this window are follow-ups
    submission_days: int = 30  # AD-2-5: time limit for first submission
    resubmission_days: int = 30  # deadline to resubmit or appeal after a response
    preauth_services: list[str] = Field(default_factory=list)  # extra codes needing prior auth
    max_per_days: dict[str, tuple[int, int]] = Field(default_factory=dict)  # code -> (times, days)


class QueryLimits(BaseModel):
    max_per_doctor_per_day: int = 6
    digest: bool = True  # group a doctor's open queries into one message
    quiet_hours: tuple[int, int] = (21, 8)  # no doctor messages 21:00 to 08:00 clinic time
    clinic_sessions: list[tuple[int, int]] = Field(default_factory=list)  # hours doctors see patients


class TemplateSpec(BaseModel):
    """A doctor query. WhatsApp needs an approved template name and positional parameters; e-mail
    and the in-app inbox use the text. Templates never contain patient names or diagnoses."""

    whatsapp_name: str
    params: list[str] = Field(default_factory=list)
    text: dict[str, str]

    def render(self, language: str, slots: dict[str, str]) -> str:
        body = self.text.get(language) or self.text["en"]
        return body.format_map(_Slots(slots))


class _Slots(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class ClinicProfile(BaseModel):
    name: str
    clinic_name: str
    provider_license: str
    country: str = "SA"
    rule_packs: list[str] = Field(default_factory=lambda: ["sa-base"])
    code_list: str = "demo"
    payer_allow_list: str = "sa-demo"
    insurers: dict[str, InsurerOverlay] = Field(default_factory=dict)
    default_overlay: InsurerOverlay = Field(default_factory=InsurerOverlay)
    queries: QueryLimits = Field(default_factory=QueryLimits)
    autonomy: dict[str, int] = Field(default_factory=dict)  # action type -> level 0..2
    minutes_saved: dict[str, float] = Field(default_factory=dict)
    templates: dict[str, TemplateSpec] = Field(default_factory=dict)
    note_headings: dict[str, list[str]] = Field(default_factory=dict)  # element -> headings; empty = defaults

    def overlay(self, payer_license: str) -> InsurerOverlay:
        return self.insurers.get(payer_license, self.default_overlay)


def load_profile(name: str | None = None, config_dir: Path | None = None) -> ClinicProfile:
    settings = get_settings()
    directory = (config_dir or settings.config_dir) / "clinics"
    with (directory / f"{name or settings.profile}.yaml").open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    shared = directory / "_templates.yaml"
    if shared.exists():
        with shared.open(encoding="utf-8") as handle:
            data["templates"] = {**yaml.safe_load(handle), **data.get("templates", {})}
    return ClinicProfile.model_validate(data)
