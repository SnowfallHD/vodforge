"""CI runs Deno under the signed app's rules, because it cannot sign the app."""

import plistlib
from pathlib import Path

import pytest

from scripts import check_deno_entitlements as checker
from scripts.sign_universal_macos import DENO_ENTITLEMENTS


@pytest.mark.parametrize("broken", [None, "arm64", "x86_64"])
def test_a_private_copy_runs_a_script_on_each_architecture(tmp_path, broken):
    folder = tmp_path / "Frameworks"
    folder.mkdir()
    deno = folder / "deno"
    deno.write_bytes(b"universal")
    (folder / "vodforge-helper-liblcms2.2.dylib").write_bytes(b"library")
    granted, ran = {}, []

    def run(args):
        tool = Path(args[0]).name
        if tool == "lipo":
            Path(args[-1]).write_text(args[3])
            return ""
        copy = Path(args[2] if tool == "arch" else args[-1])
        assert copy.parent != folder, "the app itself was touched"
        if tool == "otool":
            # As in the release: only the Apple silicon Deno brings libraries.
            return "@rpath/vodforge-helper-liblcms2.2.dylib" * (
                copy.read_text() == "arm64"
            )
        if tool == "arch":
            arch = args[1].removeprefix("-")
            assert copy.read_text() == arch
            ran.append(arch)
            return "" if arch == broken else "42\n"
        if "--entitlements" in args:
            assert args[args.index("--options") + 1] == "runtime"
            plist = Path(args[args.index("--entitlements") + 1])
            granted[copy.read_text()] = plistlib.loads(plist.read_bytes())
        return ""

    if broken:
        with pytest.raises(ValueError, match=broken):
            checker.check(deno, run=run)
        return
    checker.check(deno, run=run)
    assert ran == ["arm64", "x86_64"]
    # Exactly the release's rules on Intel. The relaxation there hid the fault.
    assert granted["x86_64"] == DENO_ENTITLEMENTS
    assert granted["arm64"] == DENO_ENTITLEMENTS | checker.AD_HOC_LIBRARIES
    assert deno.read_bytes() == b"universal"


def test_the_release_build_runs_the_check_before_packaging():
    text = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    step = text.index("python3 -m scripts.check_deno_entitlements build/universal/dist")
    assert text.index("Build the unsigned universal review application") < step
    assert step < text.index("Package the universal review application")
