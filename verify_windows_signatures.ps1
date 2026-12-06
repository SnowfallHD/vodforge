param(
  [Parameter(Mandatory = $true)]
  [string[]]$Files,
  [string]$Python = "python"
)

$ErrorActionPreference = "Stop"

if (-not $Files) {
  throw "At least one file is required for Authenticode verification."
}

$publisher = & $Python -I -c "import runpy, sys; print(runpy.run_path(sys.argv[1])['WINDOWS_PUBLISHER'])" (Join-Path $PSScriptRoot "yt_downloader/distribution.py")
if ($LASTEXITCODE -ne 0 -or -not $publisher) { throw "Missing expected signing publisher." }
foreach ($file in $Files) {
  if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
    throw "Signed file was not found: $file"
  }
  $signature = Get-AuthenticodeSignature -LiteralPath $file
  if ($signature.Status -ne "Valid") {
    throw "Authenticode verification failed for $file`: $($signature.Status) $($signature.StatusMessage)"
  }
  $subject = $signature.SignerCertificate.SubjectName.Decode('UseNewLines, DoNotUseQuotes') -split '[\r\n]+'
  if ($subject -cnotcontains "CN=$publisher" -or $subject -cnotcontains "O=$publisher") {
    throw "Unexpected Authenticode publisher for $file`: $($signature.SignerCertificate.Subject)"
  }
  if (-not $signature.TimeStamperCertificate) {
    throw "The Authenticode signature is missing a trusted timestamp: $file"
  }
  Write-Host "Verified Authenticode signature: $file"
}
