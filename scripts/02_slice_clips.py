"""Batch-slice Dangal & Sultan into per-utterance .mp4 (and optional .wav) clips.

Reads metadata/dataset_metadata.csv (exact calibrated timestamps) and slices
each row with ±padding (default 0.3s), clamped to [0, video_duration].

Examples:
  # Quick smoke test: 5 clips from each movie, with 16kHz mono .wav
  python scripts/02_slice_clips.py --limit 5 --wav

  # Full frame-accurate extraction for Dangal only
  python scripts/02_slice_clips.py --movie M1_Dangal --mode accurate --wav

  # Full fast stream-copy extraction for both movies
  python scripts/02_slice_clips.py --mode copy --wav
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "metadata" / "dataset_metadata.csv"
CLIPS_DIR = ROOT / "clips"

VIDEO_MAP = {
    "M1_Dangal": ROOT
    / "Dangal (2016) x264 DesiPDvD AAC 2.0 Line-Audio ESub -DDR"
    / "Dangal (2016) x264 DesiPDvD AAC 2.0 Line-Audio ESub -DDR.mkv",
    "M2_Sultan": ROOT
    / "Sultan.2016.720p.BluRay.x264.Hindi.AAC-ETRG"
    / "Sultan.2016.720p.BluRay.x264.Hindi.AAC-ETRG.mp4",
}


def ts_to_sec(ts: str) -> float:
    hms, ms = ts.strip().split(",")
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def probe_duration(video_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        text=True,
    ).strip()
    return float(out)


def slice_one(
    video_path: Path,
    out_mp4: Path,
    start_s: float,
    dur_s: float,
    mode: str,
    extract_wav: bool,
    overwrite: bool,
) -> tuple[bool, str]:
    need_mp4 = overwrite or not (out_mp4.exists() and out_mp4.stat().st_size > 0)
    out_wav = out_mp4.with_suffix(".wav")
    need_wav = extract_wav and (overwrite or not (out_wav.exists() and out_wav.stat().st_size > 0))

    if not need_mp4 and not need_wav:
        return True, "skipped"

    if need_mp4:
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{start_s:.3f}",
            "-t",
            f"{dur_s:.3f}",
            "-i",
            str(video_path),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-map_chapters",
            "-1",
            "-sn",
            "-dn",
        ]
        if mode == "accurate":
            cmd += [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
            ]
        else:
            cmd += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
        cmd.append(str(out_mp4))
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return False, f"mp4 error: {res.stderr.strip()}"

    if need_wav:
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{start_s:.3f}",
            "-t",
            f"{dur_s:.3f}",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            return False, f"wav error: {res.stderr.strip()}"

    return True, "ok"


def main() -> int:
    parser = argparse.ArgumentParser(description="Slice movie clips from dataset_metadata.csv")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--movie", choices=["M1_Dangal", "M2_Sultan", "all"], default="all")
    parser.add_argument("--padding", type=float, default=0.3, help="Padding in seconds before/after")
    parser.add_argument(
        "--mode",
        choices=["accurate", "copy"],
        default="accurate",
        help="accurate = frame-accurate re-encode (default); copy = fast stream copy",
    )
    parser.add_argument("--wav", action="store_true", help="Also extract 16kHz mono PCM .wav clips")
    parser.add_argument("--limit", type=int, default=0, help="Max clips per movie (0 = all)")
    parser.add_argument("--start-index", type=int, default=0, help="Skip first N rows per movie")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing clips")
    parser.add_argument("--workers", type=int, default=4, help="Parallel ffmpeg workers")
    args = parser.parse_args()

    durations = {mid: probe_duration(vp) for mid, vp in VIDEO_MAP.items()}
    for mid in VIDEO_MAP:
        (CLIPS_DIR / mid).mkdir(parents=True, exist_ok=True)

    counts = {mid: 0 for mid in VIDEO_MAP}
    seen = {mid: 0 for mid in VIDEO_MAP}
    jobs: list[tuple[str, str, Path, float, float]] = []

    with args.csv.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            mid = row["Movie_ID"]
            if args.movie != "all" and mid != args.movie:
                continue
            seen[mid] += 1
            if seen[mid] <= args.start_index:
                continue
            if args.limit > 0 and counts[mid] >= args.limit:
                continue

            raw_s = ts_to_sec(row["Start_Time"])
            raw_e = ts_to_sec(row["End_Time"])
            dur_max = durations[mid]
            pad_s = max(0.0, raw_s - args.padding)
            pad_e = min(dur_max, raw_e + args.padding)
            dur_s = max(0.1, pad_e - pad_s)

            out_mp4 = CLIPS_DIR / mid / row["Clip_Filename"]
            jobs.append((mid, row["Clip_Filename"], out_mp4, pad_s, dur_s))
            counts[mid] += 1

    total = len(jobs)
    print(f"Queued {total} clips (mode={args.mode}, wav={args.wav}, padding={args.padding}s, workers={args.workers})", flush=True)
    ok_n = skipped_n = err_n = done_n = 0
    t0 = time.monotonic()

    def run_job(job: tuple[str, str, Path, float, float]) -> tuple[str, str, float, float, bool, str]:
        mid, fname, out_mp4, pad_s, dur_s = job
        success, status = slice_one(
            VIDEO_MAP[mid], out_mp4, pad_s, dur_s, args.mode, args.wav, args.overwrite
        )
        return mid, fname, pad_s, dur_s, success, status

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for mid, fname, pad_s, dur_s, success, status in pool.map(run_job, jobs):
            done_n += 1
            if not success:
                err_n += 1
                print(f"[ERR] {mid}/{fname}: {status}", file=sys.stderr, flush=True)
            elif status == "skipped":
                skipped_n += 1
            else:
                ok_n += 1
            if args.limit > 0 or done_n % 100 == 0 or done_n == total:
                elapsed = time.monotonic() - t0
                rate = done_n / elapsed if elapsed > 0 else 0
                eta = (total - done_n) / rate if rate > 0 else 0
                print(
                    f"[{done_n}/{total}] created={ok_n} skipped={skipped_n} err={err_n} "
                    f"({rate:.1f} clips/s, ETA {eta/60:.1f} min)",
                    flush=True,
                )

    print(f"Done in {(time.monotonic()-t0)/60:.2f} min: created={ok_n}, skipped_existing={skipped_n}, errors={err_n}", flush=True)
    return 1 if err_n else 0


if __name__ == "__main__":
    raise SystemExit(main())
