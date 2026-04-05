# AGENTS.md

## Purpose

This repo is an AI-friendly toolbox for prepping anime media and subtitles.
Prefer small, composable CLI commands over large end-to-end workflows.

Core user goals in this repo:

1. Convert media to Chrome-friendly playback.
2. Inspect and download subtitles from Jimaku.
3. Pair subtitles beside the correct episode files.
4. Sync subtitles robustly with timed-reference or AI fallback paths.
5. Produce a drag-and-drop folder for playback.

## Repo Shape

- `anitools.py`: main single-file CLI.
- `README.md`: user-facing command reference and workflow examples.
- `skills/anitools-media-prep/`: Codex skill for driving this workflow.

## Working Rules

- Keep commands inspectable and retryable.
- Do not replace the small-command model with one monolithic pipeline command unless explicitly asked.
- Prefer machine-readable outputs when useful. If adding or changing a command that feeds later steps, consider `--output-json`.
- Prefer resumable commands for long runs. If a step can take a long time, consider `--checkpoint-json` and `--max-items`.
- Reuse checkpoint files only with the same step configuration. If flags or inputs change, start a new checkpoint.
- Preserve source media by default. Write into separate output folders such as `Chrome AAC`, `Japanese SRT`, and `Player Ready`.
- Prefer episode-based pairing over manual rename assumptions when subtitles and media use different naming styles.
- Add regex override flags instead of baking in one naming convention when filename matching is ambiguous.

## Expected Command Surface

The current workflow is centered on these commands:

- `convert-chrome`
- `list-jimaku`
- `download-jimaku`
- `pair-subtitles`
- `sync-subtitles`
- `measure-offsets`
- `retime-srt`
- `assemble-player-ready`

If you change this surface, update `README.md` and the installed skill content under `skills/anitools-media-prep/`.

## Agent Workflow

When helping with a media-prep task, prefer this order:

1. Convert media with `convert-chrome`.
2. Inspect Jimaku with `list-jimaku --json`.
3. Download only the needed subtitles with `download-jimaku`.
4. Pair media and subtitles with `pair-subtitles`.
5. Sync subtitles with `sync-subtitles`.
6. Use `measure-offsets` plus `retime-srt` only when the user wants an explicit constant-shift workflow or when debugging sync quality.

Only skip steps that are clearly unnecessary for the user’s current files.
For large jobs, keep a checkpoint JSON per step and a short text progress log in the working folder.

## Validation

Use lightweight validation first:

- `python .\anitools.py --help`
- `python .\anitools.py <subcommand> --help`

For syntax validation, prefer an AST parse that does not need to write bytecode:

```powershell
@'
import ast
from pathlib import Path
ast.parse(Path("anitools.py").read_text(encoding="utf-8"))
print("syntax-ok")
'@ | python -
```

Use real file fixtures for pairing and retiming changes when possible.

## PowerShell Notes

- Subtitle names from Jimaku often contain square brackets such as `ja[cc]`.
- In PowerShell, use `-LiteralPath` when creating, reading, or deleting files with `[` or `]` in the name.
- Avoid assuming wildcard-safe filenames in tests or helper commands.

## Non-Goals

- Do not turn this into a full media server or library manager.
- Do not add heavyweight dependencies without a clear reason.
- Do not optimize for human-only workflows at the expense of agent inspectability.
