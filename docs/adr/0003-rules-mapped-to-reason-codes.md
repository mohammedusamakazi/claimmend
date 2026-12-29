# 3. Every rule names an official rejection reason

Status: accepted

## Context
The NPHIES guide ships 71 adjudication reasons. Insurers reject with these codes, so a check that names its code can be scored against what insurers actually did.

## Decision
A rule is YAML data validated by a JSON Schema: id, the reason code it predicts, a registered check function, parameters, insurer overlay parameters, severity and a fix hint. `python -m claimmend.rules.validate --guide` fails CI if a rule names a code that is not in the pinned guide.

## Consequences
Billing staff can read and review rules in a pull request; precision and recall are measured per reason code; insurer contract terms (follow-up days, prior-authorization lists, submission windows) are data, not code. A general rules engine (Drools and similar) was not chosen: heavy, Java and opaque to the people who know the rules.
