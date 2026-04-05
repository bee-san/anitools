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

- queries `note:Kiku` through AnkiConnect
- reads the `Sentence` field from each note
- strips HTML, normalizes whitespace, and normalizes text with Unicode NFKC
- by default, sends every note's `Sentence` text to Codex CLI using the `gpt-5.3-codex-spark` model
- if Spark is quota- or rate-limited, the script now automatically falls back to `gpt-5.4-mini`
- does not cache prior decisions; every run reclassifies every note again
- keeps the old regex classifier as an explicit fallback backend only
- writes an optional JSON report
- adds the `NSFW` tag only to notes that match and are not already tagged
- when run with `--apply`, it now force-syncs through AnkiConnect afterward by default

Important limitation:

- The classifier is still sentence-based, not scene-based.
- The current default is an LLM judgment on the sentence text itself, so it is much better at avoiding regex substring mistakes like `フランス` or nonsexual `ふぁっく`.
- It still cannot reliably infer off-screen context from a bland line that only becomes NSFW because of surrounding scene context.
- It is still biased toward work safety: if a line itself plausibly reads as erotic, fanservice-heavy, or awkward to flash on screen in front of a boss, the prompt prefers tagging it.

Current backend shape:

- default backend: `codex`
  - batches note sentences through Codex CLI
  - prefers `gpt-5.3-codex-spark`
  - automatically falls back to other configured models if the preferred model is usage-limited
  - asks for strict structured JSON output per sentence
  - judges against a work-safety standard, not just strict pornography
  - explicitly tells the model not to misclassify ordinary profanity, travel, clothing, or accidental substring overlaps as NSFW
- fallback backend: `regex`
  - keeps the large paranoid regex classifier for offline use, comparison, or emergency fallback
  - still intentionally over-matches and can produce false positives
  - useful when Codex CLI is unavailable, but no longer the preferred path

Current intent:

- This is no longer just a "porn detector".
- It is closer to a "do not unexpectedly surface this in front of other people" filter.
- The preferred implementation is now "high-recall scanning plus LLM judgment", not "regex only".
- The regex backend remains because it is useful as a fallback, but future agents should prefer the Codex backend first.

Windows Codex CLI note:

- On this Windows machine, Python subprocess calls should use `codex.cmd`, not the Windows Apps `codex.exe` alias.
- The Windows Apps `codex.exe` path raised `PermissionError: [WinError 5] Access is denied` when called from Python.
- Interactive PowerShell use of `codex` is fine; the special handling is only needed for scripted subprocess invocation.

Operational note:

- If Anki or AnkiConnect is not running, the script now returns a clear JSON error instead of a long Python traceback.
- If Codex CLI is unavailable or not logged in, the script will also fail with a clear runtime error.
- If the preferred Codex model is rate-limited, the script will automatically try the configured fallback model list.
- After `--apply`, the script calls the AnkiConnect `sync` action by default.
- To skip that behavior explicitly, use `--no-sync-after-apply`.

Example usage:

- dry run with report:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --report-json .\tmp\anki_kiku_nsfw_report.json`
- apply tags:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --report-json .\tmp\anki_kiku_nsfw_report.json --apply`
- apply tags with an explicit fallback model override:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --codex-fallback-model gpt-5.4-mini --report-json .\tmp\anki_kiku_nsfw_report.json --apply`
- apply tags without forcing sync:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --report-json .\tmp\anki_kiku_nsfw_report.json --apply --no-sync-after-apply`
- force the old regex backend instead:
  - `python -X utf8 .\scripts\anki_kiku_nsfw.py --backend regex --report-json .\tmp\anki_kiku_nsfw_report_regex.json`

## Code Files In This Repo

Code files created for Anki work:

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
