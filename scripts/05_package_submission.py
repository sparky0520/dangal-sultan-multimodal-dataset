"""Package the Dangal + Sultan dataset deliverables into a zip archive.

Includes:
  - README.md
  - metadata/ (CSV, XLSX, per-movie CSVs, qa_audit.csv, cleaning_report.json)
  - synced_srt/ (cleaned & video-synced EN/HI/TA subtitles)
  - scripts/ (reproducible pipeline scripts)
  - clips/ (all sliced .mp4 and .wav utterance clips, unless --no-clips)

Excludes raw movie files, torrent leftovers, .git/, and private chat exports.

Usage:
  python scripts/05_package_submission.py
  python scripts/05_package_submission.py --no-clips --output Dangal_Sultan_Metadata_Only.zip
"""

from __future__ import annotations

import argparse
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "Dangal_Sultan_Multimodal_Dataset.zip"

INCLUDE_DIRS = ["metadata", "synced_srt", "scripts"]
INCLUDE_FILES = ["README.md"]
NO_COMPRESS_EXTS = {".mp4", ".mkv", ".zip", ".xlsx"}


def collect_files(include_clips: bool) -> list[tuple[Path, str]]:
    items: list[tuple[Path, str]] = []
    for name in INCLUDE_FILES:
        p = ROOT / name
        if p.is_file():
            items.append((p, p.relative_to(ROOT).as_posix()))

    dirs = list(INCLUDE_DIRS)
    if include_clips:
        dirs.append("clips")

    for dname in dirs:
        base = ROOT / dname
        if not base.exists():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            if p.name.startswith("~$") or "__pycache__" in p.parts:
                continue
            items.append((p, p.relative_to(ROOT).as_posix()))
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description="Create submission zip for professor")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--no-clips", action="store_true", help="Exclude clips/ for a lightweight archive")
    args = parser.parse_args()

    out_zip = args.output.resolve()
    files = collect_files(include_clips=not args.no_clips)
    if not files:
        print("No files found to package.")
        return 1

    print(f"Packaging {len(files)} files into {out_zip.name} ...", flush=True)
    t0 = time.monotonic()
    tmp_zip = out_zip.with_suffix(out_zip.suffix + ".tmp")

    with zipfile.ZipFile(tmp_zip, mode="w", allowZip64=True) as zf:
        for i, (src, arcname) in enumerate(files, 1):
            compress = (
                zipfile.ZIP_STORED
                if src.suffix.lower() in NO_COMPRESS_EXTS
                else zipfile.ZIP_DEFLATED
            )
            zf.write(src, arcname=arcname, compress_type=compress)
            if i % 1000 == 0 or i == len(files):
                print(f"  [{i}/{len(files)}] packed...", flush=True)

    tmp_zip.replace(out_zip)
    size_mb = out_zip.stat().st_size / (1024 * 1024)
    print(f"Done in {time.monotonic() - t0:.1f}s -> {out_zip} ({size_mb:.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
