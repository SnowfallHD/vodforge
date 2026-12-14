from __future__ import annotations

import pytest

from yt_downloader.product_theme import (
    CUSTOM_THEME_NAME,
    DEFAULT_THEME_NAME,
    THEME,
    THEME_PRESETS,
    ThemeRenderOwner,
    apply_theme_selection,
    normalize_hex_color,
    preview_palette,
    theme_motif,
)


@pytest.fixture(autouse=True)
def _restore_default_theme():
    yield
    apply_theme_selection(DEFAULT_THEME_NAME)


def test_preset_theme_applies_complete_curated_palette() -> None:
    selection = apply_theme_selection("Jade", "#ffffff")

    assert selection.name == "Jade"
    assert THEME == THEME_PRESETS["Jade"]


def test_custom_accent_is_validated_and_darken_pair_is_derived() -> None:
    selection = apply_theme_selection(CUSTOM_THEME_NAME, "#80a0ff")

    assert selection.custom_accent == "#80a0ff"
    assert THEME["accent"] != selection.custom_accent
    assert THEME["accent_dark"] != THEME["accent"]
    assert normalize_hex_color("not-a-color") == "#796aff"


def test_unknown_theme_falls_back_without_leaking_partial_state() -> None:
    selection = apply_theme_selection("unknown", "bad")

    assert selection.name == DEFAULT_THEME_NAME
    assert THEME == THEME_PRESETS[DEFAULT_THEME_NAME]


def test_live_theme_owner_renders_only_changed_valid_snapshots() -> None:
    renders: list[str] = []
    owner = ThemeRenderOwner(
        lambda _previous, _incoming: renders.append(THEME["accent"])
    )

    assert owner.request(DEFAULT_THEME_NAME, "#7170ff") is False
    assert owner.request("Jade", "#7170ff") is True
    assert owner.request("Jade", "#7170ff") is False
    assert renders == [THEME_PRESETS["Jade"]["accent"]]


def test_live_custom_theme_waits_for_complete_hex_color() -> None:
    renders: list[str] = []
    owner = ThemeRenderOwner(
        lambda _previous, _incoming: renders.append(THEME["accent"])
    )

    assert owner.request(CUSTOM_THEME_NAME, "#12") is False
    assert owner.request(CUSTOM_THEME_NAME, "#123456") is True
    assert renders == [THEME["accent"]]


def test_color_mode_has_one_render_and_reversible_accent():
    renders = []
    owner = ThemeRenderOwner(lambda before, after: renders.append((before, after)))
    assert owner.request(CUSTOM_THEME_NAME, "#efff00")
    dark = dict(THEME)
    motif = theme_motif()
    preview = preview_palette(CUSTOM_THEME_NAME, "#efff00", light=True)
    assert dark == THEME and preview != dark
    assert owner.request(CUSTOM_THEME_NAME, "#efff00", light=True)
    assert not owner.request(CUSTOM_THEME_NAME, "#efff00", light=True)
    assert not owner.request(CUSTOM_THEME_NAME, "#bad", light=True)
    assert THEME == preview and theme_motif() == motif
    assert owner.request(CUSTOM_THEME_NAME, "#efff00", light=False)
    assert THEME == dark
    assert len(renders) == 3
    assert renders[1] == renders[2][::-1]
