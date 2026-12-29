# 10. The HL7 validator runs in CI, not on the clinic server

Status: accepted

## Context
The design proposed the official HL7 FHIR Validator as a sidecar container at the clinic. It needs a JVM, a large terminology cache and minutes per batch.

## Decision
Every bundle ClaimMend produces (claims, responses and the corrected drafts of every fix type) is validated against the pinned `nphies-fs` 1.0.0 package in `fhir.yml`. At the clinic, ClaimMend only writes drafts through code paths covered by those fixtures, and the HIS validates again before it submits.

## Consequences
A smaller, faster clinic install. If a clinic's HIS does not validate drafts, the validator can be added as a container later without changing the code that writes drafts. This is a deviation from the original design, recorded here.
