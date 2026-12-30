# Workflows

Two kinds: how a clinic uses ClaimMend day to day, and the GitHub Actions workflows that prove the
repository works.

## Clinic workflows
<!-- diagram: clinic-day -->
```mermaid
flowchart LR
  classDef time fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef who fill:#F6F5F1,stroke:#121A2B,color:#121A2B
  classDef auto fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1

  E["Evening<br/>HIS exports the day's claims and notes"]:::time
  N["Overnight · ClaimMend<br/>payer check, rules, note reading,<br/>proposals, doctor queries queued"]:::auto
  M["Morning · doctors<br/>answer queries in the HIS"]:::who
  R["Morning · ClaimMend<br/>reads updated notes and responses,<br/>checks again, triages rejections"]:::auto
  S["Midday · billing staff<br/>approve fixes, send ready claims<br/>from the HIS, mark them sent"]:::who
  C["Coder<br/>approves code changes"]:::who
  W["Weekly · owner<br/>co-approves raises, approves learned<br/>rules, reads the rejection X-ray"]:::who

  E --> N --> M --> R --> S
  S --> C
  S --> W
  W -. "approved rules apply to the next claims" .-> N
```
<!-- /diagram -->

| Workflow | Who | Where in the app | What happens |
|---|---|---|---|
| Pre-send check | ClaimMend | Claims | Each exported claim is checked; problems appear with their official reason code, evidence and a proposed fix where the data exists |
| Approve fixes | Billing staff (coder for code changes) | Approvals, case detail | Approve or reject each proposal; an approved fix is written to the HIS staging area and the claim is checked again |
| Chase documentation | ClaimMend, then doctors | Case detail (messages) | A doctor gets a short query naming the encounter and the missing element; their note update triggers a re-check |
| Send | Billing staff | Case detail | Ready claims are sent from the HIS as today, then marked sent in ClaimMend |
| Mend rejections | ClaimMend, then staff | Claims (triaged, fix drafted) | Each rejected line is routed by its reason; fixes or appeal drafts appear with the resubmission deadline |
| Raise a claim | Staff and owner | Approvals | A fix that increases the claim needs two different people, one of them the owner |
| Learn insurer rules | Owner | Learned rules | Repeated rejections propose a rule with the evidence; it applies only after approval |
| Review results | Owner | Reports | First-pass acceptance, rejections by reason, insurer and doctor, staff time saved |
| Control | Owner | Settings | Kill switch, autonomy per action type, users, audit chain verification |
| Skipped payers | Anyone | Skipped payers | Claims to payers not on the allow-list, with identifiers and the reason only |

A new clinic starts in shadow mode: findings are recorded and scored against real insurer responses
before any action runs on its own ([onboarding.md](onboarding.md)).

## GitHub Actions workflows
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

| Workflow | Runs on | Steps | What it proves | Output |
|---|---|---|---|---|
| [`ci.yml`](../.github/workflows/ci.yml) | Push to main, every pull request | ruff lint and format; diagram copies match their sources; mypy; rule packs against their schema; unit tests with coverage; Alembic upgrade, downgrade, upgrade on PostgreSQL 17; PostgreSQL tests (demo seed, audit chain); model-free eval gates; web type check, tests and build | The code is correct and every model-free release gate holds | Gate table in the job summary; eval artifact |
| [`fhir.yml`](../.github/workflows/fhir.yml) | Push to main, every pull request | Download the pinned NPHIES package and HL7 validator (checksums); rule packs use only official reason codes; tests on the guide's own examples; generate claims, responses and a corrected draft for every fix type; validate them all | Everything ClaimMend produces conforms to `nphies-fs` 1.0.0 | Validation report and validator log |
| [`evals.yml`](../.github/workflows/evals.yml) | Push to main, pull requests touching code, evals, synthetic data or config | Start Ollama, pull the CI model, smoke-check JSON output, run every eval suite | Note reading with the local model meets its English and Arabic gates; adversarial notes stay safe | Gate table in the job summary; eval artifact |
| [`e2e.yml`](../.github/workflows/e2e.yml) | Push to main, every pull request | Start the Compose stack in demo mode with the local model; seed three weeks of work; run the simulated month; Playwright walkthrough as billing staff and owner | The product works the way a clinic installs it | Videos, screenshots, month comparison, logs on failure |
| [`helm.yml`](../.github/workflows/helm.yml) | Push to main, pull requests touching the chart or the code | Lint and render the chart; kind cluster; build and load the image; install; seed; check queue, report and audit chain | The hosted option installs and works on Kubernetes | Diagnostics on failure |
| [`security.yml`](../.github/workflows/security.yml) | Push to main, every pull request, weekly | gitleaks on the full history; Trivy on dependencies, Dockerfile and chart; Terraform fmt and validate; Checkov | No secrets, no known critical or high vulnerabilities with a fix, valid infrastructure code | Findings in the log |
| [`diagrams.yml`](../.github/workflows/diagrams.yml) | Changes to `docs/diagrams`, manual | Render every Mermaid source with the project theme | Every diagram parses and renders | SVGs as an artifact |

Nothing in CI needs a cloud account or secrets: the clusters, databases and models are temporary and
created on GitHub's runners.
