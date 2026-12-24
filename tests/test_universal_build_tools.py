"""Tools that prepare the universal Mac build: helper collection and wheel fusing."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from scripts.collect_macos_helpers import collect, resolve
from scripts.create_universal_python_env import (
    fuse_wheels,
    pair_wheels,
    platform_tags,
)

ARM_CODE = bytes.fromhex("cffaedfe") + b"arm64 code"
INTEL_CODE = bytes.fromhex("cffaedfe") + b"x86_64 code"


def _wheel(
    folder: Path, platform: str, files: dict[str, bytes], tag_lines=None
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"demo-1.0-cp313-cp313-{platform}.whl"
    tag_lines = tag_lines or [f"Tag: cp313-cp313-{platform}"]
    wheel = (
        "Wheel-Version: 1.0\nRoot-Is-Purelib: false\n" + "\n".join(tag_lines) + "\n\n"
    )
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr("demo-1.0.dist-info/WHEEL", wheel)
        archive.writestr(
            "demo-1.0.dist-info/RECORD", f"different record for {platform}"
        )
    return path


def _fake_lipo(arm: bytes, intel: bytes) -> bytes:
    return b"FAT:" + arm + b"|" + intel


def test_fused_wheel_combines_compiled_code_and_rewrites_metadata(tmp_path):
    shared = {
        "demo/__init__.py": b"VALUE = 1\n",
        "demo-1.0.dist-info/METADATA": b"Name: demo\n",
    }
    arm = _wheel(
        tmp_path / "a", "macosx_11_0_arm64", {**shared, "demo/_core.so": ARM_CODE}
    )
    intel = _wheel(
        tmp_path / "x", "macosx_10_13_x86_64", {**shared, "demo/_core.so": INTEL_CODE}
    )

    fused = fuse_wheels(arm, intel, tmp_path / "out", lipo=_fake_lipo)

    assert fused.name == "demo-1.0-cp313-cp313-macosx_11_0_universal2.whl"
    with zipfile.ZipFile(fused) as archive:
        assert archive.read("demo/_core.so") == _fake_lipo(ARM_CODE, INTEL_CODE)
        assert archive.read("demo/__init__.py") == b"VALUE = 1\n"
        wheel = archive.read("demo-1.0.dist-info/WHEEL").decode().splitlines()
        assert wheel == [
            "Wheel-Version: 1.0",
            "Root-Is-Purelib: false",
            "Tag: cp313-cp313-macosx_11_0_universal2",
        ]
        record = archive.read("demo-1.0.dist-info/RECORD").decode().splitlines()
        assert {line.split(",")[0] for line in record} == set(archive.namelist())
        assert "demo-1.0.dist-info/RECORD,," in record


def test_fusing_refuses_files_that_differ_but_are_not_compiled_code(tmp_path):
    arm = _wheel(tmp_path / "a", "macosx_11_0_arm64", {"demo/data.txt": b"arm"})
    intel = _wheel(tmp_path / "x", "macosx_10_13_x86_64", {"demo/data.txt": b"intel"})
    with pytest.raises(ValueError, match="not compiled code"):
        fuse_wheels(arm, intel, tmp_path / "out", lipo=_fake_lipo)


def test_fusing_refuses_wheels_with_different_file_lists(tmp_path):
    # imageio-ffmpeg is the real example: it ships a differently named FFmpeg
    # executable for each architecture.
    arm = _wheel(tmp_path / "a", "macosx_11_0_arm64", {"demo/bin-arm": ARM_CODE})
    intel = _wheel(tmp_path / "x", "macosx_10_13_x86_64", {"demo/bin-x86": INTEL_CODE})
    with pytest.raises(ValueError, match="files differ"):
        fuse_wheels(arm, intel, tmp_path / "out", lipo=_fake_lipo)


def test_identical_wheels_are_used_as_is(tmp_path):
    files = {"demo/__init__.py": b""}
    arm = _wheel(tmp_path / "a", "macosx_10_13_universal2", files)
    intel = _wheel(tmp_path / "x", "macosx_10_13_universal2", files)
    intel.write_bytes(arm.read_bytes())
    wheels, report = pair_wheels([arm], [intel], tmp_path / "fused")
    assert wheels == [arm]
    assert report[0]["source"] == "universal2"
    assert not (tmp_path / "fused").exists()


def test_platform_tags_respect_the_macos_15_update_target_on_both_architectures():
    for arch in ("arm64", "x86_64"):
        tags = platform_tags(arch)
        majors = {int(tag.split("_")[1]) for tag in tags}
        assert max(majors) == 15
        assert tags[0].endswith("_universal2")
        assert all(tag.endswith(("_universal2", f"_{arch}")) for tag in tags)
    assert not any(
        t.startswith("macosx_10_")
        for t in platform_tags("arm64")
        if t.endswith("_arm64")
    )


def _otool_fixture(graph):
    """Fake otool: graph maps a real path to (install id, dependencies, rpaths)."""

    def run(args, path):
        identity, deps, rpaths = graph[Path(path).resolve()]
        if args == ["-D"]:
            return f"{path}:\n{identity}\n" if identity else f"{path}:\n"
        if args == ["-L"]:
            return f"{path}:\n" + "".join(
                f"\t{d} (compatibility version 1.0.0)\n" for d in deps
            )
        lines = []
        for rpath in rpaths:
            lines += [
                "Load command 9",
                "          cmd LC_RPATH",
                "      cmdsize 32",
                f"         path {rpath} (offset 12)",
            ]
        return "\n".join(lines)

    return run


def test_helper_collection_follows_every_kind_of_library_reference(tmp_path):
    cellar = tmp_path / "Cellar"
    bin_dir, lib_dir, extra = cellar / "bin", cellar / "lib", cellar / "extra"
    for folder in (bin_dir, lib_dir, extra):
        folder.mkdir(parents=True)
    tools = {}
    for name in ("ffmpeg", "ffprobe", "deno"):
        (bin_dir / name).write_bytes(b"exe " + name.encode())
        tools[name] = bin_dir / name
    for name in ("libavcodec.63.dylib", "libx265.217.dylib"):
        (lib_dir / name).write_bytes(name.encode())
    (extra / "libsqlite3.3.53.dylib").write_bytes(b"sqlite")
    (lib_dir / "libsqlite3.dylib").symlink_to(extra / "libsqlite3.3.53.dylib")
    graph = {
        tools["ffmpeg"].resolve(): (
            None,
            [f"{lib_dir}/libavcodec.63.dylib", "/usr/lib/libSystem.B.dylib"],
            [],
        ),
        tools["ffprobe"].resolve(): (
            None,
            ["@rpath/libavcodec.63.dylib"],
            ["@loader_path/../lib"],
        ),
        tools["deno"].resolve(): (
            None,
            ["/System/Library/Frameworks/Security.framework/Security"],
            [],
        ),
        (lib_dir / "libavcodec.63.dylib").resolve(): (
            "@rpath/libavcodec.63.dylib",
            [
                "@rpath/libavcodec.63.dylib",
                "@loader_path/libx265.217.dylib",
                f"{lib_dir}/libsqlite3.dylib",
            ],
            [],
        ),
        (lib_dir / "libx265.217.dylib").resolve(): (None, [], []),
        (extra / "libsqlite3.3.53.dylib").resolve(): (None, [], []),
    }

    output = tmp_path / "helpers"
    receipt = collect(output, tools, run=_otool_fixture(graph))

    assert sorted(p.name for p in output.iterdir()) == [
        "deno",
        "ffmpeg",
        "ffprobe",
        "libavcodec.63.dylib",
        "libsqlite3.dylib",
        "libx265.217.dylib",
    ]
    # A symlinked reference is stored under the name the loader asks for.
    assert (output / "libsqlite3.dylib").read_bytes() == b"sqlite"
    assert not (output / "libsqlite3.dylib").is_symlink()
    # The receipt sits beside the folder, which must hold only helpers.
    assert (tmp_path / "helpers-receipt.json").is_file()
    assert set(receipt["files"]) == {p.name for p in output.iterdir()}


def test_helper_collection_refuses_two_libraries_with_the_same_name(tmp_path):
    first, second = tmp_path / "a/libz.1.dylib", tmp_path / "b/libz.1.dylib"
    tools = {}
    for path in (first, second):
        path.parent.mkdir(parents=True)
        path.write_bytes(str(path).encode())
    for name, dep in (("ffmpeg", first), ("ffprobe", second), ("deno", None)):
        tools[name] = tmp_path / name
        tools[name].write_bytes(name.encode())
    graph = {
        tools["ffmpeg"].resolve(): (None, [str(first)], []),
        tools["ffprobe"].resolve(): (None, [str(second)], []),
        tools["deno"].resolve(): (None, [], []),
        first.resolve(): (None, [], []),
        second.resolve(): (None, [], []),
    }
    with pytest.raises(ValueError, match="both named libz.1.dylib"):
        collect(tmp_path / "out", tools, run=_otool_fixture(graph))


def test_unresolvable_rpath_reference_fails_instead_of_being_skipped(tmp_path):
    owner = tmp_path / "ffmpeg"
    owner.write_bytes(b"")
    with pytest.raises(FileNotFoundError, match="cannot resolve"):
        resolve("@rpath/libmissing.dylib", owner, owner, [tmp_path / "lib"])


def test_intel_helpers_come_from_a_pinned_published_archive(tmp_path):
    from scripts import extract_intel_helpers as intel

    assert intel.SOURCE_ASSET.endswith(".zip") and intel.SOURCE_TAG.startswith("v")
    assert len(intel.SOURCE_SHA256) == 64
    assert set(intel.SOURCE_SHA256) <= set("0123456789abcdef")
    other = tmp_path / intel.SOURCE_ASSET
    other.write_bytes(b"not the published archive")
    with pytest.raises(ValueError, match="not the pinned archive"):
        intel.verify_archive(other)
    with pytest.raises(ValueError, match="not the pinned archive"):
        intel.main(
            [
                *("--archive", str(other), "--deno-archive", str(other)),
                *("--output", str(tmp_path / "out")),
            ]
        )
    assert not (tmp_path / "out").exists()
    assert intel.DENO_TAG.startswith("v") and intel.DENO_ASSET.endswith(".zip")
    assert len(intel.DENO_SHA256) == 64
    with pytest.raises(ValueError, match="not the pinned archive"):
        intel.verify_archive(other, intel.DENO_SHA256)


def test_intel_helper_extraction_restores_names_and_keeps_only_intel(tmp_path):
    from scripts import extract_intel_helpers as intel

    folder = tmp_path / "Frameworks"
    folder.mkdir()
    archs = {
        "ffmpeg": "x86_64 arm64",
        "ffprobe": "x86_64 arm64",
        "deno": "x86_64 arm64",
        "vodforge-helper-libx265.216.dylib": "x86_64",
        "vodforge-helper-libx265.217.dylib": "arm64",
        "QtCore": "x86_64 arm64",
    }
    for name in archs:
        (folder / name).write_bytes(name.encode())
    calls = []

    def run(args):
        calls.append(args)
        tool = Path(args[0]).name
        if tool == "lipo" and args[1] == "-archs":
            return archs[Path(args[2]).name]
        if tool == "lipo":
            Path(args[-1]).write_bytes(b"thin " + Path(args[3]).read_bytes())
        if tool == "otool" and Path(args[2]).name == "ffmpeg":
            return (
                "ffmpeg:\n"
                "\t@rpath/vodforge-helper-libx265.216.dylib (compatibility version 1)\n"
                "\t/usr/lib/libSystem.B.dylib (compatibility version 1)\n"
            )
        return ""

    output = tmp_path / "helpers-x64"
    official = tmp_path / "official" / "deno"
    official.parent.mkdir()
    official.write_bytes(b"official deno")
    with pytest.raises(ValueError, match="not an Intel executable"):
        intel.extract(folder, output, official, run=run)
    assert not output.exists()
    archs["deno"] = "x86_64"
    receipt = intel.extract(folder, output, official, run=run)

    assert sorted(path.name for path in output.iterdir()) == [
        "deno",
        "ffmpeg",
        "ffprobe",
        "libx265.216.dylib",
    ]
    assert receipt["architecture"] == "x86_64"
    assert receipt["source"]["sha256"] == intel.SOURCE_SHA256
    assert receipt["deno"]["sha256"] == intel.DENO_SHA256
    assert (output / "deno").read_bytes() == b"official deno"
    assert (output / "ffmpeg").read_bytes() == b"thin ffmpeg"
    assert (output / "libx265.216.dylib").read_bytes() == (
        b"vodforge-helper-libx265.216.dylib"
    )
    changes = [args[2:4] for args in calls if "-change" in args]
    assert changes == [
        ["@rpath/vodforge-helper-libx265.216.dylib", "@rpath/libx265.216.dylib"]
    ]
    assert (tmp_path / "helpers-x64-receipt.json").exists()
    with pytest.raises(ValueError, match="Refusing existing output"):
        intel.extract(folder, output, official, run=run)


def test_intel_helper_extraction_requires_every_tool(tmp_path):
    from scripts import extract_intel_helpers as intel

    folder = tmp_path / "Frameworks"
    folder.mkdir()
    for name in ("ffmpeg", "deno"):
        (folder / name).write_bytes(b"")
    with pytest.raises(ValueError, match="ffprobe"):
        intel.extract(
            folder, tmp_path / "out", folder / "deno", run=lambda args: "x86_64"
        )
    assert not (tmp_path / "out").exists()
