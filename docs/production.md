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
  clinic's de-identified notes, English and Arabic, and pick by the note gates; run the clinic model
  (not only the CI model) through the suite and pin it by digest ([models.md](models.md)).
- **Stronger eval statistics.** Gate on precision as well as F1, with confidence intervals, and an
  adversarial note set written independently of the code that flags planted instructions.
- **Audit anchoring.** The chain detects a changed or missing entry, and PostgreSQL refuses changes,
  but whoever controls the database could still rewrite the whole chain or cut off its newest entries.
  Copy the latest sequence number and hash off the server each day (the clinic's backup site, or a
  signed timestamp), so a rewrite is caught against a copy the server cannot change.
- **An outbox for doctor messages.** A message is sent and then recorded; if the database fails in
  between, a retry may send it once more. A transactional outbox would make that exactly once.
- **Identity.** Sign-in through the clinic's identity provider (OIDC) with two-factor for owners, so the
  two-person rule rests on verified people; and a shared store for the sign-in throttle when the app runs
  more than one replica (today it is per process).
- **Encryption of sensitive columns and a retention setting**, with deletes that keep the audit chain
  verifiable (masked entries).
- **Backups and monitoring.** Schedule `make backup` nightly and copy the encrypted files off the
  server; export the worker heartbeat and queue ages to the clinic's monitoring; alert on a broken
  audit chain.
- **Signed images.** Sign release images (cosign) and verify the signature on install.
- **More countries as packs on the same core.** A UAE pack (eClaimLink / DHA rules) and Qatar (IDS) once
  their specifications are available, each with its own evals.
- **Legal review** of the administrative scope and the data-processing terms in each country.
