"""Rule engine: versioned rule packs (YAML data) run by named check functions (code).

A rule says which official NPHIES rejection reason it prevents (`maps_to`), which claims it applies
to, which check runs and with which parameters, how severe a hit is and how to fix it. Insurer
overlays from the clinic profile change parameters per insurer (for example the follow-up window),
and approved learned rules add per-insurer parameters on top. No model is involved: rules are exact
and auditable.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import jsonschema
import yaml
from pydantic import BaseModel, Field

from claimmend.claims import Claim, PastService, PriorAuthorization
from claimmend.codes import CodeList
from claimmend.config import InsurerOverlay
from claimmend.fixes import Fix

PACKS_DIR = Path(__file__).resolve().parent / "packs"
SCHEMA_PATH = Path(__file__).resolve().parent / "rule-pack.schema.json"
Severity = Literal["block", "warn", "info"]


class AppliesTo(BaseModel):
    claim_type: str = "professional"
    subtypes: list[str] = Field(default_factory=lambda: ["op"])
    uses: list[str] = Field(default_factory=lambda: ["claim", "preauthorization"])


class RuleSpec(BaseModel):
    id: str
    maps_to: str  # official adjudication-reason code
    title: str
    applies_to: AppliesTo = Field(default_factory=AppliesTo)
    check: str
    params: dict[str, Any] = Field(default_factory=dict)
    overlay_params: dict[str, str] = Field(default_factory=dict)  # param -> InsurerOverlay field
    severity: Severity = "block"
    fix_hint: str = ""
    source: str = ""
    version: int = 1


class RulePack(BaseModel):
    name: str
    version: int
    country: str
    guide: str  # the implementation guide the codes come from
    rules: list[RuleSpec]


@dataclass
class RuleContext:
    claim: Claim
    codes: CodeList
    overlay: InsurerOverlay
    history: list[PastService] = field(default_factory=list)  # this patient's other billed services
    auths: list[PriorAuthorization] = field(default_factory=list)  # this patient's authorizations
    submit_date: date | None = None  # when the claim will be sent (today for a draft)


class Hit(BaseModel):
    rule_id: str
    reason_code: str
    severity: Severity
    message: str
    item_sequence: int | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    fix: Fix | None = None  # a deterministic fix, when the data to make it already exists
    fix_hint: str = ""


Check = Callable[[RuleContext, dict[str, Any]], list[Hit]]
CHECKS: dict[str, Check] = {}


def check(name: str) -> Callable[[Check], Check]:
    def register(fn: Check) -> Check:
        CHECKS[name] = fn
        return fn

    return register


@lru_cache
def _schema() -> dict[str, Any]:
    import json

    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def load_pack(name: str, directory: Path = PACKS_DIR) -> RulePack:
    with (directory / f"{name}.yaml").open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    jsonschema.validate(data, _schema())
    pack = RulePack.model_validate(data)
    import claimmend.rules.checks  # noqa: F401  (registers the check functions)

    unknown = [r.check for r in pack.rules if r.check not in CHECKS]
    if unknown:
        raise ValueError(f"pack {name} uses unknown checks: {', '.join(sorted(set(unknown)))}")
    ids = [r.id for r in pack.rules]
    if len(ids) != len(set(ids)):
        raise ValueError(f"pack {name} has duplicate rule ids")
    return pack


def _applies(rule: RuleSpec, claim: Claim) -> bool:
    a = rule.applies_to
    return claim.claim_type == a.claim_type and claim.subtype in a.subtypes and claim.use in a.uses


def run_rules(
    packs: list[RulePack], ctx: RuleContext, learned: dict[str, dict[str, Any]] | None = None
) -> list[Hit]:
    """Run every applicable rule. `learned` maps rule id -> approved per-insurer parameters."""
    hits: list[Hit] = []
    for pack in packs:
        for rule in pack.rules:
            if not _applies(rule, ctx.claim):
                continue
            params = dict(rule.params)
            for param, overlay_field in rule.overlay_params.items():
                params[param] = getattr(ctx.overlay, overlay_field)
            params.update((learned or {}).get(rule.id, {}))
            for hit in CHECKS[rule.check](ctx, params):
                hits.append(
                    hit.model_copy(
                        update={
                            "rule_id": rule.id,
                            "reason_code": rule.maps_to,
                            "severity": rule.severity,
                            "fix_hint": rule.fix_hint,
                        }
                    )
                )
    return hits
