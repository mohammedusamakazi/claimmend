# Privacy and security

ClaimMend handles health data, so the design keeps it on one machine the clinic controls.

| Topic | How |
|---|---|
| Location | The clinic's own server, or a VM in the clinic's own cloud account in a region that meets its data-residency rules |
| AI | Local model through Ollama only. There is no cloud model provider in the code (ADR 2) |
| Tenancy | One installation per clinic; no shared database, no shared model tuning |
| Payers | Claims to payers not on the allow-list store identifiers and the skip reason only |
| Doctor queries | Name the encounter, the missing element and the deadline, never the patient's name or diagnosis. In-app by default; WhatsApp or email only when the clinic configures them and the doctor opted in. Those messages do leave the server, through the provider the clinic chose |
| Audit | Hash-chained with sequence numbers, so a changed or missing entry is detected; on PostgreSQL a trigger refuses changes to sealed entries and deletions (a database superuser can still remove the trigger, so production should also copy chain checkpoints off the server); personal fields masked in audit data; verifiable from the app |
| Access | Roles: operator, billing, coder, owner. The operator (IT support) sees case states and rule results, not notes, claim lines, drafts or messages. Code changes need the coder role; raising a claim needs two people including the owner. Failed sign-ins are audited and slowed after 10 in 15 minutes; the owner can disable users and set passwords, and a changed password ends that user's other sessions. The session cookie is HTTPS-only unless `CLAIMMEND_COOKIE_SECURE=false` (local demo) |
| Secrets | Only in `.env` (created by the installer with random values, mode 600) or a Kubernetes Secret; never in Git. gitleaks scans the full history in CI |
| Network | Compose binds the app to 127.0.0.1 by default; the Terraform VM has no inbound ports |
| Disk | The installer warns when full-disk encryption is off; the Terraform VM's volume is encrypted |
| Backups | `make backup` writes AES-256 encrypted dumps and checks each one can be read back; `make restore` refuses to restore over live data and verifies the audit chain afterwards |
| Supply chain | Pinned versions in `versions.env` and the requirements and lock files; Trivy scans dependencies, the Dockerfile and the Helm chart |

This describes the software. Whether a deployment meets a country's law (Saudi PDPL, UAE health data
law, Qatar's PDPPL) is for the clinic and its advisers to confirm.
