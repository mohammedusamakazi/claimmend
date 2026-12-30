"""Fit identifiers into bounded database columns without losing uniqueness.

A key built from free text (a rejection reason, a list of elements, a file name) can be longer than
its column. Long keys keep a readable prefix and end with a hash of the whole key, so the same key
always maps to the same stored value and different keys stay different.
"""

from __future__ import annotations

import hashlib


def fit(key: str, limit: int) -> str:
    if len(key) <= limit:
        return key
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return f"{key[: limit - len(digest) - 1]}~{digest}"
