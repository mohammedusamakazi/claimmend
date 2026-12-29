"""Payer allow-list: which insurers this installation processes claims for.

The operator keeps a versioned list of payers. Each entry records the payer's identifier, its
insurance model, the document the classification comes from and who approved it. ClaimMend checks
the claim's payer against this list *before* anything else happens (no validation, no rule, no model
call). A claim to a payer that is not on the list is recorded as `skipped_payer`, audited, and never
shows up as work in queues or reports.

The check uses the insurer that pays the claim (the Coverage payor / Claim insurer licence), never a
third-party administrator (TPA): one administrator can serve several insurers.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from claimmend.claims import Claim

InsuranceModel = Literal["cooperative", "takaful"]


class Payer(BaseModel):
    license: str  # NPHIES payer licence, or the payer ID used by another country's exchange
    name: str
    model: InsuranceModel
    source: str  # document that supports the classification (licence, articles, regulator list)
    approved_by: str
    approved_on: date


class PayerAllowList(BaseModel):
    version: int
    country: str
    payers: list[Payer] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> PayerAllowList:
        licenses = [p.license for p in self.payers]
        if len(licenses) != len(set(licenses)):
            raise ValueError("payer licences must be unique in the allow-list")
        return self

    def find(self, license: str) -> Payer | None:
        return next((p for p in self.payers if p.license == license), None)


class PayerDecision(BaseModel):
    allowed: bool
    payer_license: str
    reason: str
    list_version: int


def check_claim(claim: Claim, allow_list: PayerAllowList) -> PayerDecision:
    """Decide from the paying insurer only. Missing or unknown payer means skip."""
    license = claim.coverage.payer_license or claim.insurer.license
    if not license:
        return PayerDecision(
            allowed=False,
            payer_license="",
            reason="claim names no paying insurer",
            list_version=allow_list.version,
        )
    payer = allow_list.find(license)
    if payer is None:
        return PayerDecision(
            allowed=False,
            payer_license=license,
            reason="payer is not on the allow-list",
            list_version=allow_list.version,
        )
    return PayerDecision(
        allowed=True,
        payer_license=license,
        reason=f"listed as {payer.model} (approved by {payer.approved_by})",
        list_version=allow_list.version,
    )


def load_allow_list(path: Path) -> PayerAllowList:
    with path.open(encoding="utf-8") as handle:
        return PayerAllowList.model_validate(yaml.safe_load(handle))
