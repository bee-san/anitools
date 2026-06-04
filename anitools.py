#!/usr/bin/env python3
"""Small CLI utilities for prepping anime files for browser and player use."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from statistics import median


JIMAKU_BASE_URL = "https://jimaku.cc"
MEDIA_HYGIENE_ROOT = Path("/Volumes/data/.media-hygiene/anitools")
PLAYER_READY_RECORD_FILENAME = "ANITOOLS_PLAYER_READY.txt"
PLAYER_READY_LOG_FILENAME = "player-ready-runs.jsonl"
PLAYER_READY_LOCK_DIRNAME = "locks"
REDACTED_VALUE = "[REDACTED]"


def parse_dotenv_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def load_dotenv_file(path: Path) -> None:
    """Load a simple KEY=VALUE .env file without overriding existing env vars."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        os.environ.setdefault(key, parse_dotenv_value(value))


def load_local_dotenv() -> None:
    """Load .env from the current directory and repo directory, if present."""
    candidates = [Path.cwd() / ".env", Path(__file__).resolve().with_name(".env")]
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        load_dotenv_file(resolved)

PRESET_PATTERNS = {
    "webrip-netflix-ja-cc": re.compile(
        r"^.+S\d+E(\d{2})\..*\.WEBRip\.Netflix\.ja\[cc\]\.srt$"
    ),
    "nanakoraws": re.compile(
        r"^\[NanakoRaws\].* - (\d{2})(?: END)? \(AT-X 1920x1080 x265 AAC\)\.srt$"
    ),
    "shincaps": re.compile(
        r"^\[shincaps\].* - (\d{2}) \(AT-X 1440x1080 MPEG2 AAC\)\.srt$"
    ),
}

TIMESTAMP_RE = re.compile(
    r"(\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2},\d{3})"
)

DEFAULT_EPISODE_PATTERNS = (
    re.compile(r"\bS\d{1,2}E(\d{1,3})\b", re.IGNORECASE),
    re.compile(r"\bEpisode\s+(\d{1,3})\b", re.IGNORECASE),
    re.compile(r"\b(?:EP?|E)(\d{1,3})\b", re.IGNORECASE),
    re.compile(r"\s-\s(\d{1,3})(?:v\d+)?(?=\D|$)", re.IGNORECASE),
    re.compile(r"(?:^|[._\s-])(\d{1,3})(?:v\d+)?(?=$|[._\s(-])", re.IGNORECASE),
)

TEXT_SUBTITLE_SUFFIXES = (".srt", ".ass", ".ssa", ".vtt")
IMAGE_BASED_SUBTITLE_CODECS = {
    "hdmv_pgs_subtitle",
    "dvd_subtitle",
    "dvb_subtitle",
}
SYNC_VARIANT_SUFFIXES = {
    "alass": ".alass.srt",
    "ai": ".ai.srt",
    "shift": ".shift.srt",
}
SUBTITLE_TAG_RE = re.compile(r"<[^>]+>|{[^}]+}|\[[^\]]+\]")
LANGUAGE_ALIASES = {
    "eng": {"eng", "en", "english"},
    "jpn": {"jpn", "ja", "jp", "japanese"},
}


def ensure_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"Required tool not found on PATH: {name}")
    return path


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than 0")
    return parsed


def non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must be 0 or greater")
    return parsed


def positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("value must be greater than 0")
    return parsed


def run(cmd: list[str]) -> None:
    print("+", " ".join(f'"{c}"' if " " in c else c for c in cmd))
    subprocess.run(cmd, check=True)


def fetch_text(url: str) -> str:
    with urllib.request.urlopen(url) as response:
        return response.read().decode("utf-8", errors="replace")


def download_file(url: str, dest: Path) -> None:
    with urllib.request.urlopen(url) as response:
        dest.write_bytes(response.read())


def iter_files(directory: Path, pattern: str) -> list[Path]:
    return sorted(path for path in directory.glob(pattern) if path.is_file())


def parse_jimaku_entry_files(entry_html: str) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    for match in re.finditer(r'data-extra="(?P<json>.*?)"', entry_html):
        payload = html.unescape(match.group("json"))
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue
        name = obj.get("name")
        url = obj.get("url")
        if not name or not url:
            continue
        files.append(
            {
                "name": name,
                "url": urllib.parse.urljoin(JIMAKU_BASE_URL, url),
            }
        )
    return files


def normalize_jimaku_entry(entry: str) -> str:
    if entry.isdigit():
        return f"{JIMAKU_BASE_URL}/entry/{entry}"
    return entry


def parse_timestamp(value: str) -> float:
    hours, minutes, rest = value.split(":")
    seconds, millis = rest.split(",")
    return (
        int(hours) * 3600
        + int(minutes) * 60
        + int(seconds)
        + int(millis) / 1000.0
    )


def format_timestamp(value: float) -> str:
    if value < 0:
        value = 0.0
    millis_total = int(round(value * 1000))
    hours, rem = divmod(millis_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_srt_intervals(path: Path) -> list[tuple[float, float]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    intervals: list[tuple[float, float]] = []
    for start, end in TIMESTAMP_RE.findall(text):
        intervals.append((parse_timestamp(start), parse_timestamp(end)))
    return intervals


def parse_ass_intervals(path: Path) -> list[tuple[float, float]]:
    intervals: list[tuple[float, float]] = []
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        intervals.append((parse_ass_time(parts[1]), parse_ass_time(parts[2])))
    return intervals


def parse_ass_time(value: str) -> float:
    hours, minutes, seconds = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def score_overlap(
    target_intervals: list[tuple[float, float]],
    reference_intervals: list[tuple[float, float]],
    shift: float,
    step: float,
) -> int:
    end_time = max(
        max(end for _, end in target_intervals) + abs(shift),
        max(end for _, end in reference_intervals),
    )
    bins = int(end_time / step) + 3
    target_bins = bytearray(bins)
    reference_bins = bytearray(bins)

    for start, end in target_intervals:
        start += shift
        end += shift
        if end <= 0:
            continue
        start_index = max(0, int(start / step))
        end_index = min(bins - 1, int(end / step))
        for index in range(start_index, end_index + 1):
            target_bins[index] = 1

    for start, end in reference_intervals:
        start_index = max(0, int(start / step))
        end_index = min(bins - 1, int(end / step))
        for index in range(start_index, end_index + 1):
            reference_bins[index] = 1

    return sum(1 for left, right in zip(target_bins, reference_bins) if left and right)


def best_shift(
    target_intervals: list[tuple[float, float]],
    reference_intervals: list[tuple[float, float]],
    min_shift: float,
    max_shift: float,
    step: float,
    score_step: float,
) -> float:
    return best_shift_with_score(
        target_intervals=target_intervals,
        reference_intervals=reference_intervals,
        min_shift=min_shift,
        max_shift=max_shift,
        step=step,
        score_step=score_step,
    )[0]


def retime_text(text: str, shift: float) -> tuple[str, int]:
    def replace(match: re.Match[str]) -> str:
        start = parse_timestamp(match.group(1)) + shift
        end = parse_timestamp(match.group(2)) + shift
        if end < start:
            end = start
        return f"{format_timestamp(start)} --> {format_timestamp(end)}"

    return TIMESTAMP_RE.subn(replace, text)


def compile_episode_patterns(patterns: list[str] | None) -> list[re.Pattern[str]]:
    if not patterns:
        return list(DEFAULT_EPISODE_PATTERNS)
    return [re.compile(pattern, re.IGNORECASE) for pattern in patterns]


def extract_episode_number(name: str, patterns: list[re.Pattern[str]]) -> int | None:
    for pattern in patterns:
        match = pattern.search(name)
        if not match:
            continue
        try:
            return int(match.group(1))
        except (IndexError, ValueError):
            continue
    return None


def build_episode_map(
    paths: list[Path],
    patterns: list[re.Pattern[str]],
    label: str,
) -> dict[int, Path]:
    episode_map: dict[int, Path] = {}
    unresolved: list[str] = []
    for path in paths:
        episode = extract_episode_number(path.stem, patterns)
        if episode is None:
            unresolved.append(path.name)
            continue
        if episode in episode_map:
            first = episode_map[episode].name
            raise SystemExit(
                f"Multiple {label} files matched episode {episode:02d}: {first}, {path.name}"
            )
        episode_map[episode] = path

    if unresolved:
        names = ", ".join(unresolved)
        raise SystemExit(
            f"Could not determine episode numbers for {label} files: {names}"
        )
    return episode_map


def format_episode_list(episodes: list[int]) -> str:
    return ", ".join(f"{episode:02d}" for episode in episodes)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def json_safe_value(value: object) -> object:
    if isinstance(value, Path):
        return normalize_path_string(str(value))
    if isinstance(value, dict):
        return {str(key): json_safe_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [json_safe_value(item) for item in value]
    if isinstance(value, list):
        return [json_safe_value(item) for item in value]
    if isinstance(value, set):
        return [json_safe_value(item) for item in sorted(value, key=repr)]
    return value


def stable_json_dumps(payload: object) -> str:
    return json.dumps(json_safe_value(payload), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def read_json_object(path: Path) -> dict[str, object] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"Expected a JSON object in {path}")
    return payload


def command_argument_snapshot(args: argparse.Namespace) -> dict[str, object]:
    pathish_keys = {
        "anime_root",
        "backup_dir",
        "central_log_dir",
        "checkpoint_json",
        "input_dir",
        "media_dir",
        "offsets_json",
        "output_dir",
        "record_file",
        "subtitle_dir",
        "temp_dir",
        "video_dir",
    }
    payload: dict[str, object] = {}
    for key, value in vars(args).items():
        if key == "func" or value is None:
            continue
        if re.search(r"(secret|token|password|api[_-]?key)", key, re.IGNORECASE):
            payload[key] = REDACTED_VALUE
        elif key in pathish_keys:
            payload[key] = normalize_path_string(str(value))
        else:
            payload[key] = json_safe_value(value)
    return payload


def repo_version_info() -> dict[str, object]:
    repo_root = Path(__file__).resolve().parent
    if not (repo_root / ".git").exists():
        return {"source": "filesystem"}

    def git_output(command: list[str]) -> str | None:
        result = subprocess.run(
            ["git", *command],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            return None
        output = result.stdout.strip()
        return output or None

    sha = git_output(["rev-parse", "HEAD"])
    describe = git_output(["describe", "--always", "--dirty", "--tags"])
    status = git_output(["status", "--porcelain"])
    info: dict[str, object] = {"source": "git"}
    if sha is not None:
        info["sha"] = sha
        info["short_sha"] = sha[:12]
    if describe is not None:
        info["describe"] = describe
    if status is not None:
        info["dirty"] = bool(status)
    return info


def media_hygiene_root(log_dir_value: str | None = None) -> Path:
    return Path(log_dir_value).expanduser() if log_dir_value else MEDIA_HYGIENE_ROOT


def record_file_path(anime_root: Path, record_file_value: str | None = None) -> Path:
    if record_file_value:
        return Path(record_file_value).expanduser().resolve(strict=False)
    return anime_root / PLAYER_READY_RECORD_FILENAME


def title_lock_id(anime_root: Path) -> str:
    canonical_root = str(anime_root.resolve(strict=False))
    digest = hashlib.sha256(canonical_root.encode("utf-8")).hexdigest()[:12]
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", anime_root.name).strip("._-") or "anime"
    return f"{slug}-{digest}"


def lock_dir_path(log_root: Path, anime_root: Path) -> Path:
    return log_root / PLAYER_READY_LOCK_DIRNAME / f"{title_lock_id(anime_root)}.lock"


def is_process_alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire_directory_lock(lock_dir: Path, owner_payload: dict[str, object]) -> Path:
    lock_dir.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            lock_dir.mkdir()
        except FileExistsError:
            existing_owner = read_json_object(lock_dir / "owner.json")
            if existing_owner is not None and is_process_alive(existing_owner.get("pid")):
                owner_title = existing_owner.get("anime_title") or existing_owner.get("title") or "this title"
                owner_pid = existing_owner.get("pid")
                owner_task = existing_owner.get("task_id") or "unknown task"
                raise SystemExit(
                    f"Another run is already processing {owner_title} (pid {owner_pid}, task {owner_task}); "
                    f"lock: {lock_dir}"
                )
            shutil.rmtree(lock_dir, ignore_errors=True)
            continue
        break
    write_json_file(lock_dir / "owner.json", owner_payload)
    return lock_dir


def release_directory_lock(lock_dir: Path | None) -> None:
    if lock_dir is not None:
        shutil.rmtree(lock_dir, ignore_errors=True)


def append_jsonl_file(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = stable_json_dumps(payload) + "\n"
    fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def player_ready_record_matches(
    record: dict[str, object],
    run_fingerprint: str,
    expected_outputs: list[dict[str, object]],
) -> bool:
    if record.get("status") != "completed":
        return False
    if record.get("run_fingerprint") != run_fingerprint:
        return False
    if json_safe_value(record.get("planned_outputs")) != json_safe_value(expected_outputs):
        return False
    for item in expected_outputs:
        destination = item.get("destination")
        if not isinstance(destination, Path) and not isinstance(destination, str):
            return False
        if not Path(str(destination)).exists():
            return False
    return True


def build_player_ready_record(
    *,
    anime_root: Path,
    record_path: Path,
    central_log_path: Path,
    lock_path: Path,
    started_at: str,
    completed_at: str,
    run_fingerprint: str,
    args: argparse.Namespace,
    planned_outputs: list[dict[str, object]],
    source_summary: dict[str, object],
    output_file_counts: dict[str, int],
    validation_status: str,
    validation_checks: list[dict[str, object]],
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "command": "assemble-player-ready",
        "stage": "player-ready",
        "status": "completed",
        "anime_title": anime_root.name,
        "anime_root": normalize_path_string(str(anime_root)),
        "record_path": normalize_path_string(str(record_path)),
        "central_log_path": normalize_path_string(str(central_log_path)),
        "lock_path": normalize_path_string(str(lock_path)),
        "started_at": started_at,
        "completed_at": completed_at,
        "run_fingerprint": run_fingerprint,
        "task_id": os.environ.get("HERMES_KANBAN_TASK"),
        "workspace": os.environ.get("HERMES_KANBAN_WORKSPACE"),
        "git": repo_version_info(),
        "command_args": command_argument_snapshot(args),
        "source_paths": {
            "video_dir": normalize_path_string(args.video_dir),
            "subtitle_dir": normalize_path_string(args.subtitle_dir),
        },
        "output_paths": {
            "player_ready_dir": normalize_path_string(args.output_dir),
            "record_file": normalize_path_string(str(record_path)),
        },
        "source_summary": json_safe_value(source_summary),
        "output_file_counts": json_safe_value(output_file_counts),
        "planned_outputs": json_safe_value(planned_outputs),
        "validation": {
            "status": validation_status,
            "checks": json_safe_value(validation_checks),
        },
        "promotion_manifest_path": None,
        "quarantine_manifest_path": None,
    }


def write_json_file(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def maybe_write_json_file(path_value: str | None, payload: object) -> None:
    if path_value:
        write_json_file(Path(path_value), payload)


def normalize_path_string(path_value: str | None) -> str | None:
    if path_value is None:
        return None
    return str(Path(path_value).expanduser().resolve(strict=False))


def file_signature(path_value: str | None) -> dict[str, object] | None:
    if path_value is None:
        return None
    path = Path(path_value).expanduser()
    signature: dict[str, object] = {
        "path": str(path.resolve(strict=False)),
        "exists": path.exists(),
    }
    if path.is_file():
        stat = path.stat()
        signature["size"] = stat.st_size
        signature["mtime_ns"] = stat.st_mtime_ns
    return signature


def normalize_list(values: list[object] | None, *, sort_values: bool = False) -> list[object]:
    if not values:
        return []
    normalized = list(values)
    if sort_values:
        normalized = sorted(normalized)
    return normalized


def build_checkpoint_config(fields: dict[str, object]) -> dict[str, object]:
    return {
        key: value
        for key, value in fields.items()
        if value not in (None, [], {})
    }


def load_checkpoint(
    checkpoint_json: str | None,
    command: str,
    config: dict[str, object] | None = None,
) -> tuple[Path | None, dict[str, object]]:
    if not checkpoint_json:
        return None, {"command": command, "items": {}}

    path = Path(checkpoint_json)
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Invalid checkpoint JSON in {path}: {exc}") from exc
        if not isinstance(state, dict):
            raise SystemExit(f"Checkpoint file must contain a JSON object: {path}")
        existing_command = state.get("command")
        if existing_command not in (None, command):
            raise SystemExit(
                f"Checkpoint file {path} belongs to {existing_command!r}, not {command!r}"
            )
        items = state.get("items", {})
        if not isinstance(items, dict):
            raise SystemExit(f"Checkpoint file has invalid items map: {path}")
        existing_config = state.get("config")
        if existing_config is not None and config is not None and existing_config != config:
            raise SystemExit(
                f"Checkpoint file {path} was created for different {command} arguments"
            )
        state["command"] = command
        state["items"] = items
        if config is not None and existing_config is None:
            state["config"] = config
        return path, state

    state = {
        "command": command,
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "items": {},
    }
    if config is not None:
        state["config"] = config
    return path, state


def checkpoint_entry(state: dict[str, object], key: str) -> dict[str, object] | None:
    items = state.get("items")
    if not isinstance(items, dict):
        return None
    entry = items.get(key)
    if not isinstance(entry, dict):
        return None
    if entry.get("status") != "done":
        return None
    return entry


def save_checkpoint(
    checkpoint_path: Path | None,
    state: dict[str, object],
    key: str,
    payload: dict[str, object],
) -> None:
    items = state.setdefault("items", {})
    if not isinstance(items, dict):
        raise SystemExit("Checkpoint items state is invalid")
    items[key] = {"status": "done", **payload}
    state["updated_at"] = utc_now_iso()
    state["summary"] = {
        "completed": sum(
            1
            for item in items.values()
            if isinstance(item, dict) and item.get("status") == "done"
        )
    }
    if checkpoint_path is not None:
        write_json_file(checkpoint_path, state)


def reached_max_items(max_items: int | None, processed_count: int) -> bool:
    return max_items is not None and processed_count >= max_items


def resolve_jimaku_pattern(
    *,
    filter_regex: str | None,
    preset: str | None,
    default_preset: str | None = None,
) -> re.Pattern[str] | None:
    if filter_regex:
        return re.compile(filter_regex)
    if preset:
        return PRESET_PATTERNS[preset]
    if default_preset:
        return PRESET_PATTERNS[default_preset]
    return None


def collect_jimaku_srt_files(
    entry_url: str,
    pattern: re.Pattern[str] | None,
    subtitle_patterns: list[re.Pattern[str]],
) -> list[dict[str, object]]:
    entry_html = fetch_text(entry_url)
    files = parse_jimaku_entry_files(entry_html)
    items: list[dict[str, object]] = []
    for item in files:
        if not item["name"].endswith(".srt"):
            continue
        if pattern is not None and not pattern.search(item["name"]):
            continue
        items.append(
            {
                "name": item["name"],
                "url": item["url"],
                "episode": extract_episode_number(item["name"], subtitle_patterns),
            }
        )
    items.sort(
        key=lambda item: (
            item["episode"] is None,
            item["episode"] if item["episode"] is not None else 999,
            item["name"],
        )
    )
    return items


def build_jimaku_download_plan(
    items: list[dict[str, object]],
    rename_template: str,
) -> list[dict[str, object]]:
    planned: list[dict[str, object]] = []
    destinations: dict[str, str] = {}
    for item in items:
        episode = item["episode"]
        try:
            destination_name = rename_template.format(
                episode=episode if episode is not None else "",
                original_name=item["name"],
                stem=Path(str(item["name"])).stem,
            )
        except (IndexError, KeyError, ValueError) as exc:
            raise SystemExit(f"Invalid --rename-template: {exc}") from exc

        if not destination_name:
            raise SystemExit("--rename-template produced an empty destination name")
        if destination_name in destinations:
            other_name = destinations[destination_name]
            raise SystemExit(
                "Multiple Jimaku files would write to the same destination "
                f"{destination_name!r}: {other_name}, {item['name']}. "
                "Use a different --rename-template or a tighter filter."
            )

        destinations[destination_name] = str(item["name"])
        planned.append({**item, "destination_name": destination_name})
    return planned


def require_intervals(
    intervals: list[tuple[float, float]],
    *,
    label: str,
    path: Path,
) -> list[tuple[float, float]]:
    if not intervals:
        raise SystemExit(f"No {label} found in {path}")
    return intervals


def same_path(left: Path, right: Path) -> bool:
    try:
        return left.resolve() == right.resolve()
    except FileNotFoundError:
        return False


def appledouble_sidecar_path(path: Path) -> Path:
    return path.with_name(f"._{path.name}")


def remove_appledouble_sidecar(path: Path) -> None:
    # On macOS volumes that externalize resource forks, copying media can leave
    # a visible AppleDouble companion file ("._name.ext"). Strip it so player-
    # ready output counts reflect only the media assets we intended to place.
    sidecar = appledouble_sidecar_path(path)
    try:
        sidecar.unlink()
    except FileNotFoundError:
        pass


def placement_prefix(plan: bool) -> str:
    return "PLAN " if plan else ""


def existing_place_file_action(
    source: Path,
    dest: Path,
    link_mode: str,
    overwrite: bool,
    *,
    plan: bool,
) -> str | None:
    if same_path(source, dest):
        if not plan:
            remove_appledouble_sidecar(dest)
        print(f"{placement_prefix(plan)}KEEP {dest.name}")
        return "keep"

    if not dest.exists():
        return None

    if not overwrite:
        if not plan:
            remove_appledouble_sidecar(dest)
        print(f"{placement_prefix(plan)}SKIP {dest.name}")
        return "skip"

    if plan:
        print(f"PLAN REPLACE {source} -> {dest}")
        return link_mode

    dest.unlink()
    remove_appledouble_sidecar(dest)
    return None


def write_placed_file(source: Path, dest: Path, link_mode: str) -> str:
    print(f"ADD {source} -> {dest}")
    if link_mode == "copy":
        shutil.copy2(source, dest)
        remove_appledouble_sidecar(dest)
        return "copy"
    dest.hardlink_to(source)
    return "hardlink"


def place_file(source: Path, dest: Path, link_mode: str, overwrite: bool, *, plan: bool = False) -> str:
    existing_action = existing_place_file_action(source, dest, link_mode, overwrite, plan=plan)
    if existing_action is not None:
        return existing_action

    if plan:
        print(f"PLAN ADD {source} -> {dest}")
        return link_mode

    return write_placed_file(source, dest, link_mode)


def normalize_language_aliases(value: str | None) -> set[str]:
    if value is None:
        return set()
    normalized = value.strip().lower()
    for aliases in LANGUAGE_ALIASES.values():
        if normalized in aliases:
            return set(aliases)
    return {normalized}


def score_subtitle_stream(
    stream_info: dict[str, object],
    reference_language: str | None = None,
) -> int:
    tags = stream_info.get("tags", {})
    if not isinstance(tags, dict):
        tags = {}
    disposition = stream_info.get("disposition", {})
    if not isinstance(disposition, dict):
        disposition = {}

    title = str(tags.get("title", "")).lower()
    stream_language = str(tags.get("language", "")).lower()
    codec_name = str(stream_info.get("codec_name", "")).lower()
    language_aliases = normalize_language_aliases(reference_language)

    score = 0
    if codec_name in IMAGE_BASED_SUBTITLE_CODECS:
        score -= 500
    else:
        score += 25

    if language_aliases:
        if stream_language in language_aliases:
            score += 100
        elif stream_language:
            score -= 10

    if any(keyword in title for keyword in ("commentary", "comment", "comms")):
        score -= 200
    if any(keyword in title for keyword in ("signs", "songs", "s&s", "sign", "song")):
        score -= 150
    if "forced" in title:
        score -= 100

    if disposition.get("comment", 0):
        score -= 200
    if disposition.get("forced", 0):
        score -= 100
    if disposition.get("default", 0):
        score += 10

    if any(keyword in title for keyword in ("full", "dialogue", "dialog")):
        score += 20
    if any(keyword in title for keyword in ("sdh", "cc", "hearing impaired")):
        score += 15

    if codec_name in {"subrip", "srt"}:
        score += 5
    elif codec_name in {"ass", "ssa", "webvtt", "mov_text"}:
        score += 2

    return score


def probe_media_streams(ffprobe: str, media_path: Path) -> list[dict[str, object]]:
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "stream=index,codec_name,codec_type:stream_tags=language,title:stream_disposition=default,forced,comment",
        "-of",
        "json",
        str(media_path),
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(
            f"Failed to inspect subtitle streams in {media_path}: {result.stderr.strip()}"
        )

    payload = json.loads(result.stdout or "{}")
    streams = payload.get("streams", [])
    if not isinstance(streams, list):
        raise SystemExit(f"Invalid ffprobe stream payload for {media_path}")
    return [stream for stream in streams if isinstance(stream, dict)]


def select_best_embedded_reference_stream(
    streams: list[dict[str, object]],
    reference_language: str | None,
) -> dict[str, object] | None:
    ranked_streams: list[dict[str, object]] = []
    relative_index = 0
    for stream in streams:
        if stream.get("codec_type") != "subtitle":
            continue
        ranked_streams.append(
            {
                "relative_index": relative_index,
                "score": score_subtitle_stream(stream, reference_language),
                "stream": stream,
            }
        )
        relative_index += 1

    if not ranked_streams:
        return None

    ranked_streams.sort(key=lambda item: int(item["score"]), reverse=True)
    best = ranked_streams[0]
    if int(best["score"]) <= 0:
        return None
    return best


def normalize_srt_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    return normalized.rstrip() + "\n"


def repair_srt_text(text: str) -> str:
    normalized = normalize_srt_text(text)
    lines = normalized.splitlines()
    cues: list[dict[str, object]] = []
    index = 0

    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            index += 1
            continue

        timestamp_line = ""
        if TIMESTAMP_RE.fullmatch(stripped):
            timestamp_line = stripped
            index += 1
        elif (
            stripped.isdigit()
            and index + 1 < len(lines)
            and TIMESTAMP_RE.fullmatch(lines[index + 1].strip())
        ):
            timestamp_line = lines[index + 1].strip()
            index += 2
        else:
            index += 1
            continue

        match = TIMESTAMP_RE.fullmatch(timestamp_line)
        if not match:
            continue

        text_lines: list[str] = []
        while index < len(lines):
            current = lines[index]
            current_stripped = current.strip()
            if current_stripped.isdigit():
                if (
                    index + 1 < len(lines)
                    and TIMESTAMP_RE.fullmatch(lines[index + 1].strip())
                ):
                    break
            elif TIMESTAMP_RE.fullmatch(current_stripped):
                break

            if current_stripped:
                text_lines.append(current.strip())
            index += 1

        cues.append(
            {
                "start": parse_timestamp(match.group(1)),
                "end": parse_timestamp(match.group(2)),
                "text": "\n".join(text_lines).strip(),
            }
        )

    if not cues:
        return normalized

    parts: list[str] = []
    for cue_index, cue in enumerate(cues, start=1):
        parts.append(str(cue_index))
        parts.append(
            f"{format_timestamp(float(cue['start']))} --> {format_timestamp(float(cue['end']))}"
        )
        text_value = str(cue["text"]).strip()
        if text_value:
            parts.append(text_value)
        parts.append("")
    return "\n".join(parts).rstrip() + "\n"


def sanitize_srt_path(path: Path) -> Path:
    path.write_text(
        repair_srt_text(path.read_text(encoding="utf-8-sig", errors="replace")),
        encoding="utf-8",
    )
    return path


def copy_or_convert_subtitle_to_srt(ffmpeg: str, source: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() == ".srt":
        dest.write_text(
            repair_srt_text(source.read_text(encoding="utf-8-sig", errors="replace")),
            encoding="utf-8",
        )
        return dest

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-c:s",
        "srt",
        str(dest),
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(
            f"Failed to convert subtitle {source} to SRT: {result.stderr.strip()}"
        )
    return sanitize_srt_path(dest)


def extract_subtitle_stream_to_srt(
    ffmpeg: str,
    media_path: Path,
    relative_index: int,
    dest: Path,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(media_path),
        "-map",
        f"0:s:{relative_index}",
        "-c:s",
        "srt",
        str(dest),
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(
            f"Failed to extract subtitle stream 0:s:{relative_index} from {media_path}: "
            f"{result.stderr.strip()}"
        )
    return sanitize_srt_path(dest)


def select_best_sidecar_reference(
    media_path: Path,
    target_subtitle: Path,
    reference_language: str | None,
) -> tuple[Path, int] | None:
    language_aliases = normalize_language_aliases(reference_language)
    candidates: list[tuple[int, Path]] = []
    seen_paths: set[Path] = set()
    search_directories = [media_path.parent]
    if target_subtitle.parent != media_path.parent:
        search_directories.append(target_subtitle.parent)

    for directory in search_directories:
        for suffix in TEXT_SUBTITLE_SUFFIXES:
            for path in directory.glob(f"{media_path.stem}*{suffix}"):
                if not path.is_file():
                    continue
                resolved = path.resolve(strict=False)
                if resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                if same_path(path, target_subtitle):
                    continue
                if path.parent.name == "_before_sync":
                    continue
                if any(path.name.endswith(variant_suffix) for variant_suffix in SYNC_VARIANT_SUFFIXES.values()):
                    continue

                tokens = {
                    token
                    for token in re.split(r"[.\s_-]+", path.stem.lower())
                    if token
                }
                score = 0
                if path.stem.startswith(f"{media_path.stem}."):
                    score += 20
                if path.parent == media_path.parent:
                    score += 10
                if language_aliases:
                    if tokens & language_aliases:
                        score += 100
                    else:
                        score -= 10
                if any(token in {"commentary", "comment", "comms"} for token in tokens):
                    score -= 200
                if any(token in {"signs", "songs", "sign", "song", "forced"} for token in tokens):
                    score -= 100
                if any(token in {"full", "dialogue", "dialog"} for token in tokens):
                    score += 20
                if any(token in {"sdh", "cc"} for token in tokens):
                    score += 10
                candidates.append((score, path))

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0], reverse=True)
    best_score, best_path = candidates[0]
    if best_score <= 0:
        return None
    return best_path, best_score


def resolve_reference_subtitle(
    ffmpeg: str,
    ffprobe: str,
    media_path: Path,
    target_subtitle: Path,
    reference_language: str | None,
    temp_root: Path,
) -> dict[str, object] | None:
    sidecar_reference = select_best_sidecar_reference(
        media_path,
        target_subtitle,
        reference_language,
    )
    if sidecar_reference is not None:
        source_path, score = sidecar_reference[0], sidecar_reference[1]
        normalized_path = temp_root / f"{media_path.stem}.reference.sidecar.srt"
        copy_or_convert_subtitle_to_srt(ffmpeg, source_path, normalized_path)
        return {
            "kind": "sidecar",
            "path": str(normalized_path),
            "source": str(source_path),
            "score": score,
        }

    streams = probe_media_streams(ffprobe, media_path)
    embedded_reference = select_best_embedded_reference_stream(
        streams,
        reference_language,
    )
    if embedded_reference is None:
        return None

    stream_info = embedded_reference["stream"]
    normalized_path = temp_root / f"{media_path.stem}.reference.embedded.srt"
    extract_subtitle_stream_to_srt(
        ffmpeg,
        media_path,
        int(embedded_reference["relative_index"]),
        normalized_path,
    )
    tags = stream_info.get("tags", {})
    if not isinstance(tags, dict):
        tags = {}
    return {
        "kind": "embedded",
        "path": str(normalized_path),
        "score": int(embedded_reference["score"]),
        "relative_index": int(embedded_reference["relative_index"]),
        "language": str(tags.get("language", "")),
        "title": str(tags.get("title", "")),
    }


def sync_variant_path(target_subtitle: Path, strategy: str) -> Path:
    suffix = SYNC_VARIANT_SUFFIXES[strategy]
    return target_subtitle.with_name(f"{target_subtitle.stem}{suffix}")


def parse_srt_cues(path: Path) -> list[dict[str, object]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    blocks = re.split(r"\n\s*\n", normalize_srt_text(text).strip())
    cues: list[dict[str, object]] = []
    for block in blocks:
        lines = [line.rstrip("\n") for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        timestamp_line = lines[0]
        text_lines = lines[1:]
        if len(lines) > 1 and TIMESTAMP_RE.fullmatch(lines[1]):
            timestamp_line = lines[1]
            text_lines = lines[2:]
        match = TIMESTAMP_RE.fullmatch(timestamp_line)
        if not match:
            continue
        cues.append(
            {
                "index": len(cues) + 1,
                "start": parse_timestamp(match.group(1)),
                "end": parse_timestamp(match.group(2)),
                "text": "\n".join(text_lines).strip(),
            }
        )
    return cues


def write_srt_cues(path: Path, cues: list[dict[str, object]]) -> None:
    parts: list[str] = []
    for index, cue in enumerate(cues, start=1):
        start = format_timestamp(float(cue["start"]))
        end = format_timestamp(float(cue["end"]))
        text = str(cue["text"]).strip()
        parts.append(f"{index}\n{start} --> {end}\n{text}".rstrip())
    path.write_text("\n\n".join(parts).rstrip() + "\n", encoding="utf-8")


def normalize_alignment_text(text: str) -> str:
    stripped = SUBTITLE_TAG_RE.sub(" ", text)
    return re.sub(r"[\W_]+", "", stripped.casefold())


def similarity_ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()


def ai_backend_available() -> bool:
    return (
        importlib.util.find_spec("faster_whisper") is not None
        or importlib.util.find_spec("whisper") is not None
    )


def transcribe_media_segments(
    media_path: Path,
    *,
    model_name: str,
    language: str = "ja",
) -> dict[str, object]:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        WhisperModel = None

    if WhisperModel is not None:
        device = "cpu"
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                device = "cuda"
        except ImportError:
            device = "cpu"

        compute_type = "float16" if device == "cuda" else "int8"
        model = WhisperModel(model_name, device=device, compute_type=compute_type)
        segments_iter, _ = model.transcribe(
            str(media_path),
            language=language,
            task="transcribe",
            vad_filter=True,
        )
        segments = [
            {
                "start": float(segment.start),
                "end": float(segment.end),
                "text": str(segment.text).strip(),
            }
            for segment in segments_iter
            if str(segment.text).strip()
        ]
        return {
            "backend": "faster-whisper",
            "device": device,
            "segments": segments,
        }

    try:
        import whisper  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "AI sync requires a local Whisper backend. Install either "
            "'faster-whisper' or 'openai-whisper'."
        ) from exc

    model = whisper.load_model(model_name)
    result = model.transcribe(
        str(media_path),
        language=language,
        task="transcribe",
        verbose=False,
    )
    segments = [
        {
            "start": float(segment["start"]),
            "end": float(segment["end"]),
            "text": str(segment["text"]).strip(),
        }
        for segment in result.get("segments", [])
        if str(segment.get("text", "")).strip()
    ]
    return {
        "backend": "openai-whisper",
        "device": "unknown",
        "segments": segments,
    }


def align_subtitle_cues_to_transcript(
    cues: list[dict[str, object]],
    transcript_segments: list[dict[str, object]],
) -> dict[str, object]:
    normalized_segments = [
        normalize_alignment_text(str(segment["text"]))
        for segment in transcript_segments
    ]
    aligned_cues: list[dict[str, object]] = []
    scores: list[float] = []
    cursor = 0

    for cue in cues:
        normalized_cue = normalize_alignment_text(str(cue["text"]))
        if not normalized_cue or not transcript_segments:
            aligned_cues.append(dict(cue))
            continue

        best_match: dict[str, object] | None = None
        upper_bound = min(len(transcript_segments) - 1, cursor + 12)
        for start_index in range(cursor, upper_bound + 1):
            combined = ""
            for end_index in range(start_index, min(len(transcript_segments), start_index + 8)):
                combined += normalized_segments[end_index]
                if not combined:
                    continue
                score = similarity_ratio(normalized_cue, combined)
                length_gap = abs(len(normalized_cue) - len(combined)) / max(
                    len(normalized_cue),
                    len(combined),
                )
                adjusted_score = score - (length_gap * 0.1)
                if best_match is None or adjusted_score > float(best_match["adjusted_score"]):
                    best_match = {
                        "start_index": start_index,
                        "end_index": end_index,
                        "score": score,
                        "adjusted_score": adjusted_score,
                    }
                if len(combined) > max(len(normalized_cue) * 2, 80):
                    break

        if best_match is None:
            aligned_cues.append(dict(cue))
            continue

        start_segment = transcript_segments[int(best_match["start_index"])]
        end_segment = transcript_segments[int(best_match["end_index"])]
        new_start = float(start_segment["start"])
        new_end = float(end_segment["end"])
        if aligned_cues:
            previous_end = float(aligned_cues[-1]["end"])
            if new_start < previous_end:
                new_start = previous_end
            if new_end < new_start:
                new_end = new_start

        aligned_cues.append(
            {
                "index": cue["index"],
                "start": new_start,
                "end": new_end,
                "text": cue["text"],
            }
        )
        cursor = max(cursor, int(best_match["end_index"]) + 1)
        scores.append(float(best_match["score"]))

    average_score = sum(scores) / len(scores) if scores else 0.0
    low_confidence = sum(1 for score in scores if score < 0.35)
    return {
        "cues": aligned_cues,
        "average_similarity": average_score,
        "matched_cues": len(scores),
        "low_confidence_cues": low_confidence,
        "transcript_segment_count": len(transcript_segments),
    }


def best_shift_with_score(
    target_intervals: list[tuple[float, float]],
    reference_intervals: list[tuple[float, float]],
    min_shift: float,
    max_shift: float,
    step: float,
    score_step: float,
) -> tuple[float, int]:
    best_value: float | None = None
    best_score = -1
    current = min_shift
    while current <= max_shift + 1e-9:
        overlap = score_overlap(target_intervals, reference_intervals, current, score_step)
        if overlap > best_score or (
            overlap == best_score
            and best_value is not None
            and abs(current) < abs(best_value)
        ):
            best_score = overlap
            best_value = current
        current = round(current + step, 10)

    if best_value is None:
        raise RuntimeError("Unable to calculate a timing shift")
    return best_value, best_score


def convert_chrome_checkpoint_config(
    args: argparse.Namespace,
    output_dir: Path,
) -> dict[str, object]:
    return build_checkpoint_config(
        {
            "input_dir": normalize_path_string(args.input_dir),
            "output_dir": normalize_path_string(str(output_dir)),
            "pattern": args.pattern,
            "audio_bitrate": args.audio_bitrate,
            "video_map": args.video_map,
            "overwrite": args.overwrite,
        }
    )


def build_convert_chrome_command(
    ffmpeg: str,
    source: Path,
    dest: Path,
    args: argparse.Namespace,
) -> list[str]:
    ffmpeg_overwrite_flag = "-y" if args.overwrite else "-n"
    return [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        ffmpeg_overwrite_flag,
        "-i",
        str(source),
        "-map",
        args.video_map,
        "-map",
        "0:a",
        "-map",
        "0:s?",
        "-map",
        "0:t?",
        "-map_metadata",
        "0",
        "-map_chapters",
        "0",
        "-c",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        args.audio_bitrate,
        str(dest),
    ]


def save_convert_chrome_checkpoint(
    checkpoint_path: Path | None,
    checkpoint_state: dict[str, object],
    key: str,
    source: Path,
    dest: Path,
    result: str,
) -> None:
    save_checkpoint(
        checkpoint_path,
        checkpoint_state,
        key,
        {
            "source": str(source),
            "destination": str(dest),
            "result": result,
        },
    )


def skip_existing_convert_output(
    args: argparse.Namespace,
    checkpoint_path: Path | None,
    checkpoint_state: dict[str, object],
    key: str,
    source: Path,
    dest: Path,
) -> bool:
    if not dest.exists() or args.overwrite:
        return False

    print(f"SKIP {dest.name}")
    if not args.plan:
        save_convert_chrome_checkpoint(
            checkpoint_path,
            checkpoint_state,
            key,
            source,
            dest,
            "skipped-existing",
        )
    return True


def process_convert_chrome_source(
    ffmpeg: str,
    output_dir: Path,
    args: argparse.Namespace,
    checkpoint_path: Path | None,
    checkpoint_state: dict[str, object],
    source: Path,
) -> bool:
    dest = output_dir / source.name
    key = source.name
    existing_entry = checkpoint_entry(checkpoint_state, key)
    if existing_entry is not None and dest.exists() and not args.overwrite:
        print(f"RESUME {dest.name}")
        return False
    if skip_existing_convert_output(args, checkpoint_path, checkpoint_state, key, source, dest):
        return False

    cmd = build_convert_chrome_command(ffmpeg, source, dest, args)
    if args.plan:
        print(f"PLAN CONVERT {source} -> {dest}")
    else:
        run(cmd)
        save_convert_chrome_checkpoint(
            checkpoint_path,
            checkpoint_state,
            key,
            source,
            dest,
            "converted",
        )
    return True


def command_convert_chrome(args: argparse.Namespace) -> int:
    ffmpeg = "ffmpeg" if args.plan else ensure_tool("ffmpeg")
    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir) if args.output_dir else input_dir / "Chrome AAC"
    if not args.plan:
        output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "convert-chrome",
        convert_chrome_checkpoint_config(args, output_dir),
    )

    mkv_files = iter_files(input_dir, args.pattern)
    if not mkv_files:
        raise SystemExit(f"No files matched {args.pattern!r} in {input_dir}")

    processed_count = 0
    for source in mkv_files:
        processed = process_convert_chrome_source(
            ffmpeg,
            output_dir,
            args,
            checkpoint_path,
            checkpoint_state,
            source,
        )
        if not processed:
            continue
        processed_count += 1
        if reached_max_items(args.max_items, processed_count):
            print(
                f"STOP after {processed_count} converted file(s); "
                "rerun with the same checkpoint to continue."
            )
            break
    return 0


def command_list_jimaku(args: argparse.Namespace) -> int:
    entry_url = normalize_jimaku_entry(args.entry)
    pattern = resolve_jimaku_pattern(
        filter_regex=args.filter_regex,
        preset=args.preset,
    )
    subtitle_patterns = compile_episode_patterns(args.subtitle_episode_regex)
    if pattern is not None and pattern.groups:
        subtitle_patterns = [pattern, *subtitle_patterns]

    items = collect_jimaku_srt_files(entry_url, pattern, subtitle_patterns)
    if not items:
        raise SystemExit("No Jimaku subtitle files matched the requested filter")

    if args.json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return 0

    for item in items:
        episode = item["episode"]
        episode_text = "" if episode is None else f"{episode:02d}"
        print(f"{episode_text}\t{item['name']}\t{item['url']}")
    return 0


def command_download_jimaku(args: argparse.Namespace) -> int:
    entry_url = normalize_jimaku_entry(args.entry)
    output_dir = Path(args.output_dir)
    if not args.plan:
        output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "download-jimaku",
        build_checkpoint_config(
            {
                "entry_url": entry_url,
                "output_dir": normalize_path_string(args.output_dir),
                "preset": args.preset,
                "filter_regex": args.filter_regex,
                "rename_template": args.rename_template,
                "episode": normalize_list(args.episode, sort_values=True),
                "exact_name": normalize_list(args.exact_name, sort_values=True),
                "subtitle_episode_regex": normalize_list(args.subtitle_episode_regex),
                "overwrite": args.overwrite,
            }
        ),
    )

    pattern = resolve_jimaku_pattern(
        filter_regex=args.filter_regex,
        preset=args.preset,
        default_preset="webrip-netflix-ja-cc",
    )
    if pattern is None:
        raise SystemExit("download-jimaku requires either --preset or --filter-regex")

    subtitle_patterns = compile_episode_patterns(args.subtitle_episode_regex)
    if pattern.groups:
        subtitle_patterns = [pattern, *subtitle_patterns]

    matches = collect_jimaku_srt_files(entry_url, pattern, subtitle_patterns)
    if not matches:
        raise SystemExit("No Jimaku subtitle files matched the requested filter")

    selected = matches

    if args.exact_name:
        exact_names = set(args.exact_name)
        selected = [item for item in selected if item["name"] in exact_names]
        missing_names = sorted(exact_names - {item["name"] for item in selected})
        if missing_names:
            raise SystemExit(
                "Jimaku file names not found after filtering: " + ", ".join(missing_names)
            )

    if args.episode:
        requested_episodes = set(args.episode)
        selected = [item for item in selected if item["episode"] in requested_episodes]

        selected_by_episode: dict[int, dict[str, object]] = {}
        for item in selected:
            episode = item["episode"]
            if episode is None:
                continue
            if episode in selected_by_episode:
                other = selected_by_episode[episode]["name"]
                raise SystemExit(
                    f"Multiple Jimaku files matched requested episode {episode:02d}: "
                    f"{other}, {item['name']}. Use --exact-name or a tighter filter."
                )
            selected_by_episode[episode] = item

        missing_episodes = sorted(requested_episodes - set(selected_by_episode))
        if missing_episodes:
            raise SystemExit(
                "Requested episodes not found after filtering: "
                f"{format_episode_list(missing_episodes)}"
            )

    planned_downloads = build_jimaku_download_plan(selected, args.rename_template)
    report: list[dict[str, object]] = []
    processed_count = 0
    for item in planned_downloads:
        episode = item["episode"]
        destination_name = str(item["destination_name"])
        destination = output_dir / destination_name
        key = destination_name
        existing_entry = checkpoint_entry(checkpoint_state, key)
        if existing_entry is not None and destination.exists() and not args.overwrite:
            print(f"RESUME {destination.name}")
            report.append(
                {
                    "name": existing_entry["name"],
                    "episode": existing_entry.get("episode"),
                    "destination": str(existing_entry["destination"]),
                    "status": "resumed",
                }
            )
            if not args.plan:
                maybe_write_json_file(args.output_json, report)
            continue
        if destination.exists() and not args.overwrite:
            print(f"SKIP {destination.name}")
            payload = {
                "name": item["name"],
                "episode": episode,
                "destination": str(destination),
                "result": "skipped-existing",
            }
            if not args.plan:
                save_checkpoint(
                    checkpoint_path,
                    checkpoint_state,
                    key,
                    payload,
                )
            report.append(
                {
                    "name": item["name"],
                    "episode": episode,
                    "destination": str(destination),
                    "status": "skipped",
                }
            )
            if not args.plan:
                maybe_write_json_file(args.output_json, report)
            continue
        if args.plan:
            print(f"PLAN DOWNLOAD {item['name']} -> {destination.name}")
        else:
            print(f"DOWNLOAD {item['name']} -> {destination.name}")
            download_file(str(item["url"]), destination)
            save_checkpoint(
                checkpoint_path,
                checkpoint_state,
                key,
                {
                    "name": item["name"],
                    "episode": episode,
                    "destination": str(destination),
                    "result": "downloaded",
                },
            )
        report.append(
            {
                "name": item["name"],
                "episode": episode,
                "destination": str(destination),
                "status": "planned" if args.plan else "downloaded",
            }
        )
        if not args.plan:
            maybe_write_json_file(args.output_json, report)
        processed_count += 1
        if reached_max_items(args.max_items, processed_count):
            print(
                f"STOP after {processed_count} downloaded subtitle(s); "
                "rerun with the same checkpoint to continue."
            )
            break

    if args.output_json and not args.plan:
        maybe_write_json_file(args.output_json, report)
        print(f"Wrote {Path(args.output_json)}")
    return 0


def build_sync_work_items(
    media_dir: Path,
    subtitle_dir: Path,
    media_pattern: str,
    subtitle_ext: str,
) -> list[tuple[Path, Path | None]]:
    media_files = iter_files(media_dir, media_pattern)
    if not media_files:
        raise SystemExit(f"No files matched {media_pattern!r} in {media_dir}")

    subtitle_files = iter_files(subtitle_dir, f"*{subtitle_ext}")
    subtitle_map = {subtitle.stem: subtitle for subtitle in subtitle_files}
    single_subtitle = subtitle_files[0] if len(media_files) == 1 and len(subtitle_files) == 1 else None
    return [
        (media_file, subtitle_map.get(media_file.stem) or single_subtitle)
        for media_file in media_files
    ]


def ensure_sync_backup(target_subtitle: Path) -> Path:
    backup_dir = target_subtitle.parent / "_before_sync"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / target_subtitle.name
    if not backup_path.exists():
        shutil.copy2(target_subtitle, backup_path)
    return backup_path


def run_alass_alignment(
    alass: str,
    reference_subtitle: Path,
    original_subtitle: Path,
    variant_path: Path,
) -> str:
    cmd = [
        alass,
        str(reference_subtitle),
        str(original_subtitle),
        str(variant_path),
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(
            f"alass failed for {original_subtitle.name}: {result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def run_shift_sync(
    original_subtitle: Path,
    reference_subtitle: Path,
    variant_path: Path,
    *,
    min_shift: float,
    max_shift: float,
    search_step: float,
    score_step: float,
) -> dict[str, object]:
    target_text = normalize_srt_text(
        original_subtitle.read_text(encoding="utf-8-sig", errors="replace")
    )
    target_intervals = require_intervals(
        parse_srt_intervals(original_subtitle),
        label="SRT cue timings",
        path=original_subtitle,
    )
    reference_intervals = require_intervals(
        parse_srt_intervals(reference_subtitle),
        label="reference subtitle cues",
        path=reference_subtitle,
    )
    shift, overlap_score = best_shift_with_score(
        target_intervals=target_intervals,
        reference_intervals=reference_intervals,
        min_shift=min_shift,
        max_shift=max_shift,
        step=search_step,
        score_step=score_step,
    )
    new_text, cue_count = retime_text(target_text, shift)
    variant_path.write_text(normalize_srt_text(new_text), encoding="utf-8")
    return {
        "shift_seconds": shift,
        "overlap_score": overlap_score,
        "cue_count": cue_count,
    }


def run_ai_sync(
    media_path: Path,
    original_subtitle: Path,
    variant_path: Path,
    *,
    ai_model: str,
) -> dict[str, object]:
    transcript = transcribe_media_segments(
        media_path,
        model_name=ai_model,
        language="ja",
    )
    transcript_segments = transcript.get("segments", [])
    if not isinstance(transcript_segments, list) or not transcript_segments:
        raise SystemExit(f"AI sync did not return transcript segments for {media_path}")

    cues = parse_srt_cues(original_subtitle)
    if not cues:
        raise SystemExit(f"No SRT cues found in {original_subtitle}")

    alignment = align_subtitle_cues_to_transcript(cues, transcript_segments)
    write_srt_cues(variant_path, alignment["cues"])
    return {
        "backend": transcript["backend"],
        "device": transcript["device"],
        "average_similarity": alignment["average_similarity"],
        "matched_cues": alignment["matched_cues"],
        "low_confidence_cues": alignment["low_confidence_cues"],
        "transcript_segment_count": alignment["transcript_segment_count"],
    }


def command_sync_subtitles(args: argparse.Namespace) -> int:
    media_dir = Path(args.media_dir)
    subtitle_dir = Path(args.subtitle_dir) if args.subtitle_dir else media_dir
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "sync-subtitles",
        build_checkpoint_config(
            {
                "media_dir": normalize_path_string(args.media_dir),
                "subtitle_dir": normalize_path_string(str(subtitle_dir)),
                "media_pattern": args.media_pattern,
                "subtitle_ext": args.subtitle_ext,
                "mode": args.mode,
                "reference_language": args.reference_language,
                "ai_model": args.ai_model,
                "allow_missing_subtitles": args.allow_missing_subtitles,
                "min_shift": args.min_shift,
                "max_shift": args.max_shift,
                "search_step": args.search_step,
                "score_step": args.score_step,
                "overwrite": args.overwrite,
            }
        ),
    )
    work_items = build_sync_work_items(
        media_dir=media_dir,
        subtitle_dir=subtitle_dir,
        media_pattern=args.media_pattern,
        subtitle_ext=args.subtitle_ext,
    )

    needs_reference_lookup = args.mode in {"auto", "alass", "shift"}
    ffmpeg = ensure_tool("ffmpeg") if needs_reference_lookup else None
    ffprobe = ensure_tool("ffprobe") if needs_reference_lookup else None
    temp_root = subtitle_dir / f"anitools_sync_{uuid.uuid4().hex[:8]}"
    temp_root.mkdir(parents=True, exist_ok=False)

    report: dict[str, dict[str, object]] = {}
    processed_count = 0

    try:
        for media_path, target_subtitle in work_items:
            if target_subtitle is None:
                if args.allow_missing_subtitles:
                    print(f"SKIP {media_path.name} (missing subtitle to sync)")
                    continue
                raise SystemExit(
                    f"Missing subtitle for {media_path.name}. Run pair-subtitles or assemble-player-ready first, "
                    f"or place a matching {args.subtitle_ext} beside the media."
                )

            key = media_path.stem
            existing_entry = checkpoint_entry(checkpoint_state, key)
            expected_variant = None
            if existing_entry is not None:
                strategy = existing_entry.get("strategy")
                if isinstance(strategy, str) and strategy in SYNC_VARIANT_SUFFIXES:
                    expected_variant = sync_variant_path(target_subtitle, strategy)
            backup_path = target_subtitle.parent / "_before_sync" / target_subtitle.name
            if (
                existing_entry is not None
                and expected_variant is not None
                and backup_path.exists()
                and expected_variant.exists()
                and target_subtitle.exists()
                and not args.overwrite
            ):
                print(f"RESUME {target_subtitle.name}")
                report[target_subtitle.name] = {
                    "strategy": existing_entry.get("strategy"),
                    "variant": str(expected_variant),
                    "winner": str(target_subtitle),
                    "backup": str(backup_path),
                    "status": "resumed",
                }
                maybe_write_json_file(args.output_json, report)
                continue

            source_subtitle = ensure_sync_backup(target_subtitle)
            reference_info = None
            dependency_info = {
                "alass_available": shutil.which("alass") is not None,
                "ai_available": ai_backend_available(),
            }

            if needs_reference_lookup:
                assert ffmpeg is not None
                assert ffprobe is not None
                reference_info = resolve_reference_subtitle(
                    ffmpeg=ffmpeg,
                    ffprobe=ffprobe,
                    media_path=media_path,
                    target_subtitle=target_subtitle,
                    reference_language=args.reference_language,
                    temp_root=temp_root,
                )

            strategy = args.mode
            if args.mode == "auto":
                if reference_info is not None and dependency_info["alass_available"]:
                    strategy = "alass"
                elif dependency_info["ai_available"]:
                    strategy = "ai"
                else:
                    details = "No usable timed text reference subtitle found."
                    if reference_info is not None:
                        details = "A timed reference subtitle exists but 'alass' is not installed."
                    raise SystemExit(
                        f"{details} Install 'alass' or a local Whisper backend ('faster-whisper' or "
                        "'openai-whisper') to continue."
                    )
            elif args.mode == "alass":
                if reference_info is None:
                    raise SystemExit(
                        f"No usable timed text reference subtitle found for {media_path.name}. "
                        "Provide a reference sidecar subtitle or an embedded text subtitle track."
                    )
                dependency_info["alass_available"] = True
                ensure_tool("alass")
            elif args.mode == "ai":
                if not dependency_info["ai_available"]:
                    raise SystemExit(
                        "AI sync requires a local Whisper backend. Install either "
                        "'faster-whisper' or 'openai-whisper'."
                    )
            elif args.mode == "shift":
                if reference_info is None:
                    raise SystemExit(
                        f"No usable timed text reference subtitle found for {media_path.name}. "
                        "Shift mode requires a timed text reference subtitle."
                    )

            variant_path = sync_variant_path(target_subtitle, strategy)
            metrics: dict[str, object]

            print(f"SYNC {target_subtitle.name} via {strategy}")
            if strategy == "alass":
                reference_path = Path(str(reference_info["path"]))
                stdout = run_alass_alignment(
                    ensure_tool("alass"),
                    reference_path,
                    source_subtitle,
                    variant_path,
                )
                metrics = {
                    "reference_kind": str(reference_info["kind"]),
                    "reference_source": str(reference_info.get("source") or reference_info.get("title") or ""),
                    "reference_score": reference_info.get("score"),
                    "alass_output": stdout,
                }
            elif strategy == "shift":
                assert reference_info is not None
                reference_path = Path(str(reference_info["path"]))
                metrics = {
                    "reference_kind": str(reference_info["kind"]),
                    "reference_source": str(reference_info.get("source") or reference_info.get("title") or ""),
                    "reference_score": reference_info.get("score"),
                    **run_shift_sync(
                        source_subtitle,
                        reference_path,
                        variant_path,
                        min_shift=args.min_shift,
                        max_shift=args.max_shift,
                        search_step=args.search_step,
                        score_step=args.score_step,
                    ),
                }
            else:
                metrics = run_ai_sync(
                    media_path,
                    source_subtitle,
                    variant_path,
                    ai_model=args.ai_model,
                )
                if metrics.get("device") == "cpu":
                    print(
                        f"WARN {media_path.name}: AI sync is running on CPU and may be slow."
                    )

            shutil.copy2(variant_path, target_subtitle)
            payload = {
                "media": str(media_path),
                "subtitle": str(source_subtitle),
                "backup": str(source_subtitle),
                "winner": str(target_subtitle),
                "variant": str(variant_path),
                "strategy": strategy,
                "reference": None if reference_info is None else dict(reference_info),
                "dependencies": dependency_info,
                "metrics": metrics,
            }
            save_checkpoint(
                checkpoint_path,
                checkpoint_state,
                key,
                payload,
            )
            report[target_subtitle.name] = {
                "strategy": strategy,
                "backup": str(source_subtitle),
                "winner": str(target_subtitle),
                "variant": str(variant_path),
                "dependencies": dependency_info,
                "metrics": metrics,
                "status": "synced",
            }
            maybe_write_json_file(args.output_json, report)
            processed_count += 1
            if reached_max_items(args.max_items, processed_count):
                print(
                    f"STOP after {processed_count} synced subtitle(s); "
                    "rerun with the same checkpoint to continue."
                )
                break
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    if args.output_json:
        maybe_write_json_file(args.output_json, report)
        print(f"Wrote {Path(args.output_json)}")
    return 0


def command_measure_offsets(args: argparse.Namespace) -> int:
    ffmpeg = ensure_tool("ffmpeg")
    media_dir = Path(args.media_dir)
    subtitle_dir = Path(args.subtitle_dir) if args.subtitle_dir else media_dir
    if args.min_shift > args.max_shift:
        raise SystemExit("--min-shift must be less than or equal to --max-shift")
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "measure-offsets",
        build_checkpoint_config(
            {
                "media_dir": normalize_path_string(args.media_dir),
                "subtitle_dir": normalize_path_string(str(subtitle_dir)),
                "media_pattern": args.media_pattern,
                "subtitle_ext": args.subtitle_ext,
                "reference_stream": args.reference_stream,
                "min_shift": args.min_shift,
                "max_shift": args.max_shift,
                "search_step": args.search_step,
                "score_step": args.score_step,
                "match_by_episode": args.match_by_episode,
                "video_episode_regex": normalize_list(args.video_episode_regex),
                "subtitle_episode_regex": normalize_list(args.subtitle_episode_regex),
                "allow_missing_subtitles": args.allow_missing_subtitles,
            }
        ),
    )
    mkv_files = iter_files(media_dir, args.media_pattern)
    if not mkv_files:
        raise SystemExit(f"No files matched {args.media_pattern!r} in {media_dir}")

    if args.temp_dir:
        temp_root = Path(args.temp_dir)
        temp_root.mkdir(parents=True, exist_ok=True)
        cleanup_temp_root = False
    else:
        temp_root = media_dir / f"anitools_ref_{uuid.uuid4().hex[:8]}"
        temp_root.mkdir(parents=True, exist_ok=False)
        cleanup_temp_root = True

    if args.match_by_episode:
        video_patterns = compile_episode_patterns(args.video_episode_regex)
        subtitle_patterns = compile_episode_patterns(args.subtitle_episode_regex)
        video_map = build_episode_map(mkv_files, video_patterns, "media")
        subtitle_files = iter_files(subtitle_dir, f"*{args.subtitle_ext}")
        if not subtitle_files:
            raise SystemExit(f"No subtitle files matched *{args.subtitle_ext!s} in {subtitle_dir}")
        subtitle_map = build_episode_map(subtitle_files, subtitle_patterns, "subtitle")

        missing_subtitles = sorted(episode for episode in video_map if episode not in subtitle_map)
        if missing_subtitles and not args.allow_missing_subtitles:
            raise SystemExit(
                "Missing external subtitles for media episodes: "
                f"{format_episode_list(missing_subtitles)}"
            )

        work_items = [
            (episode, video_map[episode], subtitle_map.get(episode))
            for episode in sorted(video_map)
        ]
    else:
        work_items = [
            (None, mkv, subtitle_dir / f"{mkv.stem}{args.subtitle_ext}")
            for mkv in mkv_files
        ]

    results: dict[str, float] = {}
    processed_count = 0

    try:
        for episode, mkv, external_subtitle in work_items:
            key = mkv.stem
            existing_entry = checkpoint_entry(checkpoint_state, key)
            if existing_entry is not None:
                shift_value = existing_entry.get("shift")
                if not isinstance(shift_value, (int, float)):
                    raise SystemExit(
                        f"Checkpoint entry for {mkv.name} is missing a numeric shift"
                    )
                results[mkv.stem] = float(shift_value)
                print(f"RESUME {mkv.name}: {float(shift_value):+.2f}s")
                maybe_write_json_file(args.output_json, results)
                continue
            if external_subtitle is None:
                print(f"SKIP {mkv.name} (no subtitle for episode {episode:02d})")
                continue
            if not external_subtitle.exists():
                if args.allow_missing_subtitles:
                    print(
                        f"SKIP {mkv.name} "
                        f"(missing external subtitle: {external_subtitle.name})"
                    )
                    continue
                raise SystemExit(f"Missing external subtitle: {external_subtitle}")

            reference_subtitle = temp_root / f"{mkv.stem}.ass"
            cmd = [
                ffmpeg,
                "-hide_banner",
                "-nostdin",
                "-y",
                "-i",
                str(mkv),
                "-map",
                f"0:s:{args.reference_stream}",
                str(reference_subtitle),
            ]
            run(cmd)

            target_intervals = require_intervals(
                parse_srt_intervals(external_subtitle),
                label="SRT cue timings",
                path=external_subtitle,
            )
            reference_intervals = require_intervals(
                parse_ass_intervals(reference_subtitle),
                label="reference subtitle cues",
                path=reference_subtitle,
            )
            shift = best_shift(
                target_intervals=target_intervals,
                reference_intervals=reference_intervals,
                min_shift=args.min_shift,
                max_shift=args.max_shift,
                step=args.search_step,
                score_step=args.score_step,
            )
            results[mkv.stem] = shift
            print(f"{mkv.name}: {shift:+.2f}s")
            save_checkpoint(
                checkpoint_path,
                checkpoint_state,
                key,
                {
                    "media": str(mkv),
                    "subtitle": str(external_subtitle),
                    "shift": shift,
                },
            )
            maybe_write_json_file(args.output_json, results)
            processed_count += 1
            if reached_max_items(args.max_items, processed_count):
                print(
                    f"STOP after {processed_count} measured file(s); "
                    "rerun with the same checkpoint to continue."
                )
                break
    finally:
        if cleanup_temp_root:
            shutil.rmtree(temp_root, ignore_errors=True)

    if args.output_json:
        maybe_write_json_file(args.output_json, results)
        print(f"Wrote {Path(args.output_json)}")

    if results:
        shifts = list(results.values())
        print(
            f"Summary: median={median(shifts):+.2f}s min={min(shifts):+.2f}s max={max(shifts):+.2f}s"
        )
    return 0


def command_retime_srt(args: argparse.Namespace) -> int:
    subtitle_dir = Path(args.subtitle_dir)
    backup_dir = Path(args.backup_dir) if args.backup_dir else subtitle_dir / "_before_retime"
    backup_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "retime-srt",
        build_checkpoint_config(
            {
                "subtitle_dir": normalize_path_string(args.subtitle_dir),
                "pattern": args.pattern,
                "shift": args.shift,
                "offsets_json": file_signature(args.offsets_json),
                "backup_dir": normalize_path_string(str(backup_dir)),
            }
        ),
    )

    offsets: dict[str, float] = {}
    if args.offsets_json:
        try:
            offsets_payload = json.loads(Path(args.offsets_json).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Invalid offsets JSON in {args.offsets_json}: {exc}") from exc
        if not isinstance(offsets_payload, dict):
            raise SystemExit("--offsets-json must contain a JSON object of subtitle shifts")
        for key, value in offsets_payload.items():
            if not isinstance(key, str) or not isinstance(value, (int, float)):
                raise SystemExit(
                    "--offsets-json must map subtitle names or stems to numeric shifts"
                )
            offsets[key] = float(value)

    subtitle_files = iter_files(subtitle_dir, args.pattern)
    if not subtitle_files:
        raise SystemExit(f"No files matched {args.pattern!r} in {subtitle_dir}")

    report: dict[str, dict[str, float | int]] = {}
    processed_count = 0

    for subtitle in subtitle_files:
        key = subtitle.name
        existing_entry = checkpoint_entry(checkpoint_state, key)
        if existing_entry is not None:
            shift_value = existing_entry.get("shift")
            cue_count = existing_entry.get("cue_count")
            if not isinstance(shift_value, (int, float)) or not isinstance(cue_count, int):
                raise SystemExit(
                    f"Checkpoint entry for {subtitle.name} is missing retime details"
                )
            report[subtitle.name] = {"shift": float(shift_value), "cue_count": cue_count}
            print(f"RESUME {subtitle.name}: {float(shift_value):+.2f}s ({cue_count} cues)")
            maybe_write_json_file(args.output_json, report)
            continue
        if args.shift is not None:
            shift = args.shift
        else:
            if subtitle.stem in offsets:
                shift = offsets[subtitle.stem]
            elif subtitle.name in offsets:
                shift = offsets[subtitle.name]
            else:
                raise SystemExit(f"No offset found for {subtitle.name}")

        backup_path = backup_dir / subtitle.name
        if not backup_path.exists():
            shutil.copy2(subtitle, backup_path)

        text = subtitle.read_text(encoding="utf-8-sig", errors="replace")
        new_text, count = retime_text(text, shift)
        subtitle.write_text(new_text, encoding="utf-8")
        print(f"{subtitle.name}: {shift:+.2f}s ({count} cues)")
        report[subtitle.name] = {"shift": shift, "cue_count": count}
        save_checkpoint(
            checkpoint_path,
            checkpoint_state,
            key,
            {
                "subtitle": str(subtitle),
                "backup": str(backup_path),
                "shift": shift,
                "cue_count": count,
            },
        )
        maybe_write_json_file(args.output_json, report)
        processed_count += 1
        if reached_max_items(args.max_items, processed_count):
            print(
                f"STOP after {processed_count} retimed subtitle(s); "
                "rerun with the same checkpoint to continue."
            )
            break

    if args.output_json:
        maybe_write_json_file(args.output_json, report)
        print(f"Wrote {Path(args.output_json)}")
    return 0


def command_assemble_player_ready(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir)
    anime_root = Path(args.anime_root).expanduser().resolve(strict=False) if args.anime_root else output_dir.parent.resolve(strict=False)
    record_path = record_file_path(anime_root, args.record_file)
    central_log_root = media_hygiene_root(args.central_log_dir)
    central_log_path = central_log_root / PLAYER_READY_LOG_FILENAME
    lock_path = lock_dir_path(central_log_root, anime_root)
    checkpoint_config = build_checkpoint_config(
        {
            "video_dir": normalize_path_string(args.video_dir),
            "subtitle_dir": normalize_path_string(args.subtitle_dir),
            "output_dir": normalize_path_string(args.output_dir),
            "video_pattern": args.video_pattern,
            "subtitle_pattern": args.subtitle_pattern,
            "link_mode": args.link_mode,
            "overwrite": args.overwrite,
        }
    )
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "assemble-player-ready",
        checkpoint_config,
    )

    video_dir = Path(args.video_dir)
    subtitle_dir = Path(args.subtitle_dir)
    video_files = iter_files(video_dir, args.video_pattern)
    if not video_files:
        raise SystemExit(f"No files matched {args.video_pattern!r} in {video_dir}")
    subtitle_files = iter_files(subtitle_dir, args.subtitle_pattern)
    if not subtitle_files:
        raise SystemExit(f"No files matched {args.subtitle_pattern!r} in {subtitle_dir}")

    planned_outputs: list[dict[str, object]] = []
    for source in video_files:
        planned_outputs.append(
            {
                "kind": "video",
                "source": normalize_path_string(str(source)),
                "destination": normalize_path_string(str(output_dir / source.name)),
            }
        )
    for source in subtitle_files:
        planned_outputs.append(
            {
                "kind": "subtitle",
                "source": normalize_path_string(str(source)),
                "destination": normalize_path_string(str(output_dir / source.name)),
            }
        )

    source_summary = {
        "video_file_count": len(video_files),
        "subtitle_file_count": len(subtitle_files),
    }
    fingerprint_payload = {
        "command": "assemble-player-ready",
        "config": checkpoint_config,
        "planned_outputs": [
            {
                "kind": item["kind"],
                "source": item["source"],
                "destination": item["destination"],
            }
            for item in planned_outputs
        ],
    }
    run_fingerprint = hashlib.sha256(stable_json_dumps(fingerprint_payload).encode("utf-8")).hexdigest()

    completed_record = read_json_object(record_path)
    if completed_record is not None and player_ready_record_matches(completed_record, run_fingerprint, planned_outputs):
        print(f"RESUME {anime_root.name} from {record_path.name}")
        return 0

    lock_owner = None
    started_at = utc_now_iso()
    if not args.plan:
        lock_owner = acquire_directory_lock(
            lock_path,
            {
                "pid": os.getpid(),
                "task_id": os.environ.get("HERMES_KANBAN_TASK"),
                "anime_title": anime_root.name,
                "record_path": normalize_path_string(str(record_path)),
                "run_fingerprint": run_fingerprint,
                "started_at": started_at,
            },
        )
        completed_record = read_json_object(record_path)
        if completed_record is not None and player_ready_record_matches(completed_record, run_fingerprint, planned_outputs):
            print(f"RESUME {anime_root.name} from {record_path.name}")
            return 0

    processed_count = 0
    try:
        if not args.plan:
            output_dir.mkdir(parents=True, exist_ok=True)
        for label, source_dir, pattern in [
            ("video", video_dir, args.video_pattern),
            ("subtitle", subtitle_dir, args.subtitle_pattern),
        ]:
            for source in iter_files(source_dir, pattern):
                dest = output_dir / source.name
                key = f"{label}:{source.name}"
                existing_entry = checkpoint_entry(checkpoint_state, key)
                if existing_entry is not None and dest.exists() and not args.overwrite:
                    print(f"RESUME {dest.name}")
                    continue
                action = place_file(source, dest, args.link_mode, args.overwrite, plan=args.plan)
                if not args.plan and action in {"copy", "hardlink", "skip", "keep"}:
                    save_checkpoint(
                        checkpoint_path,
                        checkpoint_state,
                        key,
                        {
                            "source": str(source),
                            "destination": str(dest),
                            "kind": label,
                            "result": action,
                        },
                    )
                if action in {"copy", "hardlink"}:
                    processed_count += 1
                    if reached_max_items(args.max_items, processed_count):
                        print(
                            f"STOP after {processed_count} assembled file(s); "
                            "rerun with the same checkpoint to continue."
                        )
                        return 0
    finally:
        if lock_owner is not None:
            release_directory_lock(lock_owner)

    if args.plan:
        return 0

    output_file_counts = {
        "video": len(iter_files(output_dir, args.video_pattern)),
        "subtitle": len(iter_files(output_dir, args.subtitle_pattern)),
    }
    output_file_counts["total"] = output_file_counts["video"] + output_file_counts["subtitle"]
    validation_checks = [
        {
            "name": "all planned outputs exist",
            "passed": all(Path(str(item["destination"])).exists() for item in planned_outputs),
        },
        {
            "name": "video count matches source",
            "passed": output_file_counts["video"] == source_summary["video_file_count"],
        },
        {
            "name": "subtitle count matches source",
            "passed": output_file_counts["subtitle"] == source_summary["subtitle_file_count"],
        },
    ]
    validation_status = "passed" if all(check["passed"] for check in validation_checks) else "warning"
    completed_at = utc_now_iso()
    record = build_player_ready_record(
        anime_root=anime_root,
        record_path=record_path,
        central_log_path=central_log_path,
        lock_path=lock_path,
        started_at=started_at,
        completed_at=completed_at,
        run_fingerprint=run_fingerprint,
        args=args,
        planned_outputs=planned_outputs,
        source_summary=source_summary,
        output_file_counts=output_file_counts,
        validation_status=validation_status,
        validation_checks=validation_checks,
    )
    write_json_file(record_path, record)
    append_jsonl_file(central_log_path, record)
    return 0


def command_pair_subtitles(args: argparse.Namespace) -> int:
    video_dir = Path(args.video_dir)
    subtitle_dir = Path(args.subtitle_dir)
    output_dir = Path(args.output_dir)
    if not args.plan:
        output_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path, checkpoint_state = load_checkpoint(
        args.checkpoint_json,
        "pair-subtitles",
        build_checkpoint_config(
            {
                "video_dir": normalize_path_string(args.video_dir),
                "subtitle_dir": normalize_path_string(args.subtitle_dir),
                "output_dir": normalize_path_string(args.output_dir),
                "video_pattern": args.video_pattern,
                "subtitle_pattern": args.subtitle_pattern,
                "video_episode_regex": normalize_list(args.video_episode_regex),
                "subtitle_episode_regex": normalize_list(args.subtitle_episode_regex),
                "link_mode": args.link_mode,
                "allow_missing_subtitles": args.allow_missing_subtitles,
                "overwrite": args.overwrite,
            }
        ),
    )

    video_files = iter_files(video_dir, args.video_pattern)
    if not video_files:
        raise SystemExit(f"No files matched {args.video_pattern!r} in {video_dir}")
    subtitle_files = iter_files(subtitle_dir, args.subtitle_pattern)
    if not subtitle_files:
        raise SystemExit(f"No files matched {args.subtitle_pattern!r} in {subtitle_dir}")

    video_patterns = compile_episode_patterns(args.video_episode_regex)
    subtitle_patterns = compile_episode_patterns(args.subtitle_episode_regex)
    video_map = build_episode_map(video_files, video_patterns, "video")
    subtitle_map = build_episode_map(subtitle_files, subtitle_patterns, "subtitle")

    missing_subtitles = sorted(episode for episode in video_map if episode not in subtitle_map)
    if missing_subtitles and not args.allow_missing_subtitles:
        raise SystemExit(
            "Missing subtitles for video episodes: "
            f"{format_episode_list(missing_subtitles)}"
        )

    report: list[dict[str, object]] = []
    processed_count = 0
    for episode, video in sorted(video_map.items()):
        subtitle = subtitle_map.get(episode)
        dest_video = output_dir / video.name
        key = f"{episode:03d}"
        existing_entry = checkpoint_entry(checkpoint_state, key)
        expected_subtitle_dest = None if subtitle is None else output_dir / f"{video.stem}{subtitle.suffix.lower()}"
        if (
            existing_entry is not None
            and dest_video.exists()
            and (
                expected_subtitle_dest is None
                or expected_subtitle_dest.exists()
            )
            and not args.overwrite
        ):
            print(f"RESUME episode {episode:02d}")
            report.append(
                {
                    "episode": episode,
                    "video": str(existing_entry["video"]),
                    "subtitle": existing_entry.get("subtitle"),
                    "dest_video": str(existing_entry["dest_video"]),
                    "dest_subtitle": existing_entry.get("dest_subtitle"),
                    "status": "resumed",
                }
            )
            if not args.plan:
                maybe_write_json_file(args.output_json, report)
            continue

        video_action = place_file(video, dest_video, args.link_mode, args.overwrite, plan=args.plan)

        dest_subtitle: str | None = None
        subtitle_action = "missing"
        if subtitle is None:
            print(f"SKIP subtitle for {video.name} (episode {episode:02d})")
        else:
            subtitle_dest = output_dir / f"{video.stem}{subtitle.suffix.lower()}"
            subtitle_action = place_file(subtitle, subtitle_dest, args.link_mode, args.overwrite, plan=args.plan)
            dest_subtitle = str(subtitle_dest)

        if not args.plan:
            save_checkpoint(
                checkpoint_path,
                checkpoint_state,
                key,
                {
                    "episode": episode,
                    "video": str(video),
                    "subtitle": None if subtitle is None else str(subtitle),
                    "dest_video": str(dest_video),
                    "dest_subtitle": dest_subtitle,
                    "video_result": video_action,
                    "subtitle_result": subtitle_action,
                },
            )
        report.append(
            {
                "episode": episode,
                "video": str(video),
                "subtitle": None if subtitle is None else str(subtitle),
                "dest_video": str(dest_video),
                "dest_subtitle": dest_subtitle,
            }
        )
        if not args.plan:
            maybe_write_json_file(args.output_json, report)
        if video_action in {"copy", "hardlink"} or subtitle_action in {"copy", "hardlink"}:
            processed_count += 1
            if reached_max_items(args.max_items, processed_count):
                print(
                    f"STOP after {processed_count} paired episode(s); "
                    "rerun with the same checkpoint to continue."
                )
                break

    for episode in sorted(episode for episode in subtitle_map if episode not in video_map):
        print(f"SKIP {subtitle_map[episode].name} (no matching video for episode {episode:02d})")

    if args.output_json and not args.plan:
        maybe_write_json_file(args.output_json, report)
        print(f"Wrote {Path(args.output_json)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Anime utility commands for browser-safe conversion and subtitle work."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    convert = subparsers.add_parser(
        "convert-chrome",
        help="Copy video/subtitles and re-encode audio to AAC for browser playback.",
    )
    convert.add_argument("--input-dir", required=True)
    convert.add_argument("--output-dir")
    convert.add_argument("--pattern", default="*.mkv")
    convert.add_argument("--audio-bitrate", default="192k")
    convert.add_argument("--video-map", default="0:v:0")
    convert.add_argument(
        "--checkpoint-json",
        help="Write per-file completion state here and resume from it on rerun.",
    )
    convert.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly converted files.",
    )
    convert.add_argument("--overwrite", action="store_true")
    convert.add_argument("--plan", action="store_true")
    convert.set_defaults(func=command_convert_chrome)

    list_jimaku = subparsers.add_parser(
        "list-jimaku",
        help="List Jimaku SRT files so an agent can inspect names before downloading.",
    )
    list_jimaku.add_argument("--entry", required=True, help="Jimaku entry id or full entry URL.")
    list_jimaku.add_argument(
        "--preset",
        choices=sorted(PRESET_PATTERNS),
        help="Optional built-in file-name filter for a subtitle set.",
    )
    list_jimaku.add_argument(
        "--filter-regex",
        help="Optional custom regex filter. Overrides --preset when provided.",
    )
    list_jimaku.add_argument(
        "--subtitle-episode-regex",
        action="append",
        help="Custom regex with one capture group for extracting episode numbers from subtitle names. Can be repeated.",
    )
    list_jimaku.add_argument(
        "--json",
        action="store_true",
        help="Print matching files as JSON.",
    )
    list_jimaku.set_defaults(func=command_list_jimaku)

    download = subparsers.add_parser(
        "download-jimaku",
        help="Download a filtered SRT set from a Jimaku entry page.",
    )
    download.add_argument("--entry", required=True, help="Jimaku entry id or full entry URL.")
    download.add_argument("--output-dir", required=True)
    download.add_argument(
        "--preset",
        choices=sorted(PRESET_PATTERNS),
        default="webrip-netflix-ja-cc",
        help="Built-in file-name filter for a subtitle set.",
    )
    download.add_argument(
        "--filter-regex",
        help="Custom regex filter. Overrides --preset when provided.",
    )
    download.add_argument(
        "--rename-template",
        default="{original_name}",
        help="Python format string. Fields: episode, original_name, stem.",
    )
    download.add_argument("--episode", type=positive_int, action="append")
    download.add_argument("--exact-name", action="append")
    download.add_argument(
        "--subtitle-episode-regex",
        action="append",
        help="Custom regex with one capture group for extracting episode numbers from subtitle names. Can be repeated.",
    )
    download.add_argument(
        "--checkpoint-json",
        help="Write per-file completion state here and resume from it on rerun.",
    )
    download.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly downloaded subtitles.",
    )
    download.add_argument("--output-json")
    download.add_argument("--overwrite", action="store_true")
    download.add_argument("--plan", action="store_true")
    download.set_defaults(func=command_download_jimaku)

    sync = subparsers.add_parser(
        "sync-subtitles",
        help="Sync external subtitles using alass or a local Whisper fallback.",
    )
    sync.add_argument("--media-dir", required=True)
    sync.add_argument("--subtitle-dir")
    sync.add_argument("--media-pattern", default="*.mkv")
    sync.add_argument("--subtitle-ext", default=".srt")
    sync.add_argument(
        "--mode",
        choices=["auto", "alass", "ai", "shift"],
        default="auto",
    )
    sync.add_argument(
        "--reference-language",
        default="eng",
        help="Preferred language for timed text reference subtitles.",
    )
    sync.add_argument(
        "--ai-model",
        default="turbo",
        help="Local Whisper model name for AI sync fallback.",
    )
    sync.add_argument("--min-shift", type=float, default=-2.0)
    sync.add_argument("--max-shift", type=float, default=2.0)
    sync.add_argument("--search-step", type=positive_float, default=0.05)
    sync.add_argument("--score-step", type=positive_float, default=0.10)
    sync.add_argument(
        "--checkpoint-json",
        help="Write per-file completion state here and resume from it on rerun.",
    )
    sync.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly synced subtitle files.",
    )
    sync.add_argument("--output-json")
    sync.add_argument("--allow-missing-subtitles", action="store_true")
    sync.add_argument("--overwrite", action="store_true")
    sync.set_defaults(func=command_sync_subtitles)

    measure = subparsers.add_parser(
        "measure-offsets",
        help="Estimate constant subtitle shifts by comparing external SRTs to MKV subtitle timing.",
    )
    measure.add_argument("--media-dir", required=True)
    measure.add_argument("--subtitle-dir")
    measure.add_argument("--media-pattern", default="*.mkv")
    measure.add_argument("--subtitle-ext", default=".srt")
    measure.add_argument("--reference-stream", type=non_negative_int, default=0)
    measure.add_argument("--min-shift", type=float, default=-2.0)
    measure.add_argument("--max-shift", type=float, default=2.0)
    measure.add_argument("--search-step", type=positive_float, default=0.05)
    measure.add_argument("--score-step", type=positive_float, default=0.10)
    measure.add_argument("--temp-dir")
    measure.add_argument(
        "--checkpoint-json",
        help="Write per-file completion state here and resume from it on rerun.",
    )
    measure.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly measured media files.",
    )
    measure.add_argument("--output-json")
    measure.add_argument("--match-by-episode", action="store_true")
    measure.add_argument(
        "--video-episode-regex",
        action="append",
        help="Custom regex with one capture group for extracting episode numbers from media names. Can be repeated.",
    )
    measure.add_argument(
        "--subtitle-episode-regex",
        action="append",
        help="Custom regex with one capture group for extracting episode numbers from subtitle names. Can be repeated.",
    )
    measure.add_argument("--allow-missing-subtitles", action="store_true")
    measure.set_defaults(func=command_measure_offsets)

    retime = subparsers.add_parser(
        "retime-srt",
        help="Apply a constant shift or JSON offsets map to SRT files, with backups.",
    )
    retime.add_argument("--subtitle-dir", required=True)
    retime.add_argument("--pattern", default="*.srt")
    retime_mode = retime.add_mutually_exclusive_group(required=True)
    retime_mode.add_argument("--shift", type=float)
    retime_mode.add_argument("--offsets-json")
    retime.add_argument("--backup-dir")
    retime.add_argument(
        "--checkpoint-json",
        help="Write per-file completion state here and resume from it on rerun.",
    )
    retime.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly retimed subtitle files.",
    )
    retime.add_argument("--output-json")
    retime.set_defaults(func=command_retime_srt)

    assemble = subparsers.add_parser(
        "assemble-player-ready",
        help="Gather videos and subtitles into one folder for a player.",
    )
    assemble.add_argument("--video-dir", required=True)
    assemble.add_argument("--subtitle-dir", required=True)
    assemble.add_argument("--output-dir", required=True)
    assemble.add_argument("--video-pattern", default="*.mkv")
    assemble.add_argument("--subtitle-pattern", default="*.srt")
    assemble.add_argument("--link-mode", choices=["copy", "hardlink"], default="copy")
    assemble.add_argument(
        "--checkpoint-json",
        help="Write per-file completion state here and resume from it on rerun.",
    )
    assemble.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly copied or linked files.",
    )
    assemble.add_argument("--anime-root")
    assemble.add_argument("--record-file")
    assemble.add_argument("--central-log-dir", default=str(MEDIA_HYGIENE_ROOT))
    assemble.add_argument("--overwrite", action="store_true")
    assemble.add_argument("--plan", action="store_true")
    assemble.set_defaults(func=command_assemble_player_ready)

    pair = subparsers.add_parser(
        "pair-subtitles",
        help="Copy or link videos plus the matching subtitle beside each episode in one folder.",
    )
    pair.add_argument("--video-dir", required=True)
    pair.add_argument("--subtitle-dir", required=True)
    pair.add_argument("--output-dir", required=True)
    pair.add_argument("--video-pattern", default="*.mkv")
    pair.add_argument("--subtitle-pattern", default="*.srt")
    pair.add_argument(
        "--video-episode-regex",
        action="append",
        help="Custom regex with one capture group for extracting episode numbers from video names. Can be repeated.",
    )
    pair.add_argument(
        "--subtitle-episode-regex",
        action="append",
        help="Custom regex with one capture group for extracting episode numbers from subtitle names. Can be repeated.",
    )
    pair.add_argument("--link-mode", choices=["copy", "hardlink"], default="copy")
    pair.add_argument("--allow-missing-subtitles", action="store_true")
    pair.add_argument(
        "--checkpoint-json",
        help="Write per-episode completion state here and resume from it on rerun.",
    )
    pair.add_argument(
        "--max-items",
        type=positive_int,
        help="Stop after this many newly paired episodes.",
    )
    pair.add_argument("--output-json")
    pair.add_argument("--overwrite", action="store_true")
    pair.add_argument("--plan", action="store_true")
    pair.set_defaults(func=command_pair_subtitles)

    return parser


def main(argv: list[str] | None = None) -> int:
    load_local_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
