# Command Recipes

Use these templates with the resolved `anitools.py` path.

## Resolve placeholders

- `TOOL`: `python <path-to-anitools.py>`
- `SOURCE_DIR`: folder containing the original MKVs
- `WORK_DIR`: converted-media + subtitle output folder, typically `Player Ready`
- `FINAL_DIR`: drag-and-drop folder, typically `Player Ready` (often same as `WORK_DIR`)
- `ENTRY`: Jimaku entry id or full Jimaku entry URL
- `QUERY`: cleaned title used to search Jimaku when no entry URL is known

## Progress Files

For long jobs, keep these files in the working directory:

- one checkpoint JSON per command step, for example `convert-checkpoint.json`
- one report JSON when the command supports it
- one text log such as `media-prep-progress.md`
- reuse a checkpoint file only with the same command arguments; start a new checkpoint if the step configuration changes

These files are temporary run artifacts. After the final folder is complete and you do not need resume/debug state anymore, delete the checkpoint JSON, report JSON, and progress log for that run.

Append short log entries such as:

```text
2026-04-03 convert-chrome completed episodes 001-025, checkpoint convert-checkpoint.json
2026-04-03 pair-subtitles resumed and completed episodes 026-050, checkpoint pair-checkpoint.json
```

## Convert to Chrome-friendly MKV

```powershell
python .\anitools.py convert-chrome `
  --input-dir "<SOURCE_DIR>" `
  --output-dir "<WORK_DIR>" `
  --checkpoint-json ".\convert-checkpoint.json" `
  --overwrite
```

Chunk a large run:

```powershell
python .\anitools.py convert-chrome `
  --input-dir "<SOURCE_DIR>" `
  --output-dir "<WORK_DIR>" `
  --checkpoint-json ".\convert-checkpoint.json" `
  --max-items 25
```

## Search Jimaku for an Entry

Prefer this before asking the user for a manual Jimaku entry id when only a title or folder name is available.

PowerShell with API key from the environment:

```powershell
$headers = @{ Authorization = $env:JIMAKU_API_KEY }
$query = [uri]::EscapeDataString("<QUERY>")
Invoke-RestMethod `
  -Headers $headers `
  -Uri "https://jimaku.cc/api/entries/search?anime=true&query=$query" |
ConvertTo-Json -Depth 6
```

Selection rules:

- prefer entries whose title clearly matches the source media
- prefer `flags.movie = true` for movie files and `flags.movie = false` for episode folders
- once the right entry is found, pass its numeric `id` into `list-jimaku` or `download-jimaku`

## Inspect Jimaku Before Downloading

Prefer this before downloading when the entry may contain multiple subtitle sets.

```powershell
python .\anitools.py list-jimaku `
  --entry "<ENTRY>" `
  --json
```

Common narrowing flags:

- `--preset webrip-netflix-ja-cc`
- `--filter-regex "<regex>"`
- `--subtitle-episode-regex "<regex>"`

## Download Subtitles

Download the full filtered set:

```powershell
python .\anitools.py download-jimaku `
  --entry "<ENTRY>" `
  --output-dir "<WORK_DIR>" `
  --checkpoint-json ".\download-checkpoint.json" `
  --output-json ".\jimaku-download.json" `
  --overwrite
```

Download specific episodes:

```powershell
python .\anitools.py download-jimaku `
  --entry "<ENTRY>" `
  --output-dir "<WORK_DIR>" `
  --episode 1 `
  --episode 2 `
  --checkpoint-json ".\download-checkpoint.json" `
  --output-json ".\jimaku-download.json" `
  --overwrite
```

Force an exact Jimaku filename:

```powershell
python .\anitools.py download-jimaku `
  --entry "<ENTRY>" `
  --output-dir "<WORK_DIR>" `
  --exact-name "<exact-jimaku-file-name.srt>" `
  --overwrite
```

## Pair Subtitles Beside Episodes

This produces the drag-and-drop folder with `episode.mkv` beside `episode.srt`.

```powershell
python .\anitools.py pair-subtitles `
  --video-dir "<WORK_DIR>" `
  --subtitle-dir "<WORK_DIR>" `
  --output-dir "<WORK_DIR>" `
  --checkpoint-json ".\pair-checkpoint.json" `
  --output-json ".\pair-report.json" `
  --overwrite
```

Useful flags:

- `--link-mode hardlink`
- `--video-episode-regex "<regex>"`
- `--subtitle-episode-regex "<regex>"`
- `--allow-missing-subtitles`

## Sync Subtitles

Prefer this after pairing. It writes `_before_sync`, keeps a strategy variant such as `.alass.srt` or `.ai.srt`, and copies the chosen winner back to the normal subtitle stem.

```powershell
python .\anitools.py sync-subtitles `
  --media-dir "<FINAL_DIR>" `
  --checkpoint-json ".\sync-checkpoint.json" `
  --output-json ".\sync-report.json"
```

Useful flags:

- `--mode auto`
- `--mode alass`
- `--mode ai`
- `--mode shift`
- `--reference-language "eng"`
- `--ai-model "turbo"`
- `--allow-missing-subtitles`

Behavior notes:

- `auto` prefers `alass` when a usable timed text reference subtitle exists
- if only image subtitles such as PGS are available, `auto` can fall back to a local Whisper backend
- `shift` keeps the old constant-shift style logic but writes a `.shift.srt` variant and a sync report

## Measure Subtitle Offsets

When stems already match:

```powershell
python .\anitools.py measure-offsets `
  --media-dir "<FINAL_DIR>" `
  --checkpoint-json ".\measure-checkpoint.json" `
  --output-json ".\offsets.json"
```

When matching must be done by episode number:

```powershell
python .\anitools.py measure-offsets `
  --media-dir "<FINAL_DIR>" `
  --subtitle-dir "<FINAL_DIR>" `
  --match-by-episode `
  --checkpoint-json ".\measure-checkpoint.json" `
  --output-json ".\offsets.json"
```

Useful tuning flags:

- `--reference-stream 0`
- `--min-shift -2.0`
- `--max-shift 2.0`
- `--search-step 0.05`
- `--score-step 0.10`
- `--video-episode-regex "<regex>"`
- `--subtitle-episode-regex "<regex>"`

## Apply Subtitle Retime

Apply measured offsets:

```powershell
python .\anitools.py retime-srt `
  --subtitle-dir "<FINAL_DIR>" `
  --offsets-json ".\offsets.json" `
  --checkpoint-json ".\retime-checkpoint.json" `
  --output-json ".\retime-report.json"
```

Apply a constant shift:

```powershell
python .\anitools.py retime-srt `
  --subtitle-dir "<FINAL_DIR>" `
  --shift -1.0 `
  --checkpoint-json ".\retime-checkpoint.json" `
  --output-json ".\retime-report.json"
```

## Assemble Without Pairing Logic

Use this only when filenames already match and no episode-based cleanup is needed.

```powershell
python .\anitools.py assemble-player-ready `
  --video-dir "<WORK_DIR>" `
  --subtitle-dir "<WORK_DIR>" `
  --output-dir "<FINAL_DIR>" `
  --checkpoint-json ".\assemble-checkpoint.json" `
  --overwrite
```
