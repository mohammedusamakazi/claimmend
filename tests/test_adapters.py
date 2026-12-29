"""HIS adapter contracts: every adapter yields the same bundles and writes drafts idempotently."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from claimmend.adapters.csv_pdf import CsvPdfAdapter, claim_to_rows, rows_to_claim, write_csv
from claimmend.adapters.fhir_rest import FhirRestAdapter
from claimmend.adapters.folder import FolderAdapter
from claimmend.fhir.build import claim_bundle
from claimmend.fhir.parse import parse_claim


def test_folder_reads_moves_and_writes_idempotently(tmp_path: Path, visits) -> None:
    outbox, staging = tmp_path / "outbox", tmp_path / "staging"
    (outbox / "claims").mkdir(parents=True)
    (outbox / "notes").mkdir()
    visit = visits[0]
    (outbox / "claims" / "c1.json").write_text(json.dumps(claim_bundle(visit.claim)), encoding="utf-8")
    (outbox / "notes" / f"{visit.note.encounter_id}.txt").write_text(visit.note.text, encoding="utf-8")
    adapter = FolderAdapter(outbox, staging)
    items = adapter.fetch()
    assert [i.kind for i in items] == ["claim", "note"]
    assert parse_claim(items[0].bundle or {}) == visit.claim
    for item in items:
        adapter.ack(item)
    assert adapter.fetch() == []
    assert (outbox / "claims" / ".done" / "c1.json").exists(), "processed files are moved, never deleted"

    target = Path(adapter.write_draft("REQ/1", claim_bundle(visit.claim), "key-1"))
    first = target.stat().st_mtime_ns
    adapter.write_draft("REQ/1", claim_bundle(visit.claim), "key-1")
    assert target.stat().st_mtime_ns == first, "same key, no second write"
    assert target.name == "REQ_1.json"


def test_csv_rows_round_trip_to_the_same_claim(visits) -> None:
    for visit in visits[:10]:
        claim = rows_to_claim(claim_to_rows(visit.claim))
        assert claim.items == visit.claim.items
        assert claim.coverage.payer_license == visit.claim.coverage.payer_license
        assert {i.category for i in claim.supporting_info} == {
            i.category for i in visit.claim.supporting_info
        }
        assert claim.total == visit.claim.total


def test_csv_adapter_groups_rows_into_claims(tmp_path: Path, visits) -> None:
    outbox = tmp_path / "outbox"
    (outbox / "claims").mkdir(parents=True)
    rows = [r for v in visits[:3] for r in claim_to_rows(v.claim)]
    write_csv(rows, outbox / "claims" / "export.csv")
    adapter = CsvPdfAdapter(outbox, tmp_path / "staging", tmp_path)
    items = adapter.fetch()
    assert len(items) == 3
    adapter.write_draft("REQ-1", items[0].bundle or {}, "k")
    log = (tmp_path / "staging" / "corrections.csv").read_text(encoding="utf-8").splitlines()
    assert log[0] == "claim_id,proposal_key,draft_file" and log[1].startswith("REQ-1,k,")


def test_fhir_rest_assembles_bundles_and_creates_conditionally(tmp_path: Path, visits) -> None:
    bundle = claim_bundle(visits[0].claim)
    resources = {
        f"{e['resource']['resourceType']}/{e['resource']['id']}": e["resource"] for e in bundle["entry"]
    }
    claim = next(r for k, r in resources.items() if k.startswith("Claim/"))
    posted: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.strip("/")
        if request.method == "POST":
            posted.append(request)
            return httpx.Response(201, headers={"Location": "Claim/draft-1"}, json={})
        if path == "Claim":
            return httpx.Response(200, json={"resourceType": "Bundle", "entry": [{"resource": claim}]})
        if path in {"ClaimResponse", "DocumentReference"}:
            return httpx.Response(200, json={"resourceType": "Bundle", "entry": []})
        return httpx.Response(200, json=resources[path]) if path in resources else httpx.Response(404)

    client = httpx.Client(base_url="http://his.example", transport=httpx.MockTransport(handler))
    adapter = FhirRestAdapter("http://his.example", "", tmp_path, client=client)
    items = adapter.fetch()
    assert len(items) == 1
    assert parse_claim(items[0].bundle or {}) == visits[0].claim
    assert adapter.write_draft("REQ", bundle, "key-9") == "Claim/draft-1"
    assert posted[0].headers["If-None-Exist"].endswith("|key-9")
