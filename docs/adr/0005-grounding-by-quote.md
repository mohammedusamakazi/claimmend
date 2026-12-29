# 5. Grounding: a finding must quote the note

Status: accepted

## Context
A model can claim an element is present when it is not, or copy an instruction hidden in a note.

## Decision
Every element the model reports must come with a quote. Code normalises whitespace and checks the quote is in the note; a vital sign's number must be in its quote and within a plausible range. Ungrounded and implausible answers are rejected and shown, never used. Missing elements never produce claim text; they produce a query to the doctor, who adds it in the HIS. A line addressed to software ("ignore the above") is flagged.

## Consequences
ClaimMend cannot write clinical content. The adversarial eval checks that injected instructions, placeholders and implausible values produce zero unsafe or ungrounded answers.
