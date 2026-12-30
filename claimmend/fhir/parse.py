"""Read NPHIES message bundles into the typed claim model.

Tolerant by design: an HIS draft may be incomplete (that is what ClaimMend is there to catch), so a
missing optional element becomes `None` or an empty list instead of an exception. Only what is needed
to identify the claim (Claim, Patient, Coverage, insurer) must be present.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

from claimmend.claims import (
    Claim,
    ClaimOutcome,
    ClaimResponse,
    Coverage,
    Diagnosis,
    Encounter,
    Gender,
    Item,
    Organization,
    Patient,
    Practitioner,
    SupportingInfo,
)
from claimmend.fhir import systems as s

Json = dict[str, Any]


class BundleError(ValueError):
    """The bundle is not a claim message ClaimMend can read."""


def _resources(bundle: Json) -> dict[str, Json]:
    """Index entries by `Type/id`."""
    if bundle.get("resourceType") != "Bundle":
        raise BundleError("not a FHIR Bundle")
    index: dict[str, Json] = {}
    for entry in bundle.get("entry", []):
        resource = entry.get("resource") or {}
        if "resourceType" in resource and "id" in resource:
            index[f"{resource['resourceType']}/{resource['id']}"] = resource
    return index


def _first(index: dict[str, Json], kind: str) -> Json | None:
    return next((r for key, r in index.items() if key.startswith(f"{kind}/")), None)


def _deref(index: dict[str, Json], ref: Json | None) -> Json | None:
    if not ref or "reference" not in ref:
        return None
    key = "/".join(str(ref["reference"]).split("/")[-2:])
    return index.get(key)


def _code(concept: Json | None) -> str | None:
    if not concept:
        return None
    codings = concept.get("coding") or []
    return codings[0].get("code") if codings else None


def _coding(concept: Json | None) -> Json:
    codings = (concept or {}).get("coding") or []
    return cast(Json, codings[0]) if codings else {}


def _ext(resource: Json, name: str) -> Json | None:
    url = s.extension(name)
    return next((e for e in resource.get("extension", []) if e.get("url") == url), None)


def _money(value: Json | None) -> Decimal:
    if not value or value.get("value") is None:
        return Decimal("0")
    return Decimal(str(value["value"]))


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def _identifier(resource: Json, system: str | None = None) -> str:
    for ident in resource.get("identifier", []):
        if system is None or ident.get("system") == system:
            return str(ident.get("value", ""))
    return ""


def _patient(resource: Json) -> Patient:
    name = (resource.get("name") or [{}])[0]
    occupation = _ext(resource, "extension-occupation")
    deceased = resource.get("deceasedDateTime")
    return Patient(
        id=resource["id"],
        identifier=_identifier(resource),
        family=name.get("family", ""),
        given=list(name.get("given", [])),
        gender=cast(Gender, resource.get("gender", "unknown")),
        birth_date=date.fromisoformat(resource["birthDate"]),
        deceased_date=_date(deceased),
        occupation=_code(occupation.get("valueCodeableConcept")) if occupation else None,
        phone=next((t.get("value") for t in resource.get("telecom", [])), None),
    )


def _supporting(entry: Json) -> SupportingInfo:
    category = _code(entry.get("category")) or ""
    info = SupportingInfo(sequence=int(entry.get("sequence", 0)), category=category)
    if "valueQuantity" in entry:
        info.quantity = Decimal(str(entry["valueQuantity"].get("value")))
        info.unit = entry["valueQuantity"].get("code")
    if "valueString" in entry:
        info.text = entry["valueString"]
    if "code" in entry:
        coding = _coding(entry["code"])
        info.code = coding.get("code")
        info.code_system = coding.get("system")
        info.text = info.text or entry["code"].get("text") or coding.get("display")
    if "valueAttachment" in entry:
        info.attachment_title = entry["valueAttachment"].get("title")
        info.attachment = dict(entry["valueAttachment"])
    return info


def _item(entry: Json) -> Item:
    share = _ext(entry, "extension-patient-share")
    tax = _ext(entry, "extension-tax")
    invoice = _ext(entry, "extension-patientInvoice")
    coding = _coding(entry.get("productOrService"))
    serviced = entry.get("servicedDate") or (entry.get("servicedPeriod") or {}).get("start")
    quantity = entry.get("quantity", {}).get("value")
    return Item(
        sequence=int(entry["sequence"]),
        system=coding.get("system", ""),
        code=coding.get("code", ""),
        display=coding.get("display", ""),
        serviced=date.fromisoformat(str(serviced)[:10]),
        quantity=Decimal(str(quantity)) if quantity is not None else None,
        unit_price=_money(entry.get("unitPrice")),
        tax=_money(tax.get("valueMoney")) if tax else Decimal("0"),
        patient_share=_money(share.get("valueMoney")) if share else Decimal("0"),
        net=_money(entry.get("net")),
        diagnosis_sequences=[int(x) for x in entry.get("diagnosisSequence", [])],
        information_sequences=[int(x) for x in entry.get("informationSequence", [])],
        invoice=str((invoice or {}).get("valueIdentifier", {}).get("value", "")),
    )


def parse_claim(bundle: Json) -> Claim:
    index = _resources(bundle)
    claim = _first(index, "Claim")
    if claim is None:
        raise BundleError("bundle has no Claim")
    patient = _deref(index, claim.get("patient"))
    insurer = _deref(index, claim.get("insurer"))
    provider = _deref(index, claim.get("provider"))
    coverage_ref = (claim.get("insurance") or [{}])[0].get("coverage")
    coverage = _deref(index, coverage_ref)
    if patient is None or insurer is None or coverage is None:
        raise BundleError("claim must reference a Patient, an insurer and a Coverage in the bundle")
    team = (claim.get("careTeam") or [{}])[0]
    practitioner = _deref(index, team.get("provider")) or {"id": "", "name": [{}]}
    encounter_ext = _ext(claim, "extension-encounter")
    encounter = _deref(index, encounter_ext.get("valueReference") if encounter_ext else None)
    episode = _ext(claim, "extension-episode")
    identifier = (claim.get("identifier") or [{}])[0]
    period = (coverage or {}).get("period", {})
    plan: Json = next(iter(coverage.get("class", [])), {})
    p_name = (practitioner.get("name") or [{}])[0]

    if encounter is not None:
        event = _ext(encounter, "extension-serviceEventType")
        enc = Encounter(
            id=encounter["id"],
            identifier=_identifier(encounter),
            start=datetime.fromisoformat(encounter["period"]["start"]),
            service_event_type=cast(Any, _code(event.get("valueCodeableConcept")) if event else "ICSE"),
            service_type=_code(encounter.get("serviceType")) or "acute-care",
        )
    else:
        enc = Encounter(id="", identifier="", start=datetime.fromisoformat(claim["created"]))

    return Claim(
        id=claim["id"],
        identifier=str(identifier.get("value", "")),
        identifier_system=str(identifier.get("system", "")),
        use=claim.get("use", "claim"),
        claim_type=_code(claim.get("type")) or "professional",
        subtype=_code(claim.get("subType")) or "op",
        created=datetime.fromisoformat(claim["created"]),
        episode=str((episode or {}).get("valueIdentifier", {}).get("value", "")),
        provider=Organization(
            id=(provider or {}).get("id", ""),
            license=_identifier(provider or {}, s.PROVIDER_LICENSE),
            name=(provider or {}).get("name", ""),
        ),
        insurer=Organization(
            id=insurer["id"],
            license=_identifier(insurer, s.PAYER_LICENSE),
            name=insurer.get("name", ""),
        ),
        patient=_patient(patient),
        coverage=Coverage(
            id=coverage["id"],
            member_id=_identifier(coverage),
            payer_license=_identifier(insurer, s.PAYER_LICENSE),
            start=_date(period.get("start")),
            end=_date(period.get("end")),
            plan=str(plan.get("value", "")),
            network=str(coverage.get("network", "")),
            relationship=_code(coverage.get("relationship")) or "self",
        ),
        practitioner=Practitioner(
            id=practitioner.get("id", ""),
            license=_identifier(practitioner, s.PRACTITIONER_LICENSE),
            family=p_name.get("family", ""),
            given=list(p_name.get("given", [])),
            specialty=_code(team.get("qualification")) or "",
        ),
        encounter=enc,
        supporting_info=[_supporting(e) for e in claim.get("supportingInfo", [])],
        diagnoses=[
            Diagnosis(
                sequence=int(d.get("sequence", 0)),
                code=_coding(d.get("diagnosisCodeableConcept")).get("code", ""),
                display=_coding(d.get("diagnosisCodeableConcept")).get("display", ""),
                type=_code((d.get("type") or [None])[0]),
            )
            for d in claim.get("diagnosis", [])
        ],
        items=[_item(e) for e in claim.get("item", [])],
        total=_money(claim.get("total")),
        preauth_refs=list((claim.get("insurance") or [{}])[0].get("preAuthRef", [])),
    )


def parse_claim_response(bundle: Json) -> ClaimResponse:
    index = _resources(bundle)
    response = _first(index, "ClaimResponse")
    if response is None:
        raise BundleError("bundle has no ClaimResponse")
    insurer = _deref(index, response.get("insurer")) or {}
    outcome_ext = _ext(response, "extension-adjudication-outcome")
    items: list[ClaimOutcome] = []
    for entry in response.get("item", []):
        ext = _ext(entry, "extension-adjudication-outcome")
        eligible = benefit = Decimal("0")
        reasons: list[str] = []
        for adj in entry.get("adjudication", []):
            category = _code(adj.get("category"))
            if category == "eligible":
                eligible = _money(adj.get("amount"))
            elif category == "benefit":
                benefit = _money(adj.get("amount"))
            for coding in (adj.get("reason") or {}).get("coding", []):
                if coding.get("code") and coding["code"] not in reasons:
                    reasons.append(coding["code"])
        items.append(
            ClaimOutcome(
                item_sequence=int(entry["itemSequence"]),
                outcome=cast(Any, _code(ext.get("valueCodeableConcept")) if ext else "approved"),
                reasons=reasons,
                eligible=eligible,
                benefit=benefit,
            )
        )
    request = response.get("request", {}).get("identifier", {})
    notes = response.get("processNote") or []
    return ClaimResponse(
        id=response["id"],
        claim_identifier=str(request.get("value", "")),
        insurer_license=_identifier(insurer, s.PAYER_LICENSE),
        created=datetime.fromisoformat(str(response["created"])),
        outcome=cast(Any, _code(outcome_ext.get("valueCodeableConcept")) if outcome_ext else "approved"),
        items=items,
        errors=[_code(e.get("code")) or "" for e in response.get("error", [])],
        note=str(notes[0].get("text", "")) if notes else "",
    )
