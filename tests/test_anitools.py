import contextlib
import io
import json
import os
import shutil
import unittest
import uuid
from pathlib import Path
from unittest import mock

import anitools

TEST_TMP_ROOT = Path(__file__).resolve().parents[1] / ".test_tmp"


class AnitoolsResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        TEST_TMP_ROOT.mkdir(exist_ok=True)

    @classmethod
    def tearDownClass(cls) -> None:
        if TEST_TMP_ROOT.exists():
            shutil.rmtree(TEST_TMP_ROOT, ignore_errors=True)

    def make_case_dir(self) -> Path:
        root = TEST_TMP_ROOT / f"case-{uuid.uuid4().hex}"
        root.mkdir(parents=True, exist_ok=False)
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def run_main(self, argv: list[str]) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return anitools.main(argv)

    def test_load_dotenv_file_sets_missing_values(self) -> None:
        root = self.make_case_dir()
        dotenv = root / ".env"
        dotenv.write_text(
            "# local secrets\nJIMAKU_API_KEY='fixture-key'\nINVALID-NAME=skip\n",
            encoding="utf-8",
        )
        old_value = os.environ.pop("JIMAKU_API_KEY", None)
        self.addCleanup(
            lambda: (
                os.environ.pop("JIMAKU_API_KEY", None),
                os.environ.__setitem__("JIMAKU_API_KEY", old_value)
                if old_value is not None
                else None,
            )
        )

        anitools.load_dotenv_file(dotenv)

        self.assertEqual(os.environ["JIMAKU_API_KEY"], "fixture-key")
        self.assertNotIn("INVALID-NAME", os.environ)

    def test_load_dotenv_file_does_not_override_existing_values(self) -> None:
        root = self.make_case_dir()
        dotenv = root / ".env"
        dotenv.write_text("JIMAKU_API_KEY='file-value'\n", encoding="utf-8")
        old_value = os.environ.get("JIMAKU_API_KEY")
        os.environ["JIMAKU_API_KEY"] = "existing-value"
        self.addCleanup(
            lambda: (
                os.environ.pop("JIMAKU_API_KEY", None),
                os.environ.__setitem__("JIMAKU_API_KEY", old_value)
                if old_value is not None
                else None,
            )
        )

        anitools.load_dotenv_file(dotenv)

        self.assertEqual(os.environ["JIMAKU_API_KEY"], "existing-value")

    def test_pair_subtitles_resumes_from_checkpoint(self) -> None:
        root = self.make_case_dir()
        video_dir = root / "video"
        subtitle_dir = root / "subs"
        output_dir = root / "out"
        video_dir.mkdir()
        subtitle_dir.mkdir()
        output_dir.mkdir()

        (video_dir / "Show - 01.mkv").write_bytes(b"")
        (video_dir / "Show - 02.mkv").write_bytes(b"")
        (subtitle_dir / "Show.S01E01.srt").write_text("one\n", encoding="utf-8")
        (subtitle_dir / "Show.S01E02.srt").write_text("two\n", encoding="utf-8")

        checkpoint = root / "pair-checkpoint.json"
        report = root / "pair-report.json"

        first_exit = self.run_main(
            [
                "pair-subtitles",
                "--video-dir",
                str(video_dir),
                "--subtitle-dir",
                str(subtitle_dir),
                "--output-dir",
                str(output_dir),
                "--checkpoint-json",
                str(checkpoint),
                "--output-json",
                str(report),
                "--max-items",
                "1",
            ]
        )
        self.assertEqual(first_exit, 0)
        self.assertTrue((output_dir / "Show - 01.mkv").exists())
        self.assertTrue((output_dir / "Show - 01.srt").exists())
        self.assertFalse((output_dir / "Show - 02.mkv").exists())

        second_exit = self.run_main(
            [
                "pair-subtitles",
                "--video-dir",
                str(video_dir),
                "--subtitle-dir",
                str(subtitle_dir),
                "--output-dir",
                str(output_dir),
                "--checkpoint-json",
                str(checkpoint),
                "--output-json",
                str(report),
            ]
        )
        self.assertEqual(second_exit, 0)
        self.assertTrue((output_dir / "Show - 02.mkv").exists())
        self.assertTrue((output_dir / "Show - 02.srt").exists())

        checkpoint_data = json.loads(checkpoint.read_text(encoding="utf-8"))
        self.assertEqual(checkpoint_data["summary"]["completed"], 2)
        self.assertIn("config", checkpoint_data)

    def test_assemble_player_ready_writes_record_and_skips_on_rerun(self) -> None:
        root = self.make_case_dir()
        video_dir = root / "video"
        subtitle_dir = root / "subs"
        output_dir = root / "Player Ready"
        central_log_dir = root / "media-hygiene"
        video_dir.mkdir()
        subtitle_dir.mkdir()

        (video_dir / "Show - 01.mkv").write_bytes(b"video-1")
        (video_dir / "Show - 02.mkv").write_bytes(b"video-2")
        (subtitle_dir / "Show - 01.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )
        (subtitle_dir / "Show - 02.srt").write_text(
            "1\n00:00:02,000 --> 00:00:03,000\ntwo\n",
            encoding="utf-8",
        )

        args = [
            "assemble-player-ready",
            "--video-dir",
            str(video_dir),
            "--subtitle-dir",
            str(subtitle_dir),
            "--output-dir",
            str(output_dir),
            "--central-log-dir",
            str(central_log_dir),
        ]

        first_exit = self.run_main(args)
        self.assertEqual(first_exit, 0)

        record_path = root / "ANITOOLS_PLAYER_READY.txt"
        log_path = central_log_dir / "player-ready-runs.jsonl"
        self.assertTrue(record_path.exists())
        self.assertTrue(log_path.exists())

        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual(record["command"], "assemble-player-ready")
        self.assertEqual(record["status"], "completed")
        self.assertEqual(record["source_paths"]["video_dir"], str(video_dir.resolve()))
        self.assertEqual(record["output_paths"]["player_ready_dir"], str(output_dir.resolve()))
        self.assertEqual(record["output_file_counts"], {"video": 2, "subtitle": 2, "total": 4})
        self.assertEqual(record["validation"]["status"], "passed")
        self.assertTrue(all(Path(item["destination"]).exists() for item in record["planned_outputs"]))
        self.assertIsNone(record["promotion_manifest_path"])
        self.assertIsNone(record["quarantine_manifest_path"])

        log_entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(log_entries), 1)
        self.assertEqual(log_entries[0]["run_fingerprint"], record["run_fingerprint"])
        self.assertEqual(log_entries[0]["record_path"], str(record_path.resolve()))

        second_exit = self.run_main(args)
        self.assertEqual(second_exit, 0)
        log_entries_after = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(log_entries_after), 1)

    def test_assemble_player_ready_hardlink_mode_creates_hardlinks(self) -> None:
        root = self.make_case_dir()
        video_dir = root / "video"
        subtitle_dir = root / "subs"
        output_dir = root / "Player Ready"
        central_log_dir = root / "media-hygiene"
        video_dir.mkdir()
        subtitle_dir.mkdir()

        source_video = video_dir / "Show - 01.mkv"
        source_subtitle = subtitle_dir / "Show - 01.srt"
        source_video.write_bytes(b"video-1")
        source_subtitle.write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )

        exit_code = self.run_main(
            [
                "assemble-player-ready",
                "--video-dir",
                str(video_dir),
                "--subtitle-dir",
                str(subtitle_dir),
                "--output-dir",
                str(output_dir),
                "--central-log-dir",
                str(central_log_dir),
                "--link-mode",
                "hardlink",
            ]
        )
        self.assertEqual(exit_code, 0)

        dest_video = output_dir / source_video.name
        dest_subtitle = output_dir / source_subtitle.name
        self.assertTrue(dest_video.exists())
        self.assertTrue(dest_subtitle.exists())
        self.assertEqual(source_video.stat().st_ino, dest_video.stat().st_ino)
        self.assertEqual(source_subtitle.stat().st_ino, dest_subtitle.stat().st_ino)
        self.assertEqual(source_video.stat().st_nlink, 2)
        self.assertEqual(source_subtitle.stat().st_nlink, 2)

    def test_place_file_copy_strips_appledouble_sidecar(self) -> None:
        root = self.make_case_dir()
        source = root / "source.srt"
        dest = root / "dest.srt"
        source.write_text("payload\n", encoding="utf-8")
        sidecar = dest.with_name(f"._{dest.name}")

        real_copy2 = anitools.shutil.copy2

        def fake_copy2(src: Path, dst: Path) -> str:
            self.assertEqual(src, source)
            self.assertEqual(dst, dest)
            result = real_copy2(source, dest)
            sidecar.write_bytes(b"appledouble")
            return str(result)

        with mock.patch.object(anitools.shutil, "copy2", side_effect=fake_copy2) as copy2:
            action = anitools.place_file(source, dest, "copy", overwrite=False)

        self.assertEqual(action, "copy")
        copy2.assert_called_once_with(source, dest)
        self.assertTrue(dest.exists())
        self.assertFalse(sidecar.exists())

    def test_place_file_skip_removes_existing_appledouble_sidecar(self) -> None:
        root = self.make_case_dir()
        source = root / "source.srt"
        dest = root / "dest.srt"
        source.write_text("payload\n", encoding="utf-8")
        dest.write_text("existing\n", encoding="utf-8")
        sidecar = dest.with_name(f"._{dest.name}")
        sidecar.write_bytes(b"appledouble")

        with mock.patch.object(anitools.shutil, "copy2") as copy2:
            action = anitools.place_file(source, dest, "copy", overwrite=False)

        self.assertEqual(action, "skip")
        copy2.assert_not_called()
        self.assertTrue(dest.exists())
        self.assertFalse(sidecar.exists())

    def test_place_file_plan_preserves_existing_appledouble_sidecar(self) -> None:
        root = self.make_case_dir()
        source = root / "source.srt"
        dest = root / "dest.srt"
        source.write_text("payload\n", encoding="utf-8")
        dest.write_text("existing\n", encoding="utf-8")
        sidecar = dest.with_name(f"._{dest.name}")
        sidecar.write_bytes(b"appledouble")

        with mock.patch.object(anitools.shutil, "copy2") as copy2:
            action = anitools.place_file(source, dest, "copy", overwrite=False, plan=True)

        self.assertEqual(action, "skip")
        copy2.assert_not_called()
        self.assertTrue(dest.exists())
        self.assertTrue(sidecar.exists())

    def test_place_file_keep_removes_existing_appledouble_sidecar(self) -> None:
        root = self.make_case_dir()
        dest = root / "dest.srt"
        dest.write_text("existing\n", encoding="utf-8")
        sidecar = dest.with_name(f"._{dest.name}")
        sidecar.write_bytes(b"appledouble")

        with mock.patch.object(anitools.shutil, "copy2") as copy2:
            action = anitools.place_file(dest, dest, "copy", overwrite=False)

        self.assertEqual(action, "keep")
        copy2.assert_not_called()
        self.assertTrue(dest.exists())
        self.assertFalse(sidecar.exists())

    def test_assemble_player_ready_plan_mode_does_not_write_outputs(self) -> None:
        root = self.make_case_dir()
        video_dir = root / "video"
        subtitle_dir = root / "subs"
        output_dir = root / "Player Ready"
        central_log_dir = root / "media-hygiene"
        video_dir.mkdir()
        subtitle_dir.mkdir()

        (video_dir / "Show - 01.mkv").write_bytes(b"video-1")
        (subtitle_dir / "Show - 01.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )

        exit_code = self.run_main(
            [
                "assemble-player-ready",
                "--video-dir",
                str(video_dir),
                "--subtitle-dir",
                str(subtitle_dir),
                "--output-dir",
                str(output_dir),
                "--central-log-dir",
                str(central_log_dir),
                "--plan",
            ]
        )
        self.assertEqual(exit_code, 0)
        self.assertFalse(output_dir.exists())
        self.assertFalse((root / "ANITOOLS_PLAYER_READY.txt").exists())
        self.assertFalse((central_log_dir / "player-ready-runs.jsonl").exists())

    def test_assemble_player_ready_refuses_active_lock(self) -> None:
        root = self.make_case_dir()
        video_dir = root / "video"
        subtitle_dir = root / "subs"
        output_dir = root / "Player Ready"
        central_log_dir = root / "media-hygiene"
        video_dir.mkdir()
        subtitle_dir.mkdir()

        (video_dir / "Show - 01.mkv").write_bytes(b"video-1")
        (subtitle_dir / "Show - 01.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )

        lock_dir = anitools.lock_dir_path(anitools.media_hygiene_root(str(central_log_dir)), root)
        lock_dir.parent.mkdir(parents=True, exist_ok=True)
        lock_dir.mkdir(parents=False, exist_ok=False)
        (lock_dir / "owner.json").write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "anime_title": root.name,
                    "task_id": "test-lock",
                }
            ),
            encoding="utf-8",
        )
        self.addCleanup(shutil.rmtree, lock_dir, True)

        with self.assertRaises(SystemExit) as exc_info:
            anitools.main(
                [
                    "assemble-player-ready",
                    "--video-dir",
                    str(video_dir),
                    "--subtitle-dir",
                    str(subtitle_dir),
                    "--output-dir",
                    str(output_dir),
                    "--central-log-dir",
                    str(central_log_dir),
                ]
            )

        self.assertIn("Another run is already processing", str(exc_info.exception))
        self.assertFalse(output_dir.exists())


    def test_retime_srt_resumes_without_double_shift(self) -> None:
        root = self.make_case_dir()
        subtitle_dir = root
        checkpoint = root / "retime-checkpoint.json"
        report = root / "retime-report.json"
        offsets_json = root / "offsets.json"

        (subtitle_dir / "Show - 01.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )
        (subtitle_dir / "Show - 02.srt").write_text(
            "1\n00:00:03,000 --> 00:00:04,000\ntwo\n",
            encoding="utf-8",
        )
        offsets_json.write_text(
            json.dumps({"Show - 01": 1.0, "Show - 02": -0.5}),
            encoding="utf-8",
        )

        first_exit = self.run_main(
            [
                "retime-srt",
                "--subtitle-dir",
                str(subtitle_dir),
                "--offsets-json",
                str(offsets_json),
                "--checkpoint-json",
                str(checkpoint),
                "--output-json",
                str(report),
                "--max-items",
                "1",
            ]
        )
        self.assertEqual(first_exit, 0)
        self.assertIn(
            "00:00:02,000 --> 00:00:03,000",
            (subtitle_dir / "Show - 01.srt").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "00:00:03,000 --> 00:00:04,000",
            (subtitle_dir / "Show - 02.srt").read_text(encoding="utf-8"),
        )

        second_exit = self.run_main(
            [
                "retime-srt",
                "--subtitle-dir",
                str(subtitle_dir),
                "--offsets-json",
                str(offsets_json),
                "--checkpoint-json",
                str(checkpoint),
                "--output-json",
                str(report),
            ]
        )
        self.assertEqual(second_exit, 0)
        self.assertIn(
            "00:00:02,000 --> 00:00:03,000",
            (subtitle_dir / "Show - 01.srt").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "00:00:02,500 --> 00:00:03,500",
            (subtitle_dir / "Show - 02.srt").read_text(encoding="utf-8"),
        )

        report_data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(report_data["Show - 01.srt"]["shift"], 1.0)
        self.assertEqual(report_data["Show - 02.srt"]["shift"], -0.5)

    def test_checkpoint_rejects_mismatched_arguments(self) -> None:
        root = self.make_case_dir()
        checkpoint = root / "retime-checkpoint.json"
        offsets_json = root / "offsets.json"

        (root / "Show - 01.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )
        offsets_json.write_text(
            json.dumps({"Show - 01": 1.0}),
            encoding="utf-8",
        )

        self.run_main(
            [
                "retime-srt",
                "--subtitle-dir",
                str(root),
                "--offsets-json",
                str(offsets_json),
                "--checkpoint-json",
                str(checkpoint),
                "--max-items",
                "1",
            ]
        )

        with self.assertRaises(SystemExit) as exc:
            self.run_main(
                [
                    "retime-srt",
                    "--subtitle-dir",
                    str(root),
                    "--shift",
                    "1.5",
                    "--checkpoint-json",
                    str(checkpoint),
                ]
            )

        self.assertIn("different retime-srt arguments", str(exc.exception))

    def test_download_jimaku_rejects_duplicate_destination_names(self) -> None:
        root = self.make_case_dir()
        output_dir = root / "subs"
        output_dir.mkdir()

        matches = [
            {
                "name": "Show.S01E01.WEBRip.Netflix.ja[cc].srt",
                "url": "https://example.invalid/1.srt",
                "episode": 1,
            },
            {
                "name": "Show.S01E02.WEBRip.Netflix.ja[cc].srt",
                "url": "https://example.invalid/2.srt",
                "episode": 2,
            },
        ]

        with mock.patch.object(anitools, "collect_jimaku_srt_files", return_value=matches):
            with self.assertRaises(SystemExit) as exc:
                self.run_main(
                    [
                        "download-jimaku",
                        "--entry",
                        "9430",
                        "--output-dir",
                        str(output_dir),
                        "--rename-template",
                        "shared.srt",
                    ]
                )

        self.assertIn("same destination", str(exc.exception))

    def test_measure_offsets_can_skip_missing_stem_match_subtitles(self) -> None:
        root = self.make_case_dir()
        media_dir = root / "media"
        media_dir.mkdir()
        (media_dir / "Show - 01.mkv").write_bytes(b"")

        with mock.patch.object(anitools, "ensure_tool", return_value="ffmpeg"):
            exit_code = self.run_main(
                [
                    "measure-offsets",
                    "--media-dir",
                    str(media_dir),
                    "--allow-missing-subtitles",
                ]
            )

        self.assertEqual(exit_code, 0)

    def test_retime_srt_rejects_non_object_offsets_json(self) -> None:
        root = self.make_case_dir()
        offsets_json = root / "offsets.json"
        (root / "Show - 01.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\none\n",
            encoding="utf-8",
        )
        offsets_json.write_text(
            json.dumps(["not", "a", "mapping"]),
            encoding="utf-8",
        )

        with self.assertRaises(SystemExit) as exc:
            self.run_main(
                [
                    "retime-srt",
                    "--subtitle-dir",
                    str(root),
                    "--offsets-json",
                    str(offsets_json),
                ]
        )

        self.assertIn("JSON object of subtitle shifts", str(exc.exception))

    def test_score_subtitle_stream_prefers_text_dialogue_over_pgs(self) -> None:
        text_stream = {
            "codec_name": "subrip",
            "codec_type": "subtitle",
            "tags": {"language": "eng", "title": "Full Dialogue"},
            "disposition": {"default": 1, "forced": 0, "comment": 0},
        }
        pgs_stream = {
            "codec_name": "hdmv_pgs_subtitle",
            "codec_type": "subtitle",
            "tags": {"language": "eng", "title": "Signs & Songs"},
            "disposition": {"default": 0, "forced": 0, "comment": 0},
        }

        self.assertGreater(
            anitools.score_subtitle_stream(text_stream, "eng"),
            anitools.score_subtitle_stream(pgs_stream, "eng"),
        )

    def test_repair_srt_text_removes_blank_lines_inside_cue(self) -> None:
        broken = (
            "1\n"
            "00:00:04,251 --> 00:00:07,261\n"
            "\"Wombat, let's go on a\n"
            " treasure hunt in the forest,\"\n"
            "said Piyokichi.\n"
            "\n"
            "\n"
            "\"Piyokichi, I'm feeling kind\n"
            " of drowsy so maybe another\n"
            " time,\"\n"
            " replied Wombat,\n"
            "\n"
            "\n"
            "and he soon fell back to sleep.\n"
            "\n"
            "2\n"
            "00:00:08,000 --> 00:00:09,000\n"
            "next\n"
        )

        repaired = anitools.repair_srt_text(broken)
        repaired_path = self.make_case_dir() / "repaired.srt"
        repaired_path.write_text(repaired, encoding="utf-8")

        self.assertIn(
            "\"Piyokichi, I'm feeling kind\nof drowsy so maybe another\ntime,\"\nreplied Wombat,",
            repaired,
        )
        self.assertEqual(2, len(anitools.parse_srt_cues(repaired_path)))

    def test_sync_subtitles_auto_prefers_alass_when_reference_exists(self) -> None:
        root = self.make_case_dir()
        media_dir = root / "media"
        media_dir.mkdir()
        media_path = media_dir / "Movie.mkv"
        subtitle_path = media_dir / "Movie.srt"
        reference_path = media_dir / "Movie.ref.srt"
        checkpoint = root / "sync-checkpoint.json"
        report = root / "sync-report.json"

        media_path.write_bytes(b"")
        subtitle_path.write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nbefore\n",
            encoding="utf-8",
        )
        reference_path.write_text(
            "1\n00:00:03,000 --> 00:00:04,000\nref\n",
            encoding="utf-8",
        )

        def fake_alass(_tool: str, _reference: Path, _original: Path, variant: Path) -> str:
            variant.write_text(
                "1\n00:00:05,000 --> 00:00:06,000\nafter\n",
                encoding="utf-8",
            )
            return "aligned"

        with (
            mock.patch.object(anitools, "ensure_tool", side_effect=lambda name: name),
            mock.patch.object(
                anitools,
                "resolve_reference_subtitle",
                return_value={
                    "kind": "embedded",
                    "path": str(reference_path),
                    "score": 120,
                    "title": "English",
                },
            ),
            mock.patch.object(anitools, "run_alass_alignment", side_effect=fake_alass),
            mock.patch.object(anitools.shutil, "which", return_value="alass"),
        ):
            exit_code = self.run_main(
                [
                    "sync-subtitles",
                    "--media-dir",
                    str(media_dir),
                    "--mode",
                    "auto",
                    "--checkpoint-json",
                    str(checkpoint),
                    "--output-json",
                    str(report),
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertIn("00:00:05,000 --> 00:00:06,000", subtitle_path.read_text(encoding="utf-8"))
        self.assertTrue((media_dir / "Movie.alass.srt").exists())
        report_data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(report_data["Movie.srt"]["strategy"], "alass")

    def test_sync_subtitles_auto_falls_back_to_ai_without_reference(self) -> None:
        root = self.make_case_dir()
        media_dir = root / "media"
        media_dir.mkdir()
        media_path = media_dir / "Movie.mkv"
        subtitle_path = media_dir / "Movie.srt"
        checkpoint = root / "sync-checkpoint.json"
        report = root / "sync-report.json"

        media_path.write_bytes(b"")
        subtitle_path.write_text(
            "1\n00:00:10,000 --> 00:00:11,000\nこんにちは\n\n"
            "2\n00:00:11,500 --> 00:00:12,500\n世界\n",
            encoding="utf-8",
        )

        with (
            mock.patch.object(anitools, "ensure_tool", side_effect=lambda name: name),
            mock.patch.object(anitools, "resolve_reference_subtitle", return_value=None),
            mock.patch.object(anitools, "ai_backend_available", return_value=True),
            mock.patch.object(anitools.shutil, "which", return_value=None),
            mock.patch.object(
                anitools,
                "transcribe_media_segments",
                return_value={
                    "backend": "faster-whisper",
                    "device": "cpu",
                    "segments": [
                        {"start": 1.0, "end": 2.0, "text": "こんにちは"},
                        {"start": 2.0, "end": 3.0, "text": "世界"},
                    ],
                },
            ),
        ):
            exit_code = self.run_main(
                [
                    "sync-subtitles",
                    "--media-dir",
                    str(media_dir),
                    "--mode",
                    "auto",
                    "--checkpoint-json",
                    str(checkpoint),
                    "--output-json",
                    str(report),
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertTrue((media_dir / "Movie.ai.srt").exists())
        self.assertIn("00:00:01,000 --> 00:00:02,000", subtitle_path.read_text(encoding="utf-8"))
        report_data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(report_data["Movie.srt"]["strategy"], "ai")

    def test_sync_subtitles_resumes_without_rerunning_ai(self) -> None:
        root = self.make_case_dir()
        media_dir = root / "media"
        media_dir.mkdir()
        media_path = media_dir / "Movie.mkv"
        subtitle_path = media_dir / "Movie.srt"
        checkpoint = root / "sync-checkpoint.json"
        report = root / "sync-report.json"

        media_path.write_bytes(b"")
        subtitle_path.write_text(
            "1\n00:00:10,000 --> 00:00:11,000\nこんにちは\n",
            encoding="utf-8",
        )

        with (
            mock.patch.object(anitools, "ai_backend_available", return_value=True),
            mock.patch.object(
                anitools,
                "transcribe_media_segments",
                return_value={
                    "backend": "faster-whisper",
                    "device": "cpu",
                    "segments": [
                        {"start": 1.0, "end": 2.0, "text": "こんにちは"},
                    ],
                },
            ),
        ):
            first_exit = self.run_main(
                [
                    "sync-subtitles",
                    "--media-dir",
                    str(media_dir),
                    "--mode",
                    "ai",
                    "--checkpoint-json",
                    str(checkpoint),
                    "--output-json",
                    str(report),
                ]
            )

        self.assertEqual(first_exit, 0)

        with (
            mock.patch.object(anitools, "ai_backend_available", return_value=True),
            mock.patch.object(
                anitools,
                "transcribe_media_segments",
                side_effect=AssertionError("AI path should not rerun"),
            ),
        ):
            second_exit = self.run_main(
                [
                    "sync-subtitles",
                    "--media-dir",
                    str(media_dir),
                    "--mode",
                    "ai",
                    "--checkpoint-json",
                    str(checkpoint),
                    "--output-json",
                    str(report),
                ]
            )

        self.assertEqual(second_exit, 0)
        report_data = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(report_data["Movie.srt"]["status"], "resumed")

    def test_sync_subtitles_single_movie_writes_backup_variant_and_report(self) -> None:
        root = self.make_case_dir()
        media_dir = root / "media"
        media_dir.mkdir()
        media_path = media_dir / "Movie.mkv"
        subtitle_path = media_dir / "Movie.srt"
        report = root / "sync-report.json"

        media_path.write_bytes(b"")
        subtitle_path.write_text(
            "1\n00:00:10,000 --> 00:00:11,000\nこんにちは\n",
            encoding="utf-8",
        )

        with (
            mock.patch.object(anitools, "ai_backend_available", return_value=True),
            mock.patch.object(
                anitools,
                "transcribe_media_segments",
                return_value={
                    "backend": "faster-whisper",
                    "device": "cpu",
                    "segments": [
                        {"start": 1.0, "end": 2.0, "text": "こんにちは"},
                    ],
                },
            ),
        ):
            exit_code = self.run_main(
                [
                    "sync-subtitles",
                    "--media-dir",
                    str(media_dir),
                    "--mode",
                    "ai",
                    "--output-json",
                    str(report),
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertTrue((media_dir / "_before_sync" / "Movie.srt").exists())
        self.assertTrue((media_dir / "Movie.ai.srt").exists())
        report_data = json.loads(report.read_text(encoding="utf-8"))
        self.assertIn("metrics", report_data["Movie.srt"])
        self.assertEqual(report_data["Movie.srt"]["winner"], str(subtitle_path))

    def test_sync_subtitles_auto_errors_without_reference_or_ai_backend(self) -> None:
        root = self.make_case_dir()
        media_dir = root / "media"
        media_dir.mkdir()
        (media_dir / "Movie.mkv").write_bytes(b"")
        (media_dir / "Movie.srt").write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nbefore\n",
            encoding="utf-8",
        )

        with (
            mock.patch.object(anitools, "ensure_tool", side_effect=lambda name: name),
            mock.patch.object(anitools, "resolve_reference_subtitle", return_value=None),
            mock.patch.object(anitools, "ai_backend_available", return_value=False),
            mock.patch.object(anitools.shutil, "which", return_value=None),
        ):
            with self.assertRaises(SystemExit) as exc:
                self.run_main(
                    [
                        "sync-subtitles",
                        "--media-dir",
                        str(media_dir),
                        "--mode",
                        "auto",
                    ]
                )

        self.assertIn("Install 'alass' or a local Whisper backend", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
