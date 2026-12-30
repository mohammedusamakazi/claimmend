"""Build NPHIES message bundles from the typed claim model.

Used by the synthetic generator and the simulators. The shapes follow the official examples in
nphies-fs 1.0.0 (Claim-173386, Bundle claim-request and claim-response), and every bundle built here is
validated with the HL7 FHIR Validator in CI (`fhir.yml`).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from claimmend.claims import Claim, ClaimResponse, SupportingInfo
from claimmend.fhir import systems as s

Json = dict[str, Any]


def _coding(system: str, code: str, display: str | None = None) -> Json:
    coding: Json = {"system": system, "code": code}
    if display:
        coding["display"] = display
    return {"coding": [coding]}


def _money(value: Decimal) -> Json:
    return {"value": float(value), "currency": "SAR"}


def _ref(kind: str, rid: str) -> Json:
    return {"reference": f"{kind}/{rid}"}


def _guid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _base_url(claim: Claim) -> str:
    return claim.identifier_system.rsplit("/identifiers/", 1)[0]


def _supporting(info: SupportingInfo, timing: str) -> Json:
    entry: Json = {"sequence": info.sequence, "category": _coding(s.INFO_CATEGORY, info.category)}
    if info.category in s.VITAL_SIGNS:
        entry["timingPeriod"] = {"start": timing, "end": timing}
        entry["valueQuantity"] = {
            "value": float(info.quantity or 0),
            "system": s.UCUM,
            "code": info.unit or s.VITAL_UNITS[info.category],
        }
    elif info.category == s.CHIEF_COMPLAINT:
        code: Json = _coding(info.code_system or s.SNOMED, info.code or "", info.text)
        if info.text:
            code["text"] = info.text
        entry["code"] = code
    elif info.category == "investigation-result":
        entry["code"] = _coding(s.INVESTIGATION_RESULT, info.code or "INP")
        if info.code == "IRA":  # results available: NPHIES rule BV-00846 requires the report itself
            entry["valueAttachment"] = info.attachment or {
                "contentType": "application/pdf",
                "title": info.attachment_title or "investigation-results.pdf",
                "creation": timing[:10],
            }
    elif info.category == "attachment":
        entry["valueAttachment"] = info.attachment or {
            "contentType": "application/pdf",
            "title": info.attachment_title or "document.pdf",
            "creation": timing[:10],
        }
    else:
        entry["valueString"] = info.text if info.text is not None else ""
    return entry


def claim_resource(claim: Claim) -> Json:
    base = _base_url(claim)
    created = claim.created.isoformat()
    profile = "professional-claim" if claim.use == "claim" else "professional-priorauth"
    resource: Json = {
        "resourceType": "Claim",
        "id": claim.id,
        "meta": {"profile": [s.profile(profile)]},
        "extension": [
            {
                "url": s.extension("extension-encounter"),
                "valueReference": _ref("Encounter", claim.encounter.id),
            },
            {
                "url": s.extension("extension-episode"),
                "valueIdentifier": {
                    "system": f"{base}/identifiers/episode",
                    "value": claim.episode,
                },
            },
        ],
        "identifier": [{"system": claim.identifier_system, "value": claim.identifier}],
        "status": "active",
        "type": _coding(s.CLAIM_TYPE, claim.claim_type),
        "subType": _coding(s.CLAIM_SUBTYPE, claim.subtype),
        "use": claim.use,
        "patient": _ref("Patient", claim.patient.id),
        "created": created,
        "insurer": _ref("Organization", claim.insurer.id),
        "provider": _ref("Organization", claim.provider.id),
        "priority": _coding(s.PROCESS_PRIORITY, "normal"),
        "payee": {"type": _coding(s.PAYEE_TYPE, "provider")},
        "careTeam": [
            {
                "sequence": 1,
                "provider": _ref("Practitioner", claim.practitioner.id),
                "role": _coding(s.CARE_TEAM_ROLE, "primary"),
                "qualification": _coding(s.PRACTICE_CODES, claim.practitioner.specialty),
            }
        ],
        "supportingInfo": [_supporting(i, created) for i in claim.supporting_info],
        "diagnosis": [
            {
                "sequence": d.sequence,
                "diagnosisCodeableConcept": _coding(s.ICD10AM, d.code, d.display or None),
                **({"type": [_coding(s.DIAGNOSIS_TYPE, d.type)]} if d.type else {}),
            }
            for d in claim.diagnoses
        ],
        "insurance": [
            {
                "sequence": 1,
                "focal": True,
                "coverage": _ref("Coverage", claim.coverage.id),
                **({"preAuthRef": list(claim.preauth_refs)} if claim.preauth_refs else {}),
            }
        ],
        "item": [],
        "total": _money(claim.total),
    }
    for item in claim.items:
        entry: Json = {
            "extension": [
                {
                    "url": s.extension("extension-patient-share"),
                    "valueMoney": _money(item.patient_share),
                },
                {"url": s.extension("extension-package"), "valueBoolean": False},
                {"url": s.extension("extension-tax"), "valueMoney": _money(item.tax)},
                {
                    "url": s.extension("extension-patientInvoice"),
                    "valueIdentifier": {
                        "system": f"{base}/identifiers/patientInvoice",
                        "value": item.invoice,
                    },
                },
                {"url": s.extension("extension-maternity"), "valueBoolean": False},
            ],
            "sequence": item.sequence,
            "careTeamSequence": [1],
            "diagnosisSequence": list(item.diagnosis_sequences),
            "productOrService": _coding(item.system, item.code, item.display or None),
            "servicedDate": item.serviced.isoformat(),
            "unitPrice": _money(item.unit_price),
            "net": _money(item.net),
        }
        if item.information_sequences:
            entry["informationSequence"] = list(item.information_sequences)
        if item.quantity is not None:
            entry["quantity"] = {"value": float(item.quantity)}
        # Keep the profile's element order: quantity before unitPrice.
        ordered = {k: entry[k] for k in entry if k not in {"unitPrice", "net"}}
        ordered.update({"unitPrice": entry["unitPrice"], "net": entry["net"]})
        resource["item"].append(ordered)
    return resource


def _patient(claim: Claim) -> Json:
    p = claim.patient
    iqama = p.identifier.startswith("2")
    resource: Json = {
        "resourceType": "Patient",
        "id": p.id,
        "meta": {"profile": [s.profile("patient")]},
        "extension": [
            {
                "url": s.extension("extension-occupation"),
                "valueCodeableConcept": _coding(s.OCCUPATION, p.occupation or "unknown"),
            }
        ],
        "identifier": [
            {
                "type": _coding(s.V2_0203, "PRC" if iqama else "NI"),
                "system": s.IQAMA if iqama else s.NATIONAL_ID,
                "value": p.identifier,
            }
        ],
        "active": True,
        "name": [
            {
                "use": "official",
                "text": " ".join([*p.given, p.family]),
                "family": p.family,
                "given": list(p.given),
            }
        ],
        "gender": p.gender,
        "_gender": {
            "extension": [
                {
                    "url": s.extension("extension-ksa-administrative-gender"),
                    "valueCodeableConcept": _coding(s.KSA_GENDER, p.gender),
                }
            ]
        },
        "birthDate": p.birth_date.isoformat(),
        "maritalStatus": _coding(s.MARITAL_STATUS, "U"),
    }
    if p.phone:
        resource["telecom"] = [{"system": "phone", "value": p.phone}]
    if p.deceased_date:
        resource["deceasedDateTime"] = p.deceased_date.isoformat()
    return resource


def _coverage(claim: Claim, holder_id: str) -> Json:
    c = claim.coverage
    resource: Json = {
        "resourceType": "Coverage",
        "id": c.id,
        "meta": {"profile": [s.profile("coverage")]},
        "identifier": [{"system": f"{_insurer_base(claim)}/identifiers/memberid", "value": c.member_id}],
        "status": "active",
        "type": _coding(s.COVERAGE_TYPE, "EHCPOL", "extended healthcare"),
        "policyHolder": _ref("Organization", holder_id),
        "subscriber": _ref("Patient", claim.patient.id),
        "beneficiary": _ref("Patient", claim.patient.id),
        "relationship": _coding(s.SUBSCRIBER_RELATIONSHIP, c.relationship),
        "payor": [_ref("Organization", claim.insurer.id)],
        "class": [
            {
                "type": _coding(s.COVERAGE_CLASS, "plan"),
                "value": c.plan or "PLAN-A",
                "name": c.plan or "Plan A",
            }
        ],
    }
    if c.start or c.end:
        period: Json = {}
        if c.start:
            period["start"] = c.start.isoformat()
        if c.end:
            period["end"] = c.end.isoformat()
        resource["period"] = period
    if c.network:
        resource["network"] = c.network
    return resource


def _insurer_base(claim: Claim) -> str:
    return f"http://{claim.insurer.license.lower()}.example.sa"


def _organizations(claim: Claim, holder_id: str) -> list[Json]:
    provider = {
        "resourceType": "Organization",
        "id": claim.provider.id,
        "meta": {"profile": [s.profile("provider-organization")]},
        "extension": [
            {
                "url": s.extension("extension-provider-type"),
                "valueCodeableConcept": _coding(s.PROVIDER_TYPE, "5", "Clinic"),
            }
        ],
        "identifier": [{"system": s.PROVIDER_LICENSE, "value": claim.provider.license}],
        "active": True,
        "type": [_coding(s.ORGANIZATION_TYPE, "prov")],
        "name": claim.provider.name,
    }
    insurer = {
        "resourceType": "Organization",
        "id": claim.insurer.id,
        "meta": {"profile": [s.profile("insurer-organization")]},
        "identifier": [
            {
                "use": "official",
                "type": _coding(s.V2_0203, "NII"),
                "system": s.PAYER_LICENSE,
                "value": claim.insurer.license,
            }
        ],
        "active": True,
        "type": [_coding(s.ORGANIZATION_TYPE, "ins")],
        "name": claim.insurer.name,
    }
    holder = {
        "resourceType": "Organization",
        "id": holder_id,
        "meta": {"profile": [s.profile("policyholder-organization")]},
        "identifier": [{"system": s.NPHIES_ORGANIZATION, "value": f"PH-{claim.coverage.member_id[-4:]}"}],
        "active": True,
        "name": "Employer (synthetic)",
    }
    return [provider, insurer, holder]


def _practitioner(claim: Claim) -> Json:
    p = claim.practitioner
    return {
        "resourceType": "Practitioner",
        "id": p.id,
        "meta": {"profile": [s.profile("practitioner")]},
        "identifier": [
            {
                "type": _coding(s.V2_0203, "PRN"),
                "system": s.PRACTITIONER_LICENSE,
                "value": p.license,
            }
        ],
        "active": True,
        "name": [
            {
                "use": "official",
                "text": " ".join([*p.given, p.family]),
                "family": p.family,
                "given": list(p.given),
            }
        ],
    }


def _encounter(claim: Claim) -> Json:
    e = claim.encounter
    base = _base_url(claim)
    return {
        "resourceType": "Encounter",
        "id": e.id,
        "meta": {"profile": [s.profile("encounter-claim-AMB")]},
        "extension": [
            {
                "url": s.extension("extension-serviceEventType"),
                "valueCodeableConcept": _coding(s.SERVICE_EVENT_TYPE, e.service_event_type),
            }
        ],
        "identifier": [{"system": f"{base}/identifiers/encounter", "value": e.identifier}],
        "status": "finished",
        "class": {"system": s.ACT_CODE, "code": "AMB", "display": "ambulatory"},
        "serviceType": _coding(s.SERVICE_TYPE, e.service_type),
        "priority": _coding(s.ACT_PRIORITY, "EL", "elective"),
        "subject": _ref("Patient", claim.patient.id),
        "period": {"start": e.start.isoformat()},
        "serviceProvider": _ref("Organization", claim.provider.id),
    }


def claim_bundle(claim: Claim) -> Json:
    """A `claim-request` (or `priorauth-request`) message bundle, MessageHeader first."""
    base = _base_url(claim)
    holder_id = f"ph-{claim.coverage.id}"
    event = "claim-request" if claim.use == "claim" else "priorauth-request"
    header_id = _guid(f"{base}/MessageHeader/{claim.identifier}")
    resources: list[Json] = [
        claim_resource(claim),
        _encounter(claim),
        _coverage(claim, holder_id),
        *_organizations(claim, holder_id),
        _patient(claim),
        _practitioner(claim),
    ]
    header: Json = {
        "resourceType": "MessageHeader",
        "id": header_id,
        "meta": {"profile": [s.profile("message-header")]},
        "eventCoding": {"system": s.MESSAGE_EVENTS, "code": event},
        "destination": [
            {
                "endpoint": s.PROCESS_MESSAGE,
                "receiver": {
                    "type": "Organization",
                    "identifier": {"system": s.PAYER_LICENSE, "value": claim.insurer.license},
                },
            }
        ],
        "sender": {
            "type": "Organization",
            "identifier": {"system": s.PROVIDER_LICENSE, "value": claim.provider.license},
        },
        "source": {"endpoint": base},
        "focus": [{"reference": f"{base}/Claim/{claim.id}"}],
    }
    entries = [{"fullUrl": f"urn:uuid:{header_id}", "resource": header}]
    entries += [{"fullUrl": f"{base}/{r['resourceType']}/{r['id']}", "resource": r} for r in resources]
    return {
        "resourceType": "Bundle",
        "id": _guid(f"{base}/Bundle/{claim.identifier}/{claim.created.isoformat()}"),
        "meta": {"profile": [s.profile("bundle")]},
        "type": "message",
        "timestamp": claim.created.isoformat(),
        "entry": entries,
    }


def claim_response_bundle(response: ClaimResponse, claim: Claim) -> Json:
    """A `claim-response` message from an insurer back to the clinic."""
    base = _insurer_base(claim)
    header_id = _guid(f"{base}/MessageHeader/{response.id}")
    outcome_ext = s.extension("extension-adjudication-outcome")
    items: list[Json] = []
    for item in response.items:
        adjudication: list[Json] = [
            {"category": _coding(s.ADJUDICATION, "eligible"), "amount": _money(item.eligible)},
            {"category": _coding(s.ADJUDICATION, "benefit"), "amount": _money(item.benefit)},
        ]
        if item.reasons:
            # The reason sits on the "rejected" adjudication entry; categories are unique per item
            # (BV-00391), so one reason code per item, as NPHIES responses carry it.
            adjudication.append(
                {
                    "category": _coding(s.KSA_ADJUDICATION, "rejected"),
                    "reason": _coding(s.ADJUDICATION_REASON, item.reasons[0]),
                    "amount": _money(item.eligible - item.benefit),
                }
            )
        items.append(
            {
                "extension": [
                    {
                        "url": outcome_ext,
                        "valueCodeableConcept": _coding(s.ADJUDICATION_OUTCOME, item.outcome),
                    }
                ],
                "itemSequence": item.item_sequence,
                "adjudication": adjudication,
            }
        )
    eligible = sum((i.eligible for i in response.items), Decimal("0"))
    resource: Json = {
        "resourceType": "ClaimResponse",
        "id": response.id,
        "meta": {"profile": [s.profile("claim-response")]},
        "extension": [
            {
                "url": outcome_ext,
                "valueCodeableConcept": _coding(s.ADJUDICATION_OUTCOME, response.outcome),
            }
        ],
        "identifier": [{"system": f"{base}/identifiers/claimresponse", "value": response.id}],
        "status": "active",
        "type": _coding(s.CLAIM_TYPE, claim.claim_type),
        "subType": _coding(s.CLAIM_SUBTYPE, claim.subtype),
        "use": "claim",
        "patient": _ref("Patient", claim.patient.id),
        "created": response.created.isoformat(),
        "insurer": _ref("Organization", claim.insurer.id),
        "requestor": _ref("Organization", claim.provider.id),
        "request": {
            "type": "Claim",
            "identifier": {"system": claim.identifier_system, "value": claim.identifier},
        },
        "outcome": "complete",
        "item": items,
        "total": [
            {"category": _coding(s.ADJUDICATION, "eligible"), "amount": _money(eligible)},
            {"category": _coding(s.ADJUDICATION, "benefit"), "amount": _money(response.benefit())},
        ],
        "insurance": [{"sequence": 1, "focal": True, "coverage": _ref("Coverage", claim.coverage.id)}],
    }
    if response.note:
        resource["processNote"] = [{"number": 1, "type": "display", "text": response.note}]
    holder_id = f"ph-{claim.coverage.id}"
    others: list[Json] = [
        _coverage(claim, holder_id),
        *_organizations(claim, holder_id),
        _patient(claim),
    ]
    header: Json = {
        "resourceType": "MessageHeader",
        "id": header_id,
        "meta": {"profile": [s.profile("message-header")]},
        "eventCoding": {"system": s.MESSAGE_EVENTS, "code": "claim-response"},
        "destination": [
            {
                "endpoint": _base_url(claim),
                "receiver": {
                    "type": "Organization",
                    "identifier": {"system": s.PROVIDER_LICENSE, "value": claim.provider.license},
                },
            }
        ],
        "sender": {
            "type": "Organization",
            "identifier": {"system": s.PAYER_LICENSE, "value": claim.insurer.license},
        },
        "source": {"endpoint": base},
        "response": {
            "identifier": _guid(f"{_base_url(claim)}/MessageHeader/{claim.identifier}"),
            "code": "ok",
        },
        "focus": [{"reference": f"{base}/ClaimResponse/{response.id}"}],
    }
    entries = [{"fullUrl": f"urn:uuid:{header_id}", "resource": header}]
    entries.append({"fullUrl": f"{base}/ClaimResponse/{response.id}", "resource": resource})
    entries += [{"fullUrl": f"{base}/{r['resourceType']}/{r['id']}", "resource": r} for r in others]
    return {
        "resourceType": "Bundle",
        "id": _guid(f"{base}/Bundle/{response.id}"),
        "meta": {"profile": [s.profile("bundle")]},
        "type": "message",
        "timestamp": response.created.isoformat(),
        "entry": entries,
    }
