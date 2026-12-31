# Architecture

ClaimMend is a sidecar to a clinic's HIS (hospital or clinic information system). It reads what the HIS
exports, checks and mends claims with people in the loop, and writes corrected drafts back. The HIS
keeps its certified NPHIES connection; ClaimMend never submits.

## The problem, and how the architecture answers it

> **Problem:** clinics lose income to insurance claims rejected for avoidable reasons (missing
> documentation, billing slips, insurer-specific terms), and they find out only after the insurer
> refuses. A small billing team then reworks each claim by hand against a deadline.
>
> **Solution:** ClaimMend moves that work to before the claim is sent, turns the rest into a queue of
> approvals with evidence attached, and learns each insurer's habits, without ever submitting a claim
> or letting a model change one on its own.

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

| Problem | Architectural answer | Where |
|---|---|---|
| Rejections are discovered too late | A rule engine runs every claim before sending; each rule predicts an official NPHIES rejection reason | `claimmend/rules/`, `intake.py` |
| Notes lack what the insurer requires | A note reader finds required elements (code first, local model second), grounded by quote; missing elements become doctor queries | `claimmend/notes/`, `channels.py` |
| Corrections are typed by hand | Typed fixes applied to the draft and written back to the HIS, idempotently | `fixes.py`, `executor.py`, `adapters/` |
| Rejections are cryptic and deadlines slip | Triage routes each rejected line by its reason code to a playbook and tracks the resubmission deadline | `triage.py`, `config/playbooks/sa.yaml` |
| The same insurer keeps rejecting the same thing | Learned insurer rules from repeated rejections, applied only after the owner approves | `triage.py` (learn), `learned_rules` |
| AI on health data and money is risky | Local model only; grounding; policy engine with approval tiers; two-person approval for raises; hash-chained audit | `ai.py`, `domain/policy.py`, `approvals.py`, `audit.py` |
| The HIS holds the certified NPHIES connection | Sidecar design: read from and write drafts to the HIS; never submit | `adapters/`, ADR 1 |
| Nobody sees where the money goes | Reports from the clinic's own responses: first-pass acceptance, reasons, insurers, doctors, time saved | `reports.py` |

**Contents**
1. [System context](#1-system-context)
2. [Deployment: what runs where](#2-deployment-what-runs-where)
3. [Components](#3-components)
4. [Data flow](#4-data-flow)
5. [A claim, end to end](#5-a-claim-end-to-end)
6. [After a rejection: triage and learning](#6-after-a-rejection-triage-and-learning)
7. [Guardrails on every proposal](#7-guardrails-on-every-proposal)
8. [Claim case states](#8-claim-case-states)
9. [Data model](#9-data-model)
10. [Interfaces](#10-interfaces)
11. [Configuration](#11-configuration)
12. [Code map](#12-code-map)

Diagram sources are in [`docs/diagrams`](diagrams); `diagrams.yml` renders them to SVG in the project
colours, and `scripts/sync_diagrams.py --check` (in `ci.yml`) keeps the copies in this file and the
README identical to the sources.

## 1. System context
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

| Actor | Interaction |
|---|---|
| Clinic HIS | Exports claim drafts, visit notes, prior authorizations and claim responses; imports corrected drafts; sends claims to NPHIES |
| Billing staff | Work the queues, approve fixes, send from the HIS, mark claims sent |
| Coder | Approves any change to a diagnosis or service code |
| Owner | Co-approves changes that raise a claim, approves learned rules, owns settings and the payer allow-list |
| Doctors | Receive short documentation queries and update the note in the HIS |
| Insurers (via NPHIES) | Adjudicate; their responses are ClaimMend's ground truth |

## 2. Deployment: what runs where
<!-- diagram: deployment -->
```mermaid
flowchart TB
  classDef ext fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef svc fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef ai fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1
  classDef vol fill:#FFFFFF,stroke:#0E7C6B,color:#121A2B

  BR["Staff browsers<br/>clinic LAN or VPN"]:::ext
  HIS["Clinic HIS<br/>exports and imports files,<br/>or serves FHIR REST"]:::ext

  subgraph HOST["Clinic server · Docker Compose · one image"]
    APP["app<br/>FastAPI + review app<br/>:8000 on 127.0.0.1"]:::svc
    WRK["worker<br/>polls HIS, runs jobs,<br/>re-evaluates deferred proposals"]:::svc
    PG["postgres 17"]:::svc
    OL["ollama<br/>qwen3:8b, local only"]:::ai
    V1[("pgdata")]:::vol
    V2[("models")]:::vol
    V3[("his exchange<br/>outbox/ · staging/")]:::vol
  end

  BR -- "HTTPS via reverse proxy" --> APP
  APP --> PG
  WRK --> PG
  WRK --> OL
  APP --> OL
  PG --- V1
  OL --- V2
  HIS -- "drafts, notes, responses" --> V3
  V3 -- "corrected drafts" --> HIS
  WRK --- V3
  APP --- V3
```
<!-- /diagram -->

| Container | Role | Image |
|---|---|---|
| `app` | FastAPI API and the built review app; runs `alembic upgrade head` on start | the project image |
| `worker` | Every interval: poll the HIS, re-evaluate deferred proposals, run due jobs, escalate failures; writes a heartbeat for its health check | the project image |
| `postgres` | All state: cases, findings, proposals, approvals, rules, messages, audit chain | `postgres:17.12-trixie` |
| `ollama` | The local model; no other model provider exists in the code | `ollama/ollama:0.40.21` |
| `models` | One-shot: pulls the configured model, then exits | `ollama/ollama:0.40.21` |

The same image runs on Kubernetes (`deploy/helm/claimmend`, one release per clinic, network policies
around PostgreSQL and Ollama) and on one encrypted AWS VM (`deploy/terraform/aws-vm`, no inbound
ports, SSM access).

## 3. Components
| Component | Responsibility | Code |
|---|---|---|
| HIS adapters | Read claims, notes, authorizations and responses; write drafts back idempotently. Three kinds: FHIR REST (read position from the HIS's own `meta.lastUpdated`, stored in the database; conditional create), watched folder of bundles, CSV + PDF exports | `claimmend/adapters/` |
| FHIR layer | Pydantic models for the NPHIES subset used; bundle builders and parsers; raw bundles kept | `claimmend/fhir/` |
| Payer allow-list | Checked first; unlisted payers are skipped with identifiers only | `claimmend/payers.py` |
| Rule engine | Runs YAML rule packs; each rule names an official rejection reason and may carry a typed fix | `claimmend/rules/` |
| Note reader | Finds headed sections and vitals with code; asks the local model only for what is still missing; grounds every answer | `claimmend/notes/` |
| Intake | Ingests, runs checks, proposes fixes and doctor queries, moves the case | `claimmend/intake.py` |
| Triage | Routes each rejected line by its reason code, drafts fixes and appeals, sets deadlines, learns insurer rules | `claimmend/triage.py`, `config/playbooks/sa.yaml` |
| Policy engine | Decides allow, approve, defer, shadow or deny for each typed action | `claimmend/domain/policy.py` |
| Proposals, approvals, executor | Idempotent proposals tied to the claim version, role and two-person approval under a row lock, policy checked again at execution, one-time execution | `claimmend/proposals.py`, `approvals.py`, `executor.py` |
| Channels | Doctor queries in-app, by e-mail or WhatsApp, within limits and quiet hours | `claimmend/channels.py` |
| Model router | Calls Ollama with a JSON schema, a compute cap and a record of every call | `claimmend/ai.py` |
| Audit | Hash-chained log with masked personal fields. Rows are written with the change and sealed (numbered and chained) right after commit, so no lock is held during slow work; a database trigger refuses changes to sealed rows and deletions | `claimmend/audit.py`, `privacy.py` |
| Reports | First-pass acceptance, rejections by reason, insurer and doctor, time saved | `claimmend/reports.py` |
| Worker and jobs | Polling loop, job queue with dedupe and retries | `claimmend/worker.py`, `jobs.py` |
| Review app | Queues, case detail, approvals, reports, learned rules, skipped payers, settings | `web/` |

## 4. Data flow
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

| Step | Input | What happens | Writes |
|---|---|---|---|
| 1 Intake | Bundles, CSV rows, notes, responses | Parsed into typed models; the raw bundle is kept | `claim_cases` |
| 2 Payer check | Claim's insurer licence | Unlisted: state `skipped_payer`, clinical data not stored, audited | `claim_cases`, `audit_log` |
| 3 Rules | Claim, code list, insurer overlay, patient history, prior authorizations, approved learned rules | Hits become findings with their reason code; a typed fix when the data exists | `findings`, `proposals` |
| 4 Note reading | Note text (PDF text, OCR for scans) | Sections first, then the local model for what is still missing | `model_calls` |
| 5 Grounding | Model answers | A quote must be in the note and a vital's value in its quote; others rejected and shown | `findings`, `proposals` |
| 6 Policy | Each proposal | Tier, autonomy, kill switch, quiet hours, limits; people approve what needs them | `proposals`, `approvals` |
| 7 Executor | Approved proposal | Applies the fix to the draft, writes it to HIS staging, sends queries, checks the case again | `claim_cases`, `messages`, `jobs` |
| 8 Triage | Claim response | Per rejected line: re-check, staff, authorization, appeal or write-off; deadline set; repeated reasons propose learned rules | `responses`, `drafts`, `learned_rules` |

Every step that changes state writes an audit entry.

## 5. A claim, end to end
<!-- diagram: claim-flow -->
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
  C->>D: "Treatment plan missing for encounter E-4471, please complete it in the HIS"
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
<!-- /diagram -->

## 6. After a rejection: triage and learning
<!-- diagram: rejection-flow -->
```mermaid
sequenceDiagram
  autonumber
  participant H as HIS
  participant T as Triage
  participant P as Playbook (sa.yaml)
  participant R as Rule engine
  participant S as Billing staff
  participant O as Owner

  H->>T: Claim response, line 1 rejected CV-1-9
  T->>T: Match to the case, store paid amount and resubmission deadline
  T->>P: Route for CV-1-9
  P-->>T: claim: re-check and propose the follow-up code
  T->>R: Check the case again with the response in its history
  R-->>T: Fix proposed: bill DEMO-FUP instead of the consultation
  T->>S: Proposal with evidence, deadline at the top of the queue
  S->>T: Approve, then resend from the HIS
  T->>T: A second CV-1-9 from Demo Payer A, 18 days after the last visit
  T->>O: Proposed learned rule: Demo Payer A treats 18 days as a follow-up, with both rejections
  O->>R: Approve: the rule applies to the next claims before they are sent
```
<!-- /diagram -->

Playbook routes (`config/playbooks/sa.yaml`): `claim` (re-check and fix), `note` (doctor query),
`auth` (check the prior authorization), `staff` (a person decides), `appeal` (draft quoting the note),
`write_off` (nothing on the claim can change the outcome; a person confirms). A learned rule needs at
least two matching rejections and the owner's approval.

## 7. Guardrails on every proposal
<!-- diagram: guardrails -->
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
  E{"Checked again at execution<br/>payer, kill switch, case state,<br/>claim version, quiet hours, daily cap"}:::gate
  X["Executor<br/>runs once, writes audit entry"]:::core
  W["Waits, then runs<br/>without asking again"]:::stop
  N["Denied, recorded"]:::stop

  P --> K -- yes --> N
  K -- no --> G -- no --> N
  G -- yes --> T -- "shadow" --> N
  T -- "act within limits" --> E
  T -- "suggest" --> R
  R -- no --> A1 --> E
  R -- yes --> A2 --> E
  E -- "holds" --> X
  E -- "not now" --> W
  E -- "no longer" --> N
```
<!-- /diagram -->

| Tier | Actions | Rule |
|---|---|---|
| Internal | `draft_information_message`, `draft_appeal`, `escalate` | Allowed; nothing leaves the system |
| Act, low risk | `send_doctor_query`, `schedule_recheck` | Allowed when the action's autonomy permits, within limits |
| Needs approval | `apply_claim_fix`, `attach_existing_document`, `mark_ready`, `write_off` | Every claim change: always a person; the coder for code changes; capped at suggest in code (a test checks every claim change) |
| Needs two people | `apply_claim_fix` that raises the claim value | Two different people, one of them the owner |
| Never | Submit to NPHIES, contact patients or insurers, change dates of service or identity, delete records | Not exposed as actions |

An approval answers "should this happen?"; it does not suspend the rules. When an approved proposal is
about to run, the policy is checked again: if the payer left the allow-list, the kill switch is on,
the case moved on, the owner lowered autonomy to shadow, or the claim changed since the proposal was
computed, it is refused and recorded. A doctor query that falls in quiet hours, a clinic session or
over the day's cap waits and runs later without asking again. Proposals are locked while decided and
executed, so two people approving at once never execute twice or leave a two-person approval stuck.

## 8. Claim case states
<!-- diagram: case-states -->
```mermaid
stateDiagram-v2
  [*] --> received
  received --> skipped_payer: payer not on the allow-list
  received --> checked: rules + note reading
  checked --> waiting_doctor: documentation query sent
  waiting_doctor --> checked: note updated
  checked --> waiting_staff: needs a person
  waiting_staff --> ready: fixes approved
  waiting_staff --> checked: claim re-exported or note updated
  waiting_staff --> waiting_doctor: documentation query sent
  checked --> ready: nothing left to fix
  ready --> sent: staff sent from the HIS
  sent --> sent: response pended
  sent --> approved
  sent --> rejected: rejected or partial
  rejected --> triaged
  triaged --> fix_drafted: fixable or appeal
  triaged --> closed: written off, with reason
  fix_drafted --> closed: closed by staff
  fix_drafted --> ready: fix approved, check passes
  approved --> closed
  skipped_payer --> [*]
  closed --> [*]
  note right of sent
    A response for a claim nobody marked as sent
    moves it here from any working state.
  end note
```
<!-- /diagram -->

Transitions are a table in `claimmend/domain/cases.py`; an event not in the table raises. Skipped
cases are never shown as work.

## 9. Data model
<!-- diagram: data-model -->
```mermaid
erDiagram
  CLAIM_CASES ||--o{ FINDINGS : "has"
  CLAIM_CASES ||--o{ PROPOSALS : "has"
  CLAIM_CASES ||--o{ RESPONSES : "answered by"
  CLAIM_CASES ||--o{ DRAFTS : "appeal and message drafts"
  CLAIM_CASES ||--o{ MESSAGES : "doctor queries"
  CLAIM_CASES ||--o{ CORRECTIONS : "staff corrections"
  PROPOSALS ||--o{ APPROVALS : "decided by"
  USERS ||--o{ APPROVALS : "gives"
  USERS ||--o{ LEARNED_RULES : "decides"

  CLAIM_CASES {
    int id PK
    string claim_identifier UK
    string payer_license
    string doctor_license
    date service_date
    string state
    json original_bundle
    json bundle "current draft"
    text note_text
    decimal total
    decimal paid
    datetime deadline_at
  }
  FINDINGS {
    int id PK
    int case_id FK
    string rule_id
    string reason_code "official NPHIES code"
    string severity
    json evidence
    string status
  }
  PROPOSALS {
    int id PK
    int case_id FK
    string action_type
    json payload "typed action"
    string outcome "allow approve defer shadow deny"
    int approvals_needed
    decimal value_delta
    string status
    string idempotency_key UK
    string bundle_version "claim version it was computed on"
  }
  APPROVALS {
    int id PK
    int proposal_id FK
    int user_id FK
    string role
    string decision
  }
  RESPONSES {
    int id PK
    int case_id FK
    string external_id UK
    string outcome
    json reason_codes
    decimal benefit
  }
  LEARNED_RULES {
    int id PK
    string payer_license
    string rule_id
    json definition
    json evidence_cases
    string status
  }
  AUDIT_LOG {
    int id PK
    datetime ts
    string actor
    string event
    json data "masked"
    int seq UK "set when sealed"
    string prev_hash
    string hash UK
  }
  USERS {
    int id PK
    string username UK
    string role
  }
```
<!-- /diagram -->

Also: `settings` (kill switch, autonomy, demo clock), `doctors`, `prior_auths`, `model_calls` (model,
prompt hash, compute time), `jobs` (queued work with a dedupe key and a lease: a job whose worker
stopped is taken again after 5 minutes; one that stops the worker on all 5 attempts is escalated).
Schema changes go through Alembic
(`migrations/`); CI runs upgrade, downgrade and upgrade again on PostgreSQL.

## 10. Interfaces
**HIS.** `CLAIMMEND_HIS_MODE` selects the adapter:

| Mode | Reads | Writes |
|---|---|---|
| `fhir` | `Claim`, `ClaimResponse`, `DocumentReference` updated since the last poll | Corrected `Claim` drafts by conditional create, tagged as ClaimMend drafts |
| `folder` | `outbox/claims/*.json`, `outbox/responses/*.json`, `outbox/auths/*.json`, `outbox/notes/*.txt\|.pdf` | `staging/*.json` |
| `csv` | CSV rows (one per claim line) and PDF notes | `staging/` bundles and `staging/corrections.csv` |

**Review app API** (session cookie; role checked per route):

| Area | Routes |
|---|---|
| Sign-in and users | `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `POST /api/users` (owner) |
| Queues and cases | `GET /api/queue`, `GET /api/cases/{id}`, `POST /api/cases/{id}/recheck`, `POST /api/cases/{id}/sent`, `GET /api/skipped` |
| Approvals | `GET /api/proposals`, `POST /api/proposals/{id}/decide`, `POST /api/proposals/{id}/verdict` |
| Learned rules | `GET /api/learned`, `POST /api/learned/{id}/decide` (owner) |
| Reports | `GET /api/reports/summary` |
| Settings and audit | `GET /api/settings`, `POST /api/settings/kill-switch`, `POST /api/settings/autonomy` (owner), `GET /api/audit/verify` |
| HIS and health | `POST /api/his/poll`, `GET /health` |

**Model.** `POST /api/chat` on Ollama with `format` set to a JSON schema, `think: false`,
temperature 0 and a token cap.

## 11. Configuration
| What | Where |
|---|---|
| Versions of every runtime, image, model and tool | `versions.env` |
| Secrets, HIS connection, channels, bind address | `.env` (from `.env.example`; the installer fills secrets) |
| Clinic profile: rule packs, insurer overlays, note headings, query limits, autonomy, minutes saved | `config/clinics/<clinic>.yaml` |
| Payer allow-list | `config/payers/<list>.yaml` |
| Code list (bring your own licensed lists) | `config/codes/<list>.yaml` |
| Rule packs | `claimmend/rules/packs/*.yaml` |
| Rejection playbooks | `config/playbooks/sa.yaml` |

## 12. Code map
```
claimmend/
  adapters/     fhir_rest.py · folder.py · csv_pdf.py · base.py
  api/          main.py (routes) · deps.py (sessions, roles)
  domain/       cases.py (states) · actions.py (typed actions) · policy.py
  fhir/         models, build.py, parse.py, systems.py
  notes/        sections.py · reader.py · pdf.py
  rules/        engine.py · checks.py · packs/sa-base.yaml · rule-pack.schema.json · validate.py
  intake.py · triage.py · proposals.py · approvals.py · executor.py · fixes.py
  audit.py · privacy.py · reports.py · worker.py · jobs.py · ai.py · channels.py · keys.py
config/         clinics/ · codes/ · payers/ · playbooks/
web/            src/pages (Queue, CaseDetail, Approvals, Reports, Learned, Skipped, Settings) · e2e/
synth/          synthetic clinics, visits, notes, defects, FHIR fixtures
simulator/      insurer.py (referee) · month.py (two arms) · seed.py (demo data)
evals/          suites and gates (run.py)
migrations/     Alembic
deploy/         compose/ · installer/ · helm/claimmend/ · terraform/aws-vm/
```
