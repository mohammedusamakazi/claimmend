"""Fit identifiers into bounded database columns without losing uniqueness.

A key built from free text (a rejection reason, a list of elements, a file name) can be longer than
its column. Long keys keep a readable prefix and end with a hash of the whole key, so the same key
always maps to the same stored value and different keys stay different.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def fit(key: str, limit: int) -> str:
    if len(key) <= limit:
        return key
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return f"{key[: limit - len(digest) - 1]}~{digest}"


def bundle_version(bundle: dict[str, Any]) -> str:
    """A short fingerprint of a claim bundle: changes whenever any part of the claim changes."""
    raw = json.dumps(bundle, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]
