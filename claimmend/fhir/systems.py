"""Canonical URLs and code systems from the NPHIES implementation guide (nphies-fs 1.0.0).

Every value here appears in the published package; see `.cache/nphies-fs-1.0.0` after
`make fhir-tools`. Keeping them in one module means a new guide version is one reviewed diff.
"""

from __future__ import annotations

IG = "http://nphies.sa/fhir/ksa/nphies-fs"
IG_VERSION = "1.0.0"
TERMINOLOGY = "http://nphies.sa/terminology/CodeSystem"


def profile(name: str) -> str:
    return f"{IG}/StructureDefinition/{name}|{IG_VERSION}"


def extension(name: str) -> str:
    return f"{IG}/StructureDefinition/{name}"


def code_system(name: str) -> str:
    return f"{TERMINOLOGY}/{name}"


# HL7 terminology
CLAIM_TYPE = "http://terminology.hl7.org/CodeSystem/claim-type"
PROCESS_PRIORITY = "http://terminology.hl7.org/CodeSystem/processpriority"
PAYEE_TYPE = "http://terminology.hl7.org/CodeSystem/payeetype"
CARE_TEAM_ROLE = "http://terminology.hl7.org/CodeSystem/claimcareteamrole"
ADJUDICATION = "http://terminology.hl7.org/CodeSystem/adjudication"
V2_0203 = "http://terminology.hl7.org/CodeSystem/v2-0203"
ACT_CODE = "http://terminology.hl7.org/CodeSystem/v3-ActCode"
ACT_PRIORITY = "http://terminology.hl7.org/CodeSystem/v3-ActPriority"
MARITAL_STATUS = "http://terminology.hl7.org/CodeSystem/v3-MaritalStatus"
SUBSCRIBER_RELATIONSHIP = "http://terminology.hl7.org/CodeSystem/subscriber-relationship"
COVERAGE_CLASS = "http://terminology.hl7.org/CodeSystem/coverage-class"
UCUM = "http://unitsofmeasure.org"
SNOMED = "http://snomed.info/sct"
ICD10AM = "http://hl7.org/fhir/sid/icd-10-am"

# NPHIES terminology
SERVICES = code_system("services")
PROCEDURES = code_system("procedures")
LABORATORY = code_system("laboratory")
CLAIM_SUBTYPE = code_system("claim-subtype")
INFO_CATEGORY = code_system("claim-information-category")
DIAGNOSIS_TYPE = code_system("diagnosis-type")
PRACTICE_CODES = code_system("practice-codes")
MESSAGE_EVENTS = code_system("ksa-message-events")
ADJUDICATION_OUTCOME = code_system("adjudication-outcome")
ADJUDICATION_REASON = code_system("adjudication-reason")
KSA_ADJUDICATION = code_system("ksa-adjudication")
SERVICE_EVENT_TYPE = code_system("service-event-type")
SERVICE_TYPE = code_system("service-type")
OCCUPATION = code_system("occupation")
KSA_GENDER = code_system("ksa-administrative-gender")
COVERAGE_TYPE = code_system("coverage-type")
PROVIDER_TYPE = code_system("provider-type")
ORGANIZATION_TYPE = code_system("organization-type")
INVESTIGATION_RESULT = code_system("investigation-result")

# Identifier systems
PAYER_LICENSE = "http://nphies.sa/license/payer-license"
PROVIDER_LICENSE = "http://nphies.sa/license/provider-license"
PRACTITIONER_LICENSE = "http://nphies.sa/license/practitioner-license"
NPHIES_ORGANIZATION = "http://nphies.sa/identifiers/organization"
NATIONAL_ID = "http://nphies.sa/identifier/nationalid"
IQAMA = "http://nphies.sa/identifier/iqama"
PROCESS_MESSAGE = "https://nphies.sa/fhir/$process-message"

# The seven vital signs plus the five narrative elements the professional-claim profile requires.
VITAL_SIGNS = (
    "vital-sign-systolic",
    "vital-sign-diastolic",
    "vital-sign-height",
    "vital-sign-weight",
    "pulse",
    "temperature",
    "oxygen-saturation",
    "respiratory-rate",
)
VITAL_UNITS = {
    "vital-sign-systolic": "mm[Hg]",
    "vital-sign-diastolic": "mm[Hg]",
    "vital-sign-height": "cm",
    "vital-sign-weight": "kg",
    "pulse": "/min",
    "temperature": "Cel",
    "oxygen-saturation": "%",
    "respiratory-rate": "/min",
}
NARRATIVE_ELEMENTS = (
    "history-of-present-illness",
    "patient-history",
    "physical-examination",
    "treatment-plan",
)
# Chief complaint is coded (SNOMED CT) in the profile, with the free text kept alongside.
CHIEF_COMPLAINT = "chief-complaint"
