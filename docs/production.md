# What I'd do in production

The repository is complete for a pilot in shadow mode. Before a clinic relied on it, I would add:

- **Measured numbers first.** Run the rejection X-ray on the clinic's own past responses and score the
  rule pack's predictions against them before claiming any saving.
- **Licensed code lists and a real HIS adapter.** Load the clinic's licensed diagnosis and service lists
  and test the adapter against its actual HIS export or FHIR endpoint, with the vendor's help.
- **Validation on the server if the HIS does not validate.** Add the HL7 validator container from CI
  (ADR 10) when the HIS imports drafts without validating them.
- **Automatic promotion and demotion out of shadow mode.** Precision per finding type over a minimum
  number of real responses, and automatic demotion on any critical error; today autonomy is set by hand.
- **Calibration.** Compare each finding type's predicted rejection with insurers' actual answers and set
  thresholds from it.
- **Model choice by bake-off on real notes.** Compare Qwen3, Gemma and Arabic-focused models on the
  clinic's de-identified notes, English and Arabic, and pick by the note gates.
- **Encryption of sensitive columns and a retention setting**, with deletes that keep the audit chain
  verifiable (masked entries).
- **Backups and monitoring.** Nightly PostgreSQL dumps off the server (encrypted), the worker heartbeat
  and queue ages exported to the clinic's monitoring, an alert on a broken audit chain.
- **More countries as packs on the same core.** A UAE pack (eClaimLink / DHA rules) and Qatar (IDS) once
  their specifications are available, each with its own evals.
- **Legal review** of the administrative scope and the data-processing terms in each country.
