# User guide

ClaimMend is a web app (it can also be installed as an app on a PC or phone from the browser). Staff
keep sending claims from the HIS as today; ClaimMend tells them what to fix first, and does most of
the fixing for them.

## Who does what
| Role | A normal day |
|---|---|
| **Billing staff** | Open **Approvals**, approve the proposed fixes, open **Claims → Ready to send**, send those claims from the HIS and press **I sent it from the HIS**. Work **Rejected / Fix drafted** before their deadlines |
| **Coder** | Approve diagnosis and service code changes, which only a coder or owner can approve |
| **Doctor** | Answer the occasional short query ("Visit E-4471: please complete the treatment plan") by updating the note in the HIS. No ClaimMend account needed |
| **Owner** | Co-approve changes that raise a claim, approve **Learned rules** weekly, read **Reports**, manage **Settings** and users |
| **Operator (IT)** | Read-only access to check the system is working: case states and rule results, never notes, claim lines, drafts or messages |

## The screens
| Screen | What it shows | What you do there |
|---|---|---|
| **Claims** | Every claim being worked, nearest deadline first, with its state, problems (official reason codes), total and submit-by date. Tabs: All work, Needs staff, Waiting on doctor, Checked, Ready to send, Sent, Rejected, Triaged, Fix drafted | Open a claim; press **Read from HIS** to fetch new exports now |
| **Claim detail** | Problems found (with evidence), proposed changes, drafts to send yourself (appeals, information messages), the claim itself | **Approve** or **Reject** each change; **Check again** after editing in the HIS; **Copy** a draft; **I sent it from the HIS** when sent |
| **Approvals** | Everything waiting for a decision, oldest first; in shadow mode, what ClaimMend would have done | Approve or reject; in shadow mode mark **agree**, **disagree** or **critical** so accuracy is measured |
| **Reports** | The rejection X-ray: claims, accepted first time, staff time saved, doctor queries, rejections by reason, insurer and doctor | Pick 7, 30 or 90 days |
| **Learned rules** | Rules proposed from repeated insurer rejections, with the rejections behind them | Owner: **Approve** or **Reject** |
| **Skipped payers** | Claims not processed because their payer is not on the allow-list (identifiers only) | Check nothing was skipped by mistake |
| **Settings** | Kill switch, autonomy per action, payer allow-list, users, audit log, your password | Owner: change settings, add, disable and reset users, **Verify the hash chain**. Everyone: change their own password |

## Common tasks
**Approve a fix**
1. Open **Approvals** (or the claim).
2. Read the evidence: the quote from the note, the authorization held, or the recalculated total.
3. Press **Approve**. The corrected draft is written to the HIS staging area and the claim is checked
   again. If the change raises the claim, it waits for the owner's second approval.

**When the doctor must add something**
ClaimMend sends the doctor a query and the claim shows *Waiting on doctor*. When the doctor updates the
note in the HIS, ClaimMend reads it again on its next pass and moves the claim on. Nothing to do.

**Send a claim**
When a claim is *Ready to send*, send it from the HIS as usual, then press **I sent it from the HIS** so
ClaimMend can match the insurer's response to it.

**A claim was rejected**
The response is read automatically. The claim moves to *Triaged* or *Fix drafted* with each rejected
line explained, a proposed fix or an appeal draft that quotes the note, and the resubmission deadline.
Approve the fix (or copy the appeal), resubmit from the HIS, and press **I sent it from the HIS** again.
If nothing on the claim can change the outcome, ClaimMend proposes a write-off with the reason; a person
confirms it.

**Something looks wrong**
Reject the proposal; nothing changes. The owner can press **Stop everything** (kill switch) in Settings
to halt all messages and write-backs at once.

## What ClaimMend never does
Submit to NPHIES; contact patients or insurers; add clinical text to a note; change dates of service or
a patient's identity; change a claim without a person's approval.
