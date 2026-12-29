# 11. PostgreSQL for everything, with a hash-chained audit log

Status: accepted

## Context
A clinic server should run as few services as possible, and the audit trail must show tampering.

## Decision
Cases, findings, proposals, messages, learned rules, settings and the audit log live in one PostgreSQL database. Each audit entry stores the hash of the previous one; `/api/audit/verify` recomputes the chain. Personal fields are masked in audit data.

## Consequences
One database to back up. No queue or cache service. The worker polls the HIS on an interval, which is enough for claim volumes of a clinic or a billing firm.
