# Setup

Everything a clinic changes is configuration: `.env` for secrets and connections, and plain YAML files
in `config/` for the clinic itself. No code changes. After editing, run `make restart`.

| Step | File | What you set |
|---|---|---|
| [1](#1-environment-env) | `.env` | Secrets, which clinic profile, the HIS connection, message channels |
| [2](#2-clinic-profile) | `config/clinics/<clinic>.yaml` | Clinic identity, rule packs, insurer contract terms, note headings, query limits, autonomy |
| [3](#3-payer-allow-list) | `config/payers/<list>.yaml` | The payers this installation processes |
| [4](#4-code-list) | `config/codes/<list>.yaml` | The clinic's licensed diagnosis and service codes |
| [5](#5-connect-the-his) | HIS export settings | Where the HIS drops claims, notes and responses, and picks up drafts |
| [6](#6-users-and-roles) | Settings → Users | Staff accounts and roles |
| [7](#7-autonomy-and-shadow-mode) | Settings → Autonomy | What may run on its own, and when |

To keep the clinic's files outside the repository, point `CLAIMMEND_CONFIG_SOURCE` in `.env` at a
folder with the same layout (`clinics/`, `payers/`, `codes/`, `playbooks/`).

## 1. Environment (`.env`)
The installer creates `.env` from [`.env.example`](../.env.example) with random secrets (mode 600).

| Variable | Meaning |
|---|---|
| `POSTGRES_PASSWORD`, `CLAIMMEND_SESSION_SECRET` | Random secrets; created by the installer |
| `CLAIMMEND_LOCAL_SECONDS_PER_NOTE` | Longest wait for the local model to read one note (default 120). Raise it on a slow CPU-only server |
| `CLAIMMEND_BACKUP_PASSPHRASE` | Encrypts `make backup` files. Keep a copy away from the server |
| `CLAIMMEND_COOKIE_SECURE` | `true` (default): the session cookie is sent over HTTPS only, so serve the app through a TLS reverse proxy. `false` only for the local demo on http://localhost |
| `CLAIMMEND_OWNER_USERNAME`, `CLAIMMEND_OWNER_PASSWORD` | The first owner account, created on first start |
| `CLAIMMEND_PROFILE` | File name in `config/clinics/` without `.yaml` |
| `CLAIMMEND_HIS_MODE` | `folder`, `csv` or `fhir` (step 5) |
| `CLAIMMEND_HIS_DIR` | Host folder exchanged with the HIS (`folder` and `csv` modes) |
| `CLAIMMEND_HIS_FHIR_URL`, `CLAIMMEND_HIS_FHIR_TOKEN` | FHIR endpoint and token (`fhir` mode) |
| `CLAIMMEND_HIS_NOTE_TYPES` | `fhir` mode: document type codes read as visit notes, as a JSON list (default: LOINC progress, note, consult, history and physical, procedure). Untyped documents are read too; lab reports and letters are not |
| `CLAIMMEND_WHATSAPP_PHONE_NUMBER_ID`, `CLAIMMEND_WHATSAPP_TOKEN` | Optional: doctor queries on WhatsApp (approved templates) |
| `CLAIMMEND_EMAIL_ENABLED`, `CLAIMMEND_SMTP_*`, `CLAIMMEND_EMAIL_FROM` | Optional: doctor queries by e-mail |
| `CLAIMMEND_BIND` | Address the app listens on; `127.0.0.1` by default |
| `CLAIMMEND_CONFIG_SOURCE` | Optional: the clinic's own config folder |

In-app messages to doctors always work; WhatsApp and e-mail are optional.

## 2. Clinic profile
Copy `config/clinics/muk-family.yaml` to `config/clinics/<your-clinic>.yaml` and set
`CLAIMMEND_PROFILE` to its name.

```yaml
name: city-clinic
clinic_name: City Clinic
provider_license: "<NPHIES provider licence>"
country: SA
rule_packs: [sa-base]
code_list: city-clinic          # config/codes/city-clinic.yaml
payer_allow_list: city-clinic   # config/payers/city-clinic.yaml

# Contract terms per insurer, from the clinic's agreements. Unlisted insurers use the default.
default_overlay: {followup_days: 14, submission_days: 30, resubmission_days: 30}
insurers:
  "<insurer licence>":
    followup_days: 10              # consultations within 10 days are follow-ups (CV-1-9)
    submission_days: 30            # time limit for first submission (AD-2-5)
    resubmission_days: 21          # deadline to resubmit or appeal after a response
    preauth_services: [ECG-CODE]   # extra codes this insurer wants prior authorization for
    max_per_days: {HBA1C-CODE: [1, 120]}   # at most once per 120 days

# Optional: the headings your doctors' notes use, per element (defaults cover common English and Arabic)
note_headings:
  treatment-plan: ["Plan", "Management", "الخطة"]

queries:
  max_per_doctor_per_day: 6
  digest: true                   # one message listing a doctor's open queries
  quiet_hours: [21, 8]           # no messages 21:00 to 08:00 clinic time
  clinic_sessions: [[9, 12], [16, 20]]   # do not message doctors while they see patients

autonomy:                        # 0 shadow, 1 suggest, 2 act within limits
  send_doctor_query: 0
  apply_claim_fix: 1             # claim changes are capped at 1 in code
  mark_ready: 1
  write_off: 1

minutes_saved:                   # staff minutes each executed action replaces (for reports)
  apply_claim_fix: 8
  send_doctor_query: 6
  draft_appeal: 20
```

Learned insurer rules do not need editing here: they are proposed from repeated rejections and approved
by the owner in the app.

## 3. Payer allow-list
Only claims to payers on this list are processed; others are skipped before any work and shown on the
Skipped payers page with identifiers only.

```yaml
version: 1
country: SA
payers:
  - license: "<insurer licence>"
    name: "<insurer name>"
    model: cooperative            # or takaful
    source: "<document the classification comes from>"
    approved_by: "<owner>"
    approved_on: 2026-12-30
```
Raise `version` on every change. The file is reviewed by the owner; each change is visible in Git or in
your config folder's history.

## 4. Code list
The repository ships a small made-up list. A clinic loads its own licensed lists in the same format:

```yaml
name: city-clinic
version: 1
diagnoses:
  - {code: E11.9, display: "Type 2 diabetes mellitus without complication", min_age: 10}
  - {code: N40, display: "Hyperplasia of prostate", gender: male, min_age: 40}
services:
  - {code: "<service code>", display: "<official display>", kind: consultation, price: 300}
  - {code: "<lab code>", display: "<display>", kind: lab, price: 90, max_per_days: [1, 90]}
  - {code: "<procedure code>", display: "<display>", kind: procedure, price: 450, preauth: true, max_quantity: 3}
```
`kind` is one of `consultation`, `followup`, `lab`, `procedure`, `imaging` or `other`.
Age and gender limits drive the demographic checks; `preauth`, `max_quantity` and `max_per_days` drive
the authorization, quantity and frequency checks.

## 5. Connect the HIS
| Mode | When | The HIS does | ClaimMend writes |
|---|---|---|---|
| `fhir` | The HIS has a FHIR R4 API | Serves `Claim`, `ClaimResponse`, `DocumentReference` | Corrected `Claim` drafts by conditional create, tagged as ClaimMend drafts. Changes to the patient (occupation) are listed for staff to make in the HIS |
| `folder` | The HIS can export NPHIES bundles to a folder | Writes `outbox/claims/*.json`, `outbox/responses/*.json`, `outbox/auths/*.json`, `outbox/notes/<encounter>.txt` or `.pdf` | `staging/*.json` for the HIS to import |
| `csv` | The HIS exports spreadsheets | Writes `outbox/claims/*.csv` (one row per billed line) and `outbox/notes/<encounter>.pdf` | `staging/` bundles and `staging/corrections.csv` listing each change for staff to apply |

A file the HIS is still writing, or cannot be read, is skipped and read again on the next pass; the
others are processed. A CSV file moves to `.done/` only when every claim in it has been processed.

The exchange folder (`CLAIMMEND_HIS_DIR`) must be writable by the container user:
`chown -R 10001 <folder>`. The worker polls every `CLAIMMEND_WORKER_INTERVAL` seconds (60 by default);
staff can also press **Read from HIS** on the Claims page.

## 6. Users and roles
The owner signs in first and adds staff in **Settings → Users** (passwords of 12 characters or more).

| Role | Can |
|---|---|
| `operator` | Read-only access for IT and support |
| `billing` | Work the queues, approve fixes and documentation changes, mark claims sent |
| `coder` | Everything billing can, plus approve diagnosis and service code changes |
| `owner` | Everything, plus co-approve changes that raise a claim, approve learned rules, the kill switch, autonomy, users |

Doctors do not need accounts: they receive queries and update notes in the HIS.

## 7. Autonomy and shadow mode
In **Settings → Autonomy** each action type has a level:

| Level | Behaviour |
|---|---|
| Shadow | Checked and recorded only; staff can mark whether they agree, which measures accuracy |
| Suggest | Appears for a person to approve |
| Act | Runs on its own within limits (doctor queries, attaching an existing document, scheduled re-checks) |

Claim changes, marking ready and write-offs are capped at Suggest in code, whatever is chosen. Start a
new clinic in Shadow for two to four weeks ([onboarding](onboarding.md)), then raise levels from what
the shadow period showed. The **kill switch** stops every outbound message and write-back at once.
