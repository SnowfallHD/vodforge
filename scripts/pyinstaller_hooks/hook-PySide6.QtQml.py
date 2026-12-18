"""Collect VODForge's Qt Quick runtime without the unused browser plugins.

These plugins pull Chromium into otherwise native desktop installations.
Filter at QML discovery, before PyInstaller walks their native dependencies.
Leave all normal QtQml dependencies, controls and multimedia plugins intact.
"""

from pathlib import PureWindowsPath

from PyInstaller.utils.hooks.qt import add_qt6_dependencies, pyside6_library_info


def _used_plugins(entries):
    for source, destination in entries:
        # PyInstaller uses either slash convention, including on Windows.
        parts = PureWindowsPath(destination).parts
        if "qml" in parts:
            root = parts.index("qml") + 1
            if root < len(parts) and parts[root] in {"QtWebEngine", "QtWebView"}:
                continue
        yield source, destination


hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
plugins, resources = pyside6_library_info.collect_qtqml_files()
binaries.extend(_used_plugins(plugins))
datas.extend(_used_plugins(resources))
