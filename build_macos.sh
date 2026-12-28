#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "The macOS application must be built on macOS."
  exit 1
fi

if [[ $# -gt 1 || ( $# -eq 1 && "$1" != "--source-checks" ) ]]; then
  echo "Usage: ./build_macos.sh [--source-checks]" >&2
  exit 2
fi

python_bin="${VODFORGE_PYTHON:-}"
if [[ -z "$python_bin" && -x ".venv/bin/python" ]]; then
  python_bin=".venv/bin/python"
fi
if [[ -z "$python_bin" ]] && command -v python3.13 >/dev/null 2>&1; then
  python_bin="$(command -v python3.13)"
fi
if [[ -z "$python_bin" && -x "/opt/homebrew/opt/python@3.13/bin/python3.13" ]]; then
  python_bin="/opt/homebrew/opt/python@3.13/bin/python3.13"
fi
if [[ -z "$python_bin" ]]; then
  echo "Python 3.13 was not found. Run ./install_macos_dependencies.sh first."
  exit 1
fi



if [[ "$python_bin" != ".venv/bin/python" ]]; then
  "$python_bin" -m venv .venv
  python_bin=".venv/bin/python"
fi

"$python_bin" -m pip install --upgrade pip
"$python_bin" -m pip install -r requirements-dev.txt -r engineering-quality/requirements.txt
native_arch="$("$python_bin" -c 'import platform; print(platform.machine())')"
minimum_macos="$("$python_bin" -c 'import os,sys; from scripts.build_macos_fullscreen import deployment_minimum; print(deployment_minimum(sys.argv[1], os.environ.get("VODFORGE_MACOS_MIN_VERSION")))' "$native_arch")"
# Reject incompatible host inputs before source campaigns and PyInstaller work.
# The sealed bundle and actual target OS still require their own qualification.
"$python_bin" scripts/check_macos_runtime_inputs.py --python-inputs \
  --maximum "$minimum_macos" \
  --report "${VODFORGE_COMPATIBILITY_REPORT:-build/macos-input-compatibility.json}"
"$python_bin" -m compileall -q yt_downloader main.py qt_main.py macos_smoke_test.py
(
  # Build policy belongs to the packaged bytes, not to source tests that may
  # create live Qt bridges and telemetry owners in the same process.
  unset VODFORGE_UI VODFORGE_BUILD_TELEMETRY VODFORGE_BUILD_VERSION VODFORGE_DIST_DIR
  export QT_QUICK_CONTROLS_STYLE=Basic QT_QUICK_BACKEND=software
  if [[ "${1:-}" == "--source-checks" ]]; then
    exec "$python_bin" engineering-quality/runners/ci_tests.py all
  fi
  for group in core qt scene updater; do
    "$python_bin" engineering-quality/runners/ci_tests.py "$group"
  done
)

# The universal job packages its own Python environment after these checks.
if [[ "${1:-}" == "--source-checks" ]]; then
  exit 0
fi

ui_mode="${VODFORGE_UI:-qt}"
if [[ "$ui_mode" != "qt" ]]; then
  echo "VODFORGE_UI must be qt."
  exit 1
fi
entrypoint="main.py"

build_version="${VODFORGE_BUILD_VERSION:-0.1.0-dev}"
if [[ ! "$build_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
  echo "VODFORGE_BUILD_VERSION must use semantic versioning, for example 1.2.3."
  exit 1
fi
dist_dir="${VODFORGE_DIST_DIR:-dist}"
app_bundle="$dist_dir/VODForge.app"
build_version_dir="build/version"
mkdir -p "$build_version_dir"
build_version_file="$build_version_dir/VODFORGE_VERSION"
printf '%s' "$build_version" > "$build_version_file"
"$python_bin" scripts/write_build_revision.py "$build_version_dir/VODFORGE_BUILD_REVISION"
telemetry_policy="${VODFORGE_BUILD_TELEMETRY:-disabled}"
if [[ "$telemetry_policy" != "disabled" && "$telemetry_policy" != "production" && "$telemetry_policy" != "preview" ]]; then
  echo "VODFORGE_BUILD_TELEMETRY must be disabled, production, or preview."
  exit 1
fi
printf '%s' "$telemetry_policy" > "$build_version_dir/VODFORGE_TELEMETRY_POLICY"
icon_file="assets/VODForge.icns"
icon_png="assets/VODForge.png"
icon_asset_dir="assets/icons/lucide"
if [[ ! -f "$icon_file" || ! -f "$icon_png" || ! -d "$icon_asset_dir" ]]; then
  echo "VODForge icon assets are missing."
  exit 1
fi

ffmpeg="$(command -v ffmpeg || true)"
ffprobe="$(command -v ffprobe || true)"
deno="$(command -v deno || true)"
if [[ -z "$ffmpeg" || -z "$ffprobe" || -z "$deno" ]]; then
  echo "FFmpeg, ffprobe, and Deno are required for a self-contained app."
  echo "Run ./install_macos_dependencies.sh first."
  exit 1
fi

# Build this candidate's native phase owner explicitly; app startup never
# compiles or searches for an external helper. Keep failures/receipts for review.
native_build_root="$(mktemp -d build/macos-fullscreen-XXXXXX)"
"$python_bin" -m scripts.build_macos_fullscreen \
  --source yt_downloader/platforms/macos/fullscreen_lifecycle.m \
  --output "$native_build_root/helper" --arch "$native_arch"
native_helper="$native_build_root/helper/libvodforge_fullscreen.dylib"

# The bundle's contents are listed once, in scripts/macos_package_contents.py,
# which the universal build uses too.
package_args=()
while IFS= read -r -d '' option; do
  package_args+=("$option")
done < <("$python_bin" -m scripts.macos_package_contents \
  --version-dir "$build_version_dir" \
  --native-helper "$native_helper" \
  --ffmpeg "$ffmpeg" --ffprobe "$ffprobe" --deno "$deno")
if [[ "${#package_args[@]}" -eq 0 ]]; then
  echo "The macOS package contents could not be listed."
  exit 1
fi

# --clean only clears the selected cache; candidate-specific caches otherwise
# accumulate. This wrapper owns and retires only this invocation's binary cache,
# including command failure. PyInstaller work diagnostics and dist stay intact.
"$python_bin" scripts/run_with_ephemeral_pyinstaller_cache.py "$python_bin" -m PyInstaller \
  --noconfirm \
  --clean \
  --target-arch "$native_arch" \
  --distpath "$dist_dir" \
  "${package_args[@]}" \
  "$entrypoint"

app_binary="$app_bundle/Contents/MacOS/VODForge"
if [[ ! -x "$app_binary" ]]; then
  echo "Expected application executable was not created: $app_binary"
  exit 1
fi

app_plist="$app_bundle/Contents/Info.plist"
bundle_version="${build_version%%-*}"
for version_key in CFBundleShortVersionString CFBundleVersion; do
  if /usr/libexec/PlistBuddy -c "Print :$version_key" "$app_plist" >/dev/null 2>&1; then
    /usr/libexec/PlistBuddy -c "Set :$version_key $bundle_version" "$app_plist"
  else
    /usr/libexec/PlistBuddy -c "Add :$version_key string $bundle_version" "$app_plist"
  fi
done

# Match the input-floor gate above; this declares the package requirement and
# does not lower deployment commands in any already compiled dependency.
: "${minimum_macos:?Target architecture minimum was not selected}"
if /usr/libexec/PlistBuddy -c "Print :LSMinimumSystemVersion" "$app_plist" >/dev/null 2>&1; then
  /usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $minimum_macos" "$app_plist"
else
  /usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string $minimum_macos" "$app_plist"
fi

if [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app_plist")" != "$bundle_version" ]] || \
   [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$app_plist")" != "$bundle_version" ]] || \
   [[ "$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$app_plist")" != "$minimum_macos" ]]; then
  echo "Packaged macOS version/minimum metadata does not match $bundle_version / $minimum_macos."
  exit 1
fi

bundle_icon_name="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIconFile' "$app_plist")"
bundle_icon="$app_bundle/Contents/Resources/$bundle_icon_name"
if [[ "$bundle_icon_name" != "VODForge.icns" ]] || [[ ! -f "$bundle_icon" ]] || ! cmp -s "$icon_file" "$bundle_icon"; then
  echo "Packaged macOS Finder and Dock icon must both use the exact VODForge.icns asset."
  exit 1
fi

# PyInstaller ad-hoc signs the initial bundle, but the version metadata above is
# intentionally finalized afterward. Re-sign only after every local bundle
# mutation so the test application is structurally valid on disk. Public
# releases still replace this ad-hoc signature with Developer ID signing.
/usr/bin/codesign --force --deep --sign - "$app_bundle"
/usr/bin/codesign --verify --deep --strict "$app_bundle"

"$app_binary" --runtime-smoke
echo "Built ad-hoc signed local VODForge v${build_version}: $app_bundle"
echo "Developer ID signing and notarization are still required before public distribution."
