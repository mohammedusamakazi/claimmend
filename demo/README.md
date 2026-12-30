# The narrated demo video

A five-minute screen recording of one morning of real work in ClaimMend, with a spoken
narration and English captions. It is not a slide deck: every click happens in the running app,
on the Compose demo stack, and the new claims' free-text notes are read live by the clinic's local
model (qwen3:8b).

| Round | What happens on screen |
|---|---|
| 1 | The billing clerk reads three new claims from the HIS. Claim 1 has no treatment plan, so ClaimMend asks the doctor; the doctor adds the plan, ClaimMend quotes it onto the claim, and the claim is marked ready and sent. Claim 2 has the plan in a free-text note but not on the claim; the model finds it and ClaimMend proposes adding it with the quote. Claim 3 is billed SAR 50 under price; the fix raises the claim, so it takes two approvals. |
| 2 | The owner gives the second approval. |
| 3 | A rejection from earlier weeks, with the drafted reply or appeal; learned insurer rules; the rejection X-ray; autonomy, the kill switch and the audit-chain check. |

## How it is made

`.github/workflows/demo-video.yml` builds it on a GitHub runner; no audio or data leaves the runner.

| Step | File | What it does |
|---|---|---|
| 1. Stack | `deploy/compose/` | The demo stack with the clinic model (`CLINIC_TEXT_MODEL`, qwen3:8b), seeded with three weeks of synthetic clinic work |
| 2. Fresh claims | `simulator/demo_visit.py` | Writes three new claims and free-text notes to the simulated HIS, and later the doctor's updated note |
| 3. Voice | `demo/narration.yaml`, `demo/narrate.py` | Speaks each caption sentence with [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), an open-weights voice model (Apache-2.0) run on the CPU, at the commit pinned in `versions.env` |
| 4. Walkthrough | `web/demo/demo.spec.ts` | Playwright drives Chromium, paced by the narration; Chromium streams every frame it paints, with its time (no browser bars, nothing else on screen) |
| 5. Edit | `demo/assemble.py` | Cuts the waits while the model reads notes on a CPU, lays the narration on the timeline, and writes the MP4 with subtitles |

Output (workflow artifact `claimmend-demo`): `claimmend-demo.mp4` (1080p, H.264 and AAC, with an
English subtitle track), `captions.vtt`, `transcript.md` and `poster.png`.

## Accessibility

- Every spoken sentence is also on screen as a caption, and in the subtitle track and transcript.
- Captions are off-white on navy, at least 19 px at 720p layout, with a step label above.
- A teal pointer and outline show where each action happens; there is no flashing.

## Changing it

Edit `demo/narration.yaml` (what is said) and `web/demo/demo.spec.ts` (what is done), keeping the
scene ids in the same order; `tests/test_demo_visit.py` checks the three claims still lead to the
steps the narration describes. The `say` map fixes how the voice pronounces terms like NPHIES.
Every sentence must be true of what is on screen or stated in the docs.
