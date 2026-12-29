"""Defect injection: break clean synthetic claims in the ways real claims get rejected.

Each defect knows the official rejection reason it should cause (`expects`). The rule evals inject
defects into clean claims and measure whether ClaimMend finds the reason before the claim is sent
(recall), and whether it raises anything on clean claims (false alarms).

Documentation defects come in two kinds, because they need different handling:
- `in_note`: the element is in the doctor's note but missing from the claim (copy it, with a quote);
- `not_documented`: the element is missing from both (only the doctor can add it: ask them).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from claimmend.claims import Claim, Item, PastService, PriorAuthorization
from claimmend.fhir import systems as s
from synth.visits import Visit

TEXT_ELEMENTS = {
    "history-of-present-illness": "SE-1-2",
    s.CHIEF_COMPLAINT: "SE-1-3",
    "physical-examination": "SE-1-4",
    "patient-history": "SE-1-5",
    "treatment-plan": "SE-1-8",
}


@dataclass
class Case:
    """One claim to check, with the context the rules see and the reasons it should raise."""

    visit: Visit
    defect: str
    expects: frozenset[str]
    history: list[PastService] = field(default_factory=list)
    auths: list[PriorAuthorization] = field(default_factory=list)
    submit_date: date | None = None
    tags: tuple[str, ...] = ()

    @property
    def claim(self) -> Claim:
        return self.visit.claim


Inject = Callable[[Visit, random.Random], Case | None]
DEFECTS: dict[str, Inject] = {}


def defect(name: str) -> Callable[[Inject], Inject]:
    def register(fn: Inject) -> Inject:
        DEFECTS[name] = fn
        return fn

    return register


def _copy(visit: Visit) -> Visit:
    return replace(
        visit,
        claim=visit.claim.model_copy(deep=True),
        note=visit.note.model_copy(deep=True),
        truth=dict(visit.truth),
        auth=visit.auth.model_copy(deep=True) if visit.auth else None,
        tags=list(visit.tags),
    )


def _case(v: Visit, name: str, *reasons: str, **kw: object) -> Case:
    auths = [v.auth] if v.auth else []
    return Case(visit=v, defect=name, expects=frozenset(reasons), auths=auths, **kw)  # type: ignore[arg-type]


def _reprice(claim: Claim, item: Item) -> None:
    rate = item.tax / (item.quantity * item.unit_price) if item.quantity and item.unit_price else Decimal(0)
    base = (item.quantity or Decimal(0)) * item.unit_price
    item.tax = (base * rate).quantize(Decimal("0.01"))
    item.net = base + item.tax
    claim.total = claim.expected_total()


def _drop_info(claim: Claim, category: str) -> None:
    claim.supporting_info = [i for i in claim.supporting_info if i.category != category]


# ---------------------------------------------------------------- documentation


def _text_defect(category: str, reason: str, documented: bool) -> Inject:
    def inject(visit: Visit, rng: random.Random) -> Case | None:
        v = _copy(visit)
        _drop_info(v.claim, category)
        if not documented:
            quote = v.truth.get(category)
            if quote:
                v.note = v.note.model_copy(update={"text": v.note.text.replace(quote, "")})
            v.truth[category] = None
        tag = "in_note" if documented else "not_documented"
        return _case(v, f"missing_{category}_{tag}", reason, tags=(tag,))

    return inject


for _category, _reason in TEXT_ELEMENTS.items():
    DEFECTS[f"missing_{_category}_in_note"] = _text_defect(_category, _reason, True)
    DEFECTS[f"missing_{_category}_not_documented"] = _text_defect(_category, _reason, False)


@defect("missing_vitals")
def missing_vitals(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    for category in rng.sample(list(s.VITAL_SIGNS), rng.randint(1, 3)):
        _drop_info(v.claim, category)
    return _case(v, "missing_vitals", "SE-1-1", tags=("in_note",))


@defect("missing_investigation")
def missing_investigation(visit: Visit, rng: random.Random) -> Case | None:
    if visit.claim.info("investigation-result") is None or not any(
        i.code.startswith("DEMO-LAB") for i in visit.claim.items
    ):
        return None
    v = _copy(visit)
    _drop_info(v.claim, "investigation-result")
    return _case(v, "missing_investigation", "SE-1-6")


@defect("no_principal_diagnosis")
def no_principal_diagnosis(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    v.claim.diagnoses[0].type = None
    return _case(v, "no_principal_diagnosis", "SE-1-7")


@defect("missing_quantity")
def missing_quantity(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    item = rng.choice(v.claim.items)
    item.quantity = None
    return _case(v, "missing_quantity", "SE-1-9", "BE-1-6")


@defect("missing_occupation")
def missing_occupation(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    v.claim.patient.occupation = None
    return _case(v, "missing_occupation", "SE-1-10")


# ---------------------------------------------------------------- dates


@defect("service_before_coverage")
def service_before_coverage(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    v.claim.coverage.start = v.claim.service_date() + timedelta(days=rng.randint(1, 20))
    return _case(v, "service_before_coverage", "AD-2-3")


@defect("duplicate_line")
def duplicate_line(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    first = v.claim.items[0]
    v.claim.items.append(first.model_copy(update={"sequence": len(v.claim.items) + 1}))
    v.claim.total = v.claim.expected_total()
    return _case(v, "duplicate_line", "AD-2-4")


@defect("billed_twice")
def billed_twice(visit: Visit, rng: random.Random) -> Case | None:
    claim = visit.claim
    item = claim.items[-1]
    earlier = PastService(
        claim_identifier=f"{claim.identifier}-EARLIER",
        patient_id=claim.patient.id,
        payer_license=claim.coverage.payer_license,
        code=item.code,
        serviced=item.serviced,
        specialty="99.99",  # another department, so only the duplicate rule applies
        practitioner_license="OTHER",
    )
    return _case(_copy(visit), "billed_twice", "AD-2-4", history=[earlier])


@defect("late_submission")
def late_submission(visit: Visit, rng: random.Random) -> Case | None:
    late = visit.claim.service_date() + timedelta(days=rng.randint(45, 90))
    return _case(_copy(visit), "late_submission", "AD-2-5", submit_date=late)


@defect("auth_expired")
def auth_expired(visit: Visit, rng: random.Random) -> Case | None:
    if visit.auth is None:
        return None
    v = _copy(visit)
    assert v.auth is not None
    v.auth.end = v.claim.service_date() - timedelta(days=rng.randint(1, 10))
    v.auth.start = v.auth.end - timedelta(days=30)
    return _case(v, "auth_expired", "AD-2-6")


@defect("birth_after_service")
def birth_after_service(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    v.claim.patient.birth_date = v.claim.service_date() + timedelta(days=rng.randint(1, 400))
    return _case(v, "birth_after_service", "AD-2-1")


@defect("deceased_before_service")
def deceased_before_service(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    v.claim.patient.deceased_date = v.claim.service_date() - timedelta(days=rng.randint(1, 60))
    return _case(v, "deceased_before_service", "AD-2-2")


# ---------------------------------------------------------------- age and gender


@defect("diagnosis_wrong_gender")
def diagnosis_wrong_gender(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    gender = v.claim.patient.gender
    if gender not in {"male", "female"} or v.claim.age_on(v.claim.service_date()) < 40:
        return None
    v.claim.diagnoses[0].code = "N95.1" if gender == "male" else "N40"
    return _case(v, "diagnosis_wrong_gender", "AD-3-6")


@defect("diagnosis_wrong_age")
def diagnosis_wrong_age(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    if v.claim.age_on(v.claim.service_date()) >= 65:
        return None
    v.claim.diagnoses[0].code = "R54"
    return _case(v, "diagnosis_wrong_age", "AD-3-5")


def _add_service(v: Visit, code: str, price: Decimal) -> None:
    last = v.claim.items[-1]
    item = last.model_copy(
        update={"sequence": len(v.claim.items) + 1, "code": code, "display": code, "unit_price": price}
    )
    item.patient_share = Decimal(0)
    item.tax = (price * Decimal("0.15")).quantize(Decimal("0.01"))
    item.net = price + item.tax
    v.claim.items.append(item)
    v.claim.total = v.claim.expected_total()


@defect("service_wrong_gender")
def service_wrong_gender(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    gender = v.claim.patient.gender
    if gender not in {"male", "female"} or v.claim.age_on(v.claim.service_date()) < 40:
        return None
    _add_service(v, "DEMO-PAP" if gender == "male" else "DEMO-LAB-PSA", Decimal("140"))
    return _case(v, "service_wrong_gender", "AD-3-8")


@defect("service_wrong_age")
def service_wrong_age(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    if v.claim.patient.gender != "male" or v.claim.age_on(v.claim.service_date()) >= 40:
        return None
    _add_service(v, "DEMO-LAB-PSA", Decimal("120"))
    return _case(v, "service_wrong_age", "AD-3-7")


# ---------------------------------------------------------------- billing


@defect("preauth_not_referenced")
def preauth_not_referenced(visit: Visit, rng: random.Random) -> Case | None:
    if visit.auth is None:
        return None
    v = _copy(visit)
    v.claim.preauth_refs = []
    return _case(v, "preauth_not_referenced", "BE-1-4")


@defect("preauth_never_requested")
def preauth_never_requested(visit: Visit, rng: random.Random) -> Case | None:
    if visit.auth is None:
        return None
    v = _copy(visit)
    v.claim.preauth_refs = []
    v.auth = None
    return _case(v, "preauth_never_requested", "BE-1-4")


@defect("above_authorized_quantity")
def above_authorized_quantity(visit: Visit, rng: random.Random) -> Case | None:
    if visit.auth is None:
        return None
    v = _copy(visit)
    item = next(i for i in v.claim.items if v.auth and i.code in v.auth.services)
    item.quantity = Decimal(2)
    _reprice(v.claim, item)
    return _case(v, "above_authorized_quantity", "BE-1-5")


@defect("wrong_net")
def wrong_net(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    item = rng.choice(v.claim.items)
    item.net += Decimal(rng.choice([-50, -10, 10, 25, 100]))
    v.claim.total = v.claim.expected_total()
    return _case(v, "wrong_net", "BE-1-6")


@defect("wrong_total")
def wrong_total(visit: Visit, rng: random.Random) -> Case | None:
    v = _copy(visit)
    v.claim.total += Decimal("75.00")
    return _case(v, "wrong_total", "BE-1-6")


# ---------------------------------------------------------------- coverage


@defect("consultation_in_followup_period")
def consultation_in_followup_period(visit: Visit, rng: random.Random) -> Case | None:
    claim = visit.claim
    first = claim.items[0]
    if first.code not in {"83600-00-10", "DEMO-CONS-GP"}:
        return None
    earlier = PastService(
        claim_identifier=f"{claim.identifier}-PREV",
        patient_id=claim.patient.id,
        payer_license=claim.coverage.payer_license,
        code=first.code,
        serviced=first.serviced - timedelta(days=rng.randint(3, 9)),
        specialty=claim.practitioner.specialty,
        practitioner_license=claim.practitioner.license,
    )
    return _case(_copy(visit), "consultation_in_followup_period", "CV-1-9", history=[earlier])


@defect("too_frequent")
def too_frequent(visit: Visit, rng: random.Random) -> Case | None:
    claim = visit.claim
    item = next((i for i in claim.items if i.code in {"DEMO-LAB-HBA1C", "DEMO-LAB-LIPID"}), None)
    if item is None:
        return None
    earlier = PastService(
        claim_identifier=f"{claim.identifier}-LAB",
        patient_id=claim.patient.id,
        payer_license=claim.coverage.payer_license,
        code=item.code,
        serviced=item.serviced - timedelta(days=rng.randint(20, 60)),
        specialty="99.99",
        practitioner_license="OTHER",
    )
    return _case(_copy(visit), "too_frequent", "CV-3-2", history=[earlier])


def clean_case(visit: Visit) -> Case:
    return _case(_copy(visit), "clean")


def inject_all(visits: list[Visit], per_defect: int = 12, seed: int = 7) -> list[Case]:
    """Up to `per_defect` cases of every defect, from different clean visits."""
    rng = random.Random(seed)
    cases: list[Case] = []
    for _name, inject in sorted(DEFECTS.items()):
        pool = list(visits)
        rng.shuffle(pool)
        made = 0
        for visit in pool:
            if made >= per_defect:
                break
            case = inject(visit, rng)
            if case is not None:
                cases.append(case)
                made += 1
    return cases
