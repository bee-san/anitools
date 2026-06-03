import argparse
import json
import re
import urllib.error
import urllib.request
from html import unescape
from pathlib import Path
from urllib.parse import unquote


URL_DEFAULT = "http://127.0.0.1:8765"
QUERY_DEFAULT = "note:Kiku"
TOKEN_MODE_FIELD_DEFAULT = "Sentence"

BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
TAG_RE = re.compile(r"<[^>]+>")
IMG_SRC_RE = re.compile(r"""<img\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)
SOUND_RE = re.compile(r"""\[sound:([^\]]+)\]""", re.IGNORECASE)
TOKEN_MODE_PREFIX_RE = re.compile(r"^\s*Token Mode\s*", re.IGNORECASE)


def invoke(url: str, action: str, **params):
    payload = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)
    except urllib.error.URLError as exc:
        raise RuntimeError(f"AnkiConnect unavailable at {url}. Make sure Anki desktop is open and the add-on is running.") from exc
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data["result"]


def iter_notes(url: str, query: str, batch_size: int):
    note_ids = invoke(url, "findNotes", query=query)
    for index in range(0, len(note_ids), batch_size):
        batch = note_ids[index : index + batch_size]
        for note in invoke(url, "notesInfo", notes=batch):
            yield note


def strip_tags(fragment: str) -> str:
    text = BR_RE.sub("\n", fragment or "")
    return unescape(TAG_RE.sub("", text))


def normalize_media_filename(source: str) -> str | None:
    value = unescape((source or "").strip())
    if not value or value.startswith(("http://", "https://", "data:")):
        return None
    value = value.split("?", 1)[0].split("#", 1)[0]
    return unquote(value)


def extract_media_references(value: str):
    seen = set()
    references = []

    for raw_source in IMG_SRC_RE.findall(value or ""):
        filename = normalize_media_filename(raw_source)
        key = ("img", filename)
        if filename and key not in seen:
            seen.add(key)
            references.append({"type": "img", "filename": filename})

    for raw_source in SOUND_RE.findall(value or ""):
        filename = normalize_media_filename(raw_source)
        key = ("sound", filename)
        if filename and key not in seen:
            seen.add(key)
            references.append({"type": "sound", "filename": filename})

    return references


def field_has_content(value: str) -> bool:
    if extract_media_references(value):
        return True
    return bool(strip_tags(value).strip())


def strip_token_mode_prefix(value: str) -> str:
    return TOKEN_MODE_PREFIX_RE.sub("", value or "", count=1)


def update_note_field(url: str, note_id: int, field_name: str, value: str):
    invoke(url, "updateNoteFields", note={"id": note_id, "fields": {field_name: value}})


def delete_notes(url: str, note_ids: list[int]):
    if note_ids:
        invoke(url, "deleteNotes", notes=note_ids)


def get_media_dir_path(url: str) -> Path | None:
    try:
        media_dir = invoke(url, "getMediaDirPath")
    except RuntimeError:
        return None
    return Path(media_dir) if media_dir else None


def media_ref_exists(url: str, filename: str, media_dir: Path | None, cache: dict[str, bool]) -> bool:
    cached = cache.get(filename)
    if cached is not None:
        return cached

    exists = False
    if media_dir is not None and (media_dir / filename).is_file():
        exists = True
    else:
        try:
            payload = invoke(url, "retrieveMediaFile", filename=filename)
        except RuntimeError:
            payload = None
        exists = bool(payload)

    cache[filename] = exists
    return exists


def build_report(url: str, query: str, batch_size: int, token_mode_field: str):
    total_notes = 0
    missing_token_mode_field_notes = 0
    empty_field_notes = []
    token_mode_matches = []
    broken_media_notes = []
    media_dir = get_media_dir_path(url)
    media_exists_cache: dict[str, bool] = {}

    for note in iter_notes(url, query, batch_size):
        total_notes += 1
        note_id = note["noteId"]
        fields = note.get("fields", {})

        empty_fields = sorted(
            field_name for field_name, field_info in fields.items() if not field_has_content(field_info.get("value", ""))
        )
        if empty_fields:
            empty_field_notes.append({"note_id": note_id, "empty_fields": empty_fields})

        field_info = fields.get(token_mode_field)
        if not field_info:
            missing_token_mode_field_notes += 1
        else:
            original = field_info.get("value", "")
            cleaned = strip_token_mode_prefix(original)
            if cleaned != original:
                token_mode_matches.append(
                    {
                        "note_id": note_id,
                        "field": token_mode_field,
                        "original": original,
                        "cleaned": cleaned,
                    }
                )

        broken_refs = []
        for field_name, field_info in fields.items():
            for media_ref in extract_media_references(field_info.get("value", "")):
                if media_ref_exists(url, media_ref["filename"], media_dir, media_exists_cache):
                    continue
                broken_refs.append(
                    {
                        "field": field_name,
                        "type": media_ref["type"],
                        "filename": media_ref["filename"],
                    }
                )

        if broken_refs:
            broken_media_notes.append(
                {
                    "note_id": note_id,
                    "card_ids": note.get("cards", []),
                    "broken_refs": broken_refs,
                }
            )

    broken_note_ids = {item["note_id"] for item in broken_media_notes}
    token_mode_updates = [item for item in token_mode_matches if item["note_id"] not in broken_note_ids]

    return {
        "query": query,
        "token_mode_field": token_mode_field,
        "media_dir_path": str(media_dir) if media_dir else None,
        "total_notes": total_notes,
        "missing_token_mode_field_notes": missing_token_mode_field_notes,
        "notes_with_empty_fields": len(empty_field_notes),
        "notes_with_token_mode": len(token_mode_matches),
        "notes_with_token_mode_to_update": len(token_mode_updates),
        "notes_with_broken_media": len(broken_media_notes),
        "broken_media_ref_count": sum(len(item["broken_refs"]) for item in broken_media_notes),
        "empty_field_notes": empty_field_notes,
        "token_mode_matches": token_mode_matches,
        "token_mode_updates": token_mode_updates,
        "broken_media_notes": broken_media_notes,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report Kiku note issues, strip leading Token Mode from Sentence, and delete notes with broken media refs."
    )
    parser.add_argument("--url", default=URL_DEFAULT)
    parser.add_argument("--query", default=QUERY_DEFAULT)
    parser.add_argument("--token-mode-field", default=TOKEN_MODE_FIELD_DEFAULT)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--report-json", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--no-sync-after-apply", action="store_true")
    args = parser.parse_args(argv)

    try:
        report = build_report(args.url, args.query, args.batch_size, args.token_mode_field)

        if args.report_json:
            args.report_json.parent.mkdir(parents=True, exist_ok=True)
            args.report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print(
            json.dumps(
                {
                    "query": report["query"],
                    "token_mode_field": report["token_mode_field"],
                    "media_dir_path": report["media_dir_path"],
                    "total_notes": report["total_notes"],
                    "missing_token_mode_field_notes": report["missing_token_mode_field_notes"],
                    "notes_with_empty_fields": report["notes_with_empty_fields"],
                    "notes_with_token_mode": report["notes_with_token_mode"],
                    "notes_with_token_mode_to_update": report["notes_with_token_mode_to_update"],
                    "notes_with_broken_media": report["notes_with_broken_media"],
                    "broken_media_ref_count": report["broken_media_ref_count"],
                    "sample_empty_field_notes": report["empty_field_notes"][:25],
                    "sample_token_mode_updates": report["token_mode_updates"][:25],
                    "sample_broken_media_notes": report["broken_media_notes"][:25],
                },
                ensure_ascii=False,
                indent=2,
            )
        )

        if args.apply:
            for item in report["token_mode_updates"]:
                update_note_field(args.url, item["note_id"], item["field"], item["cleaned"])
            print(
                json.dumps(
                    {
                        "updated_field": args.token_mode_field,
                        "updated_note_count": len(report["token_mode_updates"]),
                    },
                    ensure_ascii=False,
                )
            )

            broken_note_ids = sorted(item["note_id"] for item in report["broken_media_notes"])
            if broken_note_ids:
                delete_notes(args.url, broken_note_ids)
            print(json.dumps({"deleted_note_count": len(broken_note_ids)}, ensure_ascii=False))

            if not args.no_sync_after_apply and (report["token_mode_updates"] or broken_note_ids):
                try:
                    invoke(args.url, "sync")
                except RuntimeError as exc:
                    raise RuntimeError(
                        "Cleanup completed but AnkiConnect sync failed after apply: "
                        f"{exc}. Some local note changes may already be applied."
                    ) from exc
                print(json.dumps({"sync_after_apply": True, "sync_result": "ok"}, ensure_ascii=False))
        return 0
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
