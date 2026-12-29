# 2. Local model only; no cloud provider in the code

Status: accepted

## Context
Notes are health data. Saudi PDPL treats it as sensitive and an in-Kingdom storage rule has been proposed; UAE and Qatar law already keep health data in the country.

## Decision
The only model provider is Ollama on the clinic's server. The router has no cloud provider, and there is no setting that adds one.

## Consequences
No patient data leaves the server, and a privacy review is one sentence long. The cost is hardware (a CPU server reads a narrative note in about two minutes with qwen3:8b; a GPU is faster) and the quality ceiling of an 8B model, which the note evals measure in English and Arabic.
