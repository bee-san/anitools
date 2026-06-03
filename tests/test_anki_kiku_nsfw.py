import importlib.util
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "anki_kiku_nsfw.py"
SPEC = importlib.util.spec_from_file_location("anki_kiku_nsfw", MODULE_PATH)
anki_kiku_nsfw = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(anki_kiku_nsfw)


class AnkiKikuNsfwTests(unittest.TestCase):
    def make_args(self, **overrides):
        values = {
            "query": "note:Kiku -tag:NSFW -tag:SFW",
            "backend": "codex",
            "tag": "NSFW",
            "sfw_tag": "SFW",
            "codex_model": "gpt-5.3-codex-spark",
            "codex_fallback_models": ["gpt-5.4-mini"],
            "codex_batch_size": 4,
            "codex_parallelism": 4,
            "codex_timeout_sec": 600,
            "codex_retries": 2,
            "codex_reasoning_effort": "low",
            "codex_image_field": "Picture",
            "no_codex_images": False,
            "checkpoint_json": None,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_extract_first_image_filename(self) -> None:
        self.assertEqual(
            anki_kiku_nsfw.extract_first_image_filename('<img src="My%20Picture.webp">'),
            "My Picture.webp",
        )
        self.assertIsNone(anki_kiku_nsfw.extract_first_image_filename(""))
        self.assertIsNone(anki_kiku_nsfw.extract_first_image_filename('<img src="https://example.com/x.webp">'))

    def test_build_codex_batch_payload_attaches_picture_images(self) -> None:
        args = SimpleNamespace(url="http://127.0.0.1:8765", no_codex_images=False)
        batch = [
            {"sentence": "line one", "picture_filename": "scene-1.webp"},
            {"sentence": "line two", "picture_filename": None},
        ]

        with tempfile.TemporaryDirectory() as tempdir:
            media_dir = Path(tempdir) / "media"
            cache_dir = Path(tempdir) / "cache"
            media_dir.mkdir()
            cache_dir.mkdir()
            (media_dir / "scene-1.webp").write_bytes(b"RIFFfakewebp")

            payload, image_paths = anki_kiku_nsfw.build_codex_batch_payload(
                batch,
                args,
                media_dir,
                cache_dir,
                {},
                threading.Lock(),
            )

        self.assertEqual(payload[0]["image_attachment_index"], 0)
        self.assertIsNone(payload[1]["image_attachment_index"])
        self.assertEqual(payload[0]["picture_filename"], "scene-1.webp")
        self.assertEqual([path.name for path in image_paths], ["scene-1.webp"])

    def test_build_codex_batch_payload_can_disable_images(self) -> None:
        args = SimpleNamespace(url="http://127.0.0.1:8765", no_codex_images=True)
        batch = [{"sentence": "line one", "picture_filename": "scene-1.webp"}]

        with tempfile.TemporaryDirectory() as tempdir:
            payload, image_paths = anki_kiku_nsfw.build_codex_batch_payload(
                batch,
                args,
                Path(tempdir),
                Path(tempdir),
                {},
                threading.Lock(),
            )

        self.assertEqual(payload, [{"index": 0, "sentence": "line one"}])
        self.assertEqual(image_paths, [])

    def test_load_checkpoint_rejects_mismatched_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            checkpoint_path = Path(tempdir) / "checkpoint.json"
            checkpoint_path.write_text(
                json.dumps({"config": {"query": "old"}, "results": {}}),
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit):
                anki_kiku_nsfw.load_checkpoint_results(checkpoint_path, {"query": "new"})

    def test_classify_note_entries_resumes_from_checkpoint(self) -> None:
        note_entries = [
            {"note_id": 1, "sentence": "done", "tags": [], "picture_filename": None},
            {"note_id": 2, "sentence": "todo", "tags": [], "picture_filename": None},
        ]
        stored_result = {
            "nsfw": False,
            "reasons": [],
            "reason_mode": "codex",
            "confidence": 0.1,
            "model": "gpt-5.4-mini",
        }
        pending_result = {
            "nsfw": True,
            "reasons": ["fanservice"],
            "reason_mode": "codex",
            "confidence": 0.9,
            "model": "gpt-5.4-mini",
        }

        with tempfile.TemporaryDirectory() as tempdir:
            checkpoint_path = Path(tempdir) / "checkpoint.json"
            args = self.make_args(checkpoint_json=checkpoint_path)
            checkpoint_config = anki_kiku_nsfw.build_checkpoint_config(args)
            anki_kiku_nsfw.write_checkpoint_results(checkpoint_path, checkpoint_config, note_entries, {1: stored_result})

            def fake_classify(pending_entries, args, *, on_batch_complete=None):
                if on_batch_complete is not None:
                    on_batch_complete(pending_entries, [pending_result])
                return [pending_result]

            with mock.patch.object(anki_kiku_nsfw, "classify_note_entries_codex", side_effect=fake_classify) as classify_mock:
                results = anki_kiku_nsfw.classify_note_entries(note_entries, args)

        classify_mock.assert_called_once()
        pending_entries = classify_mock.call_args.args[0]
        self.assertEqual([entry["note_id"] for entry in pending_entries], [2])
        self.assertEqual(results, [stored_result, pending_result])

    def test_plan_tag_updates_adds_sfw_for_clean_notes(self) -> None:
        note_entries = [
            {"note_id": 1, "sentence": "safe", "tags": [], "picture_filename": None},
            {"note_id": 2, "sentence": "lewd", "tags": [], "picture_filename": "scene.webp"},
            {"note_id": 3, "sentence": "done", "tags": ["SFW"], "picture_filename": None},
        ]
        classifications = [
            {"nsfw": False, "reason_mode": "codex", "model": "gpt", "reasons": ["clean"], "confidence": 0.1},
            {"nsfw": True, "reason_mode": "codex", "model": "gpt", "reasons": ["fanservice"], "confidence": 0.9},
            {"nsfw": False, "reason_mode": "codex", "model": "gpt", "reasons": ["clean"], "confidence": 0.2},
        ]

        plan = anki_kiku_nsfw.plan_tag_updates(note_entries, classifications, "NSFW", "SFW")

        self.assertEqual(plan["nsfw_note_ids"], [2])
        self.assertEqual(plan["sfw_note_ids"], [1])
        self.assertEqual(plan["matches"][0]["picture_filename"], "scene.webp")

    def test_main_applies_both_nsfw_and_sfw_tags(self) -> None:
        notes = [
            {
                "noteId": 10,
                "tags": [],
                "fields": {
                    "Sentence": {"value": "safe line"},
                    "Picture": {"value": ""},
                },
            },
            {
                "noteId": 11,
                "tags": [],
                "fields": {
                    "Sentence": {"value": "lewd line"},
                    "Picture": {"value": ""},
                },
            },
        ]

        add_tag_calls = []

        def fake_invoke(url, action, **params):
            if action == "addTags":
                add_tag_calls.append(params)
                return None
            if action == "sync":
                return None
            raise AssertionError(f"unexpected action {action}")

        stdout = io.StringIO()
        with mock.patch.object(anki_kiku_nsfw, "iter_notes", return_value=iter(notes)):
            def fake_regex_classify(pending_entries, *, on_batch_complete=None):
                results = [
                    {"nsfw": False, "reason_mode": "clean", "reasons": [], "confidence": None},
                    {"nsfw": True, "reason_mode": "explicit", "reasons": ["x"], "confidence": None},
                ]
                if on_batch_complete is not None:
                    on_batch_complete(pending_entries, results)
                return results

            with mock.patch.object(
                anki_kiku_nsfw,
                "classify_note_entries_regex",
                side_effect=fake_regex_classify,
            ):
                with mock.patch.object(anki_kiku_nsfw, "invoke", side_effect=fake_invoke):
                    with redirect_stdout(stdout):
                        exit_code = anki_kiku_nsfw.main(["--backend", "regex", "--apply"])

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            add_tag_calls,
            [
                {"notes": [11], "tags": "NSFW"},
                {"notes": [10], "tags": "SFW"},
            ],
        )
        output = stdout.getvalue()
        self.assertIn('"nsfw_tagged_note_count": 1', output)
        self.assertIn('"sfw_tagged_note_count": 1', output)


if __name__ == "__main__":
    unittest.main()
