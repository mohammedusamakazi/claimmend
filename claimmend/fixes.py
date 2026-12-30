"""Typed claim fixes, applied to the claim bundle exactly as the HIS sent it.

Only these edits exist. Each one changes a small, named part of the original FHIR document, so
everything else the HIS sent is kept byte for byte. There is deliberately no fix that changes a date
of service, the patient or member identity, or adds a service or a diagnosis.

`apply_fix` returns the new bundle and the change in the claim total. The executor recomputes that
delta itself before writing, so an increase can never pass with a single approval.
"""

from __future__ import annotations

import copy
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from claimmend.fhir import systems as s

Json = dict[str, Any]
TEXT_CATEGORIES = frozenset({*s.NARRATIVE_ELEMENTS, s.CHIEF_COMPLAINT})


class FixError(ValueError):
    pass


class SetSupportingText(BaseModel):
    """Copy documentation the doctor already wrote in the note into the claim (quote required)."""

    kind: Literal["set_supporting_text"] = "set_supporting_text"
    category: str
    text: str = Field(min_length=1, max_length=250)


class SetVitalSign(BaseModel):
    kind: Literal["set_vital_sign"] = "set_vital_sign"
    category: str
    value: Decimal


class SetDiagnosisType(BaseModel):
    kind: Literal["set_diagnosis_type"] = "set_diagnosis_type"
    sequence: int
    diagnosis_type: Literal["principal", "secondary"]


class SetItemQuantity(BaseModel):
    kind: Literal["set_item_quantity"] = "set_item_quantity"
    sequence: int
    quantity: Decimal = Field(gt=0)


class RecalculateAmounts(BaseModel):
    """Make each item's net equal quantity x unit price + tax, and the total the sum of nets."""

    kind: Literal["recalculate_amounts"] = "recalculate_amounts"


class AddPreauthRef(BaseModel):
    kind: Literal["add_preauth_ref"] = "add_preauth_ref"
    ref: str


class SetOccupation(BaseModel):
    kind: Literal["set_occupation"] = "set_occupation"
    occupation: str


class ReplaceServiceCode(BaseModel):
    """A coder's correction of a service code on an existing line (e.g. bill as follow-up)."""

    kind: Literal["replace_service_code"] = "replace_service_code"
    sequence: int
    code: str
    display: str = ""
    unit_price: Decimal


class AddAttachment(BaseModel):
    """Reference a document the HIS already holds for this encounter."""

    kind: Literal["add_attachment"] = "add_attachment"
    title: str
    url: str  # where the HIS serves the document
    size: int
    hash: str  # base64 SHA-1 of the document, as FHIR Attachment.hash
    creation: str  # YYYY-MM-DD
    content_type: str = "application/pdf"


Fix = Annotated[
    SetSupportingText
    | SetVitalSign
    | SetDiagnosisType
    | SetItemQuantity
    | RecalculateAmounts
    | AddPreauthRef
    | SetOccupation
    | ReplaceServiceCode
    | AddAttachment,
    Field(discriminator="kind"),
]

# Fixes that change codes need the coder role; the rest need billing staff.
CODER_FIXES = frozenset({"set_diagnosis_type", "replace_service_code"})


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _num(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


def _find(bundle: Json, kind: str) -> Json:
    for entry in bundle.get("entry", []):
        if entry.get("resource", {}).get("resourceType") == kind:
            return entry["resource"]
    raise FixError(f"bundle has no {kind}")


def _category(info: Json) -> str:
    return str(info.get("category", {}).get("coding", [{}])[0].get("code", ""))


def _info(claim: Json, category: str) -> Json | None:
    return next((i for i in claim.get("supportingInfo", []) if _category(i) == category), None)


def _new_info(claim: Json, category: str) -> Json:
    infos = claim.setdefault("supportingInfo", [])
    info = {
        "sequence": max((i.get("sequence", 0) for i in infos), default=0) + 1,
        "category": {"coding": [{"system": s.INFO_CATEGORY, "code": category}]},
    }
    infos.append(info)
    return info


def _item(claim: Json, sequence: int) -> Json:
    item = next((i for i in claim.get("item", []) if i.get("sequence") == sequence), None)
    if item is None:
        raise FixError(f"claim has no item {sequence}")
    return item


def _tax(item: Json) -> Decimal:
    ext = next((e for e in item.get("extension", []) if e.get("url", "").endswith("extension-tax")), None)
    return _num((ext or {}).get("valueMoney", {}).get("value"))


def _rebase(item: Json, quantity: Decimal | None = None, unit: Decimal | None = None) -> None:
    """Change quantity or unit price and scale the line's tax with it (same rate)."""
    old_base = _num(item.get("quantity", {}).get("value")) * _num(item.get("unitPrice", {}).get("value"))
    if quantity is not None:
        item["quantity"] = {"value": float(quantity)}
    if unit is not None:
        item["unitPrice"] = {"value": float(_money(unit)), "currency": "SAR"}
    new_base = _num(item.get("quantity", {}).get("value")) * _num(item.get("unitPrice", {}).get("value"))
    ext = next((e for e in item.get("extension", []) if e.get("url", "").endswith("extension-tax")), None)
    if ext is not None:
        rate = _tax(item) / old_base if old_base else Decimal("0")
        ext["valueMoney"] = {"value": float(_money(new_base * rate)), "currency": "SAR"}


def _recalculate(claim: Json, only: int | None = None) -> None:
    for item in claim.get("item", []):
        if only is not None and item.get("sequence") != only:
            continue
        quantity = _num(item.get("quantity", {}).get("value"))
        unit = _num(item.get("unitPrice", {}).get("value"))
        item.setdefault("net", {"currency": "SAR"})["value"] = float(_money(quantity * unit + _tax(item)))
    total = sum((_num(i.get("net", {}).get("value")) for i in claim.get("item", [])), Decimal("0"))
    claim.setdefault("total", {"currency": "SAR"})["value"] = float(_money(total))


def claim_total(bundle: Json) -> Decimal:
    return _money(_num(_find(bundle, "Claim").get("total", {}).get("value")))


def apply_fix(bundle: Json, fix: Fix) -> tuple[Json, Decimal]:
    before = claim_total(bundle)
    out = copy.deepcopy(bundle)
    claim = _find(out, "Claim")
    match fix:
        case SetSupportingText():
            if fix.category not in TEXT_CATEGORIES:
                raise FixError(f"{fix.category} is not a text element")
            info = _info(claim, fix.category) or _new_info(claim, fix.category)
            if fix.category == s.CHIEF_COMPLAINT:
                code = info.setdefault("code", {})
                code["text"] = fix.text
                if not code.get("coding"):
                    raise FixError("chief complaint needs its code in the HIS; only the text is copied")
            else:
                info["valueString"] = fix.text
        case SetVitalSign():
            if fix.category not in s.VITAL_SIGNS:
                raise FixError(f"{fix.category} is not a vital sign")
            info = _info(claim, fix.category) or _new_info(claim, fix.category)
            info.setdefault("timingPeriod", {"start": claim["created"], "end": claim["created"]})
            info["valueQuantity"] = {
                "value": float(fix.value),
                "system": s.UCUM,
                "code": s.VITAL_UNITS[fix.category],
            }
        case SetDiagnosisType():
            target = next((d for d in claim.get("diagnosis", []) if d.get("sequence") == fix.sequence), None)
            if target is None:
                raise FixError(f"claim has no diagnosis {fix.sequence}")
            target["type"] = [{"coding": [{"system": s.DIAGNOSIS_TYPE, "code": fix.diagnosis_type}]}]
        case SetItemQuantity():
            _rebase(_item(claim, fix.sequence), quantity=fix.quantity)
            _recalculate(claim, only=fix.sequence)
        case RecalculateAmounts():
            _recalculate(claim)
        case AddPreauthRef():
            insurance = claim.get("insurance") or []
            if not insurance:
                raise FixError("claim has no insurance entry")
            refs = insurance[0].setdefault("preAuthRef", [])
            if fix.ref not in refs:
                refs.append(fix.ref)
        case SetOccupation():
            patient = _find(out, "Patient")
            patient["extension"] = [
                e
                for e in patient.get("extension", [])
                if not e.get("url", "").endswith("extension-occupation")
            ] + [
                {
                    "url": s.extension("extension-occupation"),
                    "valueCodeableConcept": {"coding": [{"system": s.OCCUPATION, "code": fix.occupation}]},
                }
            ]
        case ReplaceServiceCode():
            item = _item(claim, fix.sequence)
            coding: Json = {"system": s.SERVICES, "code": fix.code}
            if fix.display:
                coding["display"] = fix.display
            item["productOrService"] = {"coding": [coding]}
            _rebase(item, unit=fix.unit_price)
            _recalculate(claim, only=fix.sequence)
        case AddAttachment():
            info = _new_info(claim, "attachment")
            info["valueAttachment"] = {
                "contentType": fix.content_type,
                "title": fix.title,
                "creation": fix.creation,
                "url": fix.url,
                "size": fix.size,
                "hash": fix.hash,
            }
    return out, claim_total(out) - before
