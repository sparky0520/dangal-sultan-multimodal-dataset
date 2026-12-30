"""Validate MELD + MaSaC annotations and auto-compute Emotion_Shift.

Rules (per approved schema):
  - Emotion:       anger, disgust, fear, joy, neutral, sadness, surprise
  - Sentiment:     positive, negative, neutral
  - Sarcasm:       0 or 1
  - Emotion_Shift: 1 if the speaker's Emotion differs from their previous
                   utterance in the same (Movie_ID, Dialogue_ID), else 0.
                   Left blank if Speaker or Emotion is blank.

Usage:
  python scripts/03_compute_emotion_shift.py
  python scripts/03_compute_emotion_shift.py --input metadata/dataset_metadata.csv --dry-run
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "metadata" / "dataset_metadata.csv"

VALID_EMOTIONS = {"anger", "disgust", "fear", "joy", "neutral", "sadness", "surprise"}
VALID_SENTIMENTS = {"positive", "negative", "neutral"}
VALID_BINARY = {"0", "1"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate labels and compute Emotion_Shift")
    parser.add_argument("--input", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--output", type=Path, default=None, help="Defaults to --input")
    parser.add_argument("--dry-run", action="store_true", help="Validate and report only")
    args = parser.parse_args()

    out_path = args.output or args.input
    with args.input.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    errors: list[str] = []
    groups: dict[tuple[str, int], list[dict]] = defaultdict(list)

    for row in rows:
        sr = row.get("Sr_No", "?")
        emo = (row.get("Emotion") or "").strip().lower()
        sent = (row.get("Sentiment") or "").strip().lower()
        sarc = (row.get("Sarcasm") or "").strip()

        if emo:
            if emo not in VALID_EMOTIONS:
                errors.append(f"Sr_No={sr}: invalid Emotion '{emo}'")
            else:
                row["Emotion"] = emo
        if sent:
            if sent not in VALID_SENTIMENTS:
                errors.append(f"Sr_No={sr}: invalid Sentiment '{sent}'")
            else:
                row["Sentiment"] = sent
        if sarc:
            if sarc not in VALID_BINARY:
                errors.append(f"Sr_No={sr}: invalid Sarcasm '{sarc}'")
            else:
                row["Sarcasm"] = sarc

        groups[(row["Movie_ID"], int(row["Dialogue_ID"]))].append(row)

    computed = 0
    shifts = 0
    for key, dlg_rows in groups.items():
        dlg_rows.sort(key=lambda r: int(r["Utterance_ID"]))
        last_emo: dict[str, str] = {}
        for row in dlg_rows:
            spk = (row.get("Speaker") or "").strip().lower()
            emo = (row.get("Emotion") or "").strip().lower()
            if not spk or not emo or emo not in VALID_EMOTIONS:
                row["Emotion_Shift"] = ""
                continue
            if spk not in last_emo:
                shift = 0
            else:
                shift = 1 if emo != last_emo[spk] else 0
            row["Emotion_Shift"] = str(shift)
            last_emo[spk] = emo
            computed += 1
            shifts += shift

    emo_counts = Counter(r["Emotion"] for r in rows if r.get("Emotion"))
    sent_counts = Counter(r["Sentiment"] for r in rows if r.get("Sentiment"))
    sarc_counts = Counter(r["Sarcasm"] for r in rows if r.get("Sarcasm"))
    spk_filled = sum(1 for r in rows if (r.get("Speaker") or "").strip())

    print(f"Total rows:      {len(rows)}")
    print(f"Speaker filled:  {spk_filled}/{len(rows)}")
    print(f"Emotion filled:  {sum(emo_counts.values())}/{len(rows)} {dict(emo_counts)}")
    print(f"Sentiment filled:{sum(sent_counts.values())}/{len(rows)} {dict(sent_counts)}")
    print(f"Sarcasm filled:  {sum(sarc_counts.values())}/{len(rows)} {dict(sarc_counts)}")
    print(f"Emotion_Shift:   computed={computed}, shifts(1)={shifts}, no_shift(0)={computed - shifts}")

    if errors:
        print(f"\nValidation errors ({len(errors)}):")
        for e in errors[:20]:
            print(f"  - {e}")
        if len(errors) > 20:
            print(f"  ... and {len(errors) - 20} more")
        if not args.dry_run:
            print("Aborting write due to validation errors.")
        return 1

    if not args.dry_run:
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(out_path)
        print(f"Saved: {out_path}")
    else:
        print("Dry run complete (no file modified).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
