import json
import plistlib
from pathlib import Path

import pytest

from scripts.sign_universal_macos import DENO_ENTITLEMENTS, sign


@pytest.mark.parametrize(
    "unexpected,notary,accepted,deno_allowed,deno_runs",
    [
        (False, "Accepted", True, True, True),
        (True, "Accepted", False, True, True),
        (False, "Invalid", False, True, True),
        (False, "Accepted", False, False, True),
        (False, "Accepted", False, True, False),
    ],
)
def test_universal_signing_never_broadens_permissions(
    tmp_path, monkeypatch, unexpected, notary, accepted, deno_allowed, deno_runs
):
    monkeypatch.setattr(
        "scripts.sign_universal_macos.audit_payload", lambda *_: {"qualified": True}
    )
    calls = []

    def run(args):
        calls.append(args)
        if "--display" in args and args[-1].endswith("deno"):
            return plistlib.dumps(
                DENO_ENTITLEMENTS
                if deno_allowed
                else {"com.apple.security.cs.allow-jit": True}
            ).decode()
        if args[0] == "/usr/bin/arch":
            return "42\n" if deno_runs else ""
        if "--display" in args:
            return plistlib.dumps(
                {"com.apple.security.cs.allow-unsigned-executable-memory": True}
                if unexpected
                else {}
            ).decode()
        if "notarytool" in args:
            return json.dumps({"status": notary, "id": "fixture"})
        return ""

    output = tmp_path / "signing"
    if accepted:
        receipt = sign(
            tmp_path / "VODForge.app",
            output,
            identity="existing",
            profile="existing",
            run=run,
        )
        assert receipt["entitlements"] == {"arm64": {}, "x86_64": {}}
        assert any("stapler" in row and "validate" in row for row in calls)
    else:
        with pytest.raises(ValueError):
            sign(
                tmp_path / "VODForge.app",
                output,
                identity="existing",
                profile="existing",
                run=run,
            )
        assert not any("stapler" in row for row in calls)
    assert plistlib.loads((output / "empty-entitlements.plist").read_bytes()) == {}
    signing = [row for row in calls if "--sign" in row]
    assert all("--options" in row for row in signing)
    # Deno gets its entitlements last but one; the app is resealed around it.
    assert [Path(row[-1]).name for row in signing] == [
        "VODForge.app",
        "deno",
        "VODForge.app",
    ]
    assert ["--deep" in row for row in signing] == [True, False, False]
    # Intel needs the second one: with allow-jit alone, every script crashes there.
    assert plistlib.loads((output / "deno-entitlements.plist").read_bytes()) == {
        "com.apple.security.cs.allow-jit": True,
        "com.apple.security.cs.allow-unsigned-executable-memory": True,
    }
    if unexpected or not deno_allowed or not deno_runs:
        assert not any("notarytool" in row for row in calls)


def test_signing_preserves_existing_evidence_and_refuses_bad_closure(
    tmp_path, monkeypatch
):
    output = tmp_path / "retained"
    output.mkdir()
    with pytest.raises(ValueError, match="existing"):
        sign(
            tmp_path,
            output,
            identity="x",
            profile="x",
            run=lambda _: pytest.fail("no command"),
        )
    monkeypatch.setattr(
        "scripts.sign_universal_macos.audit_payload", lambda *_: {"qualified": False}
    )
    with pytest.raises(ValueError, match="closure"):
        sign(
            tmp_path,
            tmp_path / "new",
            identity="x",
            profile="x",
            run=lambda _: pytest.fail("no signing"),
        )
    assert not (tmp_path / "new").exists()
