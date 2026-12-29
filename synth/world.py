"""The synthetic world: two clinics, their doctors and patients, and four insurers.

All names, licence numbers and identifiers are fictional. Patient numbers follow the NPHIES format
(10 digits, iqama numbers start with 2) so the bundles pass profile validation, but they are generated
from a seed and belong to nobody. Demo Payer X is deliberately missing from the payer allow-list.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date

from claimmend.claims import Coverage, Organization, Patient, Practitioner
from synth.scenarios import DERMATOLOGY, FAMILY


@dataclass(frozen=True)
class Insurer:
    license: str
    name: str
    followup_days: int  # free follow-up window after a paid consultation (CV-1-9)
    submission_days: int  # time limit for submitting a claim (AD-2-5)
    listed: bool  # on the demo payer allow-list


INSURERS: tuple[Insurer, ...] = (
    Insurer("DEMO-INS-A", "Demo Payer A", followup_days=14, submission_days=30, listed=True),
    Insurer("DEMO-INS-B", "Demo Payer B", followup_days=14, submission_days=45, listed=True),
    Insurer("DEMO-INS-C", "Demo Payer C", followup_days=10, submission_days=30, listed=True),
    Insurer("DEMO-INS-X", "Demo Payer X", followup_days=14, submission_days=30, listed=False),
)


@dataclass
class Clinic:
    key: str
    name: str
    license: str
    base_url: str
    specialty: str
    doctors: list[Practitioner] = field(default_factory=list)
    patients: list[tuple[Patient, Coverage]] = field(default_factory=list)

    @property
    def organization(self) -> Organization:
        return Organization(id=f"org-{self.key}", license=self.license, name=self.name)


_FAMILY_NAMES = (
    "Al-Harbi",
    "Al-Qahtani",
    "Al-Ghamdi",
    "Al-Zahrani",
    "Al-Otaibi",
    "Al-Shehri",
    "Al-Mutairi",
    "Al-Dosari",
    "Khan",
    "Rahman",
    "Hassan",
    "Saleh",
    "Nasser",
    "Farouk",
    "Haddad",
    "Mansour",
)
_MALE = ("Ahmed", "Omar", "Khalid", "Faisal", "Yousef", "Saad", "Imran", "Tariq", "Hamza", "Bilal")
_FEMALE = ("Noura", "Sara", "Reem", "Huda", "Amal", "Layla", "Maryam", "Fatima", "Aisha", "Hind")
_OCCUPATIONS = ("business", "education", "student", "skilled worker", "administration", "housewife")


def _iqama(rng: random.Random) -> str:
    return "2" + "".join(str(rng.randint(0, 9)) for _ in range(9))


def build_clinics(seed: int = 7, patients_per_clinic: int = 160) -> list[Clinic]:
    rng = random.Random(seed)
    clinics = [
        Clinic("family", "MUK Family Clinic", "DEMO-PR-0101", "http://muk-family.example.sa", FAMILY),
        Clinic("skin", "MUK Skin Clinic", "DEMO-PR-0102", "http://muk-skin.example.sa", DERMATOLOGY),
    ]
    for c_index, clinic in enumerate(clinics):
        for d in range(3):
            female = d % 2 == 1
            clinic.doctors.append(
                Practitioner(
                    id=f"pr-{clinic.key}-{d + 1}",
                    license=f"DEMO-P-{c_index + 1}{d + 1:03d}",
                    family=rng.choice(_FAMILY_NAMES),
                    given=[rng.choice(_FEMALE if female else _MALE)],
                    specialty=clinic.specialty,
                )
            )
        for p in range(patients_per_clinic):
            gender = rng.choice(("male", "female"))
            born = date(rng.randint(1950, 2008), rng.randint(1, 12), rng.randint(1, 28))
            patient = Patient(
                id=f"pt-{clinic.key}-{p + 1:04d}",
                identifier=_iqama(rng),
                family=rng.choice(_FAMILY_NAMES),
                given=[rng.choice(_MALE if gender == "male" else _FEMALE)],
                gender=gender,  # type: ignore[arg-type]
                birth_date=born,
                occupation=rng.choice(_OCCUPATIONS),
                phone="+9665" + "".join(str(rng.randint(0, 9)) for _ in range(8)),
            )
            # Most patients are with listed payers; about 1 in 12 is with the unlisted Payer X.
            insurer = INSURERS[3] if rng.random() < 1 / 12 else rng.choice(INSURERS[:3])
            coverage = Coverage(
                id=f"cov-{clinic.key}-{p + 1:04d}",
                member_id=f"M{rng.randint(10**7, 10**8 - 1)}",
                payer_license=insurer.license,
                start=date(2026, 1, 1),
                end=date(2026, 12, 31),
                plan=rng.choice(("CLASS-A", "CLASS-B", "CLASS-C")),
                network=rng.choice(("Gold", "Silver")),
            )
            clinic.patients.append((patient, coverage))
    return clinics


def insurer_by_license(license: str) -> Insurer:
    return next(i for i in INSURERS if i.license == license)
