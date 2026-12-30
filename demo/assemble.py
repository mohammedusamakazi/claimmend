"""Put the recorded walkthrough, the narration and captions together into one MP4.

    python demo/assemble.py --voice demo/voice --out demo/out

Inputs in --out: timeline.json and frames/ (written by web/demo/demo.spec.ts: every frame
Chromium painted, with the time it was painted); in --voice: narration.json with its WAVs
(demo/narrate.py). Waiting time the walkthrough marked as a cut (a model reading notes on a CPU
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
FPS = 30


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


def source_time(segments: list[tuple[float, float]], at: float) -> float:
    """Output time back to walkthrough time."""
    for a, b in segments:
        if at <= b - a:
            return a + at
        at -= b - a
    return segments[-1][1]


def frame_list(frames: list[tuple[float, str]], segments: list[tuple[float, float]], length: float) -> str:
    """An ffmpeg concat list showing, at each 1/30 s of output, the last frame painted by then."""
    times = [t for t, _ in frames]
    rows: list[list] = []
    for k in range(int(length * FPS)):
        i = max(0, int(np.searchsorted(times, source_time(segments, k / FPS), side="right")) - 1)
        if rows and rows[-1][0] == frames[i][1]:
            rows[-1][1] += 1
        else:
            rows.append([frames[i][1], 1])
    lines = []
    for file, count in rows:
        lines += [f"file 'frames/{file}'", f"duration {count / FPS:.6f}"]
    lines.append(f"file 'frames/{rows[-1][0]}'")  # the concat demuxer drops the last duration otherwise
    return "\n".join(lines) + "\n"


def mapper(segments: list[tuple[float, float]]):  # noqa: ANN201
    """Walkthrough time to output time."""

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
    args = parser.parse_args()
    out_dir: Path = args.out

    voice_dir: Path = args.voice
    narration = json.loads((voice_dir / "narration.json").read_text(encoding="utf-8"))
    timeline = json.loads((out_dir / "timeline.json").read_text(encoding="utf-8"))
    t0 = timeline["t0_epoch_ms"]
    frames = sorted(((f["t"] - t0) / 1000, f["file"]) for f in timeline["frames"])

    spoken = []
    for event in timeline["sentences"]:
        row = narration["scenes"][event["scene"]]["sentences"][event["index"]]
        spoken.append((event["t"] / 1000, row, narration["scenes"][event["scene"]]["title"]))
    cuts = [(a / 1000, b / 1000) for a, b in timeline["cuts"]]
    start = max(0.0, spoken[0][0] - LEAD_IN)
    end = timeline["end"] / 1000 + TAIL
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

    (out_dir / "frames.txt").write_text(frame_list(frames, segments, length), encoding="utf-8")
    video = out_dir / "claimmend-demo.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(out_dir / "frames.txt"),
            "-i", str(out_dir / "narration.wav"),
            "-i", str(out_dir / "captions.srt"),
            "-vf", f"fps={FPS},scale=1920:1080:flags=lanczos,format=yuv420p",
            "-map", "0:v", "-map", "1:a", "-map", "2:s",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS),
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
