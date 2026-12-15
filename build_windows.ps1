# Builds a Windows .exe for VODForge.
# Run from PowerShell on Windows:
#   .\build_windows.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
  throw "Python was not found. Install Python 3.11+ from https://www.python.org/downloads/windows/ and check 'Add python.exe to PATH'."
}

python -m venv .venv
. .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

$buildVersion = if ($env:VODFORGE_BUILD_VERSION) { $env:VODFORGE_BUILD_VERSION } else { "0.1.0-dev" }
if ($buildVersion -notmatch '^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$') {
  throw "VODFORGE_BUILD_VERSION must use semantic versioning, for example 1.2.3."
}
$buildMetadataDir = Join-Path $PSScriptRoot "build\version"
New-Item -ItemType Directory -Force -Path $buildMetadataDir | Out-Null
$buildVersionFile = Join-Path $buildMetadataDir "VODFORGE_VERSION"
Set-Content -Path $buildVersionFile -Value $buildVersion -NoNewline
$addData = @("--add-data", "$buildVersionFile;.")
$buildRevisionFile = Join-Path $buildMetadataDir "VODFORGE_BUILD_REVISION"
python scripts/write_build_revision.py $buildRevisionFile
if ($LASTEXITCODE -ne 0) { throw "Build provenance generation failed." }
$addData += @("--add-data", "$buildRevisionFile;.")
$telemetryPolicy = if ($env:VODFORGE_BUILD_TELEMETRY) { $env:VODFORGE_BUILD_TELEMETRY } else { "disabled" }
if ($telemetryPolicy -notin @("disabled", "production", "preview")) {
  throw "VODFORGE_BUILD_TELEMETRY must be disabled, production, or preview."
}
$telemetryPolicyFile = Join-Path $buildMetadataDir "VODFORGE_TELEMETRY_POLICY"
Set-Content -Path $telemetryPolicyFile -Value $telemetryPolicy -NoNewline
$addData += @("--add-data", "$telemetryPolicyFile;.")

$versionParts = $buildVersion.Split("-")[0].Split(".")
$numericVersion = "$($versionParts[0]), $($versionParts[1]), $($versionParts[2]), 0"
$displayVersion = $buildVersion.Replace("'", "''")
$versionResourceFile = Join-Path $buildMetadataDir "VODForge_version_info.txt"
$publisherLiteral = python -c "from yt_downloader.distribution import WINDOWS_PUBLISHER; print(repr(WINDOWS_PUBLISHER))"
if ($LASTEXITCODE -ne 0) { throw "Cannot read the distribution publisher." }
$versionResource = @"
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=($numericVersion),
    prodvers=($numericVersion),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [StringStruct('CompanyName', $publisherLiteral),
         StringStruct('FileDescription', 'VODForge'),
         StringStruct('FileVersion', '$displayVersion'),
         StringStruct('InternalName', 'VODForge'),
         StringStruct('LegalCopyright', 'Copyright (c) ' + $publisherLiteral),
         StringStruct('OriginalFilename', 'VODForge.exe'),
         StringStruct('ProductName', 'VODForge'),
         StringStruct('ProductVersion', '$displayVersion')]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@
Set-Content -Path $versionResourceFile -Value $versionResource -Encoding UTF8
$versionFile = @("--version-file", $versionResourceFile)
$iconFile = Join-Path $PSScriptRoot "assets\VODForge.ico"
$iconPng = Join-Path $PSScriptRoot "assets\VODForge.png"
$iconAssetDir = Join-Path $PSScriptRoot "assets\icons\lucide"
if (-not (Test-Path $iconFile) -or -not (Test-Path $iconPng) -or -not (Test-Path $iconAssetDir)) {
  throw "VODForge icon assets are missing."
}
$iconArgs = @("--icon", $iconFile)
$addData += @("--add-data", "$iconFile;assets", "--add-data", "$iconPng;assets", "--add-data", "$iconAssetDir;assets/icons/lucide")
$addData += @("--add-data", "assets/posthog-public-config.json;assets")
$addData += @("--add-data", "assets/brand;assets/brand")
$addData += @("--add-data", "assets/materials;assets/materials")
$addData += @("--add-data", "assets/watch-welcome-scenic.png;assets")
$addData += @("--add-data", "assets/preview_thumbnails/alpine-lake.jpg;assets/preview_thumbnails")
$addData += @("--add-data", "assets/preview_thumbnails/desert-sunset.jpg;assets/preview_thumbnails")
$addData += @("--add-data", "assets/preview_thumbnails/forest-river.jpg;assets/preview_thumbnails")
$addData += @("--add-data", "assets/whats-new/windows/caption-search.mp4;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/caption-search.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/caption-search-still.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/playlist-updates.mp4;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/playlist-updates.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/playlist-updates-still.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/playlist-review.mp4;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/playlist-review.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/playlist-review-still.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/collections.mp4;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/collections.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/collections-still.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/appearance.mp4;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/appearance.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/appearance-still.jpg;assets/whats-new/windows")
$addData += @("--add-data", "assets/whats-new/windows/manifest.json;assets/whats-new/windows")
$addData += @("--add-data", "assets/onboarding/windows/first-download.mp4;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/first-download.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/first-download-still.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/audio-format.mp4;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/audio-format.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/audio-format-still.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/youtube-access.mp4;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/youtube-access.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/youtube-access-still.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/mini-player.mp4;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/mini-player.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/mini-player-still.jpg;assets/onboarding/windows")
$addData += @("--add-data", "assets/onboarding/windows/manifest.json;assets/onboarding/windows")
$addData += @("--add-data", "THIRD_PARTY_NOTICES.md;.")

$uiMode = if ($env:VODFORGE_UI) { $env:VODFORGE_UI } else { "qt" }
if ($uiMode -ne "qt") { throw "VODFORGE_UI must be qt." }
$entrypoint = "main.py"
$qtArgs = @("--hidden-import", "PySide6.QtMultimedia", "--hidden-import", "PySide6.QtQuickControls2", "--exclude-module", "vlc", "--exclude-module", "tkinter", "--exclude-module", "PIL.ImageTk", "--exclude-module", "imageio_ffmpeg")
foreach ($qmlFile in (Get-ChildItem "yt_downloader/qt_quick" -File -Filter "*.qml")) {
  $addData += @("--add-data", "$($qmlFile.FullName);yt_downloader/qt_quick")
}

# Bundle the transcode tools and the Qt multimedia playback runtime.
$addBinary = @()
$vendorBin = Join-Path $PSScriptRoot "vendor\ffmpeg\bin"
$ffmpeg = Join-Path $vendorBin "ffmpeg.exe"
$ffprobe = Join-Path $vendorBin "ffprobe.exe"
if (Test-Path $ffmpeg) {
  $addBinary += @("--add-binary", "$ffmpeg;.")
  Write-Host "Bundling ffmpeg.exe from $ffmpeg"
  if (Test-Path $ffprobe) {
    $addBinary += @("--add-binary", "$ffprobe;.")
    Write-Host "Bundling ffprobe.exe from $ffprobe"
  } else {
    throw "ffprobe.exe is required beside vendor ffmpeg.exe for a self-contained build."
  }
} else {
  throw "vendor\ffmpeg\bin must contain ffmpeg.exe and ffprobe.exe for a self-contained build."
}



$deno = Join-Path $PSScriptRoot "vendor\deno\deno.exe"
if (Test-Path $deno) {
  $addBinary += @("--add-binary", "$deno;.")
  Write-Host "Bundling deno.exe from $deno"
} else {
  Write-Host "WARNING: deno.exe missing; yt-dlp may warn that no JavaScript runtime is available. Run install_deno_windows.ps1 for best YouTube extraction support."
}

# PyInstaller writes normal progress to stderr. Windows PowerShell can turn
# that stream into a terminating NativeCommandError under Stop, even when the
# process succeeds. Judge the native process by its exit code instead.
$ErrorActionPreference = "Continue"
python -m PyInstaller `
  --noconfirm `
  --clean `
  --windowed `
  --name "VODForge" `
  --additional-hooks-dir "scripts/pyinstaller_hooks" `
  --collect-all yt_dlp `
  --collect-all curl_cffi `
  @iconArgs `
  @versionFile `
  @addData `
  @addBinary `
  @qtArgs `
  $entrypoint
$buildExitCode = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($buildExitCode -ne 0) {
  throw "PyInstaller failed with exit code $buildExitCode."
}

$appBinary = Join-Path $PSScriptRoot "dist\VODForge\VODForge.exe"
$smokeProcess = Start-Process -FilePath $appBinary -ArgumentList "--runtime-smoke" -Wait -PassThru
if ($smokeProcess.ExitCode -ne 0) {
  throw "Packaged VODForge runtime smoke failed with exit code $($smokeProcess.ExitCode)."
}

Write-Host "Built VODForge v$buildVersion`: dist\VODForge\VODForge.exe"
