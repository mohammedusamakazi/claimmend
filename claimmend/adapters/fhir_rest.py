"""FHIR REST adapter, for an HIS with a FHIR R4 API.

Reads with standard searches and reads (`Claim`, `ClaimResponse`, `DocumentReference`) and assembles
each claim into the same message bundle the other adapters produce. Writes a fixed draft with a
conditional create (`If-None-Exist` on the proposal key), so a retry never creates a second draft.
The HIS's own NPHIES connector picks drafts up from there; this adapter never submits.
"""

from __future__ import annotations

import base64
import uuid
from pathlib import Path
from typing import Any

import httpx

from claimmend.adapters.base import AdapterError, Inbound, Json
from claimmend.fhir import systems as s

DRAFT_TAG = "http://claimmend.example/draft"


class FhirRestAdapter:
    name = "fhir"
    claim_only = True  # drafts are Claim resources; patient details stay the HIS's to change

    def __init__(
        self,
        base_url: str,
        token: str,
        staging: Path,
        client: httpx.Client | None = None,
        note_types: frozenset[str] = frozenset(),
    ) -> None:
        headers = {"Accept": "application/fhir+json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = client or httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=30)
        # Read position: the HIS's own `meta.lastUpdated`, stored in the database by the poll so it
        # survives restarts. Server time, not ours, so clock skew cannot skip anything.
        self.cursor: str | None = None
        self._unacked: dict[str, str] = {}  # key -> lastUpdated of items fetched and not yet acknowledged
        self._latest: str | None = None
        self.staging = staging
        self.note_types = note_types  # document type codes that are visit notes; empty = all

    def _get(self, path: str, params: dict[str, str] | None = None) -> Json:
        try:
            response = self._client.get(path, params=params)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"HIS FHIR read failed: {exc}") from exc
        return response.json()

    def _search(self, kind: str) -> list[Json]:
        params = {"_count": "100", "_sort": "_lastUpdated"}
        if self.cursor:
            # `ge`, not `gt`: items updated in the same instant are read again (intake is idempotent).
            params["_lastUpdated"] = f"ge{self.cursor}"
        page: Json | None = self._get(f"/{kind}", params)
        found: list[Json] = []
        while page:
            found += [
                e["resource"]
                for e in page.get("entry", [])
                if e.get("resource", {}).get("resourceType") == kind
            ]
            nxt = next(
                (link["url"] for link in page.get("link", []) if link.get("relation") == "next"),
                None,
            )
            page = self._get(nxt) if nxt else None
        return found

    def _read(self, reference: str) -> Json | None:
        if not reference or "/" not in reference:
            return None
        return self._get("/" + "/".join(reference.split("/")[-2:]))

    def _assemble(self, focus: Json, event: str) -> Json:
        """Wrap a Claim or ClaimResponse and the resources it references into a message bundle."""
        refs: list[str] = []
        for key in ("patient", "insurer", "provider", "requestor"):
            if ref := focus.get(key, {}).get("reference"):
                refs.append(ref)
        for insurance in focus.get("insurance", []):
            refs.append(insurance.get("coverage", {}).get("reference", ""))
        for team in focus.get("careTeam", []):
            refs.append(team.get("provider", {}).get("reference", ""))
        for ext in focus.get("extension", []):
            if ext.get("url", "").endswith("extension-encounter"):
                refs.append(ext.get("valueReference", {}).get("reference", ""))
        resources = [r for ref in dict.fromkeys(refs) if (r := self._read(ref))]
        base = str(self._client.base_url)
        header_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{base}/{focus['resourceType']}/{focus['id']}"))
        header = {
            "resourceType": "MessageHeader",
            "id": header_id,
            "eventCoding": {"system": s.MESSAGE_EVENTS, "code": event},
            "source": {"endpoint": base},
            "focus": [{"reference": f"{focus['resourceType']}/{focus['id']}"}],
        }
        return {
            "resourceType": "Bundle",
            "id": header_id,
            "type": "message",
            "entry": [{"fullUrl": f"urn:uuid:{header_id}", "resource": header}]
            + [
                {"fullUrl": f"{base}/{r['resourceType']}/{r['id']}", "resource": r}
                for r in [focus, *resources]
            ],
        }

    def _seen(self, resource: Json, wanted: bool) -> None:
        updated = resource.get("meta", {}).get("lastUpdated")
        if not updated:
            return
        self._latest = max(self._latest or updated, updated)
        if wanted:
            self._unacked[f"{resource['resourceType']}/{resource['id']}"] = updated

    def fetch(self) -> list[Inbound]:
        self._unacked, self._latest = {}, None
        items: list[Inbound] = []
        for claim in self._search("Claim"):
            ours = any(t.get("system") == DRAFT_TAG for t in claim.get("meta", {}).get("tag", []))
            self._seen(claim, wanted=not ours)
            if ours:
                continue  # our own drafts
            event = "priorauth-request" if claim.get("use") == "preauthorization" else "claim-request"
            items.append(
                Inbound(kind="claim", key=f"Claim/{claim['id']}", bundle=self._assemble(claim, event))
            )
        for response in self._search("ClaimResponse"):
            self._seen(response, wanted=True)
            items.append(
                Inbound(
                    kind="response",
                    key=f"ClaimResponse/{response['id']}",
                    bundle=self._assemble(response, "claim-response"),
                )
            )
        for document in self._search("DocumentReference"):
            note = self._is_visit_note(document)
            self._seen(document, wanted=note)
            if note:
                items.append(self._note(document))
        return items

    def next_cursor(self) -> str | None:
        """Where the next read starts: the oldest item not yet stored (a note waiting for its claim,
        an item that failed), else the newest item seen, else where this read started."""
        if self._unacked:
            return min(self._unacked.values())
        return self._latest or self.cursor

    def _is_visit_note(self, document: Json) -> bool:
        """Lab reports and letters on the same encounter must not replace the doctor's note."""
        codes = {c.get("code") for c in document.get("type", {}).get("coding", [])}
        return not self.note_types or not codes or bool(codes & self.note_types)

    def _note(self, document: Json) -> Inbound:
        encounters = document.get("context", {}).get("encounter", [])
        encounter_ref = encounters[0].get("reference", "") if encounters else ""
        encounter = self._read(encounter_ref) or {}
        identifier = next(
            (i.get("value") for i in encounter.get("identifier", [])), encounter_ref.split("/")[-1]
        )
        attachment: dict[str, Any] = (document.get("content") or [{}])[0].get("attachment", {})
        raw = base64.b64decode(attachment.get("data", "")) if attachment.get("data") else b""
        if attachment.get("contentType") == "application/pdf":
            from claimmend.notes.pdf import pdf_pages

            pages = pdf_pages(raw)
            return Inbound(
                kind="note",
                key=f"DocumentReference/{document['id']}",
                encounter=identifier,
                text="\n".join(pages),
                pages=pages,
            )
        return Inbound(
            kind="note",
            key=f"DocumentReference/{document['id']}",
            encounter=identifier,
            text=raw.decode("utf-8"),
        )

    def ack(self, item: Inbound) -> None:
        """Stored: the read position may move past this item."""
        self._unacked.pop(item.key, None)

    def write_draft(self, claim_identifier: str, bundle: Json, idempotency_key: str) -> str:
        claim = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Claim")
        draft = {**claim, "id": None}
        draft.pop("id")
        draft["meta"] = {
            **claim.get("meta", {}),
            "tag": [{"system": DRAFT_TAG, "code": "claimmend"}],
        }
        draft["identifier"] = [
            *claim.get("identifier", []),
            {"system": DRAFT_TAG, "value": idempotency_key},
        ]
        try:
            response = self._client.post(
                "/Claim",
                json=draft,
                headers={
                    "If-None-Exist": f"identifier={DRAFT_TAG}|{idempotency_key}",
                    "Content-Type": "application/fhir+json",
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"HIS FHIR write failed: {exc}") from exc
        return response.headers.get("Location", f"Claim?identifier={idempotency_key}")
