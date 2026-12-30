# Who benefits, and the value

ClaimMend turns claim rework (finding why a claim will be or was rejected, chasing the doctor, typing
the correction, tracking the deadline) into a short queue of approvals, done before the claim is sent.

## Value in one table
| Value | How ClaimMend delivers it | How it is measured |
|---|---|---|
| **More claims paid the first time** | Every claim is checked before sending against the official rejection reasons and the insurer's own terms | First-pass acceptance on the Reports page, from the insurers' own responses |
| **Money arrives sooner, less is lost** | Fewer rejections; the rest are triaged with a fix or appeal draft and a visible deadline | Rejected value by reason and insurer; claims past their deadline |
| **Hours of rework given back** | Fixes are proposed with evidence and applied in one click; doctor queries are sent and tracked automatically | Staff minutes saved per executed action (the clinic sets the minutes from its shadow period) |
| **Fewer interruptions for doctors** | Only documentation that is truly missing is queried, grouped into one digest, outside clinic sessions and quiet hours | Doctor queries sent and answered |
| **The same mistake stops repeating** | Repeated rejections become insurer rules, applied after the owner approves | Learned rules, and that reason's rejections falling month on month |
| **Decisions on real numbers** | The rejection X-ray by reason, insurer and doctor | Reports, from day one on past responses |
| **Safe to use on patient data** | Local model, data stays on the clinic's server, every change approved by a person, full audit trail | Audit chain verification; no outbound model calls exist in the code |

## For each audience
**Clinic owner or medical director**
- Sees where insurance income is lost: which reasons, which insurers, which doctors.
- Gets more claims paid first time and fewer write-offs, without hiring.
- Stays in control: changes that raise a claim need their approval; a kill switch stops everything.
- Keeps patient data in the building; nothing goes to a cloud AI service.

**Billing and insurance staff**
- Start the day with a queue of fixes already worked out, each with its evidence, instead of decoding
  rejection codes.
- Approve in seconds; corrected drafts go back to the HIS, so there is less retyping.
- Never miss a resubmission deadline: rejected claims come back triaged, with the deadline on top.

**Doctors**
- Hear about missing documentation the next morning, while the visit is fresh, not weeks later.
- Get one short digest naming the visit and the missing item, never during clinic sessions.
- Nothing changes in how they write notes; ClaimMend never adds clinical text.

**Billing firms and clinic groups**
- One installation per clinic (Compose, Helm or a cloud VM), each with its own data, rules and users.
- A repeatable onboarding: a clinic profile, a payer list and a code list, all configuration.
- The same reports across clinics show where each one loses money and how that changes.

**IT and compliance**
- Self-hosted, pinned versions, one command to install, health checks, backups with one command.
- Every action, model call and decision is in a hash-chained audit log; personal fields are masked.
- Administrative scope only: it never suggests a diagnosis or treatment and never submits to NPHIES.

## Estimate the value for a clinic
Use the clinic's own numbers. The Reports page provides the first three after a shadow period.

| Input | Where it comes from |
|---|---|
| Claim value per month | Reports: value of claims |
| First-pass rejection rate, without and with ClaimMend | Past responses (the X-ray) vs the shadow period's predictions scored against real responses |
| Share of rejected value that is never recovered | The clinic's own write-offs and missed deadlines |
| Staff minutes saved per action | `minutes_saved` in the clinic profile, measured during the shadow period |
| Staff cost per hour | The clinic |

```
money recovered per month = claim value × (rejection rate without − rejection rate with) × share never recovered
staff time saved per month = Σ (executed actions × minutes saved per action) ÷ 60 × cost per hour
```

**Worked example (simulated, not a promise).** In the simulated month (two synthetic clinics, 219
claims worth SAR 82,304, stated assumptions):

| | As exported | With ClaimMend |
|---|---|---|
| Accepted first time | 67.6% | 94.5% |
| Value rejected at first pass | SAR 19,031 | SAR 2,357.50 |
| Staff time from executed actions | — | about 12.5 hours (754 minutes) |
| Learned insurer rules approved | — | 2 |

The figures depend on how many claims leave the HIS with a defect, how often doctors answer, and each
insurer's terms; [evals.md](evals.md) explains the assumptions. A real clinic's numbers come from its
shadow period.
