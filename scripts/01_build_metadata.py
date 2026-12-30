"""Build MELD + MaSaC-compliant metadata CSVs and calibrated SRTs for Dangal & Sultan.

Calibrates raw BluRay/fan SRT timestamps to the actual local video files,
filters uploader credits/promo watermarks, repairs corrupted Sultan end-times,
excludes Dangal cues missing from the DesiPDvD rip at intermission, groups
utterances into Dialogue_IDs by silence gap, and writes:
  - synced_srt/*.srt          (cleaned & video-synced EN/HI/TA subtitles)
  - metadata/dataset_metadata.csv  (exact 15-column approved schema, UTF-8-BOM)
  - metadata/M1_Dangal_metadata.csv
  - metadata/M2_Sultan_metadata.csv
  - metadata/qa_audit.csv     (raw vs synced timestamps + repair notes)
  - metadata/cleaning_report.json
"""

from __future__ import annotations

import csv
import html
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
OUT_META = ROOT / "metadata"
OUT_SRT = ROOT / "synced_srt"

TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)
TAG_RE = re.compile(r"</?\s*[a-zA-Z][^>]*>")
WS_RE = re.compile(r"\s+")

PROMO_PATTERNS = [
    re.compile(r"bozxphd", re.I),
    re.compile(r"burg\s*beacon", re.I),
    re.compile(r"bollywoodiha", re.I),
    re.compile(r"balyvvdyha", re.I),
    re.compile(r"enjoy\s+the\s+flick", re.I),
    re.compile(r"first\s+edited\s+version", re.I),
    re.compile(r"translation\s*:\s*research\s+and\s+hearing", re.I),
    re.compile(r"instagram\.com/", re.I),
    re.compile(r"opensubtitles", re.I),
]

DIALOGUE_GAP_SEC = 6.0


@dataclass
class Cue:
    orig_index: int
    start_s: float
    end_s: float
    text: str


@dataclass
class MovieConfig:
    movie_id: str
    clip_prefix: str
    video_path: Path
    srt_en: Path
    srt_hi: Path
    srt_ta: Path
    map_time: Callable[[int, float], float]
    exclude_cue_ids: set[int]
    exclude_reason: str = ""


def dangal_map_time(orig_idx: int, t_srt: float) -> float:
    """Piecewise linear map calibrated against burned-in ESubs in DesiPDvD mkv.

    Act 1 (cues 2..957):   t_vid = 1.00036 * t_srt + 76.26
    Cut (cues 958..990):   missing from DesiPDvD rip at INTERMISSION (resumes at 01:16:47.061)
    Act 2 (cues 991..1953): t_vid = 1.00036 * t_srt - 51.20
    Verified across Act 1 and Act 2 (03m..155m).
    """
    if orig_idx <= 957:
        return 1.00036 * t_srt + 76.26
    return 1.00036 * t_srt - 51.20


def sultan_map_time(orig_idx: int, t_srt: float) -> float:
    """Constant offset calibrated by audio-energy cross-correlation (+4.8s).

    Confirmed visually on the opening quote card (~00:00:42.8 vs 00:00:38.0)
    and across 01m, 30m, 60m, 95m, and 130m windows.
    """
    return t_srt + 4.8


def ts_to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def sec_to_ts(sec: float) -> str:
    sec = max(0.0, sec)
    total_ms = int(round(sec * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def clean_text(raw: str) -> str:
    txt = html.unescape(raw)
    txt = TAG_RE.sub("", txt)
    txt = WS_RE.sub(" ", txt).strip()
    return txt


def parse_srt(path: Path) -> list[Cue]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    blocks = re.split(r"\r?\n\r?\n+", raw.strip())
    cues: list[Cue] = []
    for fallback_idx, block in enumerate(blocks, 1):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        if TIME_RE.search(lines[1]):
            idx = int(lines[0]) if lines[0].isdigit() else fallback_idx
            m = TIME_RE.search(lines[1])
            text_lines = lines[2:]
        elif TIME_RE.search(lines[0]):
            idx = fallback_idx
            m = TIME_RE.search(lines[0])
            text_lines = lines[1:]
        else:
            continue
        assert m is not None
        start_s = ts_to_sec(*m.groups()[:4])
        end_s = ts_to_sec(*m.groups()[4:])
        cues.append(Cue(idx, start_s, end_s, " ".join(text_lines)))
    return cues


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


def is_promo_cue(text_en: str) -> bool:
    return any(pat.search(text_en) for pat in PROMO_PATTERNS)


def write_synced_srt(path: Path, entries: list[tuple[float, float, str]]) -> None:
    lines: list[str] = []
    for i, (s, e, text) in enumerate(entries, 1):
        lines.append(f"{i}\n{sec_to_ts(s)} --> {sec_to_ts(e)}\n{text}\n")
    path.write_text("\n".join(lines), encoding="utf-8")


def process_movie(cfg: MovieConfig, sr_start: int) -> tuple[list[dict], list[dict], dict]:
    duration = probe_duration(cfg.video_path)
    en_cues = parse_srt(cfg.srt_en)
    hi_cues = parse_srt(cfg.srt_hi)
    ta_cues = parse_srt(cfg.srt_ta)

    if not (len(en_cues) == len(hi_cues) == len(ta_cues)):
        raise ValueError(
            f"{cfg.movie_id}: cue count mismatch EN={len(en_cues)}, HI={len(hi_cues)}, TA={len(ta_cues)}"
        )

    max_ts_diff = max(
        max(abs(e.start_s - h.start_s), abs(e.start_s - t.start_s))
        for e, h, t in zip(en_cues, hi_cues, ta_cues)
    )
    if max_ts_diff > 0.05:
        raise ValueError(f"{cfg.movie_id}: unexpected timestamp mismatch ({max_ts_diff:.3f}s)")

    kept_rows: list[dict] = []
    audit_rows: list[dict] = []
    synced_en: list[tuple[float, float, str]] = []
    synced_hi: list[tuple[float, float, str]] = []
    synced_ta: list[tuple[float, float, str]] = []

    skipped_promo: list[dict] = []
    skipped_excluded: list[dict] = []
    skipped_empty: list[dict] = []
    skipped_oob: list[dict] = []
    repaired_ends: list[dict] = []

    dialogue_id = 0
    utt_id = 0
    prev_end_s: float | None = None
    sr_no = sr_start

    for k, (ce, ch, ct) in enumerate(zip(en_cues, hi_cues, ta_cues)):
        text_en = clean_text(ce.text)
        text_hi = clean_text(ch.text)
        text_ta = clean_text(ct.text)

        if ce.orig_index in cfg.exclude_cue_ids:
            skipped_excluded.append(
                {
                    "orig_cue_id": ce.orig_index,
                    "raw_start": sec_to_ts(ce.start_s),
                    "raw_end": sec_to_ts(ce.end_s),
                    "text_en": text_en,
                    "reason": cfg.exclude_reason,
                }
            )
            continue

        if is_promo_cue(text_en):
            skipped_promo.append(
                {
                    "orig_cue_id": ce.orig_index,
                    "raw_start": sec_to_ts(ce.start_s),
                    "raw_end": sec_to_ts(ce.end_s),
                    "text_en": text_en,
                }
            )
            continue

        if not text_en:
            skipped_empty.append({"orig_cue_id": ce.orig_index})
            continue

        raw_start = ce.start_s
        raw_end = ce.end_s
        note = "ok"

        # Repair corrupted SRT end-timestamps (e.g. 14:13:26,000 or < start)
        if raw_end <= raw_start or (raw_end - raw_start) > 20.0:
            nxt_start = en_cues[k + 1].start_s if k + 1 < len(en_cues) else raw_start + 3.5
            repaired_end = min(nxt_start - 0.1, raw_start + 3.5)
            if repaired_end <= raw_start + 0.3:
                repaired_end = raw_start + 1.5
            repaired_ends.append(
                {
                    "orig_cue_id": ce.orig_index,
                    "raw_start": sec_to_ts(raw_start),
                    "bad_end": sec_to_ts(raw_end),
                    "repaired_end": sec_to_ts(repaired_end),
                    "text_en": text_en,
                }
            )
            raw_end = repaired_end
            note = f"repaired_end_from_{sec_to_ts(ce.end_s)}"

        sync_start = cfg.map_time(ce.orig_index, raw_start)
        sync_end = cfg.map_time(ce.orig_index, raw_end)

        if sync_start >= duration or sync_end <= 0.0:
            skipped_oob.append(
                {
                    "orig_cue_id": ce.orig_index,
                    "sync_start": round(sync_start, 3),
                    "sync_end": round(sync_end, 3),
                    "duration": round(duration, 3),
                    "text_en": text_en,
                }
            )
            continue

        sync_start = max(0.0, sync_start)
        sync_end = min(duration, sync_end)
        if sync_end - sync_start < 0.15:
            skipped_oob.append(
                {
                    "orig_cue_id": ce.orig_index,
                    "sync_start": round(sync_start, 3),
                    "sync_end": round(sync_end, 3),
                    "reason": "too_short",
                    "text_en": text_en,
                }
            )
            continue

        if prev_end_s is not None:
            gap = sync_start - prev_end_s
            if gap > DIALOGUE_GAP_SEC:
                dialogue_id += 1
                utt_id = 0
            else:
                utt_id += 1

        clip_name = f"{cfg.clip_prefix}_dia{dialogue_id}_utt{utt_id}.mp4"
        kept_rows.append(
            {
                "Sr_No": sr_no,
                "Movie_ID": cfg.movie_id,
                "Dialogue_ID": dialogue_id,
                "Utterance_ID": utt_id,
                "Speaker": "",
                "Text_HI": text_hi,
                "Text_EN": text_en,
                "Text_TA": text_ta,
                "Emotion": "",
                "Sentiment": "",
                "Emotion_Shift": "",
                "Sarcasm": "",
                "Start_Time": sec_to_ts(sync_start),
                "End_Time": sec_to_ts(sync_end),
                "Clip_Filename": clip_name,
            }
        )
        audit_rows.append(
            {
                "Sr_No": sr_no,
                "Movie_ID": cfg.movie_id,
                "Orig_Cue_ID": ce.orig_index,
                "Raw_Start_Time": sec_to_ts(ce.start_s),
                "Raw_End_Time": sec_to_ts(ce.end_s),
                "Sync_Start_Time": sec_to_ts(sync_start),
                "Sync_End_Time": sec_to_ts(sync_end),
                "Duration_Sec": round(sync_end - sync_start, 3),
                "Note": note,
            }
        )
        synced_en.append((sync_start, sync_end, text_en))
        synced_hi.append((sync_start, sync_end, text_hi))
        synced_ta.append((sync_start, sync_end, text_ta))

        prev_end_s = max(prev_end_s or 0.0, sync_end)
        sr_no += 1

    OUT_SRT.mkdir(parents=True, exist_ok=True)
    write_synced_srt(OUT_SRT / f"{cfg.movie_id}_en_synced.srt", synced_en)
    write_synced_srt(OUT_SRT / f"{cfg.movie_id}_hi_synced.srt", synced_hi)
    write_synced_srt(OUT_SRT / f"{cfg.movie_id}_ta_synced.srt", synced_ta)

    stats = {
        "movie_id": cfg.movie_id,
        "video_file": str(cfg.video_path.relative_to(ROOT)),
        "video_duration_sec": round(duration, 3),
        "raw_cues": len(en_cues),
        "kept_utterances": len(kept_rows),
        "dialogues": dialogue_id + 1 if kept_rows else 0,
        "skipped_promo_count": len(skipped_promo),
        "skipped_promo": skipped_promo,
        "skipped_excluded_count": len(skipped_excluded),
        "skipped_excluded_reason": cfg.exclude_reason,
        "skipped_excluded_range": (
            [skipped_excluded[0]["orig_cue_id"], skipped_excluded[-1]["orig_cue_id"]]
            if skipped_excluded
            else None
        ),
        "skipped_empty_count": len(skipped_empty),
        "skipped_oob_count": len(skipped_oob),
        "skipped_oob": skipped_oob,
        "repaired_ends_count": len(repaired_ends),
        "repaired_ends": repaired_ends,
    }
    return kept_rows, audit_rows, stats


SCHEMA_COLUMNS = [
    "Sr_No",
    "Movie_ID",
    "Dialogue_ID",
    "Utterance_ID",
    "Speaker",
    "Text_HI",
    "Text_EN",
    "Text_TA",
    "Emotion",
    "Sentiment",
    "Emotion_Shift",
    "Sarcasm",
    "Start_Time",
    "End_Time",
    "Clip_Filename",
]

AUDIT_COLUMNS = [
    "Sr_No",
    "Movie_ID",
    "Orig_Cue_ID",
    "Raw_Start_Time",
    "Raw_End_Time",
    "Sync_Start_Time",
    "Sync_End_Time",
    "Duration_Sec",
    "Note",
]


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    movies = [
        MovieConfig(
            movie_id="M1_Dangal",
            clip_prefix="M1",
            video_path=ROOT
            / "Dangal (2016) x264 DesiPDvD AAC 2.0 Line-Audio ESub -DDR"
            / "Dangal (2016) x264 DesiPDvD AAC 2.0 Line-Audio ESub -DDR.mkv",
            srt_en=ROOT / "Dangal (2016) Bluray-1080p-en.srt",
            srt_hi=ROOT / "Dangal (2016) Bluray-1080p-hi.srt",
            srt_ta=ROOT / "Dangal (2016) Bluray-1080p-ta.srt",
            map_time=dangal_map_time,
            exclude_cue_ids=set(range(958, 991)),
            exclude_reason="Scene missing from DesiPDvD rip at INTERMISSION card",
        ),
        MovieConfig(
            movie_id="M2_Sultan",
            clip_prefix="M2",
            video_path=ROOT
            / "Sultan.2016.720p.BluRay.x264.Hindi.AAC-ETRG"
            / "Sultan.2016.720p.BluRay.x264.Hindi.AAC-ETRG.mp4",
            srt_en=ROOT / "Sultan.2016.English-en.srt",
            srt_hi=ROOT / "Sultan.2016.English-hi.srt",
            srt_ta=ROOT / "Sultan.2016.English-ta.srt",
            map_time=sultan_map_time,
            exclude_cue_ids=set(),
        ),
    ]

    OUT_META.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict] = []
    all_audit: list[dict] = []
    report: dict = {"dialogue_gap_sec": DIALOGUE_GAP_SEC, "movies": []}

    for cfg in movies:
        rows, audit, stats = process_movie(cfg, sr_start=len(all_rows))
        write_csv(OUT_META / f"{cfg.movie_id}_metadata.csv", SCHEMA_COLUMNS, rows)
        all_rows.extend(rows)
        all_audit.extend(audit)
        report["movies"].append(stats)
        print(
            f"[{cfg.movie_id}] kept={stats['kept_utterances']} "
            f"dialogues={stats['dialogues']} "
            f"promo_dropped={stats['skipped_promo_count']} "
            f"excluded={stats['skipped_excluded_count']} "
            f"repaired_ends={stats['repaired_ends_count']} "
            f"oob_dropped={stats['skipped_oob_count']}"
        )

    write_csv(OUT_META / "dataset_metadata.csv", SCHEMA_COLUMNS, all_rows)
    write_csv(OUT_META / "qa_audit.csv", AUDIT_COLUMNS, all_audit)
    report["total_utterances"] = len(all_rows)
    report["total_dialogues"] = sum(m["dialogues"] for m in report["movies"])
    (OUT_META / "cleaning_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"TOTAL: {report['total_utterances']} utterances across {report['total_dialogues']} dialogues")


if __name__ == "__main__":
    main()
