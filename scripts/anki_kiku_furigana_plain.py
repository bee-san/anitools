import argparse
import json
import re
import urllib.error
import urllib.request
from html import unescape
from pathlib import Path


URL_DEFAULT = "http://127.0.0.1:8765"
QUERY_DEFAULT = "note:Kiku"
FIELD_DEFAULT = "ExpressionFurigana"

RUBY_RE = re.compile(r"<ruby\b[^>]*>(.*?)</ruby>", re.IGNORECASE | re.DOTALL)
RT_RE = re.compile(r"<rt\b[^>]*>(.*?)</rt>", re.IGNORECASE | re.DOTALL)
RP_RE = re.compile(r"<rp\b[^>]*>.*?</rp>", re.IGNORECASE | re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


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


def convert_ruby_fragment(fragment: str) -> str:
    fragment = RP_RE.sub("", fragment)
    reading = "".join(strip_tags(item).strip() for item in RT_RE.findall(fragment) if strip_tags(item).strip())
    base = strip_tags(RT_RE.sub("", fragment)).strip()
    if not base:
        return strip_tags(fragment).strip()
    if not reading:
        return base
    return f"{base}[{reading}]"


def convert_expression_furigana(value: str) -> str:
    text = value or ""
    if "<ruby" not in text.casefold():
        return text
    converted = RUBY_RE.sub(lambda match: convert_ruby_fragment(match.group(1)), text)
    converted = RP_RE.sub("", converted)
    return strip_tags(converted)


def update_note_field(url: str, note_id: int, field_name: str, value: str):
    invoke(url, "updateNoteFields", note={"id": note_id, "fields": {field_name: value}})


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Rewrite Kiku ExpressionFurigana ruby HTML into furigana-plain text via AnkiConnect."
    )
    parser.add_argument("--url", default=URL_DEFAULT)
    parser.add_argument("--query", default=QUERY_DEFAULT)
    parser.add_argument("--field", default=FIELD_DEFAULT)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--report-json", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--no-sync-after-apply", action="store_true")
    args = parser.parse_args(argv)

    try:
        candidates = []
        total_notes = 0
        missing_field_notes = 0
        notes_with_ruby = 0

        for note in iter_notes(args.url, args.query, args.batch_size):
            total_notes += 1
            field_info = note.get("fields", {}).get(args.field)
            if not field_info:
                missing_field_notes += 1
                continue
            original = field_info.get("value", "")
            if "<ruby" not in original.casefold():
                continue
            notes_with_ruby += 1
            converted = convert_expression_furigana(original)
            if converted == original:
                continue
            candidates.append(
                {
                    "note_id": note["noteId"],
                    "original": original,
                    "converted": converted,
                }
            )

        report = {
            "query": args.query,
            "field": args.field,
            "total_notes": total_notes,
            "missing_field_notes": missing_field_notes,
            "notes_with_ruby": notes_with_ruby,
            "notes_needing_update": len(candidates),
            "updates": candidates,
        }

        if args.report_json:
            args.report_json.parent.mkdir(parents=True, exist_ok=True)
            args.report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print(
            json.dumps(
                {
                    "query": args.query,
                    "field": args.field,
                    "total_notes": total_notes,
                    "missing_field_notes": missing_field_notes,
                    "notes_with_ruby": notes_with_ruby,
                    "notes_needing_update": len(candidates),
                    "sample_updates": candidates[:25],
                },
                ensure_ascii=False,
                indent=2,
            )
        )

        if args.apply:
            for item in candidates:
                update_note_field(args.url, item["note_id"], args.field, item["converted"])
            print(json.dumps({"updated_field": args.field, "updated_note_count": len(candidates)}, ensure_ascii=False))

            if not args.no_sync_after_apply:
                try:
                    invoke(args.url, "sync")
                except RuntimeError as exc:
                    raise RuntimeError(
                        "Field updates completed but AnkiConnect sync failed after apply: "
                        f"{exc}. Local note changes may already be applied."
                    ) from exc
                print(json.dumps({"sync_after_apply": True, "sync_result": "ok"}, ensure_ascii=False))
        return 0
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
