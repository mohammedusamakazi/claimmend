"""The HIS adapter interface: the only clinic-specific code in ClaimMend.

An adapter reads what the clinic's system produces (claim drafts, visit notes, claim responses,
prior authorizations) and writes fixed claim drafts back to a staging area the HIS imports. It never
submits anything: the HIS stays the certified NPHIES connection (design decision D2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Json = dict[str, Any]
InboundKind = Literal["claim", "note", "response", "prior_auth"]


class AdapterError(RuntimeError):
    pass


@dataclass
class Inbound:
    kind: InboundKind
    key: str  # stable id of the source item (file name, FHIR id): used for idempotency
    bundle: Json | None = None  # claim, response or prior-auth bundle
    encounter: str | None = None  # for notes
    text: str | None = None  # note text
    pages: list[str] = field(default_factory=list)
    language: str | None = None


class HisAdapter(Protocol):
    name: str
    # True when write_draft carries only the Claim resource: fixes to other resources (the Patient's
    # occupation) must then be entered in the HIS by staff, and are never reported as written.
    claim_only: bool

    def fetch(self) -> list[Inbound]:
        """New items since the last call. Items are acknowledged with `ack` once stored."""
        ...

    def ack(self, item: Inbound) -> None: ...

    def write_draft(self, claim_identifier: str, bundle: Json, idempotency_key: str) -> str:
        """Write a fixed draft for the HIS to import. Same key, same file: retries never duplicate."""
        ...
