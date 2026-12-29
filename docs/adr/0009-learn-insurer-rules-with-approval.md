# 9. Learn insurer rules from rejections, only with approval

Status: accepted

## Context
Insurer contracts differ from the defaults (a 21-day follow-up window, prior authorization for an ECG) and clinics rarely have them written down.

## Decision
Repeated rejections (at least two) for the same reason and pattern produce a proposed rule: a follow-up window, a prior-authorization code or a frequency limit. It enters the rule pack only after the owner approves it, and it always shows the rejections that prompted it.

## Consequences
ClaimMend gets better at a clinic's real insurers over time without the model writing rules. The simulated insurers have hidden contract terms to test exactly this.
