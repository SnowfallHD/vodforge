# Downloads a portable FFmpeg build with ffmpeg.exe and ffprobe.exe.
# Run from PowerShell on Windows before build_windows.ps1 if you want a fully bundled app.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$vendor = Join-Path $PSScriptRoot "vendor\ffmpeg"
$tmp = Join-Path $env:TEMP "ffmpeg-release-essentials.zip"
$url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

New-Item -ItemType Directory -Force -Path $vendor | Out-Null
Write-Host "Downloading FFmpeg from $url"
# The download host sometimes answers 503 under load; retry with growing waits
# rather than failing a whole CI job on one busy moment.
$delays = @(10, 30, 60)
# The publisher's own GitHub copy, pinned, for when the site stays down.
$mirrorUrl = "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip"
$mirrorSha256 = "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd"
for ($attempt = 1; ; $attempt++) {
  try {
    Invoke-WebRequest -Uri $url -OutFile $tmp
    break
  } catch {
    if ($attempt -gt $delays.Count) {
      Write-Host "The download site is unavailable; using the publisher's GitHub copy from $mirrorUrl"
      Invoke-WebRequest -Uri $mirrorUrl -OutFile $tmp
      $actual = (Get-FileHash -LiteralPath $tmp -Algorithm SHA256).Hash
      if ($actual -ne $mirrorSha256) { throw "The FFmpeg download did not match its expected checksum." }
      break
    }
    $wait = $delays[$attempt - 1]
    Write-Host "Download attempt $attempt failed ($($_.Exception.Message.Split([Environment]::NewLine)[0])); retrying in $wait s"
    Start-Sleep -Seconds $wait
  }
}

$extract = Join-Path $env:TEMP "ffmpeg-release-essentials"
Remove-Item -Recurse -Force $extract -ErrorAction SilentlyContinue
Expand-Archive -Path $tmp -DestinationPath $extract -Force

$bin = Get-ChildItem -Path $extract -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1 | ForEach-Object { $_.Directory.FullName }
if (-not $bin) { throw "Could not find ffmpeg.exe in downloaded archive." }

Remove-Item -Recurse -Force $vendor -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path (Join-Path $vendor "bin") | Out-Null
Copy-Item (Join-Path $bin "ffmpeg.exe") (Join-Path $vendor "bin\ffmpeg.exe") -Force
Copy-Item (Join-Path $bin "ffprobe.exe") (Join-Path $vendor "bin\ffprobe.exe") -Force

Write-Host "Installed portable FFmpeg to vendor\ffmpeg\bin"
