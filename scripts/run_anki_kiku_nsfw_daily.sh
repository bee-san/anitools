#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
state_dir="${ANKI_KIKU_NSFW_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/anitools/anki-kiku-nsfw}"
report_json="${ANKI_KIKU_NSFW_REPORT_JSON:-$state_dir/latest-report.json}"
checkpoint_json="${ANKI_KIKU_NSFW_CHECKPOINT_JSON:-$state_dir/checkpoint.json}"
query="${ANKI_KIKU_NSFW_QUERY:-note:Kiku -tag:NSFW -tag:SFW}"

mkdir -p "$state_dir"

tmp_output="$(mktemp)"
cleanup() {
  rm -f "$tmp_output"
}
trap cleanup EXIT

if /usr/bin/python3 -X utf8 "$repo_root/scripts/anki_kiku_nsfw.py" \
  --query "$query" \
  --checkpoint-json "$checkpoint_json" \
  --report-json "$report_json" \
  --apply \
  "$@" >"$tmp_output" 2>&1; then
  cat "$tmp_output"
  exit 0
fi

status=$?
cat "$tmp_output" >&2
if grep -Fq "AnkiConnect unavailable" "$tmp_output"; then
  exit 75
fi
exit "$status"
