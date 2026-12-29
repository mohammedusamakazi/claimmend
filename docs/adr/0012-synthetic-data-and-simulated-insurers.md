# 12. Synthetic data and simulated insurers as the referee

Status: accepted

## Context
There is no public NPHIES sandbox without certification, and real claims are health data.

## Decision
A generator builds Saudi-style clinics, patients, visits, notes (English, Arabic, mixed) and claims that pass the rule pack and the HL7 validator, then injects labelled defects. Simulated insurers, written separately from the rule engine, adjudicate with the official reason codes and hidden contract terms. A simulated month runs the same visits twice: sent as exported, and through ClaimMend.

## Consequences
CI proves the whole loop in minutes. The scores are upper bounds: the defects and the rules were written by the same author, which is why the simulated insurers carry terms the rule pack does not know and the eval report says so.
