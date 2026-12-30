"""Generate clean outpatient visits: a claim, the doctor's note and the ground truth.

"Clean" means: the claim passes the NPHIES profile, no base rule fires, and every required element in
the note is present. Defects and missing elements are added on top by `synth.defects` and
`synth.notes`, so each eval case differs from a known-good case by exactly what it tests.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from claimmend.claims import (
    Claim,
    Diagnosis,
    Encounter,
    Item,
    Organization,
    PastService,
    PriorAuthorization,
    SupportingInfo,
    VisitNote,
)
from claimmend.codes import CodeList, load_codes
from claimmend.config import load_profile
from claimmend.fhir import systems as s
from synth.documents import document_reference
from synth.scenarios import NOTE_LABELS, SCENARIOS, VITAL_RANGES, Scenario
from synth.world import Clinic, build_clinics, insurer_by_license

RIYADH = timezone(timedelta(hours=3))
VAT = Decimal("0.15")  # VAT on health services for non-citizens; all synthetic patients hold iqamas
NARRATIVE = (
    s.CHIEF_COMPLAINT,
    "history-of-present-illness",
    "patient-history",
    "physical-examination",
    "treatment-plan",
)
MAX_TEXT = {"en": 250, "ar": 125}  # profile rule BV-00316


def _contract_preauth(clinic_key: str, payer_license: str) -> list[str]:
    """Codes an insurer's contract with this clinic adds to the prior-authorization list."""
    return load_profile(f"muk-{clinic_key}").overlay(payer_license).preauth_services


@dataclass
class Visit:
    clinic: str
    scenario: str
    language: str
    claim: Claim
    note: VisitNote
    truth: dict[str, str | None]  # element -> exact text in the note, or None if not documented
    vitals: dict[str, float]
    auth: PriorAuthorization | None = None
    tags: list[str] = field(default_factory=list)


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pick(rng: random.Random, options: tuple[str, ...]) -> str:
    return rng.choice(options)


def _clip(text: str, language: str) -> str:
    limit = MAX_TEXT["ar" if language == "ar" else "en"]
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _texts(rng: random.Random, sc: Scenario, language: str) -> dict[str, tuple[str, str]]:
    """element -> (text, language of that text). Mixed notes switch language per element."""
    out: dict[str, tuple[str, str]] = {}
    for element, text in (
        (s.CHIEF_COMPLAINT, sc.complaint),
        ("history-of-present-illness", sc.hpi),
        ("patient-history", sc.history),
        ("physical-examination", sc.exam),
        ("treatment-plan", sc.plan),
    ):
        lang = language if language != "mixed" else rng.choice(("en", "ar"))
        out[element] = (_pick(rng, text.ar if lang == "ar" else text.en), lang)
    return out


def _vitals(rng: random.Random) -> dict[str, float]:
    values: dict[str, float] = {}
    for name, (low, high) in VITAL_RANGES.items():
        value = rng.uniform(low, high)
        values[name] = round(value, 1) if name == "temperature" else float(round(value))
    return values


def render_note(
    encounter_id: str,
    language: str,
    elements: dict[str, str | None],
    vitals: dict[str, float] | None,
) -> VisitNote:
    """Lay out a note the way clinic systems print them: one labelled line per element."""
    labels = NOTE_LABELS["ar" if language == "ar" else "en"]
    lines = [f"Encounter {encounter_id}"]
    for element in NARRATIVE:
        text = elements.get(element)
        if text:
            lines.append(f"{labels[element]}: {text}")
    if vitals:
        lines.append(
            f"{labels['vitals']}: BP {vitals['vital-sign-systolic']:.0f}/{vitals['vital-sign-diastolic']:.0f}"
            f" mmHg, HR {vitals['pulse']:.0f}/min, Temp {vitals['temperature']:.1f} C,"
            f" RR {vitals['respiratory-rate']:.0f}/min, SpO2 {vitals['oxygen-saturation']:.0f}%,"
            f" Wt {vitals['vital-sign-weight']:.0f} kg, Ht {vitals['vital-sign-height']:.0f} cm"
        )
    return VisitNote(encounter_id=encounter_id, text="\n".join(lines), language=language)  # type: ignore[arg-type]


def make_visit(
    rng: random.Random,
    clinic: Clinic,
    sc: Scenario,
    number: int,
    when: datetime,
    patient_index: int,
    codes: CodeList,
    language: str,
) -> Visit:
    patient, coverage = clinic.patients[patient_index]
    doctor = rng.choice(clinic.doctors)
    texts = _texts(rng, sc, language)
    vitals = _vitals(rng)
    encounter = Encounter(
        id=f"enc-{clinic.key}-{number}",
        identifier=f"E{number}",
        start=when,
        service_event_type="ICSE",
        service_type="acute-care",
    )

    supporting: list[SupportingInfo] = []
    for name, value in vitals.items():
        supporting.append(
            SupportingInfo(
                sequence=len(supporting) + 1,
                category=name,
                quantity=Decimal(str(value)),
                unit=s.VITAL_UNITS[name],
            )
        )
    for element in NARRATIVE:
        text, lang = texts[element]
        info = SupportingInfo(sequence=len(supporting) + 1, category=element, text=_clip(text, lang))
        if element == s.CHIEF_COMPLAINT:
            info.code, info.code_system = sc.complaint_snomed, s.SNOMED
        supporting.append(info)

    services = [sc.consult, *sc.extras]
    investigation = (
        "IRA"
        if any((svc := codes.service(c)) is not None and svc.kind == "lab" for c in services)
        else sc.investigation
    )
    supporting.append(
        SupportingInfo(
            sequence=len(supporting) + 1,
            category="investigation-result",
            code=investigation,
            code_system=s.INVESTIGATION_RESULT,
            attachment_title="investigation-results.pdf" if investigation == "IRA" else None,
            attachment=document_reference(
                clinic.base_url,
                f"lab-{clinic.key}-{number}",
                "investigation-results.pdf",
                when.date().isoformat(),
            )
            if investigation == "IRA"
            else None,
        )
    )

    items: list[Item] = []
    auth: PriorAuthorization | None = None
    for index, code in enumerate(services, start=1):
        svc = codes.service(code)
        assert svc is not None, code
        price = svc.price if svc.kind != "followup" else Decimal("0")
        tax = _money(price * VAT)
        items.append(
            Item(
                sequence=index,
                system=s.SERVICES,
                code=svc.code,
                display=svc.display,
                serviced=when.date(),
                quantity=Decimal("1"),
                unit_price=_money(price),
                tax=tax,
                patient_share=_money(price * Decimal("0.10")) if index == 1 else Decimal("0"),
                net=_money(price + tax),
                diagnosis_sequences=[1],
                invoice=f"INV-{clinic.key.upper()}-{number}",
            )
        )
        if svc.preauth or svc.code in _contract_preauth(clinic.key, coverage.payer_license):
            auth = auth or PriorAuthorization(
                ref=f"PA-{number}",
                patient_id=patient.id,
                payer_license=coverage.payer_license,
                services={},
                start=when.date() - timedelta(days=3),
                end=when.date() + timedelta(days=27),
            )
            auth.services[svc.code] = Decimal("1")

    dx = codes.diagnosis(sc.diagnosis)
    claim = Claim(
        id=f"cl-{clinic.key}-{number}",
        identifier=f"REQ-{clinic.key.upper()}-{number}",
        identifier_system=f"{clinic.base_url}/identifiers/claim",
        created=when + timedelta(hours=rng.randint(1, 30)),
        episode=f"EP-{clinic.key.upper()}-{number}",
        provider=clinic.organization,
        insurer=_insurer_org(coverage.payer_license),
        patient=patient,
        coverage=coverage,
        practitioner=doctor,
        encounter=encounter,
        supporting_info=supporting,
        diagnoses=[Diagnosis(sequence=1, code=sc.diagnosis, display=dx.display if dx else "")],
        items=items,
        preauth_refs=[auth.ref] if auth else [],
    )
    claim.total = claim.expected_total()

    truth: dict[str, str | None] = {e: texts[e][0] for e in NARRATIVE}
    note = render_note(encounter.identifier, language, dict(truth), vitals)
    return Visit(
        clinic=clinic.key,
        scenario=sc.key,
        language=language,
        claim=claim,
        note=note,
        truth=truth,
        vitals=vitals,
        auth=auth,
    )


def _insurer_org(license: str) -> Organization:
    insurer = insurer_by_license(license)
    return Organization(id=f"ins-{license.lower()}", license=insurer.license, name=insurer.name)


def generate(
    count: int,
    seed: int = 11,
    month: tuple[int, int] = (2026, 11),
    languages: tuple[tuple[str, float], ...] = (("en", 0.5), ("ar", 0.3), ("mixed", 0.2)),
) -> list[Visit]:
    """`count` clean visits in one month, each patient at most once (so no follow-up rule fires)."""
    rng = random.Random(seed)
    codes = load_codes()
    clinics = build_clinics()
    used: dict[str, set[int]] = {c.key: set() for c in clinics}
    year, mon = month
    visits: list[Visit] = []
    for number in range(1, count + 1):
        clinic = clinics[number % len(clinics)]
        options = [sc for sc in SCENARIOS if sc.specialty == clinic.specialty]
        sc = rng.choice(options)
        free = [i for i in range(len(clinic.patients)) if i not in used[clinic.key]]
        if not free:
            raise ValueError("not enough synthetic patients for this many visits")
        index = _eligible_patient(rng, clinic, sc, free, codes)
        used[clinic.key].add(index)
        day = rng.randint(1, 28)
        when = datetime.combine(
            date(year, mon, day), time(rng.randint(9, 19), rng.choice((0, 15, 30, 45))), RIYADH
        )
        language = rng.choices([lang for lang, _ in languages], [w for _, w in languages])[0]
        visits.append(make_visit(rng, clinic, sc, 4000 + number, when, index, codes, language))
    return visits


def _eligible_patient(
    rng: random.Random, clinic: Clinic, sc: Scenario, free: list[int], codes: CodeList
) -> int:
    """A patient whose age and gender fit the scenario's codes, so clean claims stay clean."""
    service_codes = [sc.consult, *sc.extras]
    day = date(2026, 11, 15)
    for _ in range(200):
        index = rng.choice(free)
        patient = clinic.patients[index][0]
        age = day.year - patient.birth_date.year
        dx = codes.diagnosis(sc.diagnosis)
        if dx and not (dx.age_ok(age) and dx.gender_ok(patient.gender)):
            continue
        if all(
            (svc := codes.service(c)) is None or (svc.age_ok(age) and svc.gender_ok(patient.gender))
            for c in service_codes
        ):
            return index
    raise ValueError(f"no eligible patient for scenario {sc.key}")


def history_for(visits: list[Visit]) -> list[PastService]:
    """Turn visits into billed-service history (what the HIS would return for past claims)."""
    return [
        PastService(
            claim_identifier=v.claim.identifier,
            patient_id=v.claim.patient.id,
            payer_license=v.claim.coverage.payer_license,
            code=item.code,
            serviced=item.serviced,
            specialty=v.claim.practitioner.specialty,
            practitioner_license=v.claim.practitioner.license,
        )
        for v in visits
        for item in v.claim.items
    ]
