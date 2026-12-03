param([string]$Executable = (Join-Path $PSScriptRoot 'dist\VODForge\VODForge.exe'))

$ErrorActionPreference = 'Stop'
$process = Start-Process -FilePath $Executable -ArgumentList '--runtime-smoke' -PassThru
try {
    if (-not $process.WaitForExit(120000)) {
        $process.Kill()
        throw 'The packaged runtime smoke check timed out.'
    }
    if ($process.ExitCode -ne 0) {
        throw "The packaged runtime smoke check failed with exit code $($process.ExitCode)."
    }
    Write-Output 'Packaged runtime smoke check passed.'
} finally {
    $process.Dispose()
}
