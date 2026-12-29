# Privacy and security

ClaimMend handles health data, so the design keeps it on one machine the clinic controls.

| Topic | How |
|---|---|
| Location | The clinic's own server, or a VM in the clinic's own cloud account in a region that meets its data-residency rules |
| AI | Local model through Ollama only. There is no cloud model provider in the code (ADR 2) |
| Tenancy | One installation per clinic; no shared database, no shared model tuning |
| Payers | Claims to payers not on the allow-list store identifiers and the skip reason only |
| Doctor queries | Name the encounter and the missing element, never the patient's name or diagnosis |
| Audit | Append-only, hash-chained; personal fields masked in audit data; verifiable from the app |
| Access | Roles: operator, billing, coder, owner. Code changes need the coder role; raising a claim needs two people including the owner |
| Secrets | Only in `.env` (created by the installer with random values, mode 600) or a Kubernetes Secret; never in Git. gitleaks scans the full history in CI |
| Network | Compose binds the app to 127.0.0.1 by default; the Terraform VM has no inbound ports |
| Disk | The installer warns when full-disk encryption is off; the Terraform VM's volume is encrypted |
| Supply chain | Pinned versions in `versions.env` and the requirements and lock files; Trivy scans dependencies, the Dockerfile and the Helm chart |

This describes the software. Whether a deployment meets a country's law (Saudi PDPL, UAE health data
law, Qatar's PDPPL) is for the clinic and its advisers to confirm.
