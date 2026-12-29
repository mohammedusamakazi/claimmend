"""Named check functions. Each looks at one thing and returns hits; packs decide which run and how.

A check fills only the message, item and evidence (and a fix when the data for it already exists in
the claim, the code list or the patient's authorizations). The engine adds rule id, reason code,
severity and fix hint from the pack.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from claimmend.claims import Item, PastService
from claimmend.fhir import systems as s
from claimmend.fixes import (
    AddPreauthRef,
    Fix,
    RecalculateAmounts,
    ReplaceServiceCode,
    SetDiagnosisType,
    SetItemQuantity,
)
from claimmend.rules.engine import Hit, RuleContext, check

Params = dict[str, Any]


def _hit(message: str, item: int | None = None, fix: Fix | None = None, **evidence: Any) -> Hit:
    return Hit(
        rule_id="",
        reason_code="",
        severity="block",
        message=message,
        item_sequence=item,
        fix=fix,
        evidence={k: str(v) for k, v in evidence.items()},
    )


def _past(ctx: RuleContext) -> list[PastService]:
    """The patient's other billed services with the same payer (never this claim's own lines)."""
    claim = ctx.claim
    return [
        p
        for p in ctx.history
        if p.patient_id == claim.patient.id
        and p.payer_license == claim.coverage.payer_license
        and p.claim_identifier != claim.identifier
    ]


def _needs_preauth(ctx: RuleContext, item: Item, extra: list[str] | None = None) -> bool:
    """From the code list, the insurer contract, or a learned rule the owner approved."""
    service = ctx.codes.service(item.code)
    return (
        bool(service and service.preauth)
        or item.code in ctx.overlay.preauth_services
        or item.code in (extra or [])
    )


# ---------------------------------------------------------------- documentation (SE-1-x)


@check("vitals_present")
def vitals_present(ctx: RuleContext, params: Params) -> list[Hit]:
    required = params.get("required") or list(s.VITAL_SIGNS)
    missing = [v for v in required if (i := ctx.claim.info(v)) is None or i.quantity is None]
    return [_hit(f"Vital signs missing: {', '.join(missing)}", missing=", ".join(missing))] if missing else []


@check("text_present")
def text_present(ctx: RuleContext, params: Params) -> list[Hit]:
    category, minimum = params["category"], int(params.get("min_chars", 3))
    info = ctx.claim.info(category)
    text = (info.text or "").strip() if info else ""
    if not text:
        return [_hit(f"{category} is missing", category=category)]
    if len(text) < minimum:
        return [_hit(f"{category} is too short ({len(text)} characters)", category=category, text=text)]
    return []


@check("investigation_present")
def investigation_present(ctx: RuleContext, params: Params) -> list[Hit]:
    kinds = set(params.get("kinds", ["lab", "imaging"]))
    billed = [
        i.code
        for i in ctx.claim.items
        if (svc := ctx.codes.service(i.code)) is not None and svc.kind in kinds
    ]
    info = ctx.claim.info("investigation-result")
    if billed and (info is None or not info.code):
        return [_hit("Investigations billed without an investigation result", services=", ".join(billed))]
    return []


@check("diagnosis_type")
def diagnosis_type(ctx: RuleContext, params: Params) -> list[Hit]:
    claim = ctx.claim
    if not claim.diagnoses:
        return [_hit("Claim has no diagnosis")]
    untyped = [d.sequence for d in claim.diagnoses if not d.type]
    principal = claim.principal_diagnoses()
    if len(principal) == 1 and not untyped:
        return []
    fix: Fix | None = None
    if not principal and claim.diagnoses[0].sequence in untyped:
        fix = SetDiagnosisType(sequence=claim.diagnoses[0].sequence, diagnosis_type="principal")
    elif len(principal) > 1:
        fix = SetDiagnosisType(sequence=principal[-1].sequence, diagnosis_type="secondary")
    return [
        _hit(
            f"Expected one principal diagnosis, found {len(principal)}; untyped: {untyped or 'none'}",
            fix=fix,
            principal=len(principal),
        )
    ]


@check("quantity_valid")
def quantity_valid(ctx: RuleContext, params: Params) -> list[Hit]:
    hits = []
    for item in ctx.claim.items:
        service = ctx.codes.service(item.code)
        limit = service.max_quantity if service and service.max_quantity else params.get("default_max")
        if item.quantity is None or item.quantity <= 0:
            fix = SetItemQuantity(sequence=item.sequence, quantity=Decimal("1"))
            hits.append(_hit(f"Line {item.sequence}: quantity missing", item=item.sequence, fix=fix))
        elif limit and item.quantity > limit:
            hits.append(
                _hit(
                    f"Line {item.sequence}: quantity {item.quantity} above {limit} for {item.code}",
                    item=item.sequence,
                    quantity=item.quantity,
                    limit=limit,
                )
            )
    return hits


@check("occupation_present")
def occupation_present(ctx: RuleContext, params: Params) -> list[Hit]:
    occupation = (ctx.claim.patient.occupation or "").strip()
    if not occupation or occupation in set(params.get("not_accepted", ["unknown"])):
        return [_hit(f"Patient occupation missing or not accepted ({occupation or 'empty'})")]
    return []


# ---------------------------------------------------------------- dates (AD-2-x)


@check("birth_before_service")
def birth_before_service(ctx: RuleContext, params: Params) -> list[Hit]:
    born = ctx.claim.patient.birth_date
    return [
        _hit(f"Line {i.sequence}: serviced {i.serviced} before birth {born}", item=i.sequence)
        for i in ctx.claim.items
        if i.serviced < born
    ]


@check("death_before_service")
def death_before_service(ctx: RuleContext, params: Params) -> list[Hit]:
    died = ctx.claim.patient.deceased_date
    if died is None:
        return []
    return [
        _hit(f"Line {i.sequence}: serviced {i.serviced} after date of death", item=i.sequence)
        for i in ctx.claim.items
        if i.serviced > died
    ]


@check("coverage_active")
def coverage_active(ctx: RuleContext, params: Params) -> list[Hit]:
    start = ctx.claim.coverage.start
    if start is None:
        return []
    return [
        _hit(f"Line {i.sequence}: serviced {i.serviced} before coverage start {start}", item=i.sequence)
        for i in ctx.claim.items
        if i.serviced < start
    ]


@check("duplicate_service")
def duplicate_service(ctx: RuleContext, params: Params) -> list[Hit]:
    seen: set[tuple[str, date]] = {(p.code, p.serviced) for p in _past(ctx)}
    hits = []
    for item in ctx.claim.items:
        key = (item.code, item.serviced)
        if key in seen:
            hits.append(
                _hit(
                    f"Line {item.sequence}: {item.code} already billed on {item.serviced}", item=item.sequence
                )
            )
        seen.add(key)
    return hits


@check("submission_window")
def submission_window(ctx: RuleContext, params: Params) -> list[Hit]:
    if ctx.submit_date is None:
        return []
    days = int(params.get("days", 30))
    age = (ctx.submit_date - ctx.claim.service_date()).days
    if age > days:
        return [_hit(f"Service is {age} days old; limit is {days}", age=age, limit=days)]
    warn_at = params.get("warn_within")
    if warn_at is not None and age > days - int(warn_at):
        return [_hit(f"Only {days - age} days left to submit", age=age, limit=days)]
    return []


@check("auth_valid_on_service")
def auth_valid_on_service(ctx: RuleContext, params: Params) -> list[Hit]:
    by_ref = {a.ref: a for a in ctx.auths}
    hits = []
    for ref in ctx.claim.preauth_refs:
        auth = by_ref.get(ref)
        if auth is None:
            continue
        for item in ctx.claim.items:
            if item.code in auth.services and not auth.start <= item.serviced <= auth.end:
                hits.append(
                    _hit(
                        f"Line {item.sequence}: serviced {item.serviced} outside authorization {ref} "
                        f"({auth.start} to {auth.end})",
                        item=item.sequence,
                    )
                )
    return hits


# ---------------------------------------------------------------- age and gender (AD-3-x)


@check("diagnosis_demographics")
def diagnosis_demographics(ctx: RuleContext, params: Params) -> list[Hit]:
    field = params["field"]  # "age" or "gender"
    claim = ctx.claim
    age = claim.age_on(claim.service_date())
    hits = []
    for dx in claim.diagnoses:
        code = ctx.codes.diagnosis(dx.code)
        if code is None:
            continue
        if field == "age" and not code.age_ok(age):
            hits.append(_hit(f"Diagnosis {dx.code} does not fit age {age}", code=dx.code, age=age))
        if field == "gender" and not code.gender_ok(claim.patient.gender):
            hits.append(_hit(f"Diagnosis {dx.code} does not fit gender {claim.patient.gender}", code=dx.code))
    return hits


@check("service_demographics")
def service_demographics(ctx: RuleContext, params: Params) -> list[Hit]:
    field = params["field"]
    claim = ctx.claim
    hits = []
    for item in claim.items:
        code = ctx.codes.service(item.code)
        if code is None:
            continue
        age = claim.age_on(item.serviced)
        if field == "age" and not code.age_ok(age):
            hits.append(_hit(f"Line {item.sequence}: {item.code} does not fit age {age}", item=item.sequence))
        if field == "gender" and not code.gender_ok(claim.patient.gender):
            hits.append(
                _hit(
                    f"Line {item.sequence}: {item.code} does not fit gender {claim.patient.gender}",
                    item=item.sequence,
                )
            )
    return hits


# ---------------------------------------------------------------- billing (BE-1-x)


@check("preauth_present")
def preauth_present(ctx: RuleContext, params: Params) -> list[Hit]:
    claim = ctx.claim
    hits = []
    for item in claim.items:
        if not _needs_preauth(ctx, item, params.get("extra_codes")):
            continue
        referenced = [a for a in ctx.auths if a.ref in claim.preauth_refs and item.code in a.services]
        if referenced or (claim.preauth_refs and not ctx.auths):
            continue  # referenced, or referenced to an authorization we cannot see: BE-1-5 decides
        held = next(
            (
                a
                for a in ctx.auths
                if a.patient_id == claim.patient.id
                and a.payer_license == claim.coverage.payer_license
                and item.code in a.services
                and a.start <= item.serviced <= a.end
            ),
            None,
        )
        fix = AddPreauthRef(ref=held.ref) if held else None
        hits.append(
            _hit(
                f"Line {item.sequence}: {item.code} needs prior authorization"
                + (f"; authorization {held.ref} exists but is not referenced" if held else ""),
                item=item.sequence,
                fix=fix,
            )
        )
    return hits


@check("preauth_matches")
def preauth_matches(ctx: RuleContext, params: Params) -> list[Hit]:
    claim = ctx.claim
    auths = [a for a in ctx.auths if a.ref in claim.preauth_refs]
    hits = []
    for item in claim.items:
        if not _needs_preauth(ctx, item, params.get("extra_codes")) or not auths:
            continue
        approved = sum((a.services.get(item.code, Decimal("0")) for a in auths), Decimal("0"))
        if approved == 0:
            hits.append(
                _hit(f"Line {item.sequence}: {item.code} is not in the authorization", item=item.sequence)
            )
        elif (item.quantity or Decimal("0")) > approved:
            hits.append(
                _hit(
                    f"Line {item.sequence}: quantity {item.quantity} above the {approved} authorized",
                    item=item.sequence,
                    fix=SetItemQuantity(sequence=item.sequence, quantity=approved),
                )
            )
    return hits


@check("amounts_consistent")
def amounts_consistent(ctx: RuleContext, params: Params) -> list[Hit]:
    claim = ctx.claim
    tolerance = Decimal(str(params.get("tolerance", "0.01")))
    hits = []
    for item in claim.items:
        if abs(item.net - item.expected_net()) > tolerance:
            hits.append(
                _hit(
                    f"Line {item.sequence}: net {item.net}, expected {item.expected_net()}",
                    item=item.sequence,
                    fix=RecalculateAmounts(),
                )
            )
    if not hits and abs(claim.total - claim.expected_total()) > tolerance:
        hits.append(
            _hit(
                f"Total {claim.total} but lines add up to {claim.expected_total()}", fix=RecalculateAmounts()
            )
        )
    return hits


# ---------------------------------------------------------------- coverage (CV-x-x)


@check("followup_window")
def followup_window(ctx: RuleContext, params: Params) -> list[Hit]:
    claim = ctx.claim
    days = int(params.get("days", 14))
    followup_code = params.get("followup_code", "DEMO-FUP")
    kinds = {"consultation", "followup"}
    consults = {c.code for c in ctx.codes.services if c.kind in kinds}
    earlier = [p for p in _past(ctx) if p.code in consults and p.specialty == claim.practitioner.specialty]
    followup = ctx.codes.service(followup_code)
    hits = []
    for item in claim.items:
        service = ctx.codes.service(item.code)
        if service is None or service.kind != "consultation":
            continue
        window = [p for p in earlier if timedelta(0) < item.serviced - p.serviced <= timedelta(days=days)]
        if not window:
            continue
        last = max(window, key=lambda p: p.serviced)
        fix = (
            ReplaceServiceCode(
                sequence=item.sequence,
                code=followup.code,
                display=followup.display,
                unit_price=followup.price,
            )
            if followup
            else None
        )
        hits.append(
            _hit(
                f"Line {item.sequence}: consultation {(item.serviced - last.serviced).days} days after the "
                f"consultation on {last.serviced}; within the {days}-day follow-up period",
                item=item.sequence,
                fix=fix,
                previous=last.claim_identifier,
            )
        )
    return hits


@check("frequency_limit")
def frequency_limit(ctx: RuleContext, params: Params) -> list[Hit]:
    past = _past(ctx)
    hits = []
    for item in ctx.claim.items:
        learned = params.get("limits", {}).get(item.code)
        limit = tuple(learned) if learned else ctx.overlay.max_per_days.get(item.code)
        if limit is None and (service := ctx.codes.service(item.code)) is not None:
            limit = service.max_per_days
        if limit is None:
            continue
        times, days = limit
        recent = [p for p in past if p.code == item.code and 0 <= (item.serviced - p.serviced).days < days]
        if len(recent) >= times:
            hits.append(
                _hit(
                    f"Line {item.sequence}: {item.code} billed {len(recent)}x in the last {days} days; "
                    f"limit is {times}",
                    item=item.sequence,
                    last=max(p.serviced for p in recent),
                )
            )
    return hits
