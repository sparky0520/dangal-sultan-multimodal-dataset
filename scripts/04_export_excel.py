"""Export metadata CSV to a formatted Excel workbook (.xlsx) with dropdowns.

Creates sheets:
  - All_Data     (full 15-column approved schema with dropdown validations)
  - M1_Dangal    (Dangal rows only)
  - M2_Sultan    (Sultan rows only)
  - Schema_Guide (column definitions, allowed values, and sync/QA summary)

Requires openpyxl: pip install openpyxl
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "metadata" / "dataset_metadata.csv"
DEFAULT_XLSX = ROOT / "metadata" / "dataset_metadata.xlsx"
REPORT_JSON = ROOT / "metadata" / "cleaning_report.json"

COL_WIDTHS = {
    "Sr_No": 8,
    "Movie_ID": 13,
    "Dialogue_ID": 12,
    "Utterance_ID": 13,
    "Speaker": 18,
    "Text_HI": 42,
    "Text_EN": 42,
    "Text_TA": 42,
    "Emotion": 14,
    "Sentiment": 14,
    "Emotion_Shift": 14,
    "Sarcasm": 10,
    "Start_Time": 15,
    "End_Time": 15,
    "Clip_Filename": 22,
}

SCHEMA_GUIDE = [
    ("Sr_No", "Integer (0, 1, 2...)", "Global unique index (MELD standard)"),
    ("Movie_ID", "M1_Dangal / M2_Sultan", "Source film identifier"),
    ("Dialogue_ID", "Integer (0, 1, 2...)", "Groups continuous scene/conversation (6s gap)"),
    ("Utterance_ID", "Integer (0, 1, 2...)", "Sequential index within a dialogue"),
    ("Speaker", "Character name", "Fill manually while reviewing clips"),
    ("Text_HI", "Devanagari string", "Hindi subtitle (note: review/Whisper recommended)"),
    ("Text_EN", "English string", "English subtitle (cleaned)"),
    ("Text_TA", "Tamil string", "Tamil subtitle (note: machine-translated)"),
    ("Emotion", "anger, disgust, fear, joy, neutral, sadness, surprise", "Exact 7 MELD classes"),
    ("Sentiment", "positive, negative, neutral", "Exact 3 MELD classes"),
    ("Emotion_Shift", "0 or 1", "Auto-computed by scripts/03_compute_emotion_shift.py"),
    ("Sarcasm", "0 or 1", "MaSaC standard binary tag"),
    ("Start_Time", "hh:mm:ss,ms", "Video-calibrated start timestamp"),
    ("End_Time", "hh:mm:ss,ms", "Video-calibrated end timestamp"),
    ("Clip_Filename", "M{1|2}_diaX_uttY.mp4", "Matches clips/<Movie_ID>/ file (±0.3s padding)"),
]


def populate_sheet(ws, columns: list[str], rows: list[dict]) -> None:
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    wrap_align = Alignment(wrap_text=True, vertical="top")
    top_align = Alignment(vertical="top")

    ws.append(columns)
    for col_idx, col_name in enumerate(columns, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = COL_WIDTHS.get(col_name, 16)

    for row_data in rows:
        ws.append([
            int(row_data[c]) if c in ("Sr_No", "Dialogue_ID", "Utterance_ID") else row_data.get(c, "")
            for c in columns
        ])

    max_row = len(rows) + 1
    for c_idx, c_name in enumerate(columns, 1):
        align = wrap_align if c_name in ("Text_HI", "Text_EN", "Text_TA") else top_align
        for r_idx in range(2, max_row + 1):
            ws.cell(row=r_idx, column=c_idx).alignment = align

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max_row}"

    if max_row >= 2:
        validations = {
            "Emotion": '"anger,disgust,fear,joy,neutral,sadness,surprise"',
            "Sentiment": '"positive,negative,neutral"',
            "Emotion_Shift": '"0,1"',
            "Sarcasm": '"0,1"',
        }
        for col_name, formula in validations.items():
            if col_name in columns:
                letter = get_column_letter(columns.index(col_name) + 1)
                dv = DataValidation(type="list", formula1=formula, allow_blank=True)
                dv.error = f"Allowed values for {col_name}: {formula.strip(chr(34))}"
                dv.errorTitle = f"Invalid {col_name}"
                ws.add_data_validation(dv)
                dv.add(f"{letter}2:{letter}{max_row}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export metadata CSV to formatted Excel workbook")
    parser.add_argument("--input", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--output", type=Path, default=DEFAULT_XLSX)
    args = parser.parse_args()

    with args.input.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        columns = list(reader.fieldnames or [])
        rows = list(reader)

    wb = Workbook()
    ws_all = wb.active
    ws_all.title = "All_Data"
    populate_sheet(ws_all, columns, rows)

    ws_m1 = wb.create_sheet("M1_Dangal")
    populate_sheet(ws_m1, columns, [r for r in rows if r["Movie_ID"] == "M1_Dangal"])

    ws_m2 = wb.create_sheet("M2_Sultan")
    populate_sheet(ws_m2, columns, [r for r in rows if r["Movie_ID"] == "M2_Sultan"])

    ws_guide = wb.create_sheet("Schema_Guide")
    ws_guide.append(["Column", "Allowed Values / Format", "Notes"])
    hdr_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)
    for c_idx, width in enumerate([20, 44, 52], 1):
        cell = ws_guide.cell(row=1, column=c_idx)
        cell.fill = hdr_fill
        cell.font = hdr_font
        ws_guide.column_dimensions[get_column_letter(c_idx)].width = width
    for entry in SCHEMA_GUIDE:
        ws_guide.append(list(entry))

    if REPORT_JSON.exists():
        rep = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
        ws_guide.append([])
        ws_guide.append(["Pipeline Summary", "", ""])
        ws_guide.cell(row=ws_guide.max_row, column=1).font = Font(bold=True)
        ws_guide.append(["Total utterances", rep.get("total_utterances", ""), ""])
        ws_guide.append(["Total dialogues", rep.get("total_dialogues", ""), f"Gap threshold: {rep.get('dialogue_gap_sec', 6.0)}s"])
        for m in rep.get("movies", []):
            ws_guide.append([
                m["movie_id"],
                f"kept={m['kept_utterances']}, dialogues={m['dialogues']}",
                f"promo_dropped={m['skipped_promo_count']}, excluded={m['skipped_excluded_count']}, repaired_ends={m['repaired_ends_count']}",
            ])

    wb.save(args.output)
    print(f"Exported Excel workbook: {args.output} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
