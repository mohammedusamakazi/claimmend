"""Deterministic first pass over a visit note: labelled sections and vital signs.

Most clinic systems print notes with headings ("Plan:", "الخطة العلاجية:"). Reading those needs no
model: a heading list per clinic (profile `note_headings`) and a vitals pattern cover them. The
model only sees what this pass could not find.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from claimmend.fhir import systems as s

DEFAULT_HEADINGS: dict[str, list[str]] = {
    s.CHIEF_COMPLAINT: ["chief complaint", "cc", "presenting complaint", "الشكوى الرئيسية", "الشكوى"],
    "history-of-present-illness": ["history of present illness", "hpi", "history", "تاريخ المرض الحالي"],
    "patient-history": ["past medical history", "pmh", "past history", "التاريخ المرضي", "السوابق المرضية"],
    "physical-examination": ["examination", "physical examination", "exam", "o/e", "الفحص السريري", "الفحص"],
    "treatment-plan": ["plan", "treatment plan", "management", "الخطة العلاجية", "الخطة"],
}
VITALS_HEADINGS = ["vitals", "vital signs", "العلامات الحيوية"]

# Text that says nothing: a heading followed by one of these is "not documented".
EMPTY = re.compile(
    r"^\s*(-+|n/?a|nil|none recorded|not recorded|to be decided|tbd|\.+|لا يوجد تسجيل|غير مسجل)\s*\.?\s*$",
    re.IGNORECASE,
)
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")

VITAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "vital-sign-systolic": re.compile(
        r"\b(?:BP|B\.P\.|blood pressure|ضغط الدم)\s*:?\s*(\d{2,3})\s*/\s*\d{2,3}", re.I
    ),
    "vital-sign-diastolic": re.compile(
        r"\b(?:BP|B\.P\.|blood pressure|ضغط الدم)\s*:?\s*\d{2,3}\s*/\s*(\d{2,3})", re.I
    ),
    "pulse": re.compile(r"\b(?:HR|pulse|PR|النبض)\s*:?\s*(\d{2,3})", re.I),
    "temperature": re.compile(r"\b(?:Temp|T|temperature|الحرارة)\s*:?\s*(\d{2}(?:\.\d)?)\s*°?\s*C?", re.I),
    "respiratory-rate": re.compile(r"\b(?:RR|resp(?:iratory)? rate|التنفس)\s*:?\s*(\d{1,2})\b", re.I),
    "oxygen-saturation": re.compile(r"\b(?:SpO2|O2 sat|sats?|الأكسجين)\s*:?\s*(\d{2,3})\s*%", re.I),
    "vital-sign-weight": re.compile(r"\b(?:Wt|weight|الوزن)\s*:?\s*(\d{1,3}(?:\.\d)?)\s*kg", re.I),
    "vital-sign-height": re.compile(r"\b(?:Ht|height|الطول)\s*:?\s*(\d{2,3})\s*cm", re.I),
}
# Values outside these ranges are typing errors or other units, not vitals; never proposed.
PLAUSIBLE: dict[str, tuple[Decimal, Decimal]] = {
    "vital-sign-systolic": (Decimal(60), Decimal(260)),
    "vital-sign-diastolic": (Decimal(30), Decimal(160)),
    "pulse": (Decimal(25), Decimal(220)),
    "temperature": (Decimal("33.0"), Decimal("43.0")),
    "respiratory-rate": (Decimal(5), Decimal(60)),
    "oxygen-saturation": (Decimal(50), Decimal(100)),
    "vital-sign-weight": (Decimal(1), Decimal(350)),
    "vital-sign-height": (Decimal(40), Decimal(230)),
}


@dataclass(frozen=True)
class Found:
    element: str
    quote: str  # verbatim from the note
    value: Decimal | None = None  # for vital signs
    source: str = "section"  # section | model


def _heading_pattern(headings: dict[str, list[str]]) -> list[tuple[str, re.Pattern[str]]]:
    patterns = []
    for element, names in headings.items():
        alternatives = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        patterns.append((element, re.compile(rf"^\s*(?:{alternatives})\s*[:\-–]\s*(.+?)\s*$", re.IGNORECASE)))
    return patterns


def find_sections(text: str, headings: dict[str, list[str]] | None = None) -> dict[str, Found]:
    """Elements written under a known heading, one line each. Empty placeholders do not count."""
    found: dict[str, Found] = {}
    patterns = _heading_pattern(headings or DEFAULT_HEADINGS)
    for line in text.splitlines():
        for element, pattern in patterns:
            match = pattern.match(line)
            if match and element not in found:
                body = match.group(1).strip()
                if body and not EMPTY.match(body):
                    found[element] = Found(element=element, quote=body)
                break
    return found


def find_empty_headings(text: str, headings: dict[str, list[str]] | None = None) -> set[str]:
    """Elements whose heading is in the note with nothing (or a placeholder) behind it.

    The doctor's own layout says the element is not documented; no reader should look elsewhere
    for it, so these go to the doctor as missing.
    """
    empty: set[str] = set()
    written = find_sections(text, headings)
    for line in text.splitlines():
        for element, names in (headings or DEFAULT_HEADINGS).items():
            alternatives = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
            match = re.match(rf"^\s*(?:{alternatives})\s*[:\-–]\s*(.*?)\s*$", line, re.IGNORECASE)
            if match:
                if element not in written and (not match.group(1) or EMPTY.match(match.group(1))):
                    empty.add(element)
                break
    return empty


def heading_names(headings: dict[str, list[str]] | None = None) -> set[str]:
    names = {n.lower() for ns in (headings or DEFAULT_HEADINGS).values() for n in ns}
    return names | {h.lower() for h in VITALS_HEADINGS}


def parse_number(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.translate(_ARABIC_DIGITS))
    except InvalidOperation:
        return None


VITALS_LINE = re.compile(
    rf"^\s*(?:{'|'.join(re.escape(h) for h in VITALS_HEADINGS)})\s*[:\-–].*$", re.IGNORECASE | re.MULTILINE
)


def find_vitals(text: str) -> dict[str, Found]:
    """Vitals from the vitals line when there is one (a history may quote an older reading), else anywhere."""
    found: dict[str, Found] = {}
    lines = [m.group(0) for m in VITALS_LINE.finditer(text)]
    for scope in [*lines, text]:
        normalised = scope.translate(_ARABIC_DIGITS)  # same length, so offsets match the original
        for element, pattern in VITAL_PATTERNS.items():
            if element in found:
                continue
            match = pattern.search(normalised)
            if not match:
                continue
            value = parse_number(match.group(1))
            if value is None:
                continue
            # Implausible values are returned too: the reader rejects them visibly (98.6 is Fahrenheit).
            found[element] = Found(
                element=element, quote=scope[match.start() : match.end()].strip(), value=value
            )
    return found
