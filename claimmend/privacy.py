"""Masking of personal and health data in logs and the audit trail.

Regex recognisers for Saudi identifiers (national ID and iqama numbers, mobile numbers), e-mail
addresses and member numbers, plus key-based masking: values under keys that hold names, notes or
free text are replaced whole. The case view shows real values only to signed-in roles; the audit log
never holds them.

Claim identifiers, codes, amounts and hashes are business identifiers the system needs, so they are
kept.
"""

from __future__ import annotations

import re
from typing import Any

_PATTERNS: dict[str, re.Pattern[str]] = {
    "SA_ID": re.compile(r"\b[12]\d{9}\b"),  # national ID (1...) or iqama (2...)
    "SA_PHONE": re.compile(r"(?:\+966|00966|0)5\d{8}\b"),
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "MEMBER_ID": re.compile(r"\bM\d{8}\b"),
}
# Keys whose whole value is personal or clinical free text.
_REDACT_KEYS = frozenset(
    {
        "family",
        "given",
        "name",
        "patient_name",
        "phone",
        "email",
        "birth_date",
        "note",
        "note_text",
        "text",
        "quote",
        "quotes",
        "evidence",
        "body",
        "identifier_value",
    }
)
# Keys never masked: identifiers and values the system must keep to work and to be audited.
_KEEP_KEYS = frozenset(
    {
        "claim",
        "claim_identifier",
        "case_id",
        "rule_id",
        "reason_code",
        "reason_codes",
        "code",
        "category",
        "amount",
        "total",
        "value_delta",
        "hash",
        "sha256",
        "prompt_sha256",
        "idempotency_key",
        "short_code",
        "payer_license",
        "encounter",
    }
)


def mask_text(text: str) -> str:
    for name, pattern in _PATTERNS.items():
        text = pattern.sub(f"<{name}>", text)
    return text


def mask_payload(value: Any, key: str = "") -> Any:
    """Recursively mask a JSON-like payload."""
    if key in _KEEP_KEYS:
        return value
    if key in _REDACT_KEYS and value not in (None, "", [], {}):
        if isinstance(value, list):
            return [f"<{key.upper()}>" for _ in value]
        return f"<{key.upper()}>"
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: mask_payload(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_payload(v, key) for v in value]
    return value
