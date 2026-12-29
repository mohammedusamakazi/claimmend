"""The FHIR layer: build -> parse round trip, the guide's key business rules, official examples."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from claimmend.claims import ClaimOutcome, ClaimResponse
from claimmend.fhir import systems as s
from claimmend.fhir.build import claim_bundle, claim_response_bundle
from claimmend.fhir.parse import BundleError, parse_claim, parse_claim_response
from synth.visits import generate

PACKAGE = Path(__file__).resolve().parent.parent / ".cache" / "nphies-fs-1.0.0" / "package"
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
VISITS = generate(60)


def _claim_json(bundle: dict) -> dict:
    return next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Claim")


@pytest.mark.parametrize("visit", VISITS[:20], ids=lambda v: v.claim.id)
def test_round_trip_keeps_every_field(visit) -> None:
    assert parse_claim(claim_bundle(visit.claim)) == visit.claim


def test_bundles_follow_the_guides_business_rules() -> None:
    """A local mirror of the BV-* invariants the HL7 validator enforces in CI (fhir.yml)."""
    for visit in VISITS:
        bundle = claim_bundle(visit.claim)
        assert GUID.match(bundle["id"]), "BV-00341 bundle id is a GUID"
        assert bundle["entry"][0]["resource"]["resourceType"] == "MessageHeader", "BV-00126"
        assert GUID.match(bundle["entry"][0]["resource"]["id"]), "BV-00168"
        claim = _claim_json(bundle)
        categories = [i["category"]["coding"][0]["code"] for i in claim["supportingInfo"]]
        required = [
            *s.VITAL_SIGNS,
            *s.NARRATIVE_ELEMENTS,
            s.CHIEF_COMPLAINT,
            "investigation-result",
        ]
        for category in required:
            assert categories.count(category) == 1, f"{visit.claim.id} needs one {category}"
        sequences = [i["sequence"] for i in claim["supportingInfo"]]
        assert len(sequences) == len(set(sequences)), "BV-00453"
        for info in claim["supportingInfo"]:
            text = info.get("valueString")
            if text is not None:
                arabic = any("\u0600" <= ch <= "\u06ff" for ch in text)
                assert len(text) <= (125 if arabic else 250), "BV-00316"
            if info["category"]["coding"][0]["code"] in s.NARRATIVE_ELEMENTS:
                assert text, "BV-00782..785 narrative needs text"
        principal = [d for d in claim["diagnosis"] if d["type"][0]["coding"][0]["code"] == "principal"]
        assert len(principal) == 1, "BV-00054"
        assert claim["subType"]["coding"][0]["code"] in {"op", "emr"}, "BV-00365"
        item_seq = [i["sequence"] for i in claim["item"]]
        assert len(item_seq) == len(set(item_seq)), "BV-00044"
        for item in claim["item"]:
            urls = {e["url"].rsplit("/", 1)[-1] for e in item["extension"]}
            assert {
                "extension-patient-share",
                "extension-patientInvoice",
                "extension-maternity",
            } <= urls
            assert item["net"]["value"] == pytest.approx(
                item["quantity"]["value"] * item["unitPrice"]["value"]
                + next(e["valueMoney"]["value"] for e in item["extension"] if e["url"].endswith("tax"))
            )
        assert claim["total"]["value"] == pytest.approx(sum(i["net"]["value"] for i in claim["item"]))
        patient = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Patient")
        ident = patient["identifier"][0]["value"]
        assert len(ident) == 10 and ident[0] in "12", "BV-00797/798"


def test_claim_response_round_trip() -> None:
    claim = VISITS[0].claim
    response = ClaimResponse(
        id="res-1",
        claim_identifier=claim.identifier,
        insurer_license=claim.insurer.license,
        created=claim.created,
        outcome="partial",
        items=[
            ClaimOutcome(
                item_sequence=1,
                outcome="rejected",
                reasons=["SE-1-8"],
                eligible=claim.items[0].net,
                benefit=claim.items[0].net * 0,
            )
        ],
    )
    parsed = parse_claim_response(claim_response_bundle(response, claim))
    assert parsed.outcome == "partial"
    assert parsed.reason_codes() == ["SE-1-8"]
    assert parsed.claim_identifier == claim.identifier
    assert parsed.insurer_license == claim.insurer.license


def test_not_a_bundle_is_refused() -> None:
    with pytest.raises(BundleError):
        parse_claim({"resourceType": "Claim"})
    with pytest.raises(BundleError):
        parse_claim({"resourceType": "Bundle", "entry": []})


@pytest.mark.fhir
def test_reads_the_official_claim_request_example() -> None:
    """The institutional claim example from nphies-fs 1.0.0 parses without loss of key fields."""
    if not PACKAGE.exists():
        pytest.skip("run `make fhir-tools` first")
    path = PACKAGE / "example" / "Bundle-a84aabfa-1163-407d-aa38-f8119a0b8888.json"
    claim = parse_claim(json.loads(path.read_text(encoding="utf-8")))
    assert claim.insurer.license == "INS-FHIR"
    assert claim.provider.license == "PR-FHIR"
    assert claim.patient.birth_date.isoformat() == "2010-08-21"
    assert claim.items and claim.total > 0
    assert any(d.type == "principal" for d in claim.diagnoses)


@pytest.mark.fhir
def test_reads_the_official_claim_response_example() -> None:
    if not PACKAGE.exists():
        pytest.skip("run `make fhir-tools` first")
    path = PACKAGE / "example" / "Bundle-c2c63768-a65b-5784-ab91-6c09012c3cbc.json"
    response = parse_claim_response(json.loads(path.read_text(encoding="utf-8")))
    assert response.outcome == "approved"
    assert response.insurer_license == "INS-FHIR"
    assert sum(i.benefit for i in response.items) == 5300
