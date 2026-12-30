# Technology stack

Every version below is pinned: runtimes, images, models and CI tools in [`versions.env`](../versions.env),
Python packages in [`requirements.txt`](../requirements.txt) and
[`requirements-dev.txt`](../requirements-dev.txt), web packages in
[`web/package.json`](../web/package.json) with its lock file.

## At a glance
```mermaid
flowchart TB
  classDef layer fill:#121A2B,stroke:#121A2B,color:#F6F5F1
  classDef ai fill:#0E7C6B,stroke:#0E7C6B,color:#F6F5F1
  classDef ops fill:#F6F5F1,stroke:#121A2B,color:#121A2B

  UI["Review app<br/>React 19 · TypeScript 5.9 · Vite 8 · React Router 7"]:::layer
  API["API and worker<br/>Python 3.12 · FastAPI · Pydantic 2 · SQLAlchemy 2.1 · Alembic"]:::layer
  DOM["Domain<br/>FHIR R4 models · YAML rule packs + JSON Schema · policy engine · hash-chained audit"]:::layer
  AI["Local AI and documents<br/>Ollama · qwen3 · PyMuPDF · Tesseract (en, ar)"]:::ai
  DB["PostgreSQL 17"]:::layer
  OPS["Packaging and delivery<br/>Docker · Compose · Helm · Terraform (AWS) · GitHub Actions"]:::ops

  UI --> API --> DOM
  DOM --> AI
  DOM --> DB
  OPS -.-> API
```

## Application
| Technology | Version | Used for | Why this | Not chosen |
|---|---|---|---|---|
| Python | 3.12.16 (image `python:3.12.16-slim-trixie`) | API, worker, rules, note reader, simulators, evals | Typed, fast to read, one language from rules to evals | Separate services in several languages |
| FastAPI | 0.165.2 | HTTP API and serving the built review app | Typed request models, dependency injection for roles and sessions | Django (more than a single-clinic API needs) |
| Uvicorn | 0.55.0 | ASGI server | Standard for FastAPI | Gunicorn workers: one clinic does not need them |
| Pydantic / pydantic-settings | 2.14.4 / 2.16.4 | FHIR subset models, typed actions and fixes, settings from the environment | Validation at every boundary; discriminated unions for actions | Hand-written dict checks |
| SQLAlchemy | 2.1.10 | ORM and queries | Typed mappings; same code on PostgreSQL and SQLite tests | Raw SQL |
| Alembic | 1.20.1 | Schema migrations | Upgrade and downgrade tested in CI | Manual SQL scripts |
| psycopg | 3.3.9 | PostgreSQL driver | Current, binary wheels | psycopg2 |
| httpx | 0.29.0 | Ollama, FHIR REST HIS, WhatsApp | One client with timeouts; mocked with respx in tests | requests |
| PyYAML / jsonschema | 6.0.4 / 4.26.0 | Rule packs, clinic profiles, playbooks; pack validation | Readable by billing staff, validated before use | A rules engine (Drools): Java, opaque |
| pwdlib (Argon2) / itsdangerous | 0.4.2 / 2.2.0 | Password hashing; signed session cookies | Current password-hashing practice | Plain bcrypt helpers |
| structlog | 26.1.0 | Structured logs | Key-value logs a clinic's monitoring can parse | print |

## Data
| Technology | Version | Used for | Why this | Not chosen |
|---|---|---|---|---|
| PostgreSQL | 17.12 | Cases, findings, proposals, approvals, rules, messages, jobs, audit chain | One store to back up; a short advisory lock while sealing keeps the audit chain linear; a trigger keeps it append-only | A queue or cache service: a clinic's volume does not need one |
| SQLite | (Python standard library) | Unit tests and evals in memory | Fast, no service | Mocks of the database |

## Standards
| Technology | Version | Used for | Why this |
|---|---|---|---|
| HL7 FHIR | R4.0.1 | Claim, ClaimResponse, Encounter, Patient, Coverage and related resources | The format NPHIES uses |
| NPHIES implementation guide `nphies-fs` | 1.0.0, CC0, checksum-pinned | Profiles, the 71 official rejection reasons, business rules (BV-*) | Rules name its reason codes; drafts are validated against it |
| HL7 FHIR Validator | 7.0.11 on Java 21 (Temurin) | Validating every generated bundle in CI | The official conformance tool |

## Local AI and documents
| Technology | Version | Used for | Why this | Not chosen |
|---|---|---|---|---|
| Ollama | 0.40.21 | Serving the local model with JSON-schema output | Simple to run on a clinic server; constrained decoding | Cloud model APIs: health data must stay local |
| qwen3 | 8b at the clinic, 1.7b in CI | Finding note elements the section reader did not find, English and Arabic | Multilingual, small enough for a CPU server; chosen by the note evals | Larger models that need a GPU |
| PyMuPDF | 1.28.2 | Text from PDF notes | Fast, no extra services | Cloud OCR |
| Tesseract + pytesseract | Debian trixie package (eng, ara) + 0.3.13 | Scanned notes | Local, Arabic language pack | Cloud OCR |

## Review app
| Technology | Version | Used for |
|---|---|---|
| React / React DOM | 19.3.1 | Queues, case detail, approvals, reports, settings |
| React Router | 7.18.7 | Pages |
| TypeScript | 5.9.3 | Types across the app and API client |
| Vite | 8.4.1 | Build and dev server; the app ships a PWA manifest and service worker |
| Vitest + Testing Library + jsdom | 5.1.2 / 16.3.3 / 31.0.1 | Component tests |
| Playwright | 1.65.2 | Recorded browser walkthrough in `e2e.yml` |
| Node.js | 22.23.5 | Building the app (image `node:22.23.5-trixie`) |

## Packaging, deployment and CI
| Technology | Version | Used for |
|---|---|---|
| Docker / Compose v2 | Engine 24+ | One image; the clinic stack (`deploy/compose`) |
| Bash installer | — | Machine checks, secrets, model pull, start (`deploy/installer/install.sh`) |
| Helm | v3.22.1 | One release per clinic (`deploy/helm/claimmend`) |
| kind / kubectl | v0.31.0 (node v1.34.3) / v1.34.3 | Temporary cluster in `helm.yml` |
| Terraform + AWS provider | 1.14.2, provider 6.x | One encrypted VM, no inbound ports (`deploy/terraform/aws-vm`) |
| GitHub Actions | — | Seven workflows, see [workflows.md](workflows.md) |
| ruff / mypy / pytest | 0.17.8 / 2.5.0 / 9.2.0 | Lint and format, type checks (untyped functions checked too), tests with coverage |
| gitleaks / Trivy / Checkov | v8.30.0 / action v0.35.0 / action v12 | Secrets, vulnerabilities and misconfiguration, Terraform policy |
| Mermaid CLI | 11.17.1 | Rendering the diagrams to SVG |
