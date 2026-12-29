"""Code lists: diagnoses and services with the attributes the rules need.

The repo ships only a demo list (config/codes/demo.yaml). Real diagnosis (ICD-10-AM) and service
lists are licensed, so each clinic loads its own in the same format ("bring your own licence").
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

ServiceKind = Literal["consultation", "followup", "lab", "procedure", "imaging", "other"]


class _Limits(BaseModel):
    gender: Literal["male", "female"] | None = None
    min_age: int | None = None
    max_age: int | None = None

    def age_ok(self, age: int) -> bool:
        return (self.min_age is None or age >= self.min_age) and (self.max_age is None or age <= self.max_age)

    def gender_ok(self, gender: str) -> bool:
        return self.gender is None or gender in {self.gender, "unknown", "other"}


class DiagnosisCode(_Limits):
    code: str
    display: str


class ServiceCode(_Limits):
    code: str
    display: str
    kind: ServiceKind = "other"
    price: Decimal = Decimal("0")
    preauth: bool = False
    max_quantity: int | None = None
    max_per_days: tuple[int, int] | None = None  # (times, days)


class CodeList(BaseModel):
    name: str
    version: int = 1
    diagnoses: list[DiagnosisCode] = Field(default_factory=list)
    services: list[ServiceCode] = Field(default_factory=list)

    def diagnosis(self, code: str) -> DiagnosisCode | None:
        return self._dx.get(code)

    def service(self, code: str) -> ServiceCode | None:
        return self._svc.get(code)

    @property
    def _dx(self) -> dict[str, DiagnosisCode]:
        return {d.code: d for d in self.diagnoses}

    @property
    def _svc(self) -> dict[str, ServiceCode]:
        return {s.code: s for s in self.services}


DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "codes" / "demo.yaml"


@lru_cache
def load_codes(path: Path = DEFAULT_PATH) -> CodeList:
    with path.open(encoding="utf-8") as handle:
        return CodeList.model_validate(yaml.safe_load(handle))
