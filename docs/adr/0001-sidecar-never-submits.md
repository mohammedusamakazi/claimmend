# 1. A sidecar to the HIS that never submits

Status: accepted

## Context
Only certified vendors may connect to NPHIES, with yearly PKI certificates and a local entity. Every clinic already has an HIS that holds that connection.

## Decision
ClaimMend reads claim drafts, notes and responses from the HIS and writes corrected drafts back to a staging folder or the HIS's FHIR endpoint (conditional create, tagged as a ClaimMend draft). Staff send from the HIS as they do today. There is no submit action in the code.

## Consequences
The certified connection, its certificates and its liability stay where they are; ClaimMend can be installed without the HIS vendor's certification work. The cost is one manual step (send from the HIS) and an adapter per HIS type: FHIR REST, a watched folder of bundles, or CSV + PDF exports.
