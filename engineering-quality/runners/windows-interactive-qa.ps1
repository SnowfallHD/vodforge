param(
  [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{40}$')][string]$SourceCommit,
  [Parameter(Mandatory=$true)][ValidatePattern('^[a-f0-9]{32}$')][string]$JobId,
  [ValidateSet('native','browser','app')][string]$Suite = 'native',
  [switch]$Worker,
  [ValidatePattern('^[a-zA-Z]:\\[^<>:"/|?*\[\]\x00-\x1F]+$')]
  [string]$QaRoot = (Join-Path $env:LOCALAPPDATA 'VODForgeQA')
)
$ErrorActionPreference = 'Stop'
$root = $QaRoot.TrimEnd('\')
$source = Join-Path $root "sources\$SourceCommit"
$run = Join-Path $root "runs\$JobId"
$taskName = "VODForgeQA-$JobId"
if (-not $Worker) {
  if (Test-Path $run) { throw 'Refusing reused run identity' }
  New-Item -ItemType Directory -Path $run | Out-Null
  if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { throw 'Task exists' }
  $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
  $arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`" -QaRoot `"$root`" -SourceCommit $SourceCommit -JobId $JobId -Suite $Suite -Worker"
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments
  $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
  $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
  Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings | Out-Null
  Start-ScheduledTask -TaskName $taskName
  @{task=$taskName;run=$run} | ConvertTo-Json -Compress
  exit
}
$result = @{job_id=$JobId;source_commit=$SourceCommit;passed=$false;session_id=[Diagnostics.Process]::GetCurrentProcess().SessionId}
try {
  if ($result.session_id -eq 0) { throw 'Not an interactive desktop session' }
  if (Get-Process LogonUI -ErrorAction SilentlyContinue | Where-Object SessionId -eq $result.session_id) { throw 'Desktop locked' }
  $env:VODFORGE_DISABLE_TELEMETRY = '1'
  $env:VODFORGE_NATIVE_UI_TESTS = '1'
  $env:PYTHONPATH = "$source;$source\engineering-quality"
  $env:TEMP = Join-Path $run 'temp'
  $env:TMP = $env:TEMP
  New-Item -ItemType Directory -Path $env:TEMP | Out-Null
  Set-Location $source
  if ($Suite -eq 'app') {
    & .\.venv\Scripts\python.exe (Join-Path $source 'engineering-quality\runners\windows-app-probe.py') (Join-Path $root 'installed\VODForge\VODForge.exe') $run *> (Join-Path $run 'app.log')
    $result.exit_code = $LASTEXITCODE
    $result.passed = $LASTEXITCODE -eq 0
  } elseif ($Suite -eq 'browser') {
    & .\.venv\Scripts\python.exe (Join-Path $source 'engineering-quality\runners\windows-browser-probe.py') (Join-Path $run 'browser.json') *> (Join-Path $run 'browser.log')
    $result.exit_code = $LASTEXITCODE
    $result.passed = $LASTEXITCODE -eq 0
  } else {
    & .\.venv\Scripts\python.exe -m pytest -q -s tests/test_qt_analytics_session.py tests/test_qt_popup_toggle_order.py *> (Join-Path $run 'tests.log')
    $result.exit_code = $LASTEXITCODE
    $result.passed = $LASTEXITCODE -eq 0
  }
} catch {
  $result.error = $_.Exception.Message
} finally {
  $result | ConvertTo-Json -Depth 12 | Set-Content (Join-Path $run 'receipt.json')
}
