"""References to synthetic documents "held by the HIS" (lab reports, scanned notes).

A real HIS gives ClaimMend a document's URL, size and hash; the demo makes them from placeholder
bytes so the attachment is a valid FHIR reference. No document content is created for a claim.
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any


def document_reference(base_url: str, name: str, title: str, creation: str) -> dict[str, Any]:
    content = f"synthetic document {name}".encode()
    return {
        "contentType": "application/pdf",
        "title": title,
        "creation": creation,
        "url": f"{base_url}/documents/{name}.pdf",
        "size": len(content),
        "hash": base64.b64encode(hashlib.sha1(content).digest()).decode(),
    }
