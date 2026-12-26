# anitools

[![Discord](https://img.shields.io/discord/754001738184392704?logo=discord&label=Discord)](https://characterdictionary.tokyo/discord)

Small Python utilities for the exact media workflow from this thread:

- convert MKVs to browser-safe AAC audio while copying video/subtitles
- inspect Jimaku subtitle sets before downloading them
- download selected `.srt` files from Jimaku
- pair subtitle episodes to video episodes even when names are funny
- sync subtitles with timed-reference or AI fallback paths
- measure subtitle offsets against subtitle tracks already inside the MKVs
- retime external `.srt` files with backups and JSON reports
- assemble videos and subtitles into one player-ready folder

The base script only requires `ffmpeg` on `PATH`.
Advanced sync has optional dependencies:

- `ffprobe` on `PATH` for embedded subtitle inspection
- `alass` on `PATH` for timed-reference subtitle realignment
- a local Whisper backend such as `faster-whisper` or `openai-whisper` for AI fallback sync

The commands are intentionally small and composable so an AI agent can inspect, choose, and retry step by step.

## Resuming Long Runs

For long shows, use these flags on the long-running commands:

- `--checkpoint-json <file>` writes per-item completion state after each successful item
- rerun the same command with the same checkpoint file to resume
- keep the command arguments the same when reusing a checkpoint file
- `--max-items <n>` intentionally stops after `n` newly processed items so you can chunk a large run
- `--plan` previews the file moves for the file-copying commands without writing outputs or records

This is most important for:

- `convert-chrome`
- `download-jimaku`
- `pair-subtitles`
- `sync-subtitles`
- `measure-offsets`
- `retime-srt`
- `assemble-player-ready`

Example:

```powershell
python .\anitools.py pair-subtitles `
  --video-dir ".\Player Ready" `
  --subtitle-dir ".\Player Ready" `
  --output-dir ".\Player Ready" `
  --checkpoint-json ".\pair-checkpoint.json" `
  --max-items 25
```

Run the same command again later with the same checkpoint file to continue where it left off.

`assemble-player-ready` also writes a per-anime `ANITOOLS_PLAYER_READY.txt` record in the anime root and a central JSONL log under `/Volumes/data/.media-hygiene/anitools/`; use `--plan` to preview before writing anything.

## Requirements

- Python 3.10+
- `ffmpeg` on `PATH`

## Local Jimaku API key

Jimaku commands automatically load a repo-local `.env` file if present. Keep this file local; it is ignored by git.

```bash
JIMAKU_API_KEY='your-jimaku-key'
```

Existing shell environment values win over `.env`, so you can override the local file for one command by exporting `JIMAKU_API_KEY` before running `anitools.py`.

## Using From Codex

If you want Codex to point at an anime folder and do the workflow for you, open this repo in Codex and ask it to use the `anitools-media-prep` skill.

Give Codex:

- the folder containing the anime files
- optionally the Jimaku entry id or full Jimaku entry URL
- whether you want subtitle sync or just pairing

Codex should then run the small commands in order instead of one giant pipeline:

1. `convert-chrome`
2. `list-jimaku`
3. `download-jimaku`
4. `pair-subtitles`
5. `sync-subtitles`
6. `measure-offsets`
7. `retime-srt`

It should keep a single `Player Ready` output folder unless you explicitly request separate intermediate folders, plus checkpoint files and a short progress log like `media-prep-progress.md`.

Example Codex prompt for a full run:

```text
Use $anitools-media-prep on "E:\Anime\Naruto".
Convert the MKVs to Chrome-friendly AAC in "E:\Anime\Naruto\Player Ready".
Inspect Jimaku entry 9430, download the subtitles into "E:\Anime\Naruto\Player Ready",
pair subtitles beside the matching episodes in "E:\Anime\Naruto\Player Ready",
sync the subtitles with `sync-subtitles`, and keep per-step checkpoint JSON files plus a progress log.
Use chunked runs of 25 episodes so the work can resume safely if interrupted.
```

Example Codex prompt to resume later:

```text
Resume the $anitools-media-prep run in "E:\Anime\Naruto".
Reuse the existing checkpoint JSON files and continue the remaining episodes only.
Keep the same arguments as the previous run and append to media-prep-progress.md.
```

Example Codex prompt if you already have subtitles and only want cleanup plus sync:

```text
Use $anitools-media-prep on "E:\Anime\Naruto".
Skip Jimaku download.
Pair from "E:\Anime\Naruto\Player Ready" to "E:\Anime\Naruto\Player Ready",
run `sync-subtitles`, and keep checkpoint JSON files.
```

If you do not provide a Jimaku entry, Codex should search Jimaku first when `JIMAKU_API_KEY` is configured and only ask when the search is ambiguous or the API key is unavailable.

## File Layout

- `anitools.py`: single-file CLI
- `anki.md`: local notes for Anki / AnkiConnect helper scripts that live outside the main media-prep workflow

## Commands

### 1. Convert MKVs to Chrome-safe AAC

This keeps the first video stream, all audio streams, all subtitle streams, chapters, and font attachments, then re-encodes audio to AAC.

```powershell
python .\anitools.py convert-chrome `
  --input-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER" `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\convert-checkpoint.json" `
  --overwrite
```

Notes:

- It intentionally maps only `0:v:0`, which avoids broken extra attached-picture video streams.
- It maps `0:t?`, so embedded font attachments are preserved.

### 2. Inspect Jimaku Before Downloading

This is useful when the Jimaku file names are messy and you want an agent to choose what to download.

```powershell
python .\anitools.py list-jimaku `
  --entry 9430 `
  --json
```

You can optionally narrow the list:

```powershell
python .\anitools.py list-jimaku `
  --entry 9430 `
  --preset webrip-netflix-ja-cc `
  --json
```

### 3. Download Japanese SRTs from Jimaku

Default preset is the `WEBRip.Netflix.ja[cc]` style we used here.

```powershell
python .\anitools.py download-jimaku `
  --entry 9430 `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --overwrite
```

Useful AI-friendly flags:

- `--episode 1 --episode 2` to download only specific episode numbers
- `--exact-name "Summer.Pockets.S01E01....srt"` to force an exact Jimaku file
- `--checkpoint-json ".\download-checkpoint.json"` to make downloads resumable
- `--max-items 50` to stop cleanly after a chunk
- `--output-json ".\jimaku-download.json"` to write a machine-readable report
- `--subtitle-episode-regex` if the Jimaku names need a custom episode extractor

Built-in presets:

- `webrip-netflix-ja-cc`
- `nanakoraws`
- `shincaps`

You can also override the built-in filter:

```powershell
python .\anitools.py download-jimaku `
  --entry https://jimaku.cc/entry/9430 `
  --filter-regex "^Summer\.Pockets\.S01E\d{2}.*\.srt$" `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready"
```

### 4. Pair Subtitles Beside Episodes

This is the AI-friendly cleanup step for "episode 1 gets subtitle 1". It renames the subtitle to the video stem in the output folder.

```powershell
python .\anitools.py pair-subtitles `
  --video-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --subtitle-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\pair-checkpoint.json" `
  --output-json ".\pair-report.json" `
  --overwrite
```

Useful flags:

- `--link-mode hardlink`
- `--video-episode-regex`
- `--subtitle-episode-regex`
- `--allow-missing-subtitles`
- `--max-items`

### 5. Sync Subtitles

This is the preferred sync step. It writes a backup into `_before_sync`, writes a strategy variant such as `.alass.srt` or `.ai.srt`, and copies the chosen winner back to the normal subtitle stem.

`auto` prefers `alass` when a usable timed text reference subtitle is available, and falls back to a local Whisper backend when it is not.

```powershell
python .\anitools.py sync-subtitles `
  --media-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\sync-checkpoint.json" `
  --output-json ".\sync-report.json"
```

Useful flags:

- `--mode auto|alass|ai|shift`
- `--reference-language eng`
- `--ai-model turbo`
- `--allow-missing-subtitles`
- `--max-items`

Notes:

- `alass` is optional and must be on `PATH` if you want timed-reference realignment.
- AI fallback currently targets same-language Japanese audio to Japanese subtitle text.
- This handles the movie case where the MKV only has Japanese PGS by falling back to Whisper when a local backend is installed.

### 6. Measure Subtitle Offsets (Optional Constant Shift)

This extracts subtitle stream `0:s:0` from each MKV, compares its cue timing to the external `.srt`, and finds the best constant shift.

```powershell
python .\anitools.py measure-offsets `
  --media-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\measure-checkpoint.json" `
  --output-json ".\offsets.json"
```

Useful flags:

- `--reference-stream 0`
- `--min-shift -2.0`
- `--max-shift 2.0`
- `--search-step 0.05`
- `--score-step 0.10`
- `--match-by-episode`
- `--video-episode-regex`
- `--subtitle-episode-regex`
- `--max-items`

### 7. Apply a Subtitle Retime

Constant shift:

```powershell
python .\anitools.py retime-srt `
  --subtitle-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\retime-checkpoint.json" `
  --shift -1.0
```

Per-file offsets from JSON:

```powershell
python .\anitools.py retime-srt `
  --subtitle-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\retime-checkpoint.json" `
  --offsets-json ".\offsets.json"
```

Notes:

- Original `.srt` files are copied into `_before_retime` by default.
- The command edits the `.srt` files in place.
- For safe resume, use `--checkpoint-json` so reruns do not double-shift already retimed files.
- `--output-json` writes the applied shifts and cue counts for automation.

### 8. Assemble a Player-Ready Folder

```powershell
python .\anitools.py assemble-player-ready `
  --video-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --subtitle-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\assemble-checkpoint.json" `
  --overwrite
```

If both directories are on the same volume, you can use hardlinks instead of copies:

```powershell
python .\anitools.py assemble-player-ready `
  --video-dir ".\video" `
  --subtitle-dir ".\subs" `
  --output-dir ".\Player Ready" `
  --link-mode hardlink
```

## Summer Pockets Workflow

This is the AI-first sequence with separate inspection and cleanup steps:
Use one `Player Ready` folder for both media and subtitles in this example unless you intentionally want split intermediates.

```powershell
python .\anitools.py convert-chrome `
  --input-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER" `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\convert-checkpoint.json" `
  --overwrite

python .\anitools.py list-jimaku `
  --entry 9430 `
  --preset webrip-netflix-ja-cc `
  --json > ".\jimaku-files.json"

python .\anitools.py download-jimaku `
  --entry 9430 `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\download-checkpoint.json" `
  --output-json ".\jimaku-download.json" `
  --overwrite

python .\anitools.py pair-subtitles `
  --video-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --subtitle-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --output-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\pair-checkpoint.json" `
  --output-json ".\pair-report.json" `
  --overwrite

python .\anitools.py sync-subtitles `
  --media-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\sync-checkpoint.json" `
  --output-json ".\sync-report.json"

# Optional manual constant-shift follow-up if you still need it:
python .\anitools.py measure-offsets `
  --media-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\measure-checkpoint.json" `
  --output-json ".\offsets.json"

python .\anitools.py retime-srt `
  --subtitle-dir "E:\Summer Pockets S01 1080p WEBRip DD+ x265-EMBER\Player Ready" `
  --checkpoint-json ".\retime-checkpoint.json" `
  --offsets-json ".\offsets.json"
```

## Senpai Single-Folder Run

```bash
ROOT="$HOME/data/Senpai.Is.an.Otokonoko.S01.1080p.BluRay.10-Bit.FLAC2.0.x265-YURASUKA"

python ./anitools.py convert-chrome \
  --input-dir "$ROOT" \
  --output-dir "$ROOT/Player Ready" \
  --checkpoint-json "$ROOT/convert-checkpoint.json" \
  --overwrite

python ./anitools.py list-jimaku \
  --entry 5975 \
  --json > "$ROOT/jimaku-files.json"

python ./anitools.py download-jimaku \
  --entry 5975 \
  --output-dir "$ROOT/Player Ready" \
  --preset webrip-netflix-ja-cc \
  --checkpoint-json "$ROOT/download-checkpoint.json" \
  --output-json "$ROOT/jimaku-download.json" \
  --overwrite

python ./anitools.py pair-subtitles \
  --video-dir "$ROOT/Player Ready" \
  --subtitle-dir "$ROOT/Player Ready" \
  --output-dir "$ROOT/Player Ready" \
  --checkpoint-json "$ROOT/pair-checkpoint.json" \
  --output-json "$ROOT/pair-report.json" \
  --overwrite

python ./anitools.py sync-subtitles \
  --media-dir "$ROOT/Player Ready" \
  --checkpoint-json "$ROOT/sync-checkpoint.json" \
  --output-json "$ROOT/sync-report.json"
```

## Limitations

- `convert-chrome` is tuned for the browser-safe MKV case, not full transcoding to H.264 MP4.
- `download-jimaku` relies on the file list being present in the entry HTML.
- `sync-subtitles --mode ai` requires a locally installed Whisper backend and is currently scoped to same-language Japanese subtitle sync.
- episode matching is heuristic unless you provide explicit `--*-episode-regex` overrides
