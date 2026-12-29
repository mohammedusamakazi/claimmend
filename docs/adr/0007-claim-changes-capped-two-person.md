# 7. Claim changes capped at suggest; raises need two people

Status: accepted

## Context
A change to a claim affects money the clinic asks an insurer for. Raising a claim without support is the risk insurers and auditors care about most.

## Decision
Claim changes never run without approval, whatever the autonomy setting says (the cap is in code). Code changes need the coder role. A change that raises the claim value needs two different people, one of them the owner.

## Consequences
Staff time is spent on approvals rather than on finding and typing fixes. The approval screen shows the evidence and the value change, so an approval takes seconds.
