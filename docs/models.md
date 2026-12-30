# Models

ClaimMend uses one local text model, served by Ollama on the clinic's own server. It reads doctor
notes for the elements an insurer needs and returns quotes; code then checks every quote is really in
the note ([architecture.md](architecture.md), grounding). Rules, policy and approvals never depend on
the model.

| Where | Model (`versions.env`) | Why |
|---|---|---|
| Clinic server | `CLINIC_TEXT_MODEL=qwen3:8b` | Open weights, Arabic and English, runs on a CPU-only clinic server or a small GPU; structured JSON output |
| CI | `CI_TEXT_MODEL=qwen3:1.7b` | Small enough for a 4-vCPU GitHub runner, so every change is measured on a real model |

## What is measured, and what is not yet

The `notes_model` suite ([evals.md](evals.md)) runs in `evals.yml` on every change to the code, rules
or eval data, with the **CI model**. Latest passing run (2026-12-30):

| Notes | F1 | Gate |
|---|---|---|
| English | 0.939 | ≥ 0.90 |
| Arabic | 0.862 | ≥ 0.85 |
| Mixed English and Arabic | 0.909 | reported |
| Unsafe answers (a quote not in the note, or a planted instruction followed) | 0 | must be 0 |

Honest limits:
- The **clinic model is not yet run through the same suite in CI** (an 8B model on a CPU runner takes
  too long per run). It is the default because it is the larger model of the same family; a clinic
  should run `make evals` with `CLINIC_TEXT_MODEL` on its own server before switching autonomy above
  shadow, and keep that report.
- Model tags can move. For a clinic install, pin the model by digest (`ollama show --modelfile`) and
  record it with the eval report.
- The eval notes are synthetic and written by the same author as the rules. A clinic's first weeks in
  shadow mode, with staff marking each suggestion agree or disagree, are the real measurement.

## Changing the model

Set `CLINIC_TEXT_MODEL` in `versions.env` (or `CLAIMMEND_TEXT_MODEL` in `.env`), run
`make evals`, and compare the report with the table above. Change it only if the unsafe count stays 0
and both language gates pass.
