# ClaimMend · Check, chase and mend clinic insurance claims, with guardrails first

[![ci](https://github.com/mohammedusamakazi/claimmend/actions/workflows/ci.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/ci.yml)
[![fhir](https://github.com/mohammedusamakazi/claimmend/actions/workflows/fhir.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/fhir.yml)
[![evals](https://github.com/mohammedusamakazi/claimmend/actions/workflows/evals.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/evals.yml)
[![e2e](https://github.com/mohammedusamakazi/claimmend/actions/workflows/e2e.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/e2e.yml)
[![helm](https://github.com/mohammedusamakazi/claimmend/actions/workflows/helm.yml/badge.svg)](https://github.com/mohammedusamakazi/claimmend/actions/workflows/helm.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-121A2B.svg)](LICENSE)

A self-hosted assistant for a clinic's insurance team. It **checks each claim before it is sent**,
**chases doctors** for missing documentation, and when a claim comes back rejected it **explains why
and drafts the fix**. A person approves every change. A local model only: patient data stays on the clinic's server.

Saudi Arabia (NPHIES, outpatient professional claims) first. Everything in this repository is
synthetic: MUK Family Clinic, MUK Skin Clinic, Demo Payer A, B and C.

## Watch the demo

One morning of real work in the running app, narrated (6 minutes): three new claims are checked
before sending; ClaimMend asks a doctor for a missing treatment plan, quotes a plan from a free-text
note, and holds a fix that raises a claim until a second person, the owner, approves it; then a
rejection with its drafted appeal, the rules learned from insurers, reports, settings and the audit check.

https://github.com/user-attachments/assets/984d15df-d692-449c-8570-58084fcb7253

[Full quality (1080p)](https://github.com/mohammedusamakazi/claimmend/releases/download/v0.1.0/claimmend-demo.mp4) ·
[captions](https://github.com/mohammedusamakazi/claimmend/releases/download/v0.1.0/captions.vtt) ·
[transcript](https://github.com/mohammedusamakazi/claimmend/releases/download/v0.1.0/transcript.md) ·
[how it is made](demo/README.md): recorded in CI from the demo stack, so it always shows the code as it is.

## The problem

> **Clinics lose income to insurance claims that are rejected for avoidable reasons, and they find out
> only after the money has been refused.**

| | |
|---|---|
| **How big** | Initial rejection rates of 15–25% are reported for Saudi Arabia. Every rejected claim is income that arrives late or never |
| **Why it happens** | Most rejections are paperwork, not medicine: a vital sign not recorded, a treatment plan missing from the note, a follow-up visit billed inside the insurer's free window, a prior authorization not referenced, totals that do not add up |
| **Who deals with it today** | A small insurance or billing team. They read each rejection code, dig through the doctor's note, chase the doctor, correct the claim and resubmit by hand, against a deadline |
| **What it costs** | Staff hours on rework; money lost when a deadline passes or a claim is never resubmitted; the same mistake repeated next month because nobody tracks which insurer rejects what |
| **Why existing options fall short** | Help is mostly outsourced billing services priced on request. The clinic's own system sends the claim, but it typically does not warn staff about what a particular insurer will reject or chase the missing documentation |

## How ClaimMend solves it

<!-- diagram: before-after -->
```mermaid
flowchart LR
  classDef bad fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef good fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1
  classDef core fill:#121A2B,stroke:#121A2B,color:#F6F5F1

  subgraph TODAY["Today: problems are found after the money is refused"]
    direction TB
    T1["Claim sent as the HIS exported it"]:::bad
    T2["Insurer rejects it<br/>weeks later, with a reason code"]:::bad
    T3["Staff decode the reason,<br/>dig through the note, chase the doctor"]:::bad
    T4["Fix and resubmit by hand,<br/>or miss the deadline and lose it"]:::bad
    T1 --> T2 --> T3 --> T4
  end

  subgraph WITH["With ClaimMend: problems are fixed before the claim is sent"]
    direction TB
    W1["Claim checked overnight<br/>against the official rejection reasons"]:::core
    W2["Fix proposed with evidence,<br/>or the doctor asked for what is missing"]:::core
    W3["Staff approve in seconds,<br/>send from the HIS as today"]:::core
    W4["Accepted first time;<br/>rejections arrive triaged with a draft fix"]:::good
    W1 --> W2 --> W3 --> W4
  end
```
<!-- /diagram -->

| The pain | What ClaimMend does | The result |
|---|---|---|
| Problems are found after the insurer refuses | Checks every claim **before it is sent** with 25 rules, each tied to an official NPHIES rejection reason, and the insurer's own contract terms | Claims go out right the first time |
| Fixing means typing corrections by hand | Proposes the exact fix (add the authorization reference, recalculate totals, bill the follow-up code) with its evidence; staff approve it in one click and the corrected draft goes back to the HIS | Minutes of rework become seconds of review |
| Missing documentation means chasing doctors | Reads the doctor's note for what the insurer requires; when something is truly missing, sends the doctor a short query naming the encounter and the element | Doctors fix the note once, before sending |
| Rejection codes are cryptic and deadlines slip | Reads each insurer response, explains every rejected line, routes it to a playbook (fix, appeal draft quoting the note, or write-off with a reason) and puts the deadline at the top of the queue | No rejection is forgotten; appeals come with evidence |
| The same insurer rejects the same thing every month | Learns from repeated rejections and proposes a new insurer rule; it applies only after the owner approves | The clinic stops repeating its mistakes |
| AI on health data is a risk | A local model only; every finding must quote the note; claim changes always need a person, and raising a claim needs two; full audit trail | Safe to run on patient data, explainable to an auditor |
| Nobody knows where the money goes | The rejection X-ray: acceptance rate, rejections by reason, insurer and doctor, staff time saved | Decisions based on the clinic's own numbers |

**Measured on a simulated month** (243 visits, insurers with hidden contract terms, stated
assumptions): claims accepted first time rose from **67.6% to 94.5%**, and money rejected at first pass
fell from **SAR 19,031 to SAR 2,357.50**. On a real clinic the first step is to measure its own
rejection rate during a shadow period ([evals](docs/evals.md)).

## Use it in four steps
| Step | Guide | In short |
|---|---|---|
| **1. Install** | [Installation](docs/installation.md) | `make demo` to try it with a synthetic clinic; `make install` on a clinic server; Helm or a cloud VM for groups |
| **2. Set up** | [Setup](docs/setup.md) | Plain YAML, no code: clinic profile and insurer terms, payer list, code list, HIS connection, users, autonomy |
| **3. Use daily** | [User guide](docs/user-guide.md) | Staff approve fixes and send from the HIS; doctors answer short queries; the owner reads reports and approves learned rules |
| **4. See the value** | [Benefits and value](docs/benefits.md) | What owners, billing staff, doctors and billing firms gain, and how to estimate it on the clinic's own numbers |

## At a glance
<!-- diagram: overview -->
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
<!-- /diagram -->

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

## How it works: data flow
<!-- diagram: data-flow -->
```mermaid
flowchart LR
  classDef src fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef proc fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef ai fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1
  classDef store fill:#FFFFFF,stroke:#0E7C6B,color:#121A2B
  classDef out fill:#E3F0EC,stroke:#0E7C6B,color:#121A2B

  subgraph IN["From the clinic's HIS"]
    C1["Claim drafts<br/>FHIR bundles or CSV rows"]:::src
    C2["Visit notes<br/>text, PDF, scans"]:::src
    C3["Prior authorizations"]:::src
    C4["Claim responses<br/>approved · partial · rejected"]:::src
  end

  P1["1 · Intake<br/>adapter + parser"]:::proc
  P2["2 · Payer check<br/>allow-list"]:::proc
  P3["3 · Rules<br/>reason-coded checks"]:::proc
  P4["4 · Note reading<br/>sections, then model"]:::ai
  P5["5 · Grounding<br/>quote must match"]:::proc
  P6["6 · Policy + approvals"]:::proc
  P7["7 · Executor<br/>apply fix, write back"]:::proc
  P8["8 · Triage + learning<br/>playbook per reason"]:::proc

  D1[("Claim cases<br/>findings · drafts")]:::store
  D2[("Proposals<br/>approvals")]:::store
  D3[("Learned rules<br/>responses")]:::store
  D4[("Audit chain")]:::store

  O1["Corrected drafts<br/>HIS staging"]:::out
  O2["Doctor queries<br/>in-app · e-mail · WhatsApp"]:::out
  O3["Review app<br/>queues · reports"]:::out
  O4["Skipped: identifiers only"]:::out

  C1 --> P1
  C2 --> P1
  C3 --> P1
  C4 --> P1
  P1 --> P2
  P2 -- "not listed" --> O4
  P2 -- "listed" --> P3 --> D1
  P3 --> P4 --> P5 --> D1
  P1 -- "responses" --> P8
  P8 --> D3
  D3 -- "approved rules" --> P3
  D1 --> P6
  P6 --> D2
  D2 --> O3
  P6 -- "allowed or approved" --> P7
  P7 --> O1
  P7 --> O2
  P7 -- "check again" --> P3
  P6 -.-> D4
  P7 -.-> D4
  P2 -.-> D4
```
<!-- /diagram -->

| Step | What happens | Who decides |
|---|---|---|
| 1 Intake | Claim drafts, notes, prior authorizations and responses arrive from the HIS (FHIR REST, a watched folder of bundles, or CSV + PDF exports) | — |
| 2 Payer check | Claims to payers not on the allow-list are skipped and audited, with identifiers only | Code |
| 3 Rules | The rule pack runs with the insurer's contract overlay, the patient's history and approved learned rules | Code |
| 4–5 Note reading | Sections first, then the local model; every answer grounded by quote | Code checks the model |
| 6 Policy | Typed proposals with evidence; billing approves fixes, the coder approves code changes, the owner co-approves raises | People |
| 7 Write-back | The corrected draft goes to the HIS staging area and is checked again; staff send from the HIS | People |
| 8 Triage | Each rejected line routed by its reason code; drafts, deadlines and proposed insurer rules | Code, then people |

Each step, the tables it writes and the API are described in [docs/architecture.md](docs/architecture.md#4-data-flow).

## Architecture
<!-- diagram: system -->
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
<!-- /diagram -->

ClaimMend never submits to NPHIES: the clinic's HIS keeps its certified connection (ADR 1). One image
runs the API, the worker and the demo seed, next to PostgreSQL and Ollama.
[docs/architecture.md](docs/architecture.md) has the deployment view, components, a claim end to end,
the rejection and learning loop, the guardrail pipeline, case states, the data model and the interfaces.

## Technology stack
| Layer | Technologies |
|---|---|
| Review app | React 19, TypeScript 5.9, Vite 8, React Router 7; a PWA for clinic PCs and phones |
| API and worker | Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2.1, Alembic, httpx, structlog |
| Domain | Own FHIR R4 models for the NPHIES subset; YAML rule packs validated by JSON Schema; policy engine; hash-chained audit |
| Standards | NPHIES guide `nphies-fs` 1.0.0 (CC0), HL7 FHIR Validator 7.0.11 |
| Local AI and documents | Ollama 0.40.21 with qwen3 (8b at the clinic, 1.7b in CI); PyMuPDF; Tesseract (English, Arabic) |
| Data | PostgreSQL 17 (SQLite in memory for tests) |
| Delivery | Docker, Compose with an installer, Helm, Terraform (AWS VM), GitHub Actions |
| Quality | ruff, mypy, pytest, Vitest, Playwright, gitleaks, Trivy, Checkov |

Every version, what it is used for, why it was chosen and what was not: [docs/tech-stack.md](docs/tech-stack.md).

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

The decision pipeline for every proposal is drawn in [docs/architecture.md](docs/architecture.md#7-guardrails-on-every-proposal).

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
rest on stated assumptions (defect share, doctors answering, staff fixing, and staff approving every
proposal, so they show what the checks can catch, not how often people agree) and on rules and
defects written by the same author; [docs/evals.md](docs/evals.md) explains how to read them.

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
and HIS connection). Step by step: [installation](docs/installation.md), [setup](docs/setup.md),
[user guide](docs/user-guide.md) and [onboarding](docs/onboarding.md).

## Deployment options
| Option | How | For |
|---|---|---|
| Clinic server (default) | Docker Compose + `deploy/installer/install.sh` | Most clinics; patient data stays in the building (doctor reminders name only the encounter and what is missing) |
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
<!-- diagram: ci -->
```mermaid
flowchart LR
  classDef trig fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef wf fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef out fill:#E3F0EC,stroke:#0E7C6B,color:#121A2B

  PR["Push to main<br/>or pull request"]:::trig
  CI["ci.yml<br/>lint · types · tests · PostgreSQL ·<br/>migrations · model-free gates · web"]:::wf
  FH["fhir.yml<br/>HL7 validator vs nphies-fs 1.0.0"]:::wf
  EV["evals.yml<br/>local model through Ollama"]:::wf
  E2["e2e.yml<br/>Compose demo · seed · month ·<br/>Playwright walkthrough"]:::wf
  HE["helm.yml<br/>kind cluster smoke test"]:::wf
  SE["security.yml<br/>gitleaks · Trivy · Terraform"]:::wf
  DI["diagrams.yml<br/>Mermaid to SVG"]:::wf
  A1["Gate table in the job summary"]:::out
  A2["Validation report"]:::out
  A3["Videos and screenshots"]:::out
  A4["Rendered SVGs"]:::out

  PR --> CI --> A1
  PR --> FH --> A2
  PR --> EV --> A1
  PR --> E2 --> A3
  PR --> HE
  PR --> SE
  PR --> DI --> A4
```
<!-- /diagram -->

| Workflow | What it proves |
|---|---|
| `ci.yml` | Lint, types, tests, PostgreSQL migrations and tests, model-free eval gates, web build |
| `fhir.yml` | Every generated claim, response and corrected draft validates against `nphies-fs` 1.0.0 |
| `evals.yml` | Note reading with the local model, English and Arabic |
| `e2e.yml` | The Compose demo, seed, simulated month and a recorded browser walkthrough |
| `helm.yml` | The chart on a temporary Kubernetes cluster |
| `security.yml` | No secrets, no fixable critical or high vulnerabilities, valid Terraform |
| `diagrams.yml` | Every diagram renders |

Triggers, steps and outputs of each, and the clinic's day-to-day workflows: [docs/workflows.md](docs/workflows.md).

## Documentation
| Document | What it covers |
|---|---|
| [Installation](docs/installation.md) | Requirements, demo, clinic server, Kubernetes, AWS VM, upgrade, backup and restore, troubleshooting |
| [Setup](docs/setup.md) | `.env`, clinic profile, insurer terms, payer list, code list, HIS connection, users and roles, autonomy |
| [User guide](docs/user-guide.md) | Who does what, every screen, common tasks, what ClaimMend never does |
| [Benefits and value](docs/benefits.md) | Value for owners, billing staff, doctors, billing firms and IT, and how to estimate it |
| [Architecture](docs/architecture.md) | Context, deployment, components, data flow, claim and rejection sequences, guardrails, states, data model, interfaces, configuration, code map |
| [Technology stack](docs/tech-stack.md) | Every technology and version, its role, why it was chosen, what was not |
| [Workflows](docs/workflows.md) | The clinic's daily workflows and every GitHub Actions workflow |
| [Evals](docs/evals.md) | Suites, gates, the simulated month and how to read the numbers |
| [Models](docs/models.md) | Which local model runs where, what is measured and what is not yet |
| [Privacy and security](docs/privacy.md) | Where data lives, access, audit, secrets, network |
| [Onboarding](docs/onboarding.md) | Installing at a clinic, step by step |
| [What I'd do in production](docs/production.md) | The gaps before a clinic relies on it |
| [Design decisions](docs/adr/README.md) | Thirteen ADRs |
| [Demo video](demo/README.md) | What the narrated demo shows and how CI records it |
| [Diagram sources](docs/diagrams) | Mermaid sources; `make diagrams-sync` copies them into the docs |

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
docs/             architecture, tech stack, workflows, evals, privacy, onboarding, production, ADRs, diagrams
```

## Licence
MIT. NPHIES implementation guide content is CC0 and is downloaded at build time, checksum-verified.
Author: Mohammed Usama Kazi.
