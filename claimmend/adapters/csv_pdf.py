"""CSV + PDF adapter, for clinics whose system can only export spreadsheets and printed notes.

The HIS exports `claims/*.csv` (one row per billed line, columns below) and `notes/<encounter>.pdf`.
Each claim's rows become one typed claim, then the same NPHIES message bundle the other adapters
produce, so the rest of ClaimMend never knows the difference. Fixed drafts are written as bundles to
staging, plus one row per change in `staging/corrections.csv` for staff to type back into the HIS.
"""

from __future__ import annotations

import csv
import io
import os
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from claimmend.adapters.base import AdapterError, Inbound, Json
from claimmend.adapters.folder import FolderAdapter, log
from claimmend.claims import (
    Claim,
    Coverage,
    Diagnosis,
    Encounter,
    Item,
    Organization,
    Patient,
    Practitioner,
    SupportingInfo,
)
from claimmend.fhir import systems as s
from claimmend.fhir.build import claim_bundle

COLUMNS = (
    "claim_id",
    "created",
    "clinic_license",
    "clinic_name",
    "clinic_url",
    "patient_id",
    "patient_number",
    "family",
    "given",
    "gender",
    "birth_date",
    "occupation",
    "member_id",
    "payer_license",
    "payer_name",
    "coverage_start",
    "coverage_end",
    "doctor_license",
    "doctor_family",
    "doctor_given",
    "specialty",
    "encounter",
    "visit_start",
    "visit_type",
    "diagnosis_code",
    "diagnosis_type",
    "line",
    "service_code",
    "service_display",
    "serviced",
    "quantity",
    "unit_price",
    "tax",
    "patient_share",
    "net",
    "invoice",
    "preauth_ref",
    "chief_complaint",
    "chief_complaint_code",
    "history_of_present_illness",
    "patient_history",
    "physical_examination",
    "treatment_plan",
    "investigation_result",
    "systolic",
    "diastolic",
    "height",
    "weight",
    "pulse",
    "temperature",
    "oxygen_saturation",
    "respiratory_rate",
)
_VITALS = {
    "systolic": "vital-sign-systolic",
    "diastolic": "vital-sign-diastolic",
    "height": "vital-sign-height",
    "weight": "vital-sign-weight",
    "pulse": "pulse",
    "temperature": "temperature",
    "oxygen_saturation": "oxygen-saturation",
    "respiratory_rate": "respiratory-rate",
}
_TEXTS = {
    "chief_complaint": s.CHIEF_COMPLAINT,
    "history_of_present_illness": "history-of-present-illness",
    "patient_history": "patient-history",
    "physical_examination": "physical-examination",
    "treatment_plan": "treatment-plan",
}


def _dec(value: str) -> Decimal | None:
    return Decimal(value) if value.strip() else None


def rows_to_claim(rows: list[dict[str, str]]) -> Claim:
    first = rows[0]
    missing = [c for c in ("claim_id", "patient_id", "payer_license", "encounter") if not first.get(c)]
    if missing:
        raise AdapterError(f"claim rows miss {', '.join(missing)}")
    supporting: list[SupportingInfo] = []
    for column, category in _VITALS.items():
        if (value := _dec(first.get(column, ""))) is not None:
            supporting.append(
                SupportingInfo(
                    sequence=len(supporting) + 1,
                    category=category,
                    quantity=value,
                    unit=s.VITAL_UNITS[category],
                )
            )
    for column, category in _TEXTS.items():
        text = first.get(column, "").strip()
        if not text:
            continue
        info = SupportingInfo(sequence=len(supporting) + 1, category=category, text=text)
        if category == s.CHIEF_COMPLAINT:
            info.code, info.code_system = first.get("chief_complaint_code") or None, s.SNOMED
        supporting.append(info)
    if first.get("investigation_result"):
        supporting.append(
            SupportingInfo(
                sequence=len(supporting) + 1,
                category="investigation-result",
                code=first["investigation_result"],
                code_system=s.INVESTIGATION_RESULT,
            )
        )
    diagnoses: list[Diagnosis] = []
    for row in rows:
        code = row.get("diagnosis_code", "")
        if code and code not in {d.code for d in diagnoses}:
            diagnoses.append(
                Diagnosis(sequence=len(diagnoses) + 1, code=code, type=row.get("diagnosis_type") or None)
            )
    items = [
        Item(
            sequence=int(row["line"]),
            system=s.SERVICES,
            code=row["service_code"],
            display=row.get("service_display", ""),
            serviced=date.fromisoformat(row["serviced"]),
            quantity=_dec(row.get("quantity", "")),
            unit_price=_dec(row.get("unit_price", "")) or Decimal("0"),
            tax=_dec(row.get("tax", "")) or Decimal("0"),
            patient_share=_dec(row.get("patient_share", "")) or Decimal("0"),
            net=_dec(row.get("net", "")) or Decimal("0"),
            diagnosis_sequences=[1],
            invoice=row.get("invoice") or row.get("claim_id", ""),
        )
        for row in rows
    ]
    claim = Claim(
        id=first["claim_id"],
        identifier=first["claim_id"],
        identifier_system=f"{first.get('clinic_url') or 'http://clinic.example'}/identifiers/claim",
        created=datetime.fromisoformat(first["created"]),
        episode=first["encounter"],
        provider=Organization(
            id=f"org-{first.get('clinic_license', '')}",
            license=first.get("clinic_license", ""),
            name=first.get("clinic_name", ""),
        ),
        insurer=Organization(
            id=f"ins-{first['payer_license'].lower()}",
            license=first["payer_license"],
            name=first.get("payer_name", ""),
        ),
        patient=Patient(
            id=first["patient_id"],
            identifier=first.get("patient_number", ""),
            family=first.get("family", ""),
            given=[g for g in first.get("given", "").split() if g],
            gender=first.get("gender", "unknown"),  # type: ignore[arg-type]
            birth_date=date.fromisoformat(first["birth_date"]),
            occupation=first.get("occupation") or None,
        ),
        coverage=Coverage(
            id=f"cov-{first['patient_id']}",
            member_id=first.get("member_id", ""),
            payer_license=first["payer_license"],
            start=date.fromisoformat(first["coverage_start"]) if first.get("coverage_start") else None,
            end=date.fromisoformat(first["coverage_end"]) if first.get("coverage_end") else None,
        ),
        practitioner=Practitioner(
            id=f"pr-{first.get('doctor_license', '')}",
            license=first.get("doctor_license", ""),
            family=first.get("doctor_family", ""),
            given=[first.get("doctor_given", "")],
            specialty=first.get("specialty", ""),
        ),
        encounter=Encounter(
            id=f"enc-{first['encounter']}",
            identifier=first["encounter"],
            start=datetime.fromisoformat(first["visit_start"]),
            service_event_type="SCSE" if first.get("visit_type", "").upper() == "SCSE" else "ICSE",
        ),
        supporting_info=supporting,
        diagnoses=diagnoses,
        items=items,
        preauth_refs=[r for r in {row.get("preauth_ref", "") for row in rows} if r],
    )
    claim.total = claim.expected_total()
    return claim


def claim_to_rows(claim: Claim, base_url: str = "") -> list[dict[str, str]]:
    """The inverse, used by the simulator to export synthetic claims as CSV."""
    info = {i.category: i for i in claim.supporting_info}
    common: dict[str, str] = {
        "claim_id": claim.identifier,
        "created": claim.created.isoformat(),
        "clinic_license": claim.provider.license,
        "clinic_name": claim.provider.name,
        "clinic_url": base_url,
        "patient_id": claim.patient.id,
        "patient_number": claim.patient.identifier,
        "family": claim.patient.family,
        "given": " ".join(claim.patient.given),
        "gender": claim.patient.gender,
        "birth_date": claim.patient.birth_date.isoformat(),
        "occupation": claim.patient.occupation or "",
        "member_id": claim.coverage.member_id,
        "payer_license": claim.coverage.payer_license,
        "payer_name": claim.insurer.name,
        "coverage_start": claim.coverage.start.isoformat() if claim.coverage.start else "",
        "coverage_end": claim.coverage.end.isoformat() if claim.coverage.end else "",
        "doctor_license": claim.practitioner.license,
        "doctor_family": claim.practitioner.family,
        "doctor_given": " ".join(claim.practitioner.given),
        "specialty": claim.practitioner.specialty,
        "encounter": claim.encounter.identifier,
        "visit_start": claim.encounter.start.isoformat(),
        "visit_type": claim.encounter.service_event_type,
        "investigation_result": (info["investigation-result"].code or "")
        if "investigation-result" in info
        else "",
        "chief_complaint_code": (info[s.CHIEF_COMPLAINT].code or "") if s.CHIEF_COMPLAINT in info else "",
    }
    for column, category in _TEXTS.items():
        common[column] = (info[category].text or "") if category in info else ""
    for column, category in _VITALS.items():
        common[column] = (
            str(info[category].quantity) if category in info and info[category].quantity is not None else ""
        )
    principal = claim.diagnoses[0] if claim.diagnoses else None
    rows = []
    for item in claim.items:
        row = dict(common)
        row.update(
            {
                "diagnosis_code": principal.code if principal else "",
                "diagnosis_type": (principal.type or "") if principal else "",
                "line": str(item.sequence),
                "service_code": item.code,
                "service_display": item.display,
                "serviced": item.serviced.isoformat(),
                "quantity": "" if item.quantity is None else str(item.quantity),
                "unit_price": str(item.unit_price),
                "tax": str(item.tax),
                "patient_share": str(item.patient_share),
                "net": str(item.net),
                "invoice": item.invoice,
                "preauth_ref": claim.preauth_refs[0] if claim.preauth_refs else "",
            }
        )
        rows.append(row)
    return rows


class CsvPdfAdapter(FolderAdapter):
    name = "csv"

    def __init__(self, outbox: Path, staging: Path, config_dir: Path) -> None:
        super().__init__(outbox, staging)
        self.config_dir = config_dir
        self._pending: dict[str, set[str]] = {}  # CSV file -> claim ids not yet acknowledged

    def fetch(self) -> list[Inbound]:
        # Notes, responses and authorizations use the plain folder layout.
        items = [i for i in super().fetch() if i.kind != "claim"]
        self._pending = {}
        claims_dir = self.outbox / "claims"
        if claims_dir.is_dir():
            for path in sorted(claims_dir.glob("*.csv")):
                try:
                    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
                    with path.open(encoding="utf-8-sig", newline="") as handle:
                        for row in csv.DictReader(handle):
                            grouped[row["claim_id"]].append(row)
                    claims = [
                        Inbound(
                            kind="claim",
                            key=f"claims/{path.name}#{claim_id}",
                            bundle=claim_bundle(rows_to_claim(rows)),
                        )
                        for claim_id, rows in grouped.items()
                    ]
                except (OSError, KeyError, ValueError, AdapterError) as exc:
                    self.unreadable.append(f"claims/{path.name}")
                    log.warning("his_file_unreadable", file=f"claims/{path.name}", error=str(exc)[:200])
                    continue
                self._pending[path.name] = set(grouped)
                items += claims
        return items

    def ack(self, item: Inbound) -> None:
        """A CSV file moves to `.done/` only when every claim in it has been processed."""
        if item.kind != "claim":
            super().ack(item)
            return
        file_key, _, claim_id = item.key.partition("#")
        name = file_key.split("/", 1)[1]
        pending = self._pending.get(name)
        if pending is not None:
            pending.discard(claim_id)
            if pending:
                return
        super().ack(Inbound(kind=item.kind, key=file_key))

    def write_draft(self, claim_identifier: str, bundle: Json, idempotency_key: str) -> str:
        target = super().write_draft(claim_identifier, bundle, idempotency_key)
        log = self.staging / "corrections.csv"
        exists = log.exists()
        line = io.StringIO()
        writer = csv.writer(line)
        if not exists:
            writer.writerow(["claim_id", "proposal_key", "draft_file"])
        writer.writerow([claim_identifier, idempotency_key, os.path.basename(target)])
        with log.open("a", encoding="utf-8", newline="") as handle:
            handle.write(line.getvalue())
        return target


def write_csv(rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
