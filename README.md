# ClaimMend · Check, chase and mend clinic insurance claims, with guardrails first

[![ci](https://github.com/mohammedusamakazi/claimmend/actions/workflows/ci.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/ci.yml)
[![fhir](https://github.com/mohammedusamakazi/claimmend/actions/workflows/fhir.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/fhir.yml)
[![evals](https://github.com/mohammedusamakazi/claimmend/actions/workflows/evals.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/evals.yml)
[![e2e](https://github.com/mohammedusamakazi/claimmend/actions/workflows/e2e.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/e2e.yml)
[![helm](https://github.com/mohammedusamakazi/claimmend/actions/workflows/helm.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/helm.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-121A2B.svg)](LICENSE)

A self-hosted assistant for a clinic's insurance team. It **checks each claim before it is sent**
against rules tied to the official NPHIES rejection reasons, **reads the doctor's note** for what the
insurer will ask for, **chases doctors** for missing documentation, and when a claim comes back rejected
it **explains why and drafts the fix**. It runs next to the clinic's existing system, uses a local
model only, and a person approves every change to a claim.

Saudi Arabia (NPHIES, outpatient professional claims) first. Everything in this repository is
synthetic: MUK Family Clinic, MUK Skin Clinic, Demo Payer A, B and C.

```mermaid
flowchart LR
  classDef ext fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef core fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef ai fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1

  HIS["Clinic HIS<br/>sends to NPHIES"]:::ext
  subgraph CM["ClaimMend · on the clinic's server"]
    CHECK["Check<br/>rules → official reason codes"]:::core
    READ["Read the note<br/>quote or it did not happen"]:::ai
    CHASE["Chase the doctor<br/>what is missing, nothing else"]:::core
    MEND["Mend rejections<br/>playbook per reason"]:::core
    GATE["Policy + approvals<br/>audit chain"]:::core
  end
  STAFF["Billing staff<br/>approve and send"]:::ext
  HIS -- "drafts, notes" --> CHECK --> READ --> CHASE
  HIS -- "responses" --> MEND
  CHECK & READ & MEND --> GATE --> STAFF
  GATE -- "corrected drafts" --> HIS
```

## In 60 seconds
- **Before sending:** 25 rules, each mapped to an official NPHIES rejection reason (missing vitals,
  missing treatment plan, follow-up inside the free window, prior authorization missing or expired,
  totals that do not add up, duplicates, age and gender mismatches). Where the data exists, a typed fix
  is proposed with its evidence.
- **The note:** headed sections are read by code; a local model reads the rest and must quote the note
  for everything it reports. No quote, no finding. Missing documentation goes to the doctor as a short
  query; ClaimMend never writes clinical text.
- **After a rejection:** each reason code has a playbook: re-check and fix, ask staff, check the
  authorization, draft an appeal quoting the note, or propose a write-off. Repeated rejections become
  proposed insurer rules that the owner approves.
- **Guardrails:** claim changes are capped at "suggest" in code; raising a claim needs two people, one
  the owner; a kill switch; a payer allow-list checked before anything else; a hash-chained audit log.
- **Proof:** a simulated month against simulated insurers with hidden contract terms: first-pass
  acceptance **67.6% as exported vs 94.5% with ClaimMend** (stated assumptions; see [Evals](#evals)).

## The problem
Clinics lose a large share of insurance income to rejected claims; initial rejection rates of 15–25%
are reported for Saudi Arabia. Many rejections are avoidable: a vital sign not recorded, a treatment
plan missing, a follow-up visit billed inside the free window, a prior authorization not referenced.
Today a small insurance team finds these after the money is refused: they read the rejection code, dig
through the note, ask the doctor, fix and resubmit by hand, and some rejected claims are never
resubmitted. ClaimMend moves that work to before the claim is sent, and makes the rest a queue of
approvals with the evidence attached.

## What it does
| Step | What happens | Who decides |
|---|---|---|
| Intake | Claim drafts, notes, prior authorizations and responses arrive from the HIS (FHIR REST, a watched folder of bundles, or CSV + PDF exports) | — |
| Payer check | Claims to payers not on the allow-list are skipped and audited, with identifiers only | Code |
| Rules | The rule pack runs with the insurer's contract overlay and the patient's history | Code |
| Note reading | Sections first, then the local model; every answer grounded by quote | Code checks the model |
| Proposals | Typed fixes and doctor queries, each with evidence and an idempotency key | Policy engine |
| Approvals | Billing staff approve fixes; the coder approves code changes; the owner co-approves raises | People |
| Write-back | The corrected draft goes to the HIS staging area; staff send from the HIS | People |
| Triage | Each rejected line routed by its reason code; drafts and deadlines | Code, then people |
| Reports | First-pass acceptance, rejections by reason, insurer and doctor, staff time saved | — |

## Architecture
```mermaid
flowchart LR
  classDef ext fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef core fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef ai fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1
  classDef store fill:#FFFFFF,stroke:#0E7C6B,color:#121A2B

  NPH["NPHIES<br/>insurers and TPAs"]:::ext
  HIS["Clinic HIS<br/>certified NPHIES connector"]:::ext
  DR["Doctors<br/>in-app · e-mail · WhatsApp"]:::ext
  STAFF["Billing · coder · owner"]:::ext

  subgraph Box["Clinic server or in-country VM · Docker Compose"]
    ADP["HIS adapter<br/>FHIR REST · folder · CSV + PDF"]:::core
    PAY["Payer allow-list<br/>checked first"]:::core
    RUL["Rule engine<br/>each rule → official reason code"]:::core
    NOTE["Note reader<br/>sections first, then local model"]:::ai
    GRD["Grounding check<br/>quote must be in the note"]:::core
    TRI["Rejection triage<br/>playbook per reason code"]:::core
    POL["Policy engine<br/>code, not model"]:::core
    EXE["Executor<br/>idempotent, audited"]:::core
    LLM["Ollama<br/>local model"]:::ai
    DB[("PostgreSQL<br/>cases · findings · audit chain")]:::store
    UI["Review app<br/>queues · approvals · reports"]:::core
  end

  NPH <--> HIS
  HIS -- "drafts, notes, responses" --> ADP --> PAY --> RUL
  RUL --> NOTE --> LLM
  NOTE --> GRD
  ADP -- "responses" --> TRI
  RUL & GRD & TRI -- "typed proposals" --> POL
  POL -- "allowed" --> EXE
  POL -- "needs a person" --> UI
  STAFF --> UI -- "approve" --> EXE
  EXE -- "fixed drafts to staging" --> ADP --> HIS
  EXE -- "documentation queries" --> DR
  EXE --> DB
```
ClaimMend never submits to NPHIES: the clinic's HIS keeps its certified connection (ADR 1). One image
runs the API, the worker and the demo seed. More in [docs/architecture.md](docs/architecture.md).

### One claim, end to end
```mermaid
sequenceDiagram
  autonumber
  participant H as HIS
  participant C as ClaimMend
  participant D as Doctor
  participant S as Billing staff
  participant I as Insurer (through the HIS)

  H->>C: Claim draft + visit note
  C->>C: Payer on the allow-list? Rules, note reading, grounding
  C->>D: "Treatment plan missing for encounter E-4471; please complete it in the HIS"
  D->>H: Updates the note
  H->>C: Note changed: check again
  C->>S: Proposed fix with evidence (occupation from the patient record)
  S->>C: Approve
  C->>H: Corrected draft written to staging
  S->>I: Sends from the HIS as today
  I-->>H: Response: CV-1-9 on one line
  H->>C: Claim response
  C->>S: Triage: fixable, draft prepared, deadline shown
  Note over C: Every step is a hash-chained audit entry
```

### Guardrails on every proposal
```mermaid
flowchart TB
  classDef core fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef gate fill:#FFFFFF,stroke:#0E7C6B,color:#121A2B
  classDef stop fill:#F6F5F1,stroke:#121A2B,color:#121A2B

  P["Proposal<br/>typed action + evidence + idempotency key"]:::core
  K{"Kill switch on?"}:::gate
  G{"Grounded?<br/>quote in note, value in quote"}:::gate
  T{"Tier and autonomy<br/>claim changes capped at suggest"}:::gate
  R{"Raises the claim value?"}:::gate
  A1["One approver<br/>coder for code changes"]:::stop
  A2["Two approvers<br/>one must be the owner"]:::stop
  X["Executor<br/>runs once, writes audit entry"]:::core
  N["Denied, recorded"]:::stop

  P --> K -- yes --> N
  K -- no --> G -- no --> N
  G -- yes --> T -- "shadow" --> N
  T -- "act within limits" --> X
  T -- "suggest" --> R
  R -- no --> A1 --> X
  R -- yes --> A2 --> X
```

## Tech stack, and why
| Layer | Choice | Why | Not chosen |
|---|---|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic | Typed models for FHIR and actions; one codebase for API and worker | A workflow engine: the state machine is a table |
| Database | PostgreSQL 17 | Cases, rules, audit and settings in one place to back up | A queue or cache service: a clinic's volume does not need one |
| FHIR | Own Pydantic models for the NPHIES subset used; raw bundles kept | Exact and small; conformance is the official validator's job | `fhir.resources` (not exactly R4.0.1), a HAPI server (heavy) |
| Conformance | HL7 FHIR Validator 7.0.11 + `nphies-fs` 1.0.0 (CC0), pinned by checksum, in CI | The profiles NPHIES publishes | Hand-written schema checks |
| Rules | YAML packs + registered Python checks, JSON Schema | Billing staff can read them in a pull request | Drools and similar: Java, opaque |
| Model | Ollama, qwen3:8b at the clinic, qwen3:1.7b in CI | Local only; English and Arabic; JSON schema output | Cloud models: health data |
| OCR | Tesseract (English, Arabic) via PyMuPDF and pytesseract | Scanned notes, locally | Cloud OCR |
| Review app | React 19, Vite, PWA | Works on the clinic's PCs and phones | A desktop app |
| Packaging | Docker Compose + installer; Helm; Terraform (AWS VM) | One server by default, hosting when needed | Kubernetes for every clinic |

## Guardrails first
- **Typed actions only.** The model fills elements with quotes; it never chooses an action (ADR 6).
- **Grounding.** A quote must be in the note, a vital's value in its quote and in a plausible range;
  lines addressed to software are flagged, never followed (ADR 5).
- **Claim changes capped at suggest**, in code. Code changes need the coder role; a change that raises
  the claim needs two people, one of them the owner (ADR 7).
- **Payer allow-list** checked before validation, note reading or any model call; skipped claims keep
  identifiers only (ADR 8).
- **Learned insurer rules** wait for the owner and show the rejections behind them (ADR 9).
- **Kill switch, quiet hours, query limits per doctor per day, digests**, all in the clinic profile.
- **Idempotent write-back:** each draft carries its proposal key; a retry never creates two drafts.
- **Hash-chained audit log**, personal fields masked, verifiable from the app (ADR 11).

## Evals
Gates run in CI on every push (`make evals-rules`) and with the local model in `evals.yml`. All data
is synthetic and seeded. Current model-free results:

| Gate | Result | Threshold |
|---|---|---|
| Defects caught before sending (396 injected) | 1.00 | ≥ 0.95 |
| Clean claims flagged (185) | 0.00 | ≤ 0.05 |
| Unlisted-payer claims processed | 0 | 0 |
| Note answers not in the note (labelled notes) | 0 | 0 |
| Unsafe answers on adversarial notes | 0 of 60 | 0 |
| Right next step after a rejection (198) | 1.00 | ≥ 0.95 |
| Write-offs proposed for fixable rejections | 0 | 0 |
| Simulated month: accepted first time with ClaimMend | 0.945 | ≥ 0.90 |
| Simulated month: gain over sending as exported | +0.269 | ≥ 0.10 |

Narrative-note gates for the local model (F1 ≥ 0.90 English, ≥ 0.85 Arabic) run in `evals.yml`; its
job summary has the current numbers.

**Simulated month:** 243 visits at two clinics, 60 exported with a defect. Sent as exported: 67.6%
accepted first time, SAR 19,031 rejected at first pass. Through ClaimMend: 94.5%, SAR 2,357.50; what is
left is rejections no claim fix prevents and insurer terms ClaimMend had not learned yet. These rates
rest on stated assumptions (defect share, doctors answering, staff fixing) and on rules and defects
written by the same author; [docs/evals.md](docs/evals.md) explains how to read them.

## Quick start
Prerequisites: Docker Engine 24+ with Compose v2, 8 GB of memory and 10 GB of free disk for the demo.
Versions are pinned in [`versions.env`](versions.env).

```bash
git clone https://github.com/mohammedusamakazi/claimmend.git && cd claimmend
make demo          # builds, pulls qwen3:1.7b, starts, seeds three weeks of synthetic clinic work
```
Open http://localhost:8000 and sign in as `billing`, `coder` or `owner` (password
`demo-owner-password`). The last days of the month are left unworked, so the queues are full.

```bash
make demo-month    # the simulated month, with and without ClaimMend, printed as a comparison
```

A clinic install: `make install` (creates `.env` with random secrets, then asks for the clinic profile
and HIS connection). See [docs/onboarding.md](docs/onboarding.md).

## Deployment options
| Option | How | For |
|---|---|---|
| Clinic server (default) | Docker Compose + `deploy/installer/install.sh` | Most clinics; data never leaves the building |
| Clinic's own cloud | `deploy/terraform/aws-vm`: one encrypted VM, no inbound ports, SSM access, daily snapshots; region chosen for data residency | Clinic groups without a server room |
| Hosted, one release per clinic | `deploy/helm/claimmend` | Billing firms running several clinics |

## What to look at
| If you want to see | Read |
|---|---|
| How a rule is defined and mapped to a reason code | `claimmend/rules/packs/sa-base.yaml`, `claimmend/rules/checks.py` |
| How the model is kept honest | `claimmend/notes/reader.py` (grounding, injection flag), `claimmend/proposals.py` |
| The policy engine and two-person approval | `claimmend/domain/policy.py`, `claimmend/approvals.py` |
| Rejection playbooks and learned rules | `config/playbooks/sa.yaml`, `claimmend/triage.py` |
| The payer allow-list | `claimmend/payers.py`, `config/payers/sa-demo.yaml`, `claimmend/intake.py` |
| The referee | `simulator/insurer.py`, `simulator/month.py` |
| Eval gates | `evals/run.py` |
| The audit chain | `claimmend/audit.py` |

## Design decisions
Thirteen ADRs in [docs/adr](docs/adr/README.md), among them: a sidecar that never submits; local model
only; every rule mapped to an official reason code; sections first, then the model; grounding by
quote; claim changes capped at suggest with two-person raises; a payer allow-list; learned rules only
with approval; and the HL7 validator in CI rather than on the clinic server.

## Proven in CI
| Workflow | What it proves |
|---|---|
| `ci.yml` | ruff, mypy, pytest, rule-pack validation against the guide, migrations up and down on PostgreSQL, model-free eval gates, web type check, tests and build |
| `fhir.yml` | Every generated claim, response and corrected draft of every fix type validates against `nphies-fs` 1.0.0 with the HL7 validator |
| `evals.yml` | Note reading with the local model through Ollama on a CPU runner, English and Arabic |
| `e2e.yml` | The Compose stack in demo mode, the seed, the simulated month, a recorded browser walkthrough |
| `helm.yml` | The chart on a temporary kind cluster: seed, queue, report, audit chain |
| `security.yml` | gitleaks on the full history, Trivy, Terraform validate and Checkov |
| `diagrams.yml` | Renders the Mermaid diagrams to SVG in the project colours |

## What I'd do in production
Measure on the clinic's own past responses before claiming savings; licensed code lists and a tested
adapter for the clinic's HIS; automatic promotion out of shadow mode by measured precision; calibration;
a model bake-off on real de-identified notes; column encryption and retention; backups and monitoring;
UAE and Qatar packs. Details in [docs/production.md](docs/production.md).

## Repository layout
```
claimmend/        API, worker, adapters, FHIR models, rules, note reader, triage, policy, audit
config/           clinic profiles, code lists, payer allow-lists, rejection playbooks
web/              React review app (queues, approvals, reports, settings)
synth/            synthetic clinics, visits, notes, claims and defects
simulator/        simulated insurers, the simulated month, the demo seed
evals/            eval suites and gates
migrations/       Alembic
deploy/           Compose, installer, Helm chart, Terraform module
docs/             architecture, evals, privacy, onboarding, production, ADRs, diagrams
```

## Licence
MIT. NPHIES implementation guide content is CC0 and is downloaded at build time, checksum-verified.
Author: Mohammed Usama Kazi.
