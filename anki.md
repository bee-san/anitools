# Anki Notes For Future Agents

This file documents Anki and AnkiConnect knowledge learned while helping with desktop note cleanup. It is intentionally separate from the media-prep CLI because this workflow is outside the main repo scope.

## When The User Wants A One-Off Cleanup In Desktop Anki

Prefer Anki's built-in Browser tools over writing code.

For the specific cleanup requested here:

- Goal: remove the literal prefix `Token Mode` from the `Sentence` field only.
- Constraint: do not touch the furigana field.
- User note type context: `kiku` / `Kiku` note type in desktop Anki.

Recommended workflow in Anki Desktop:

1. Open `Browse`.
2. Search for the target notes. Start with:
   - `note:kiku Sentence:re:^Token Mode`
   - If the note type name contains spaces or different casing, use the exact note type name, for example `note:"Kiku"`.
3. Select the matching notes.
4. Open `Notes` -> `Find and Replace`.
5. Set the target field to `Sentence`.
6. Find pattern:
   - `^Token Mode\s*`
7. Replace with:
   - empty string
8. Enable `Regular expression`.
9. Keep `selected notes only` enabled unless the user explicitly wants a wider change.

Why this is the preferred fix:

- It updates only the chosen field.
- It does not require add-ons or scripts.
- It leaves any furigana field untouched because the replacement is scoped to `Sentence`.

## Anki Search And Replacement Notes

- Field-limited search is supported in Anki Browser searches.
- Regex search uses the `re:` prefix.
- Regex can be limited to a specific field, which is important when only one field should be changed.
- Find and Replace in the Browser can also be scoped to a specific field and to selected notes only.

Practical example used for this task:

- Search: `note:kiku Sentence:re:^Token Mode`
- Replace in field `Sentence`: `^Token Mode\s*` -> ``

Follow-up caveat discovered later:

- `SentenceFurigana` may still contain `Token Mode` even after `Sentence` is clean.
- In this setup, `SentenceFurigana` stored tokenized HTML like `<span class="term">Token Mode</span>...` or `<span class="term">Token Mode莉</span>...`.
- That means a plain Browser regex like `^Token Mode` will miss those cases.
- For scripted cleanup, inspect the raw field HTML and strip only a leading `Token Mode` inside the first `<span class="term">...</span>` wrapper, then verify the remaining match count is zero.

## When To Use AnkiConnect Instead

Use AnkiConnect only if the user wants automation, batch updates from code, or repeatable scripted cleanup.

Working assumptions:

- Anki Desktop must be open.
- The AnkiConnect add-on must be installed and functioning.
- In practice, AnkiConnect is commonly reached at `http://127.0.0.1:8765/` or `http://localhost:8765/`.

Useful action flow for scripted field cleanup:

1. `findNotes` to get note IDs from an Anki query.
2. `notesInfo` to inspect the actual note type and field names before editing.
3. `updateNoteFields` to update only the intended fields on the matching note IDs.
4. `addTags` to tag matching notes.

Important behavioral notes:

- `updateNoteFields` is for note fields, not tags.
- If tags also need updating, plan on separate tag operations such as `addTags` or `removeTags`.
- There are reports of `updateNoteFields` returning a null error/result shape while the intended change does not land, so verify edits with a follow-up read such as `notesInfo`.
- On this desktop AnkiConnect setup, `addTags` accepted a JSON list of note IDs. Passing a comma-separated string produced a type error.

Practical rule:

- For a field-only text cleanup like removing `Token Mode` from `Sentence`, a Browser regex replace is simpler and lower-risk than writing an AnkiConnect script.

## Scripted NSFW Tagging For Kiku

This repo now contains a helper script for sentence-level NSFW tagging:

- `scripts/anki_kiku_nsfw.py`

What it does:

- queries only unreviewed Kiku notes by default with `note:Kiku -tag:NSFW -tag:SFW`
- reads the `Sentence` field from each note
- reads the `Picture` field and, by default, uploads that image to Codex alongside the note text when using the Codex backend
- strips HTML, normalizes whitespace, and normalizes text with Unicode NFKC
- by default, sends every note's `Sentence` text plus its `Picture` image to Codex CLI using the `gpt-5.3-codex-spark` model
- if Spark is quota- or rate-limited, the script now automatically falls back to `gpt-5.4-mini`
- if Spark is quota-blocked during a run, the script now marks it unavailable until the reported retry time instead of retrying it for every later batch
- does not cache prior decisions; every run reclassifies every note again
- can resume interrupted long runs with `--checkpoint-json`
- keeps the old regex classifier as an explicit fallback backend only
- writes an optional JSON report
- adds the `NSFW` tag to notes that classify as lewd
- adds the `SFW` tag to notes that classify as not lewd
- leaves already-reviewed notes alone, so future runs only revisit notes with neither tag
- when run with `--apply`, it now force-syncs through AnkiConnect afterward by default

Important limitation:

- The default classifier is now multimodal, not sentence-only.
- It uses the note text plus the Kiku `Picture` image when one is present, so it can catch visual fanservice or explicit imagery that the sentence alone misses.
- It still cannot infer context that is absent from both the sentence and the attached picture.
- It is still biased toward work safety: if a line itself plausibly reads as erotic, fanservice-heavy, or awkward to flash on screen in front of a boss, the prompt prefers tagging it.

Current backend shape:

- default backend: `codex`
  - batches note text through Codex CLI and attaches `Picture` images by default
  - prefers `gpt-5.3-codex-spark`
  - automatically falls back to other configured models if the preferred model is usage-limited
  - now skips re-trying a rate-limited model until its reported reset time
  - asks for strict structured JSON output per sentence
  - defaults `--codex-image-field` to `Picture`
  - can disable image uploads explicitly with `--no-codex-images`
  - now uses a smaller default Codex batch size than before because image uploads materially increase request size
  - now uses a higher default timeout than before because image-heavy batches can run materially longer
  - judges against a work-safety standard, not just strict pornography
  - explicitly tells the model not to misclassify ordinary profanity, travel, clothing, or accidental substring overlaps as NSFW
- fallback backend: `regex`
  - keeps the large paranoid regex classifier for offline use, comparison, or emergency fallback
  - still intentionally over-matches and can produce false positives
  - useful when Codex CLI is unavailable, but no longer the preferred path

Current intent:

- This is no longer just a "porn detector".
- It is closer to a "do not unexpectedly surface this in front of other people" filter.
- The preferred implementation is now "high-recall multimodal scanning plus LLM judgment", not "regex only".
- The regex backend remains because it is useful as a fallback, but future agents should prefer the Codex backend first.

Windows Codex CLI note:

- On this Windows machine, Python subprocess calls should use `codex.cmd`, not the Windows Apps `codex.exe` alias.
- The Windows Apps `codex.exe` path raised `PermissionError: [WinError 5] Access is denied` when called from Python.
- Interactive PowerShell use of `codex` is fine; the special handling is only needed for scripted subprocess invocation.

Operational note:

- If Anki or AnkiConnect is not running, the script now returns a clear JSON error instead of a long Python traceback.
- If Codex CLI is unavailable or not logged in, the script will also fail with a clear runtime error.
- If the preferred Codex model is rate-limited, the script will automatically try the configured fallback model list.
- With the default Codex settings, the script now exports both note text and Kiku `Picture` images to Codex for classification.
- For long runs, `--checkpoint-json` now stores per-note classifications so the job can resume after interruption.
- On a successful `--apply` run, the script removes its checkpoint file after tagging and sync finish cleanly.
- After `--apply`, the script calls the AnkiConnect `sync` action by default.
- To skip that behavior explicitly, use `--no-sync-after-apply`.

Example usage:

- dry run with report:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --report-json .\tmp\anki_kiku_nsfw_report.json`
- dry run with resume support for a large job:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --checkpoint-json .\tmp\anki_kiku_nsfw_checkpoint.json --report-json .\tmp\anki_kiku_nsfw_report.json`
- apply tags:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --report-json .\tmp\anki_kiku_nsfw_report.json --apply`
- apply tags but force text-only Codex classification:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --no-codex-images --report-json .\tmp\anki_kiku_nsfw_report_text_only.json --apply`
- apply tags with an explicit fallback model override:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --codex-fallback-model gpt-5.4-mini --report-json .\tmp\anki_kiku_nsfw_report.json --apply`
- apply tags without forcing sync:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --report-json .\tmp\anki_kiku_nsfw_report.json --apply --no-sync-after-apply`
- force the old regex backend instead:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --backend regex --report-json .\tmp\anki_kiku_nsfw_report_regex.json`

## User systemd timer

This repo now also includes a user-level systemd wrapper and timer for the NSFW tagging pass:

- `scripts/run_anki_kiku_nsfw_daily.sh`
- `systemd/user/anitools-anki-kiku-nsfw.service`
- `systemd/user/anitools-anki-kiku-nsfw.timer`

What the daily wrapper does:

- runs `scripts/anki_kiku_nsfw.py --apply`
- with the current default script behavior, uploads note text plus Kiku `Picture` images to Codex for classification
- writes a resumable checkpoint to `$XDG_STATE_HOME/anitools/anki-kiku-nsfw/checkpoint.json` while the run is in progress
- writes the latest JSON report to `$XDG_STATE_HOME/anitools/anki-kiku-nsfw/latest-report.json`
  - if `XDG_STATE_HOME` is unset, it falls back to `~/.local/state/anitools/anki-kiku-nsfw/latest-report.json`
- defaults the Anki query to `note:Kiku -tag:NSFW -tag:SFW` so already-reviewed notes are not fetched and reclassified
- treats `AnkiConnect unavailable ...` as a skipped run for systemd purposes instead of a hard unit failure

Optional overrides:

- The service reads `~/.config/anitools/anki-kiku-nsfw.env` if it exists.
- Supported environment overrides are:
  - `ANKI_KIKU_NSFW_QUERY`
  - `ANKI_KIKU_NSFW_CHECKPOINT_JSON`
  - `ANKI_KIKU_NSFW_STATE_DIR`
  - `ANKI_KIKU_NSFW_REPORT_JSON`
  - `PATH`

Typical installation flow on Linux:

- copy or symlink the unit files into `~/.config/systemd/user/`
- run `systemctl --user daemon-reload`
- run `systemctl --user enable --now anitools-anki-kiku-nsfw.timer`

Useful checks:

- `systemctl --user status anitools-anki-kiku-nsfw.timer`
- `systemctl --user list-timers anitools-anki-kiku-nsfw.timer`
- `journalctl --user -u anitools-anki-kiku-nsfw.service -n 100 --no-pager`

## Scripted ExpressionFurigana fix

Kiku's installation docs expect the `ExpressionFurigana` field to be filled from Yomitan's `{furigana-plain}` value, not ruby HTML markup.

Relevant source:

- Kiku installation docs: https://kiku-docs.vercel.app/installation.html
  - `ExpressionFurigana` should be mapped to `{furigana-plain}`

This repo now contains a helper script to fix already-mined notes that still have ruby tags in `ExpressionFurigana`:

- `scripts/anki_kiku_furigana_plain.py`

What it does:

- queries `note:Kiku` through AnkiConnect by default
- reads the `ExpressionFurigana` field
- looks for notes whose field still contains `<ruby ...>...</ruby>`
- rewrites ruby markup like `<ruby>危<rt>あぶ</rt></ruby>なっかしい` into `危[あぶ]なっかしい`
- updates only notes whose converted plain form differs from the stored field
- when run with `--apply`, it force-syncs through AnkiConnect afterward by default

Example usage:

- dry run with report:
  - `python -X utf8 .\scripts\anki_kiku_furigana_plain.py --report-json .\tmp\anki_kiku_furigana_plain_report.json`
- apply field updates:
  - `python -X utf8 .\scripts\anki_kiku_furigana_plain.py --report-json .\tmp\anki_kiku_furigana_plain_report.json --apply`
- apply field updates without forcing sync:
  - `python -X utf8 .\scripts\anki_kiku_furigana_plain.py --report-json .\tmp\anki_kiku_furigana_plain_report.json --apply --no-sync-after-apply`

This repo also includes a user-level systemd wrapper and timer for the daily field fix:

- `scripts/run_anki_kiku_furigana_plain_daily.sh`
- `systemd/user/anitools-anki-kiku-furigana-plain.service`
- `systemd/user/anitools-anki-kiku-furigana-plain.timer`

What the daily wrapper does:

- runs `scripts/anki_kiku_furigana_plain.py --apply`
- writes the latest JSON report to `$XDG_STATE_HOME/anitools/anki-kiku-furigana-plain/latest-report.json`
  - if `XDG_STATE_HOME` is unset, it falls back to `~/.local/state/anitools/anki-kiku-furigana-plain/latest-report.json`
- defaults the Anki query to `note:Kiku`
- treats `AnkiConnect unavailable ...` as a skipped run for systemd purposes instead of a hard unit failure

Optional overrides:

- The service reads `~/.config/anitools/anki-kiku-furigana-plain.env` if it exists.
- Supported environment overrides are:
  - `ANKI_KIKU_FURIGANA_PLAIN_QUERY`
  - `ANKI_KIKU_FURIGANA_PLAIN_STATE_DIR`
  - `ANKI_KIKU_FURIGANA_PLAIN_REPORT_JSON`
  - `PATH`

## Scripted Token Mode And Broken Media Cleanup

This repo now contains a helper script for the narrower Kiku cleanup pass the user asked for:

- `scripts/anki_kiku_field_lint.py`

What it does:

- queries `note:Kiku` through AnkiConnect by default
- reports notes with empty fields
- reports notes whose `Sentence` field still starts with `Token Mode`
- reports notes with broken local media references found in field HTML or `[sound:...]` markup
- when run with `--apply`, strips the leading `Token Mode` prefix from `Sentence`
- when run with `--apply`, deletes notes that contain broken media references
- intentionally does not rewrite or lint furigana fields during this pass
- force-syncs through AnkiConnect after apply by default

Important behavior:

- `Token Mode` cleanup is currently scoped to the `Sentence` field only.
- Notes flagged for broken media are deleted, not repaired in place.
- A note with broken media is excluded from the `Token Mode` update list because it is going to be deleted anyway.
- Broken media detection currently looks for local `<img src="...">` and `[sound:...]` references.
- Remote URLs and `data:` image sources are ignored.

Example usage:

- dry run with report:
  - `python -X utf8 .\scripts\anki_kiku_field_lint.py --report-json .\tmp\anki_kiku_field_lint_report.json`
- apply both actions:
  - `python -X utf8 .\scripts\anki_kiku_field_lint.py --report-json .\tmp\anki_kiku_field_lint_report.json --apply`
- apply without forcing sync:
  - `python -X utf8 .\scripts\anki_kiku_field_lint.py --report-json .\tmp\anki_kiku_field_lint_report.json --apply --no-sync-after-apply`

## Code Files In This Repo

Code files created for Anki work:

- `scripts/anki_kiku_field_lint.py`
- `scripts/anki_kiku_nsfw.py`

If future work requires scripted Anki cleanup, add a small, inspectable utility rather than a large workflow wrapper, and record:

- required AnkiConnect endpoint assumptions
- exact note type and field names
- sample query used with `findNotes`
- verification step after `updateNoteFields`

## Sources

- Anki Manual, Browsing / Find and Replace: https://docs.ankiweb.net/browsing.html
- Anki Manual, Searching / field and regex search: https://docs.ankiweb.net/searching.html
- Archived AnkiConnect repository landing page: https://github.com/FooSoft/anki-connect
- AnkiConnect issue noting tags are separate from `updateNoteFields`: https://github.com/FooSoft/anki-connect/issues/183
- AnkiConnect issue reporting `updateNoteFields` can appear to succeed without changing data: https://github.com/FooSoft/anki-connect/issues/82

## Notes On Confidence

- The Browser cleanup workflow above is directly supported by the Anki manual.
- The AnkiConnect action sequence (`findNotes` -> `notesInfo` -> `updateNoteFields`) is the standard practical pattern inferred from AnkiConnect usage and issue history, but it was not exercised locally in this repo during this task.
- The `scripts/anki_kiku_nsfw.py` workflow was exercised locally against desktop Anki on 2026-04-04.
- Earlier regex-only passes added `NSFW` tags in desktop Anki.
- The later Codex CLI backend was smoke-tested locally on representative sentences, including previous false-positive cases such as `フランス` and nonsexual `ふぁっく`.
- The Codex backend was not run across the full Kiku note set during this update because it intentionally re-sends every note sentence on every run and is materially more expensive than the regex backend.
