"""Put the recorded walkthrough, the narration and captions together into one MP4.

    python demo/assemble.py --voice demo/voice --out demo/out

Inputs in --out: capture.mkv (the screen, from ffmpeg), capture-start-ms (when the capture
started) and timeline.json (written by web/demo/demo.spec.ts); in --voice: narration.json with
its WAVs (demo/narrate.py). Waiting time the walkthrough marked as a cut (a model reading notes on a CPU
runner) is removed, and narration and captions are placed on the shortened timeline.

Writes claimmend-demo.mp4 (H.264 and AAC, with English subtitles), captions.vtt, transcript.md
and poster.png.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

LEAD_IN = 0.6  # seconds of picture kept before the first sentence
TAIL = 2.5  # and after the last
GAP_KEPT = 0.4  # of each cut, so the jump is not abrupt


def kept_segments(start: float, end: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    segments, position = [], start
    for a, b in sorted(cuts):
        a, b = max(a, start), min(b - GAP_KEPT, end)
        if b <= a:
            continue
        if a > position:
            segments.append((position, a))
        position = max(position, b)
    if end > position:
        segments.append((position, end))
    return segments


def mapper(segments: list[tuple[float, float]]):  # noqa: ANN201
    """Capture time to output time."""

    def out(t: float) -> float:
        elapsed = 0.0
        for a, b in segments:
            if t < a:
                return elapsed
            if t <= b:
                return elapsed + (t - a)
            elapsed += b - a
        return elapsed

    return out


def stamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("out"))
    parser.add_argument("--voice", type=Path, default=Path(__file__).with_name("voice"))
    parser.add_argument("--capture-delay", type=float, default=0.25, help="ffmpeg start-up, seconds")
    args = parser.parse_args()
    out_dir: Path = args.out

    voice_dir: Path = args.voice
    narration = json.loads((voice_dir / "narration.json").read_text(encoding="utf-8"))
    timeline = json.loads((out_dir / "timeline.json").read_text(encoding="utf-8"))
    capture_start = int((out_dir / "capture-start-ms").read_text().strip()) / 1000 + args.capture_delay
    shift = timeline["t0_epoch_ms"] / 1000 - capture_start  # spec time 0, in capture seconds

    spoken = []
    for event in timeline["sentences"]:
        row = narration["scenes"][event["scene"]]["sentences"][event["index"]]
        spoken.append((shift + event["t"] / 1000, row, narration["scenes"][event["scene"]]["title"]))
    cuts = [(shift + a / 1000, shift + b / 1000) for a, b in timeline["cuts"]]
    start = max(0.0, spoken[0][0] - LEAD_IN)
    end = shift + timeline["end"] / 1000 + TAIL
    segments = kept_segments(start, end, cuts)
    to_out = mapper(segments)
    length = sum(b - a for a, b in segments)

    rate = narration["sample_rate"]
    track = np.zeros(int((length + 1) * rate), dtype=np.float32)
    cues = []
    for at, row, title in spoken:
        audio, file_rate = sf.read(voice_dir / row["file"], dtype="float32")
        assert file_rate == rate
        begin = int(to_out(at) * rate)
        track[begin : begin + len(audio)] += audio[: max(0, len(track) - begin)]
        cues.append((to_out(at), to_out(at) + row["seconds"], row["text"], title))
    sf.write(out_dir / "narration.wav", np.clip(track, -1, 1), rate)

    vtt = ["WEBVTT", ""]
    for number, (a, b, text, _) in enumerate(cues, start=1):
        vtt += [str(number), f"{stamp(a)} --> {stamp(b)}", text, ""]
    (out_dir / "captions.vtt").write_text("\n".join(vtt), encoding="utf-8")
    srt = []
    for number, (a, b, text, _) in enumerate(cues, start=1):
        srt += [str(number), f"{stamp(a).replace('.', ',')} --> {stamp(b).replace('.', ',')}", text, ""]
    (out_dir / "captions.srt").write_text("\n".join(srt), encoding="utf-8")

    transcript, current = ["# ClaimMend demo: transcript", ""], ""
    for a, _, text, title in cues:
        if title != current:
            transcript += ["", f"## {title} ({int(a // 60)}:{int(a % 60):02d})", ""]
            current = title
        transcript.append(text)
    (out_dir / "transcript.md").write_text("\n".join(transcript).strip() + "\n", encoding="utf-8")

    # One streaming pass: keep frames inside the kept segments and renumber them. (Splitting the
    # input into a trim per segment makes ffmpeg buffer decoded 1080p frames for every branch.)
    keep = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in segments)
    parts = [f"[0:v]fps=30,select='{keep}',setpts=N/30/TB[v]"]
    video = out_dir / "claimmend-demo.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(out_dir / "capture.mkv"),
            "-i", str(out_dir / "narration.wav"),
            "-i", str(out_dir / "captions.srt"),
            "-filter_complex", ";".join(parts),
            "-map", "[v]", "-map", "1:a", "-map", "2:s",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "160k",
            "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
            "-metadata", "title=ClaimMend demo",
            "-shortest", "-movflags", "+faststart",
            str(video),
        ],
        check=True,
    )  # fmt: skip
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{min(20.0, length / 3):.1f}", "-i", str(video),
         "-frames:v", "1", str(out_dir / "poster.png")],
        check=True,
    )  # fmt: skip
    print(f"{video}: {length / 60:.1f} minutes, {len(cues)} captions, {len(cuts)} waits cut")


if __name__ == "__main__":
    main()
