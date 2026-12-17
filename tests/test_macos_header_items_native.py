"""Native header materials must render upright in AppKit's flipped views.

The header draws the shared Qt button image (`action_button_image`) with
NSImage nine-part drawing, which ignores `respectFlipped`. A previous version
rendered it upside down: raised buttons looked sunken and the pressed button's
shadow flipped. This compiles header_items.m and checks real drawn pixels.
"""

import ctypes
import io
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or shutil.which("xcrun") is None,
    reason="AppKit drawing requires macOS",
)


def build_library(folder, *defines):
    out = folder / "libheaderitems.dylib"
    subprocess.run(
        [
            "/usr/bin/xcrun",
            "clang",
            "-dynamiclib",
            "-fno-objc-arc",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-framework",
            "AppKit",
            "-framework",
            "Foundation",
            *defines,
            str(ROOT / "yt_downloader/platforms/macos/header_items.m"),
            "-o",
            str(out),
        ],
        check=True,
        capture_output=True,
    )
    lib = ctypes.CDLL(str(out))
    lib.vf_toolbar_probe_material.restype = ctypes.c_int
    lib.vf_toolbar_probe_material.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_char_p,
    ]
    return lib


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    return build_library(tmp_path_factory.mktemp("header-items"))


@pytest.mark.parametrize("state", ["normal", "pressed"])
def test_button_material_draws_upright_in_flipped_view(library, state):
    from PIL import Image

    from yt_downloader.visual_chrome import action_button_image

    width, height, scale = 105, 44, 2
    source = action_button_image(
        width, height, accent=False, state=state, density=scale
    )
    png = io.BytesIO()
    source.save(png, format="PNG")
    data = png.getvalue()
    pw, ph = width * scale, height * scale
    buffer = ctypes.create_string_buffer(pw * ph * 4)
    assert library.vf_toolbar_probe_material(
        data, len(data), width, height, 14, pw, ph, buffer
    )
    drawn = Image.frombuffer("RGBA", (pw, ph), buffer.raw, "raw", "RGBA", 0, 1)

    def profile(image, column):
        flat = Image.new("RGBA", image.size, (47, 43, 54, 255))
        flat.alpha_composite(image.convert("RGBA"))
        gray = flat.convert("L")
        return [gray.getpixel((column, y)) for y in range(image.height)]

    reference = source.convert("RGBA").resize((pw, ph))
    for column in (20, pw // 2):
        got, upright = profile(drawn, column), profile(reference, column)
        flipped = upright[::-1]
        upright_error = sum(abs(a - b) for a, b in zip(got, upright)) / ph
        flipped_error = sum(abs(a - b) for a, b in zip(got, flipped)) / ph
        assert upright_error < 1.5, (column, upright_error)
        assert upright_error < flipped_error, (column, upright_error, flipped_error)


def header_rect(width):
    import AppKit

    return AppKit.NSMakeRect(12, 68, width, 610)


@contextmanager
def header_window(library):
    import AppKit
    import objc

    AppKit.NSApplication.sharedApplication()
    style = (
        AppKit.NSWindowStyleMaskTitled
        | AppKit.NSWindowStyleMaskClosable
        | AppKit.NSWindowStyleMaskResizable
        | AppKit.NSWindowStyleMaskMiniaturizable
        | AppKit.NSWindowStyleMaskFullSizeContentView
    )

    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        header_rect(1100), style, AppKit.NSBackingStoreBuffered, False
    )
    window.setReleasedWhenClosed_(False)
    window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    window.setTitlebarAppearsTransparent_(True)
    pointer = ctypes.c_void_p
    library.vf_toolbar_create.argtypes = [pointer, ctypes.c_char_p]
    library.vf_toolbar_create.restype = pointer
    library.vf_toolbar_set_search.argtypes = [pointer, ctypes.c_int] + [
        ctypes.c_char_p
    ] * 3
    library.vf_toolbar_destroy.argtypes = [pointer]
    handle = library.vf_toolbar_create(objc.pyobjc_id(window), bytes(ROOT / "assets"))
    assert handle
    try:
        yield window, handle
    finally:
        library.vf_toolbar_destroy(handle)
        window.close()


def resized_controls(window, width, expect="search"):
    """Resize without ordering the window on screen, then read what AppKit shows.

    AppKit may settle overflow over several run-loop turns on a busy machine.
    """
    import AppKit

    window.setFrame_display_(header_rect(width), False)
    toolbar = window.toolbar()
    for _ in range(50):
        AppKit.NSRunLoop.currentRunLoop().runUntilDate_(
            AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.04)
        )
        window.contentView().superview().layoutSubtreeIfNeeded()
        controls = {
            item.itemIdentifier().split(".")[-1]: item.view()
            for item in toolbar.visibleItems()
            if item.view() is not None
        }
        if expect in controls:
            break
    else:
        state = {
            item.itemIdentifier().split(".")[-1]: (
                bool(item.isHidden()),
                item.view() is not None and item.view().window() is not None,
                item.view()
                and tuple(
                    tuple(part)
                    for part in item.view().convertRect_toView_(
                        item.view().bounds(), None
                    )
                ),
            )
            for item in toolbar.items()
        }
        pytest.fail(
            f"{expect} stayed out of the toolbar at {width}: (hidden, in window, frame)"
            f" {state}; frame {tuple(window.frame().size)};"
            f" macOS {AppKit.NSProcessInfo.processInfo().operatingSystemVersionString()}"
        )
    return controls


@pytest.mark.parametrize("width", [1000, 961, 960, 959, 900, 820])
def test_search_survives_the_first_time_a_window_narrows(library, width):
    """AppKit overflowed search at its old width and left it hidden until the next resize."""
    with header_window(library) as (window, handle):
        assert library.vf_toolbar_set_search(
            handle, 1, b"Search your library...", b"", b"Search library"
        )
        assert "search" in resized_controls(window, 1100)
        assert "search" in resized_controls(window, width)


def test_search_stays_in_the_toolbar_across_compact_and_full_brand_widths(library):
    """Exercise AppKit's actual overflow decisions without ordering a window on screen."""
    with header_window(library) as (window, handle):
        for text in ("", "A long search with spaces • " * 8):
            assert library.vf_toolbar_set_search(
                handle, 1, b"Search your library...", text.encode(), b"Search library"
            )
            for width in (1100, 820, 846, 940, 959, 960, 1024, 980, 959, 820, 1100):
                controls = resized_controls(window, width)
                assert {
                    "Forge",
                    "Library",
                    "Watch",
                    "Activity",
                    "search",
                    "settings",
                    "x",
                } <= controls.keys(), (width, controls.keys())
                box = controls["search"]
                assert 88 <= box.frame().size.width <= 285
                field = box.subviews()[0]
                assert field.stringValue() == text
                assert field.accessibilityLabel() == "Search library"
                hint = field.placeholderAttributedString()
                assert hint is not None
                assert hint.size().width <= field.frame().size.width
                if width == 820:
                    assert hint.string() == "Search…"
                if width == 1100:
                    # macOS versions leave different room; the full hint must fit.
                    assert hint.string() == "Search your library..."


def test_search_adapts_when_macos_needs_more_room_than_expected(tmp_path):
    """macOS 26 overflowed search at a width that fits on macOS 27."""
    library = build_library(tmp_path, "-DVFTB_TOOLBAR_RESERVE=40")
    with header_window(library) as (window, handle):
        assert library.vf_toolbar_set_search(
            handle, 1, b"Search your library...", b"", b"Search library"
        )
        for width in (1024, 960, 959, 820, 1100, 900):
            controls = resized_controls(window, width)
            search = controls["search"]
            assert 88 <= search.frame().size.width <= 285
            settings = controls["settings"]
            edge = settings.convertRect_toView_(settings.bounds(), None)
            assert edge.origin.x + edge.size.width <= width
            hint = search.subviews()[0].placeholderAttributedString()
            assert hint.size().width <= search.subviews()[0].frame().size.width


def test_our_button_gaps_give_way_when_macos_adds_its_own(tmp_path):
    """Doubled gaps pushed search out of the smallest window on macOS 26."""
    # Treat this Mac's layout as separated, whatever its real gap is.
    library = build_library(tmp_path, "-DVFTB_SPACED_GAP=-1")
    with header_window(library) as (window, handle):
        assert library.vf_toolbar_set_search(
            handle, 1, b"Search your library...", b"", b"Search library"
        )
        for width in (1100, 820, 960):
            controls = resized_controls(window, width)
            # Library keeps only its caption, icon and padding: no leading gap.
            assert controls["Library"].frame().size.width == pytest.approx(105, abs=3)
            assert {"Forge", "Watch", "Activity", "x", "settings"} <= controls.keys()
