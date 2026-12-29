# 6. Typed proposals and a policy engine in code

Status: accepted

## Context
An agent that can call arbitrary tools is hard to bound. The clinic needs to know exactly what the software can do.

## Decision
Every action is a typed proposal: ApplyClaimFix carrying one typed fix (SetSupportingText, SetVitalSign, AddPreauthRef, ReplaceServiceCode, RecalculateAmounts and others), SendDoctorQuery, MarkReady, WriteOff, DraftAppeal, DraftInformationMessage, ScheduleRecheck, Escalate, with evidence and an idempotency key. A policy engine in code decides allow, approve, defer, shadow or deny from the action's tier, the clinic's autonomy setting, the kill switch, quiet hours and query limits. The executor runs a proposal once and records it in the audit chain.

## Consequences
The model never chooses an action; it only fills an element with a quote. Everything ClaimMend did can be listed from the audit log by action type.
