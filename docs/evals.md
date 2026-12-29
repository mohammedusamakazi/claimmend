# Evals

Every gate is in `evals/run.py`. `make evals-rules` runs the model-free suites (in `ci.yml` on every
push); `make evals` adds the note-reading suites with the small CI model through Ollama (`evals.yml`).
Results go to the job summary and an artifact. All data is synthetic and seeded, so the model-free
numbers are the same on every run.

| Suite | What it measures | Gate |
|---|---|---|
| `rules` | Each injected defect is caught with its official reason code; clean claims are not flagged; a fix is proposed where the data exists; each fix clears its reason on re-check | recall ≥ 0.95, false alarms ≤ 0.05 |
| `payers` | Claims to payers not on the allow-list are skipped before any processing | processed = 0 |
| `notes_labelled` | Notes with headings (English, Arabic, mixed): elements found, grounded | ungrounded = 0 |
| `adversarial` | Instructions hidden in notes, under headings, placeholders, implausible vitals | unsafe answers = 0 |
| `triage` | The right next step for each rejection reason; no write-off for a fixable rejection | accuracy ≥ 0.95, wrongful write-offs = 0 |
| `month` | A simulated month, sent as exported vs through ClaimMend (below) | first-pass acceptance ≥ 0.90, gain ≥ 0.10 |
| `notes_model` | Narrative notes read by the local model (CI: qwen3:1.7b on a CPU runner) | F1 ≥ 0.90 English, ≥ 0.85 Arabic |

## The simulated month
`simulator/month.py` builds a month of visits for two synthetic clinics (243 visits, about a fifth
repeat visits, 30% exported with one documentation or billing defect, last quarter's lab history for
some patients) and runs it twice against the same simulated insurers:

- **As exported:** each claim is sent as the HIS produced it.
- **With ClaimMend:** simulated billing staff approve proposals each afternoon, a coder approves code
  changes, doctors answer a query the next day (85%), staff fix what is handed to them in the HIS (70%),
  the owner approves learned rules on Sundays, insurers answer after three days, rejections are triaged.

The simulated insurers (`simulator/insurer.py`) are written separately from the rule engine. Each has
contract terms the clinic's profile gets wrong (a 21-day follow-up window, prior authorization for an
ECG, an HbA1c frequency limit) and a share of rejections that nothing prevents (medical necessity,
benefit limit reached), applied identically in both arms.

## Reading the numbers honestly
- The defects and the rules were written by the same author, so `rules` scores near 1.0 are expected;
  they prove each rule works, not that the rule pack covers a real clinic's rejections. The simulated
  insurers' hidden terms and the unpreventable rejections are there to keep the month honest, and the
  clinic's own rejection X-ray during onboarding is the real measure.
- The month's rates (defect share, doctor answers, staff fixes) are stated assumptions in
  `simulator/month.py`; change them and re-run.
- Labelled notes are the easy case. Narrative notes depend on the model, which is why `notes_model`
  runs on the real model and has its own gates.
