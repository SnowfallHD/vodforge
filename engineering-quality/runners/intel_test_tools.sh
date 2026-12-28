#!/bin/bash
# Use the same verified releases as the universal builder. Homebrew builds
# these tools and their dependency graph from source on Intel Macs.
set -euo pipefail

source_value() { python -c "import scripts.extract_intel_helpers as s; print(s.$1)"; }

fetch() {
  local archive=$1 prefix=$2
  if [[ ! -f "$archive" ]]; then
    curl --fail --location --proto '=https' --retry 3 --output "$archive" \
      "https://github.com/$(source_value "${prefix}_REPOSITORY")/releases/download/$(source_value "${prefix}_TAG")/$(source_value "${prefix}_ASSET")"
  fi
  # Validate cached and fresh downloads before extracting or running anything.
  python - "$archive" "$prefix" <<'PY'
from pathlib import Path
import sys
from scripts import extract_intel_helpers as pins

pins.verify_archive(Path(sys.argv[1]), getattr(pins, sys.argv[2] + "_SHA256"))
PY
}

tools="$(mktemp -d "$RUNNER_TEMP/media-tools.XXXXXXXX")"
archive="$RUNNER_TEMP/ffmpeg-source.zip"
fetch "$archive" SOURCE
folder="$(source_value HELPER_FOLDER)"
unzip -q -j "$archive" "$folder/ffmpeg" "$folder/ffprobe" "$folder/$(source_value PRIVATE_PREFIX)*.dylib" -d "$tools"
"$tools/ffmpeg" -version
"$tools/ffprobe" -version
if [[ "${1:-}" == --with-deno ]]; then
  fetch "$RUNNER_TEMP/deno.zip" DENO
  unzip -q -j "$RUNNER_TEMP/deno.zip" deno -d "$tools"
  "$tools/deno" --version
fi
echo "$tools" >> "$GITHUB_PATH"
