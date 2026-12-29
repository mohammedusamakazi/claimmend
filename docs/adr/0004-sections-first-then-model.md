# 4. Read note sections with code first, then the model

Status: accepted

## Context
Many clinic notes have headings ("Plan:", "الخطة:"); others are narrative. A model call costs minutes on a CPU, and a regex cannot invent a fact.

## Decision
The note reader finds headed sections and the vitals line with code. Only elements still missing go to the local model, with a JSON schema. A heading with only a placeholder ("N/A", "-") counts as empty.

## Consequences
Headed notes need no model call at all, so most of a clinic's notes are read in milliseconds and the model's error rate only applies to the rest. The model eval measures narrative notes separately, because that is where it matters.
