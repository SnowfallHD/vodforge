"""The packaged smoke check must run JavaScript, not only ask for a version."""

import subprocess
from types import SimpleNamespace

import pytest

from yt_downloader import download_service


@pytest.mark.parametrize(
    "returncode,output,works", [(0, "42\n", True), (133, "", False), (0, "", False)]
)
def test_smoke_requires_deno_to_execute_a_script(
    monkeypatch, returncode, output, works
):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["input"]))
        return SimpleNamespace(returncode=returncode, stdout=output, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    if works:
        download_service._smoke_deno_javascript("deno")
    else:
        with pytest.raises(RuntimeError, match="JavaScript did not run"):
            download_service._smoke_deno_javascript("deno")
    [(command, script)] = calls
    assert command[:2] == ["deno", "run"] and command[-1] == "-"
    assert "console.log" in script


def test_runtime_smoke_fails_when_deno_only_reports_a_version(monkeypatch, capsys):
    core = download_service.DownloadWorkerCore
    for name in ("_find_ffmpeg", "_find_ffprobe", "_find_deno"):
        monkeypatch.setattr(core, name, staticmethod(lambda: "tool"))
    monkeypatch.setattr(download_service, "probe_runtime_version", lambda *_: "1")
    monkeypatch.setattr(download_service, "write_diagnostic", lambda _message: None)
    monkeypatch.setattr(
        download_service, "_smoke_ytdlp_stack", lambda: ("1", "1", ("solver",))
    )
    monkeypatch.setattr(
        download_service, "_smoke_impersonation_targets", lambda: ("chrome",)
    )

    def crash(_path):
        raise RuntimeError("JavaScript did not run (exit 133)")

    monkeypatch.setattr(download_service, "_smoke_deno_javascript", crash)
    assert download_service.runtime_smoke() == 1
    assert "dependencies=deno" in capsys.readouterr().out
