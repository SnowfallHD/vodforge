import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

StonePopup {
    id: dialog
    objectName: "fileReviewDialog"
    readonly property var report: bridge.fileReview
    readonly property bool playlist: report.absentCount >= 0
    readonly property bool checking: report.phase === "checking"
    readonly property bool remembering: ["remembering", "stopping"].includes(report.phase)
    readonly property bool saving: report.phase === "saving" || remembering
    readonly property bool offering: ["dragging", "copying", "offering"].includes(report.phase)
    readonly property bool hasResults: report.phase === "ready" || saving || offering
    readonly property var files: report.files
    readonly property var issues: files.filter(item => !["verified", "measured", "unchanged"].includes(item.state))
    readonly property bool confirming: reviewMeasurements && report.measuredCount > 0
    property bool reviewMeasurements: false
    property bool issuesOnly: false
    property string locationIssue: ""
    signal locationsRequested()
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(780, parent.width - 40)
    topMargin: modalTopMargin(20)
    bottomMargin: 20
    height: Math.min(620, parent.height - topMargin - bottomMargin)
    padding: 22
    surfaceOpacity: 1
    modal: true
    closePolicy: saving ? Popup.NoAutoClose : Popup.CloseOnEscape
    onClosed: {
        report.reset()
        locationIssue = ""
        reviewMeasurements = false
    }

    function locate(folder) {
        if (bridge.locateCheckedFolder(folder)) {
            close()
            locationsRequested()
        } else {
            locationIssue = "Choose a different folder, or check these files again when active work has finished."
        }
    }

    function openResult(owner, missing) {
        // Closing clears the model and destroys the delegate that was clicked.
        close()
        if (missing) bridge.openLibraryOwner(owner)
        else bridge.openLibraryDetails(owner)
    }

    function reviewPlaylist(source) {
        if (!bridge.previewPlaylistReport(source)) return
        issuesOnly = false
        open()
    }

    function review(owners) {
        issuesOnly = false
        report.begin(owners)
        open()
    }

    FolderDialog {
        id: chooseOriginalFolder
        title: "Choose the new location of " + dialog.report.previousFolder
        onAccepted: dialog.locate(selectedFolder)
    }
    FileDialog {
        id: saveReport
        title: dialog.playlist ? "Save playlist report" : "Save file check"
        fileMode: FileDialog.SaveFile
        nameFilters: ["JSON report (*.json)"]
        defaultSuffix: "json"
        onAccepted: dialog.report.save(selectedFile, "json")
    }
    FileDialog {
        id: saveList
        title: "Save playlist in a folder containing the media"
        fileMode: FileDialog.SaveFile
        nameFilters: ["Local playlist (*.m3u8)"]
        defaultSuffix: "m3u8"
        onAccepted: dialog.report.save(selectedFile, "m3u8")
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: dialog.confirming ? "Remember first checksums" : dialog.playlist ? "Playlist report" : dialog.checking ? "Checking files" : "File check"
                color: theme.text
                Layout.fillWidth: true
                font.pixelSize: 24
                font.bold: true
            }
            StoneButton {
                objectName: "fileReviewIssues"
                visible: dialog.hasResults && dialog.issues.length > 0 && !dialog.confirming
                label: dialog.issuesOnly ? "Show all" : "Needs attention (" + dialog.issues.length + ")"
                size: "compact"
                selected: dialog.issuesOnly
                onActivated: dialog.issuesOnly = !dialog.issuesOnly
            }
        }
        Text {
            objectName: "fileReviewSummary"
            visible: dialog.hasResults && !dialog.confirming
            text: dialog.report.summary
            color: theme.text
            font.pixelSize: 16
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }
        Text {
            text: dialog.confirming ?
                  "Future checks will compare these files with their contents today. " +
                  "This can reveal later changes, even if a file is already edited or incomplete." : dialog.playlist ?
                  "All " + dialog.files.length + " listed positions, including entries outside the selection." +
                  (dialog.report.absentCount ? " " + dialog.report.absentCount + " saved but no longer listed." : "") :
                  "Verified files match their export. Unchanged files match a checksum you saved." +
                  (dialog.report.measuredCount ? " Remember first checksums to detect later edits." : "")
            color: theme.muted
            wrapMode: Text.WordWrap
            font.pixelSize: 14
            Layout.fillWidth: true
        }
        Rectangle {
            visible: dialog.checking || dialog.remembering
            Layout.fillWidth: true
            implicitHeight: 6
            radius: 3
            color: theme.accent_surface
            Rectangle {
                width: parent.width * dialog.report.progress
                height: parent.height
                radius: parent.radius
                color: theme.action
            }
        }
        ListView {
            id: list
            objectName: "fileReviewList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 64
            clip: true
            spacing: 3
            model: dialog.confirming ? dialog.files.filter(item => item.state === "measured") :
                   dialog.issuesOnly ? dialog.issues : dialog.files
            ScrollBar.vertical: ScrollBar {}
            VerticalScrollChain { scrolledItem: list }
            delegate: RowLayout {
                required property var modelData
                required property int index
                id: fileRow
                width: list.width - 14
                height: 64
                spacing: 14
                readonly property var item: modelData
                readonly property bool recover: item.state === "missing" || item.state === "offline"
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 120
                    spacing: 3
                    Text {
                        text: fileRow.item.title
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        font.pixelSize: 15
                        font.weight: Font.Medium
                        elide: Text.ElideRight
                        color: theme.text
                    }
                    Text {
                        text: [fileRow.item.repeatedFrom ? "Repeat of " + fileRow.item.repeatedFrom : "",
                               fileRow.item.previousPosition ? "Previously " + fileRow.item.previousPosition : "",
                               fileRow.item.baselineAt ? "Saved " + fileRow.item.baselineAt.slice(0, 10) : "",
                               fileRow.item.filename || fileRow.item.format].filter(Boolean).join("  ·  ")
                        visible: text.length > 0
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        font.pixelSize: 13
                        elide: Text.ElideMiddle
                        color: theme.muted
                    }
                }
                Text {
                    text: fileRow.item.label
                    color: ["verified", "unchanged"].includes(fileRow.item.state) ? theme.success :
                           fileRow.item.state === "measured" ? theme.muted : theme.warning
                    font.pixelSize: 14
                    font.weight: Font.Medium
                }
                StoneButton {
                    objectName: "fileReviewOpen_" + fileRow.index
                    visible: !dialog.playlist && !dialog.confirming
                    label: fileRow.recover ? "Recover" : "Details"
                    accessibilityLabel: label + " for " + fileRow.item.title
                    enabled: !dialog.saving
                    size: "compact"
                    Layout.preferredWidth: 104
                    onActivated: dialog.openResult(fileRow.item.owner, fileRow.recover)
                }
            }
        }
        RowLayout {
            visible: !!dialog.report.previousFolder && !dialog.confirming
            Layout.fillWidth: true
            spacing: 12
            StoneButton {
                objectName: "locateReviewedFolder"
                label: "Find folder…"
                enabled: dialog.report.phase === "ready"
                onActivated: {
                    dialog.locationIssue = ""
                    chooseOriginalFolder.open()
                }
            }
            Text {
                id: previousFolderLabel
                text: "Look for " + dialog.report.locateCount +
                      (dialog.report.locateCount === 1 ? " file from " : " files from ") +
                      dialog.report.previousFolder
                Layout.fillWidth: true
                color: theme.text
                font.pixelSize: 14
                elide: Text.ElideMiddle
                textFormat: Text.PlainText
                HoverHandler { id: oldFolderHover }
                LiquidToolTip { visible: oldFolderHover.hovered && previousFolderLabel.truncated; text: previousFolderLabel.text }
            }
        }
        Text {
            objectName: "fileReviewMessage"
            visible: text.length > 0
            text: dialog.locationIssue || dialog.report.message
            textFormat: Text.PlainText
            color: dialog.locationIssue ? theme.warning : theme.action
            elide: Text.ElideMiddle
            maximumLineCount: 2
            font.pixelSize: 15
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.muted; opacity: 0.2 }
        Text {
            visible: dialog.hasResults
            Layout.fillWidth: true
            text: dialog.confirming ?
                  "VODForge saves these checksums and today’s date in your Library. The files stay untouched." : dialog.playlist ?
                  "The JSON report includes every position and status, plus file names and checksums for verified files. " +
                  "M3U8 includes verified files only, in playlist order with repeats." :
                  "The report includes file names, order, format, status and checksums. M3U8 uses relative paths." +
                  (dialog.report.playlistCount && !dialog.issuesOnly
                    ? " Click Copy to paste the checked files elsewhere, or drag the button to your editor." : "")
            wrapMode: Text.WordWrap
            font.pixelSize: 13
            color: theme.muted
        }
        RowLayout {
            visible: dialog.confirming
            Layout.fillWidth: true
            spacing: 10
            StoneButton {
                objectName: "fileReviewConfirmBaseline"
                label: "Remember " + dialog.report.measuredCount + (dialog.report.measuredCount === 1 ? " checksum" : " checksums")
                enabled: !dialog.saving
                primary: true
                onActivated: {
                    dialog.locationIssue = bridge.rememberCheckedFiles() ? "" :
                        "Finish active work and check these files again before saving checksums."
                }
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                objectName: "fileReviewCancelBaseline"
                label: dialog.remembering ? "Stop check" : "Back"
                enabled: dialog.report.phase !== "stopping"
                onActivated: {
                    dialog.locationIssue = ""
                    if (dialog.remembering) dialog.report.stopRemembering()
                    else dialog.reviewMeasurements = false
                }
            }
        }
        RowLayout {
            visible: !dialog.confirming
            Layout.fillWidth: true
            spacing: 10
            StoneButton {
                objectName: "fileReviewSaveManifest"
                visible: dialog.hasResults
                enabled: !dialog.saving
                label: "Save report…"
                onActivated: saveReport.open()
            }
            StoneButton {
                objectName: "fileReviewRemember"
                visible: dialog.hasResults && dialog.report.measuredCount > 0 && !dialog.issuesOnly
                enabled: dialog.report.phase === "ready"
                label: "Remember checksums…"
                accessibilityLabel: "Remember first checksums in Library"
                onActivated: {
                    dialog.locationIssue = ""
                    dialog.reviewMeasurements = true
                }
            }
            StoneButton {
                objectName: "fileReviewSavePlaylist"
                visible: dialog.hasResults
                enabled: !dialog.saving && !!dialog.report.playlistFolder.toString()
                label: dialog.playlist ? "Export M3U8 (" + dialog.report.playlistCount + ")…" : "Export M3U8…"
                onActivated: {
                    saveList.currentFolder = dialog.report.playlistFolder
                    saveList.open()
                }
            }
            StoneButton {
                id: offerFiles
                objectName: "fileReviewOfferFiles"
                visible: !dialog.playlist && dialog.hasResults && !dialog.issuesOnly && dialog.report.playlistCount > 0
                enabled: !dialog.saving && (!dialog.offering || dragFiles.active)
                label: "Copy " + dialog.report.playlistCount + (dialog.report.playlistCount === 1 ? " file" : " files")
                onActivated: dialog.report.offerFiles(false)
                DragHandler {
                    id: dragFiles
                    target: null
                    acceptedButtons: Qt.LeftButton
                    onActiveChanged: {
                        if (active) dialog.report.offerFiles(true)
                        else dialog.report.cancelDrag()
                    }
                }
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                objectName: "closeFileReview"
                label: dialog.checking ? "Cancel" : "Done"
                primary: !dialog.checking
                enabled: !dialog.saving
                onActivated: dialog.close()
            }
        }
    }
}
