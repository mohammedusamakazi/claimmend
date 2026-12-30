"""Watched-folder adapter: the HIS exports files into an outbox, ClaimMend writes drafts to staging.

Layout of the HIS outbox (configurable root):

    claims/     claim-request or priorauth-request bundles (*.json)
    notes/      visit notes, one per encounter: <encounter>.txt or <encounter>.pdf
    responses/  claim-response bundles (*.json)
    auths/      prior-authorization responses as JSON (see PriorAuthorization)

Processed files move to `.done/` inside the same folder, so nothing is read twice and nothing is
deleted. Fixed drafts are written to the staging folder as `<claim identifier>.json`, tagged with
the proposal key: writing again with the same key changes nothing.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import structlog

from claimmend.adapters.base import Inbound, InboundKind, Json
from claimmend.keys import fit
from claimmend.notes.pdf import pdf_pages

_FOLDERS: dict[str, InboundKind] = {
    "claims": "claim",
    "notes": "note",
    "responses": "response",
    "auths": "prior_auth",
}
_SUFFIXES: dict[InboundKind, frozenset[str]] = {
    "claim": frozenset({".json"}),
    "note": frozenset({".txt", ".pdf"}),
    "response": frozenset({".json"}),
    "prior_auth": frozenset({".json"}),
}
KEY_TAG = "http://claimmend.example/proposal-key"
log = structlog.get_logger()


class FolderAdapter:
    name = "folder"
    claim_only = False  # the whole bundle is written

    def __init__(self, outbox: Path, staging: Path) -> None:
        self.outbox, self.staging = outbox, staging
        self.unreadable: list[str] = []  # files skipped on the last fetch; read again next time

    def fetch(self) -> list[Inbound]:
        items: list[Inbound] = []
        self.unreadable = []
        for folder, kind in _FOLDERS.items():
            directory = self.outbox / folder
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                if (
                    not path.is_file()
                    or path.name.startswith(".")
                    or path.suffix.lower() not in _SUFFIXES[kind]
                ):
                    continue
                try:
                    items.append(self._read(path, kind))
                except (OSError, ValueError) as exc:
                    # One bad or half-written file must not stop everything else: skip it, say so,
                    # and read it again next time (the HIS may still be writing it).
                    self.unreadable.append(f"{folder}/{path.name}")
                    log.warning("his_file_unreadable", file=f"{folder}/{path.name}", error=str(exc)[:200])
        return items

    def _read(self, path: Path, kind: InboundKind) -> Inbound:
        key = f"{path.parent.name}/{path.name}"
        if kind == "note":
            if path.suffix.lower() == ".pdf":
                pages = pdf_pages(path.read_bytes())
                return Inbound(kind=kind, key=key, encounter=path.stem, text="\n".join(pages), pages=pages)
            return Inbound(kind=kind, key=key, encounter=path.stem, text=path.read_text(encoding="utf-8"))
        return Inbound(kind=kind, key=key, bundle=json.loads(path.read_text(encoding="utf-8")))

    def ack(self, item: Inbound) -> None:
        source = self.outbox / item.key
        done = source.parent / ".done"
        done.mkdir(exist_ok=True)
        if source.exists():
            source.rename(done / source.name)

    def write_draft(self, claim_identifier: str, bundle: Json, idempotency_key: str) -> str:
        self.staging.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in claim_identifier)
        target = self.staging / f"{safe}.json"
        tagged = dict(bundle)
        meta = dict(tagged.get("meta", {}))
        meta["tag"] = [t for t in meta.get("tag", []) if t.get("system") != KEY_TAG] + [
            {"system": KEY_TAG, "code": fit(idempotency_key, 64)}
        ]
        tagged["meta"] = meta
        if target.exists():
            current = json.loads(target.read_text(encoding="utf-8"))
            if any(t.get("code") == fit(idempotency_key, 64) for t in current.get("meta", {}).get("tag", [])):
                return str(target)
        temporary = target.with_suffix(".json.part")
        temporary.write_text(json.dumps(tagged, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, target)  # atomic: the HIS never imports a half-written file
        return str(target)
