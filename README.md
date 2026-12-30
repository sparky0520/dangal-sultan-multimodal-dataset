# Dangal + Sultan Multilingual Multimodal Dataset Pipeline

MELD + MaSaC-compliant dataset preparation pipeline for **M1_Dangal** and **M2_Sultan**, based on the approved 15-column schema.

## Folder Structure

- `scripts/01_build_metadata.py` — Cleans raw SRTs, calibrates timestamps to the actual local video files, groups utterances into `Dialogue_ID`s (6s silence gap), and outputs metadata CSVs + synced SRTs.
- `scripts/02_slice_clips.py` — Resume-safe parallel ffmpeg wrapper to slice `.mp4` (and optional 16 kHz mono `.wav`) utterance clips with `±0.3s` padding.
- `scripts/03_compute_emotion_shift.py` — Validates `Emotion`, `Sentiment`, and `Sarcasm` labels and auto-computes `Emotion_Shift` per `(Movie_ID, Dialogue_ID)`.
- `scripts/04_export_excel.py` — Exports `metadata/dataset_metadata.xlsx` with dropdown validations, frozen headers, per-movie tabs, and a `Schema_Guide` tab.
- `scripts/05_package_submission.py` — Packages deliverables (`README.md`, `metadata/`, `synced_srt/`, `scripts/`, and `clips/`) into a zip archive for sharing (excludes raw movies, `.git/`, and private chats).
- `synced_srt/` — Video-synced, cleaned EN/HI/TA `.srt` files.
- `metadata/` — `dataset_metadata.csv` (UTF-8 with BOM for Excel Devanagari/Tamil rendering), per-movie CSVs, `qa_audit.csv`, and `cleaning_report.json`.
- `clips/` — Generated utterance clips (gitignored).

Raw `.mkv`/`.mp4` video files and generated `clips/` are excluded via `.gitignore`.

## Important Sync & Data Quality Findings

1. **Subtitle sync offsets (calibrated to local video files):**
   - **M1_Dangal (`DesiPDvD` mkv vs `Bluray-1080p` SRT):**
     - Act 1 (cues 2–957): `t_vid = 1.00036 * t_srt + 76.26`
     - Cues 958–990 (33 cues) are **missing from the DesiPDvD rip** at the `INTERMISSION` card (which fades back in at `01:16:47.061`) and are excluded (logged in `metadata/cleaning_report.json`).
     - Act 2 (cues 991–1953): `t_vid = 1.00036 * t_srt - 51.20`
     - Verified visually against the burned-in English subtitles across both acts (03m–155m, `±0.1–0.3s` accuracy).
   - **M2_Sultan (`720p BluRay` mp4 vs fan SRT):**
     - Constant `+4.8s` offset (`t_vid = t_srt + 4.8`), verified visually on the opening quote card and by audio-energy cross-correlation across 01m, 30m, 60m, 95m, and 130m windows.
2. **Corrupted timestamps repaired:**
   - Sultan SRT contained 12 mangled end-timestamps (e.g., `14:13:26,000` or `< start_time`). These were capped to `min(next_start - 0.1s, start + 3.5s)` and logged in `metadata/qa_audit.csv` and `metadata/cleaning_report.json`.
3. **Watermark/credit cues removed:**
   - Uploader/translator promo lines (`bozxphd`, `Burg Beacon`, `Bollywoodiha`, `Balyvvdyha`, etc.) were filtered out.
4. **Translation quality caveat (review before publication):**
   - All HI and TA `.srt` files have byte-identical timestamps to the EN `.srt` and literally translated uploader credits (and e.g., Sultan's `"struggle that lies"` → `"जो झूठ है"` / `"பொய்யான"`). They are machine-translated from the English subtitles, **not** native Hindi transcripts or official Tamil subs. Consider running Whisper on the sliced Hindi `.wav` clips to get accurate native `Text_HI` (and optionally IndicTrans2/LLM verification for `Text_TA` / `Text_EN`).

## Schema (15 Approved Columns)

`Sr_No`, `Movie_ID`, `Dialogue_ID`, `Utterance_ID`, `Speaker`, `Text_HI`, `Text_EN`, `Text_TA`, `Emotion`, `Sentiment`, `Emotion_Shift`, `Sarcasm`, `Start_Time`, `End_Time`, `Clip_Filename`

- `Emotion`: `anger`, `disgust`, `fear`, `joy`, `neutral`, `sadness`, `surprise` (MELD 7 classes)
- `Sentiment`: `positive`, `negative`, `neutral` (MELD 3 classes)
- `Emotion_Shift`: `0` or `1` (computed after `Speaker` and `Emotion` are filled)
- `Sarcasm`: `0` or `1` (MaSaC binary tag)

## Usage

```powershell
# 1. Build/rebuild metadata CSVs and synced SRTs
python scripts/01_build_metadata.py

# 2. Smoke test: slice 5 clips per movie (frame-accurate .mp4 + 16kHz mono .wav)
python scripts/02_slice_clips.py --limit 5 --wav

# 3. Full extraction (resume-safe; re-run anytime to continue)
python scripts/02_slice_clips.py --mode accurate --wav --workers 6
# Or faster stream-copy mode (may have minor keyframe drift):
python scripts/02_slice_clips.py --mode copy --wav --workers 6

# 4. Export formatted Excel workbook with dropdown validations
python scripts/04_export_excel.py

# 5. After annotating Speaker & Emotion, validate and compute Emotion_Shift
python scripts/03_compute_emotion_shift.py

# 6. Package final submission zip for your professor
python scripts/05_package_submission.py
# Or lightweight metadata-only zip (no clips):
python scripts/05_package_submission.py --no-clips --output Dangal_Sultan_Metadata_Only.zip
```
