# Architecture decision records

| # | Decision |
|---|---|
| 1 | [A sidecar to the HIS that never submits](0001-sidecar-never-submits.md) |
| 2 | [Local model only; no cloud provider in the code](0002-local-model-only.md) |
| 3 | [Every rule names an official rejection reason](0003-rules-mapped-to-reason-codes.md) |
| 4 | [Read note sections with code first, then the model](0004-sections-first-then-model.md) |
| 5 | [Grounding: a finding must quote the note](0005-grounding-by-quote.md) |
| 6 | [Typed proposals and a policy engine in code](0006-typed-proposals-policy-in-code.md) |
| 7 | [Claim changes capped at suggest; raises need two people](0007-claim-changes-capped-two-person.md) |
| 8 | [A payer allow-list, checked first](0008-payer-allow-list.md) |
| 9 | [Learn insurer rules from rejections, only with approval](0009-learn-insurer-rules-with-approval.md) |
| 10 | [The HL7 validator runs in CI, not on the clinic server](0010-hl7-validator-in-ci.md) |
| 11 | [PostgreSQL for everything, with a hash-chained audit log](0011-postgres-hash-chained-audit.md) |
| 12 | [Synthetic data and simulated insurers as the referee](0012-synthetic-data-and-simulated-insurers.md) |
| 13 | [Compose for a clinic, Helm for hosted, Terraform for a cloud VM](0013-compose-for-clinic-helm-for-hosted.md) |
