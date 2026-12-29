# Architecture

ClaimMend is one Python service (API and worker share the same code), a React review app, PostgreSQL
and Ollama, installed per clinic. It sits next to the clinic's HIS and never talks to NPHIES.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"primaryColor": "#FFFFFF", "primaryTextColor": "#121A2B", "lineColor": "#0E7C6B"}}}%%
flowchart LR
  HIS["Clinic HIS"] -- "drafts, notes, responses" --> ADP["HIS adapter"]
  ADP --> PAY["Payer allow-list"] --> RUL["Rule engine"] --> NOTE["Note reader"]
  ADP -- "responses" --> TRI["Triage"]
  RUL & NOTE & TRI --> POL["Policy engine"] --> EXE["Executor"]
  POL --> UI["Review app"] --> EXE
  EXE -- "drafts to staging" --> HIS
  EXE -- "queries" --> DR["Doctors"]
```
The full diagram is [docs/diagrams/system.mmd](diagrams/system.mmd); `diagrams.yml` renders every
diagram to SVG in the project colours.

## Code map
| Path | What it does |
|---|---|
| `claimmend/adapters/` | `fhir_rest.py` (search with a `_lastUpdated` watermark, conditional create of drafts), `folder.py` (watched folder of bundles and notes), `csv_pdf.py` (CSV rows + PDF notes) |
| `claimmend/fhir/` | Pydantic models for the subset of NPHIES FHIR R4 that ClaimMend reads and writes; bundle builders and parsers |
| `claimmend/payers.py` | The payer allow-list, checked in `intake.ingest_claim` before anything else |
| `claimmend/rules/` | Rule engine, registered checks, the `sa-base` pack (25 rules, each mapped to an official reason code), schema and validator |
| `claimmend/notes/` | Section and vitals finder, model reader, grounding, doctor queries; PDF text and Tesseract OCR |
| `claimmend/intake.py` | Ingests claims, notes, authorizations; runs checks; proposes fixes; moves the case |
| `claimmend/triage.py` | Reads claim responses, routes each reason through `config/playbooks/sa.yaml`, drafts fixes or appeals, learns insurer rules |
| `claimmend/domain/` | Case states and transitions, typed actions and tiers, the policy engine |
| `claimmend/proposals.py`, `approvals.py`, `executor.py` | Idempotent proposals, role and two-person approval, execution |
| `claimmend/audit.py` | Hash-chained audit log and its verifier |
| `claimmend/reports.py` | First-pass acceptance, rejections by reason, insurer and doctor, time saved |
| `claimmend/api/`, `web/` | FastAPI and the React review app |
| `claimmend/worker.py` | Polls the HIS, re-evaluates deferred proposals, runs scheduled jobs |
| `synth/`, `simulator/`, `evals/` | Synthetic data, simulated insurers and month, eval suites and gates |

## A claim's path
1. **Intake.** The adapter yields a claim bundle. If the payer is not on the allow-list the case becomes
   `skipped_payer` with identifiers only, and processing stops.
2. **Rules.** The rule packs run with the claim, the code list, the insurer's overlay, the patient's
   history and the clinic's prior authorizations. Each hit is a finding with its reason code; when the
   data exists, it carries a typed fix (add the authorization reference, recalculate amounts, bill the
   follow-up code).
3. **Note.** Required elements the claim lacks are looked for in the note: headed sections first, then
   the local model for the rest. Every answer is grounded by quote. Found elements become fix proposals
   with the quote as evidence; elements that are checked and absent become a doctor query.
4. **Policy.** Each proposal goes through the policy engine. Claim changes wait for a person; queries
   run within the clinic's limits and quiet hours when their autonomy allows.
5. **Write-back.** An approved fix updates the case's draft and writes it to the HIS staging area; the
   case is checked again. A clean case is proposed as ready; staff send it from the HIS and mark it sent.
6. **Response.** A claim response is matched to its case. Each rejected line's reason goes to the
   playbook: re-check and fix, ask staff, check the authorization, draft an appeal quoting the note, or
   propose a write-off. Repeated reasons feed learned insurer rules, which wait for the owner.

## Case states
See [docs/diagrams/case-states.mmd](diagrams/case-states.mmd). Transitions are a table in
`claimmend/domain/cases.py`; anything not in the table raises.
