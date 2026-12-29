# 8. A payer allow-list, checked first

Status: accepted

## Context
An operator may decide which insurers' claims the software handles, for example only cooperative or takaful insurers.

## Decision
A versioned allow-list (identifier, model, source document, who approved it) is checked before any validation, note reading or model call. A claim to an unlisted payer becomes a `skipped_payer` case that stores only identifiers and the reason; it never appears in queues or reports as work. Changes to the list need the owner role and are audited.

## Consequences
The skip is enforced in code and proven by an eval gate (processed unlisted claims = 0). The list's contents are the operator's decision, recorded with its source.
