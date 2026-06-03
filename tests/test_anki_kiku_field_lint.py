import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "anki_kiku_field_lint.py"
SPEC = importlib.util.spec_from_file_location("anki_kiku_field_lint", MODULE_PATH)
anki_kiku_field_lint = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(anki_kiku_field_lint)


class AnkiKikuFieldLintTests(unittest.TestCase):
    def test_extract_media_references_finds_image_and_sound(self) -> None:
        refs = anki_kiku_field_lint.extract_media_references(
            '<img src="scene%201.webp"> [sound:line-1.mp3] <img src="https://example.com/x.webp">'
        )

        self.assertEqual(
            refs,
            [
                {"type": "img", "filename": "scene 1.webp"},
                {"type": "sound", "filename": "line-1.mp3"},
            ],
        )

    def test_field_has_content_treats_media_markup_as_non_empty(self) -> None:
        self.assertTrue(anki_kiku_field_lint.field_has_content('<img src="scene.webp">'))
        self.assertTrue(anki_kiku_field_lint.field_has_content("[sound:line.mp3]"))
        self.assertFalse(anki_kiku_field_lint.field_has_content(" \n "))

    def test_main_reports_token_mode_broken_media_and_empty_fields(self) -> None:
        notes = [
            {
                "noteId": 101,
                "cards": [1001],
                "fields": {
                    "Sentence": {"value": "Token Mode 危ない"},
                    "Picture": {"value": '<img src="ok.webp">'},
                    "Audio": {"value": ""},
                },
            },
            {
                "noteId": 202,
                "cards": [2002],
                "fields": {
                    "Sentence": {"value": "safe line"},
                    "Picture": {"value": '<img src="missing.webp">'},
                    "Audio": {"value": "[sound:missing.mp3]"},
                },
            },
        ]

        def fake_media_ref_exists(url, filename, media_dir, cache):
            return filename == "ok.webp"

        with tempfile.TemporaryDirectory() as tempdir:
            report_path = Path(tempdir) / "report.json"
            stdout = io.StringIO()
            with mock.patch.object(anki_kiku_field_lint, "iter_notes", return_value=iter(notes)):
                with mock.patch.object(anki_kiku_field_lint, "get_media_dir_path", return_value=Path(tempdir)):
                    with mock.patch.object(anki_kiku_field_lint, "media_ref_exists", side_effect=fake_media_ref_exists):
                        with contextlib.redirect_stdout(stdout):
                            exit_code = anki_kiku_field_lint.main(["--report-json", str(report_path)])

            self.assertEqual(exit_code, 0)
            printed = json.loads(stdout.getvalue())
            self.assertEqual(printed["notes_with_empty_fields"], 1)
            self.assertEqual(printed["notes_with_token_mode"], 1)
            self.assertEqual(printed["notes_with_token_mode_to_update"], 1)
            self.assertEqual(printed["notes_with_broken_media"], 1)
            self.assertEqual(printed["broken_media_ref_count"], 2)

            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["empty_field_notes"][0]["note_id"], 101)
            self.assertEqual(report["token_mode_updates"][0]["cleaned"], "危ない")
            self.assertEqual(report["broken_media_notes"][0]["note_id"], 202)

    def test_main_apply_updates_surviving_notes_and_deletes_broken_notes(self) -> None:
        report = {
            "query": "note:Kiku",
            "token_mode_field": "Sentence",
            "media_dir_path": "/tmp/media",
            "total_notes": 2,
            "missing_token_mode_field_notes": 0,
            "notes_with_empty_fields": 0,
            "notes_with_token_mode": 2,
            "notes_with_token_mode_to_update": 1,
            "notes_with_broken_media": 1,
            "broken_media_ref_count": 1,
            "empty_field_notes": [],
            "token_mode_matches": [
                {"note_id": 1, "field": "Sentence", "original": "Token Mode keep", "cleaned": "keep"},
                {"note_id": 2, "field": "Sentence", "original": "Token Mode delete", "cleaned": "delete"},
            ],
            "token_mode_updates": [
                {"note_id": 1, "field": "Sentence", "original": "Token Mode keep", "cleaned": "keep"},
            ],
            "broken_media_notes": [
                {
                    "note_id": 2,
                    "card_ids": [22],
                    "broken_refs": [{"field": "Picture", "type": "img", "filename": "missing.webp"}],
                }
            ],
        }

        update_calls = []
        delete_calls = []
        invoke_calls = []

        def fake_update_note_field(url, note_id, field_name, value):
            update_calls.append((note_id, field_name, value))

        def fake_delete_notes(url, note_ids):
            delete_calls.append(note_ids)

        def fake_invoke(url, action, **params):
            invoke_calls.append((action, params))
            if action == "sync":
                return None
            raise AssertionError(f"unexpected action {action}")

        stdout = io.StringIO()
        with mock.patch.object(anki_kiku_field_lint, "build_report", return_value=report):
            with mock.patch.object(anki_kiku_field_lint, "update_note_field", side_effect=fake_update_note_field):
                with mock.patch.object(anki_kiku_field_lint, "delete_notes", side_effect=fake_delete_notes):
                    with mock.patch.object(anki_kiku_field_lint, "invoke", side_effect=fake_invoke):
                        with contextlib.redirect_stdout(stdout):
                            exit_code = anki_kiku_field_lint.main(["--apply"])

        self.assertEqual(exit_code, 0)
        self.assertEqual(update_calls, [(1, "Sentence", "keep")])
        self.assertEqual(delete_calls, [[2]])
        self.assertEqual(invoke_calls, [("sync", {})])

        output_lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.startswith("{\"")]
        self.assertEqual(output_lines[0]["updated_note_count"], 1)
        self.assertEqual(output_lines[1]["deleted_note_count"], 1)
        self.assertEqual(output_lines[2]["sync_result"], "ok")


if __name__ == "__main__":
    unittest.main()
