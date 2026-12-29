"""Run the real Windows journey's backup and restore against disposable files."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from yt_downloader.updates import WINDOWS_POWERSHELL_MODULE_PATH

RUNNER = Path(__file__).parents[1] / "runners" / "windows-release-journey.ps1"


def test_qa_workspaces_default_to_user_storage_and_follow_the_worker():
    for name in (
        "bootstrap",
        "installer-qa",
        "interactive-qa",
        "release-journey",
        "dev-tests",
        "update-qa",
    ):
        runner = RUNNER.with_name(f"windows-{name}.ps1").read_text(encoding="utf-8")
        parameters = runner.split("$ErrorActionPreference", 1)[0]
        root = {"dev-tests": "RunRoot", "update-qa": "OutputDirectory"}.get(
            name, "QaRoot"
        )
        assert f"${root} = (Join-Path $env:LOCALAPPDATA 'VODForgeQA" in parameters
        if name in {"interactive-qa", "release-journey"}:
            assert "$root = $QaRoot.TrimEnd(" in runner
            assert '-QaRoot `"$root`"' in runner.split("if (-not $Worker)", 1)[1]


def test_controller_returns_a_failed_worker_receipt():
    script = RUNNER.read_text(encoding="utf-8")
    controller, worker = script.split("$result = @{job_id", 1)
    assert "($summary | ConvertFrom-Json).passed -ne $true" in controller
    assert "exit 1" in controller.split("ConvertFrom-Json", 1)[1]
    assert "Move-Item -LiteralPath (Join-Path $run 'receipt.tmp')" in worker


@pytest.mark.skipif(sys.platform != "win32", reason="Runs in Windows PowerShell")
def test_registration_is_restored_only_after_a_complete_backup(tmp_path: Path):
    source = RUNNER.read_text(encoding="utf-8")
    helper = source[
        source.index("function Backup-Name") : source.index("if (-not $Worker)")
    ]
    worker = source[source.index("$result = @{job_id") :]
    worker = worker.replace(
        r"$registryPath = $uninstallKey.Replace('HKCU\', 'HKCU:\')",
        "$registryPath = $uninstallKey",
    ).replace("[Diagnostics.Process]::GetCurrentProcess().SessionId", "42")
    for command, stub in {
        "cmd.exe /c": "Mock-Registry",
        "Get-Process ": "Mock-Process ",
        "Stop-Process ": "Mock-Process ",
        "Start-Process": "Mock-Journey",
        "Start-Sleep ": "Mock-Sleep ",
        "Copy-Item ": "Mock-Copy ",
    }.items():
        worker = worker.replace(command, stub)
    for forbidden in (
        "HKCU",
        "HKEY_",
        "reg.exe import",
        "reg.exe delete",
        "cmd.exe",
        "Start-Process",
        "GetFolderPath",
        "ScheduledTask",
    ):
        assert forbidden.casefold() not in worker.casefold()
    fixture = r"""
$ErrorActionPreference = 'Stop'
$JobId = 'registration-test'
$Journey = 'update_journey.py'
$App = 'unused'
$Source = 'unused'
$Python = 'unused'
function Mock-Process {}
function Mock-Sleep {}
function Mock-Journey {
  $events.launched = $true
  foreach ($file in $files) { Set-Content -LiteralPath $file -Value 'modified' }
  throw 'End of simulated journey'
}
function Mock-Copy([Alias('LiteralPath')]$Path, $Destination, [switch]$Force) {
  if ($Path -eq $shortcuts[1]) {
    if ($case -eq 'read-failed') { throw 'Cannot read second link' }
    if ($case -eq 'corrupt') { Set-Content $Destination 'bad'; return }
  }
  if ($case -eq 'restore-failed' -and $Destination -eq $shortcuts[0]) { throw 'Write error' }
  Copy-Item -LiteralPath $Path -Destination $Destination -Force:$Force
}
function Mock-Registry($cmd) {
  $saved = Join-Path $backup 'uninstall.reg'
  $code = 0
  if ($cmd.StartsWith('reg export ')) {
    if ($case -eq 'export-failed') { $code = 1 }
    elseif ($case -eq 'empty') { New-Item $saved -ItemType File | Out-Null }
    else { Copy-Item -LiteralPath $uninstallKey -Destination $saved }
  } elseif ($cmd.StartsWith('reg delete ')) {
    $events.deletes++
    Remove-Item -LiteralPath $uninstallKey
  } elseif ($cmd.StartsWith('reg import ')) {
    $events.imports++
    Copy-Item -LiteralPath $saved -Destination $uninstallKey
  } else { throw 'Unexpected command' }
  Set-Variable -Scope 1 -Name LASTEXITCODE -Value $code
}
foreach ($case in 'export-failed','empty','read-failed','corrupt','changed','absent','restore-failed') {
  $run = Join-Path $PWD $case
  $uninstallKey = Join-Path $run 'key'
  $shortcuts = @("$run\Desktop\VODForge.lnk","$run\Programs\VODForge.lnk")
  New-Item "$run\Desktop","$run\Programs" -ItemType Directory | Out-Null
  $files = @($uninstallKey) + $shortcuts
  $events = @{launched=$false; deletes=0; imports=0}
  if ($case -ne 'absent') {
    foreach ($file in $files) { Set-Content -LiteralPath $file -Value $file -Encoding UTF8 }
  }
  & {
__WORKER__
  }
  $events | ConvertTo-Json | Set-Content -Encoding UTF8 "$run\events.json"
}
"""
    # CI launches Python from PowerShell 7. The subprocess needs the built-in
    # Get-FileHash from its own Windows PowerShell installation.
    script = WINDOWS_POWERSHELL_MODULE_PATH + fixture.replace(
        "__WORKER__", helper + worker
    )
    subprocess.run(
        [
            "powershell.exe",
            "-NonInteractive",
            "-NoProfile",
            "-EncodedCommand",
            base64.b64encode(script.encode("utf-16-le")).decode("ascii"),
        ],
        cwd=tmp_path,
        env={**os.environ, "PSModulePath": str(tmp_path / "foreign-modules")},
        timeout=45,
        check=True,
    )
    for case in (
        "export-failed",
        "empty",
        "read-failed",
        "corrupt",
        "changed",
        "absent",
        "restore-failed",
    ):
        root = tmp_path / case
        events = json.loads((root / "events.json").read_text(encoding="utf-8-sig"))
        receipt = json.loads((root / "receipt.json").read_bytes())
        started = case in ("changed", "absent", "restore-failed")
        assert events["launched"] is started, (case, receipt)
        assert events["deletes"] == int(started)
        assert events["imports"] == int(started and case != "absent")
        assert bool(receipt.get("registration_restored")) == (
            case in ("changed", "absent")
        )
        assert receipt["passed"] is False
        for name in ("key", "Desktop/VODForge.lnk", "Programs/VODForge.lnk"):
            path = root / name
            if case == "absent":
                assert not path.exists()
            else:
                expected = (
                    "modified"
                    if case == "restore-failed" and name.startswith("Desktop/")
                    else str(path)
                )
                assert path.read_text(encoding="utf-8-sig").strip() == expected
