# Output folder picker

Forge, Settings and recovery share the [folder dialog](../yt_downloader/qt_quick/Main.qml).
Each opening creates a fresh Qt Quick dialog and sets its initial folder
before showing it. Reusing a dialog can make it reopen at an earlier location.
Repeated triggers while the picker is pending or visible should open only one
window.

Use the selected folder if it is an existing absolute directory. Otherwise
start at Downloads if available, then the home directory. The starting
location is a suggestion. Keep the saved destination until the user accepts
a valid new one. Reject relative selections and report access failures.

## Check the behavior

Run the [picker tests](../tests/test_qt_output_picker.py) in the development
environment.

```sh
python -m pytest -q tests/test_qt_output_picker.py
```

On Windows and macOS, choose a folder with spaces, Unicode and literal
percent or hash characters. Reopen the picker from another screen and
confirm it starts there. Check direct path entry, cancel and restart.
Repeat with a missing destination, then a denied folder. Verify both the
displayed location and the saved preference. A simulated selection cannot
establish how the native picker handles access or path entry.
