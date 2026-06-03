#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
state_dir="${ANKI_KIKU_FURIGANA_PLAIN_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/anitools/anki-kiku-furigana-plain}"
report_json="${ANKI_KIKU_FURIGANA_PLAIN_REPORT_JSON:-$state_dir/latest-report.json}"
query="${ANKI_KIKU_FURIGANA_PLAIN_QUERY:-note:Kiku}"

mkdir -p "$state_dir"

tmp_output="$(mktemp)"
cleanup() {
  rm -f "$tmp_output"
}
trap cleanup EXIT

if /usr/bin/python3 -X utf8 "$repo_root/scripts/anki_kiku_furigana_plain.py" \
  --query "$query" \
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
