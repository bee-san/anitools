---
name: anitools-media-prep
description: Prepare anime and subtitle files with `anitools.py`. Use when Codex needs to convert MKVs to Chrome-friendly AAC, search Jimaku entries and inspect or download subtitles, pair subtitle episodes beside media episodes, sync subtitles with timed-reference or AI fallback paths, measure subtitle timing against embedded subtitle streams, retime external `.srt` files, or assemble a drag-and-drop player-ready folder. Trigger for requests about Jimaku, browser-safe anime files, subtitle syncing, or episode/subtitle cleanup.
---

# Anitools Media Prep

Use `anitools.py` as a small-command toolbox. Prefer inspectable steps over one-shot workflows, keep source media untouched, and write JSON reports only while they are still useful for resume or inspection.

## Resolve the Tool

- First look for `anitools.py` in the current workspace.
- If it is not present, use `D:\GitHub\anitools\anitools.py`.
- Confirm `ffmpeg` is on `PATH` before running `convert-chrome`, `sync-subtitles`, or `measure-offsets`.
- Prefer having `ffprobe`, `alass`, and a local Whisper backend available before doing subtitle sync; `sync-subtitles auto` is strongest when both the deterministic and AI paths are usable.
- If `alass` is installed but the current shell still cannot resolve it, prefix the command `PATH` explicitly for that run instead of assuming a user `PATH` change has propagated into the active session.
- Run `python <path-to-anitools.py> --help` or subcommand help if the installed surface may have changed.
- If `JIMAKU_API_KEY` is available, use it for Jimaku entry discovery through the API before asking the user for a manual entry URL.

## Default Workflow

1. Convert media with `convert-chrome` directly into `Player Ready` when you want a single drag-and-drop folder, or into `Chrome AAC` as an intermediate step when requested.
2. If the user did not provide a Jimaku entry id or URL, search Jimaku for the title first and select the best matching entry.
3. Inspect Jimaku with `list-jimaku --json` before downloading when the entry may contain multiple subtitle sets or messy names.
4. Download subtitles with `download-jimaku`; when running single-folder mode, write to the same `Player Ready` folder used by `convert-chrome`.
5. Pair videos and subtitles with `pair-subtitles` into the final drag-and-drop folder. In single-folder mode, set both `--video-dir` and `--subtitle-dir` to `Player Ready` and keep `--output-dir` as `Player Ready`.
6. Use `--plan` on `convert-chrome`, `download-jimaku`, `pair-subtitles`, or `assemble-player-ready` when you only want a preview; `assemble-player-ready` writes a per-anime `ANITOOLS_PLAYER_READY.txt` record plus a central JSONL log under `/Volumes/data/.media-hygiene/anitools/` after a real run.
7. Sync subtitles with `sync-subtitles`; let `auto` choose timed-reference alignment first and AI fallback second, then inspect the sync report before treating the result as final.
8. Use `measure-offsets` plus `retime-srt --offsets-json` only when the user explicitly wants a constant-shift workflow or when debugging sync quality.
9. Re-run only the failed or ambiguous step instead of restarting the whole workflow.

## Resume Strategy

- For long runs, always use `--checkpoint-json` on `convert-chrome`, `download-jimaku`, `pair-subtitles`, `sync-subtitles`, `measure-offsets`, `retime-srt`, and `assemble-player-ready`.
- Use `--plan` on the file-copying commands when you want to preview a run without writing outputs or records.
- Use `--max-items` to intentionally chunk large jobs such as long-running shows.
- Reuse the same checkpoint file when rerunning the same step so the command resumes completed items instead of starting over.
- Keep the arguments the same when reusing a checkpoint file; if the step configuration changes, start a new checkpoint file.
- For `retime-srt`, treat the checkpoint file as required for safe resume; otherwise a rerun can double-shift subtitles.
- Keep one human-readable progress log such as `media-prep-progress.md` in the working folder and append a short note after each command run.
- Treat checkpoint files, report JSON, and progress logs as temporary run artifacts unless the user explicitly wants them preserved.

## Completion Cleanup

- Once the requested media-prep run is fully complete, remove step artifacts such as `*-checkpoint.json`, report JSON like `jimaku-download.json`, `pair-report.json`, `sync-report.json`, and any temporary progress log for that run unless the user asked to keep them.
- Do not delete artifacts when the run is incomplete, when the user still plans to resume a step, or when sync/debugging results still need inspection.
- In single-folder mode, cleanup should leave the final `Player Ready` media and subtitle files intact and remove only the temporary bookkeeping files.

## Operating Rules

- Prefer single-folder mode for a single `Player Ready` result when names allow. If needed, still use `Chrome AAC` + `Japanese SRT` as explicit intermediate folders.
- Prefer searching Jimaku with the API when only a title, folder name, or release name is available; derive a clean query from the media title before asking the user for an entry id.
- When searching Jimaku, prefer entries whose movie/series flags match the source media and whose English, Romaji, or Japanese names clearly match the title.
- Prefer `list-jimaku` plus `download-jimaku --episode` or `--exact-name` over broad downloads when the Jimaku entry is ambiguous.
- If a built-in Jimaku preset misses files that `list-jimaku --json` clearly shows, switch to an explicit `--filter-regex` based on the real file names instead of forcing the preset.
- Prefer `pair-subtitles` over manual renames when episode numbers can be inferred so `sync-subtitles` can work on matching stems.
- Use `--video-episode-regex` and `--subtitle-episode-regex` when filenames are weird instead of renaming source files by hand.
- If a folder contains non-numeric OVA or special names alongside numbered episodes, pair the numbered episodes first with `--video-pattern` plus episode regex overrides, then copy unmatched specials into `Player Ready` separately and note any missing subtitle coverage.
- Prefer `--output-json` on commands that support it so later steps can inspect machine-readable artifacts.
- Prefer a matching `--checkpoint-json` file next to each machine-readable report.
- Remove those machine-readable artifacts after a successful completed run unless the user wants to keep them for audit or resume purposes.
- Use `--link-mode hardlink` only when source and destination are on the same volume and the user wants space savings.
- Keep one-file-per-episode outputs paired in the same folder when requested; otherwise keep converted media and downloaded subtitles in separate intermediate folders until pairing is correct.
- On Windows terminals, prefer redirecting `list-jimaku --json` output to a UTF-8 file or setting `PYTHONIOENCODING=utf-8` when the results may contain Japanese text.
- Prefer `sync-subtitles` over `measure-offsets` for user-facing sync work because it can use `alass` with timed text references and fall back to a local Whisper backend when only image subtitles are available.
- Do not treat a movie as unsyncable just because its Japanese subtitle track is PGS or another image format; inspect all embedded subtitle streams because a different timed text track can still be a valid reference for `alass`.
- When `sync-subtitles` writes both `.alass.srt` and `.ai.srt`, prefer the `alass` result when the reference track looks plausible and the report shows a successful deterministic sync.
- Treat AI sync as same-language Japanese subtitle alignment in v1; do not assume translated subtitle retiming will be good enough.
- If sync succeeds only via AI and the report shows weak confidence on most files, treat the result as best-effort, preserve the variants, and tell the user to spot-check a few episodes before trusting the whole season.

## Jimaku Search

- Use the Jimaku API search endpoint when `JIMAKU_API_KEY` is available: `GET https://jimaku.cc/api/entries/search?anime=true&query=<query>` with the `Authorization` header set to that key.
- Prefer a query built from the folder or file title with release tags, codec tags, and bracketed group names removed.
- After choosing an entry, continue with `list-jimaku --json` or the entry files API so the actual downloadable file names are inspected before download.
- Ask the user only when search results remain ambiguous after title matching, media-type matching, and any obvious release clues.

## Decision Points

- If the user does not provide a Jimaku entry id or URL, search Jimaku first when `JIMAKU_API_KEY` is available and ask only if the search is ambiguous or no API key is configured.
- If `list-jimaku` shows multiple plausible subtitle sets, summarize the candidates and ask which one to use only if the video naming or requested release source does not make the choice clear.
- If `pair-subtitles` aborts because OVA or special filenames do not expose episode numbers, narrow the pairing run to numbered episodes and handle the specials separately instead of renaming the source files.
- If `sync-subtitles` cannot find a timed text reference, allow `auto` to fall back to AI when a local Whisper backend is available.
- If `sync-subtitles` falls back to AI because `alass` is missing, install or expose `alass` on `PATH` and rerun before concluding that the subtitle cannot be synced well.
- If the AI result has weak confidence signals in the report, such as low average similarity or many low-confidence cues, do not accept it blindly; retry with `alass` if any usable timed text reference exists, otherwise try a better Jimaku file choice.
- If `alass` fails because an extracted embedded reference subtitle is malformed, rerun with the current `anitools.py` and the same sync checkpoint before abandoning deterministic sync.
- If `sync-subtitles` still cannot produce a usable result, retry with a better Jimaku file choice or fall back to `measure-offsets` plus `retime-srt` when a constant shift is sufficient.
- If the user only wants a drag-and-drop folder and not sync, stop after `pair-subtitles`.
- If the user already has synced `.srt` files, skip `sync-subtitles`, measurement, and retime.
- If a run was interrupted, rerun the same command with the same checkpoint file before trying alternative fixes.

## Reference

- Read [references/command-recipes.md](references/command-recipes.md) for exact command patterns and the recommended flag combinations for convert, Jimaku inspection/download, pairing, timing measurement, retiming, and final folder assembly.
