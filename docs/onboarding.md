# Onboarding a clinic

Target: one working day, then a shadow period.

| Step | What happens | Command or file |
|---|---|---|
| 1. Install | Machine check, secrets created, model downloaded once | `make install` |
| 2. Clinic profile | Name, licence, rule packs, insurer overlays (follow-up days, submission windows, prior-authorization lists), note headings, query limits | `config/clinics/<clinic>.yaml` (copy `_templates.yaml`) |
| 3. Payer allow-list | The payers this installation processes, each with its source | `config/payers/<list>.yaml` |
| 4. Code list | The clinic's licensed diagnosis and service codes (the repo ships a small made-up list) | `config/codes/<list>.yaml` |
| 5. Connect the HIS | FHIR endpoint, or the exchange folder the HIS exports to and imports from | `.env`: `CLAIMMEND_HIS_MODE`, `CLAIMMEND_HIS_DIR` or `CLAIMMEND_HIS_FHIR_URL` |
| 6. Rejection X-ray | Load the last months of claim responses; the Reports page shows the real rejection rate by reason, insurer and doctor | drop responses into the HIS folder; Reports |
| 7. Shadow period | Autonomy 0 for every action: findings are recorded and scored against real responses | Settings → Autonomy |
| 8. Go live | Raise autonomy per action type from what the shadow period showed | Settings → Autonomy |

Users: the owner account is created from `.env` on first start; the owner adds billing, coder and
operator users in the app.
