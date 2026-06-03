import contextlib
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "anki_kiku_furigana_plain.py"
SPEC = importlib.util.spec_from_file_location("anki_kiku_furigana_plain", MODULE_PATH)
anki_kiku_furigana_plain = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(anki_kiku_furigana_plain)


class AnkiKikuFuriganaPlainTests(unittest.TestCase):
    def test_convert_expression_furigana_rewrites_simple_ruby(self) -> None:
        self.assertEqual(
            anki_kiku_furigana_plain.convert_expression_furigana("<ruby>危<rt>あぶ</rt></ruby>なっかしい"),
            "危[あぶ]なっかしい",
        )

    def test_convert_expression_furigana_rewrites_multiple_ruby_segments(self) -> None:
        self.assertEqual(
            anki_kiku_furigana_plain.convert_expression_furigana(
                "<ruby>取<rt>と</rt></ruby>り<ruby>返<rt>かえ</rt></ruby>す"
            ),
            "取[と]り返[かえ]す",
        )

    def test_convert_expression_furigana_handles_rb_rt_rp_markup(self) -> None:
        self.assertEqual(
            anki_kiku_furigana_plain.convert_expression_furigana(
                "<ruby><rb>危</rb><rp>(</rp><rt>あぶ</rt><rp>)</rp></ruby>ない"
            ),
            "危[あぶ]ない",
        )

    def test_convert_expression_furigana_leaves_plain_text_alone(self) -> None:
        self.assertEqual(
            anki_kiku_furigana_plain.convert_expression_furigana("危[あぶ]ない"),
            "危[あぶ]ない",
        )

    def test_main_reports_candidates_without_apply(self) -> None:
        notes = [
            {
                "noteId": 101,
                "fields": {
                    "ExpressionFurigana": {
                        "value": "<ruby>危<rt>あぶ</rt></ruby>なっかしい",
                    }
                },
            },
            {
                "noteId": 102,
                "fields": {
                    "ExpressionFurigana": {
                        "value": "危[あぶ]ない",
                    }
                },
            },
        ]

        with tempfile.TemporaryDirectory() as tempdir:
            report_path = Path(tempdir) / "report.json"
            stdout = io.StringIO()
            with mock.patch.object(anki_kiku_furigana_plain, "iter_notes", return_value=iter(notes)):
                with contextlib.redirect_stdout(stdout):
                    exit_code = anki_kiku_furigana_plain.main(["--report-json", str(report_path)])

            self.assertEqual(exit_code, 0)
            printed = json.loads(stdout.getvalue())
            self.assertEqual(printed["notes_with_ruby"], 1)
            self.assertEqual(printed["notes_needing_update"], 1)
            self.assertEqual(printed["sample_updates"][0]["converted"], "危[あぶ]なっかしい")

            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["notes_needing_update"], 1)
            self.assertEqual(report["updates"][0]["note_id"], 101)


if __name__ == "__main__":
    unittest.main()
