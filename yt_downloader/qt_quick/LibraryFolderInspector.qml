import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs

Column {
    id: inspector
    objectName: "libraryFolderInspector"
    property var appBridge
    required property var item
    required property var folders
    readonly property var issueSettings: item.settings || ({})
    readonly property var captionRetries: !item.retryUnavailable && !item.sidecarsOnly
        && issueSettings.output_type === "MP4" ? (issueSettings.captionRetries || []) : []
    required property var recoveryActions
    property string section: "Item"
    property bool compact: false
    // Only one of the wide and compact copies answers a request.
    property bool answersRequests: visible
    signal closeRequested()
    function chooseRetryFolder() {
        issueFolderDialog.currentFolder = inspector.issueSettings.output_url || ""
        issueFolderDialog.open()
    }
    onRecoveryActionsChanged: {
        if (retrySettingsToggle.selectionKey !== (recoveryActions.selectionKey || "")) {
            issuePanel.contentItem.contentY = 0
            retrySettingsToggle.expanded = false
            if (issueSubtitleMenu.visible) issueSubtitleMenu.close()
            retrySettingsToggle.selectionKey = recoveryActions.selectionKey || ""
        }
    }
    Connections {
        target: inspector.appBridge
        function onIssueRetrySettingsRequested() {
            Qt.callLater(function() { retrySettingsToggle.expanded = true })
        }
        function onIssueRetryFolderRequested() {
            if (inspector.answersRequests)
                Qt.callLater(inspector.chooseRetryFolder)
        }
    }
    property real targetPanelBottom: height
    spacing: 8

    QtObject {
        id: issueManualAdapter
        property var manualValues: inspector.issueSettings.manual
                                   ? inspector.issueSettings.manual : inspector.appBridge.manualValues
        function setManualValue(key, value) {
            inspector.appBridge.setIssueManualValue(key, value)
        }
    }
    Timer {
        id: revealManualTimer
        interval: 50
        onTriggered: {
            if (!issueManualSettings.visible)
                return
            const viewport = issuePanel.contentItem
            const manualTop = issueManualSettings.mapToItem(issueContent, 0, 0).y + issueContent.y
            const target = manualTop - viewport.height * 0.45
            viewport.contentY = Math.max(0, Math.min(target,
                viewport.contentHeight - viewport.height))
        }
    }

    Item {
        width: parent.width
        height: inspector.compact ? 30 : eyebrow.implicitHeight
        Text {
            id: eyebrow
            objectName: "libraryFolderInspectorHeading"
            anchors.verticalCenter: parent.verticalCenter
            text: inspector.item.folder ? "CURRENT FOLDER" : inspector.item.issue ? "ISSUES & RECOVERY" : "SELECTED ITEM"
            color: theme.muted
            font.pixelSize: 12
            font.bold: true
        }
        StoneButton {
            objectName: "libraryCompactDone"
            visible: inspector.compact
            anchors.right: parent.right
            height: parent.height
            size: "inline"
            emphasized: true
            label: "Done"
            onActivated: inspector.closeRequested()
        }
    }
    Item {
        id: overview
        objectName: "libraryFolderOverview"
        width: parent.width
        height: inspector.item.folder ? 214 : Math.max(81, selectedOverview.implicitHeight + 8)
        StoneField {
            objectName: "libraryFolderArtworkFrame"
            visible: !inspector.item.folder
            width: 124; height: 70
            ArtworkImage {
                anchors.fill: parent
                source: inspector.item.artwork || ""
            }
        }
        SceneIcon {
            objectName: "libraryFolderOverviewFallbackIcon"
            x: inspector.item.folder ? (parent.width - width) / 2 : 45
            y: inspector.item.folder ? 12 : 18
            width: inspector.item.folder ? 112 : 34
            height: width
            name: inspector.item.file ? "file" : inspector.item.folder ? "folder-solid" : "folder"
            visible: !(inspector.item.artwork || "")
        }
        Column {
            id: selectedOverview
            x: inspector.item.folder ? 0 : 136
            y: inspector.item.folder ? 136 : 0
            width: inspector.item.folder ? parent.width : Math.max(130, inspector.width - 136)
            spacing: 4
            Text {
                objectName: "libraryFolderSelectedTitle"
                text: inspector.item.title || "Choose a saved item to inspect its metadata."
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: inspector.item.folder ? 20 : 15
                horizontalAlignment: inspector.item.folder ? Text.AlignHCenter : Text.AlignLeft
                font.bold: true
                width: parent.width
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }
            Text {
                visible: !inspector.item.folder
                text: [inspector.item.creator, inspector.item.type].filter(Boolean).join("  ·  ")
                textFormat: Text.PlainText
                color: theme.muted
                font.pixelSize: 12
                width: parent.width
                elide: Text.ElideRight
            }
            OutputPathField {
                objectName: "libraryFolderSelectedLocation"
                visible: !inspector.recoveryActions.location && !!path
                path: inspector.item.location || ""
                width: parent.width
                height: 34
            }
            Text {
                objectName: "libraryFolderSelectedSummary"
                visible: !inspector.item.folder && !!text
                text: [inspector.item.status, inspector.item.modeLabel].filter(Boolean).join("  ·  ")
                color: theme.muted
                font.pixelSize: 12
                width: parent.width
                wrapMode: Text.WordWrap
            }
        }
    }
    OutputPathField {
        id: recoveryPath
        objectName: "libraryInspectorExactLocation"
        visible: !!inspector.recoveryActions.location
        width: parent.width
        height: 34
        path: inspector.recoveryActions.location || ""
        interactive: !!inspector.recoveryActions.canOpenLocation
        accessibilityLabel: "Open output location"
        onActivated: inspector.appBridge.openInspectorLocation(inspector.recoveryActions.selectionKey)
    }
    StoneButton {
        id: openCurrentFolder
        objectName: "libraryFolderOpenLocationButton"
        visible: inspector.folders.mode === "folders"
                 && !!inspector.folders.path
        label: "Open this folder"
        width: parent.width; height: 40
        onActivated: inspector.appBridge.openLibraryCurrentFolder()
    }
    StoneField {
        visible: !!inspector.item.folder
        width: parent.width
        height: folderContents.implicitHeight + 24
        Column {
            id: folderContents
            x: 12; y: 12; width: parent.width - 24; spacing: 10
            Text {
                text: inspector.item.count + (inspector.item.count === 1 ? " item" : " items") + " in this folder"
                color: theme.text; font.pixelSize: 13
                width: parent.width; wrapMode: Text.WordWrap
            }
            Text {
                text: inspector.item.unavailableCount > 0 ?
                      inspector.item.unavailableCount +
                      (inspector.item.unavailableCount === 1 ? " saved file is missing from this folder." : " saved files are missing from this folder.") :
                      "Choose a folder to browse it, or select a file to see its details."
                color: theme.muted; font.pixelSize: 12
                width: parent.width; wrapMode: Text.WordWrap
            }
            StoneButton {
                objectName: "libraryFolderReviewMissingButton"
                visible: (inspector.item.unavailableItems || []).length > 0
                label: "Recover: " + ((inspector.item.unavailableItems || [])[0] || {}).title
                width: parent.width; height: 40
                onActivated: inspector.appBridge.openFolderMissingIssue(inspector.item.unavailableItems[0].owner)
            }
            StoneButton {
                visible: inspector.item.unavailableCount > 1
                label: "See all in Issues & Recovery"
                width: parent.width; height: 40
                onActivated: inspector.appBridge.navigateLibraryFolders("issues")
            }
        }
    }
    PageScrollView {
        id: filePanel
        objectName: "libraryFolderFileInspector"
        visible: !!inspector.item.file
        width: parent.width
        height: Math.max(0, inspector.height - eyebrow.height - overview.height
                         - openCurrentFolder.height - inspector.spacing * 4)
        contentHeight: fileContents.implicitHeight + 24
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        background: StoneField {}
        Column {
            id: fileContents
            x: 12; y: 12; width: filePanel.availableWidth - 24; spacing: 12
            Text {
                text: inspector.item.type || "File"
                color: theme.accent; font.pixelSize: 14; font.bold: true
            }
            Text {
                text: inspector.item.location || ""
                color: theme.muted; font.pixelSize: 12
                width: parent.width; wrapMode: Text.WrapAnywhere
            }
            StoneButton {
                objectName: "libraryFolderFileOpenLocation"
                label: "Open this location"
                width: parent.width; height: 40
                onActivated: inspector.appBridge.openSelectedFolderFileLocation()
            }
            Text {
                visible: !!inspector.item.isMetadata
                text: "LIBRARY TAGS & DESCRIPTION"
                color: theme.accent; font.pixelSize: 12; font.bold: true
            }
            Text {
                visible: !!inspector.item.isMetadata
                text: "These edits are saved with this Library item."
                color: theme.muted; font.pixelSize: 12
                width: parent.width; wrapMode: Text.WordWrap
            }
            Text {
                visible: !!inspector.item.isMetadata
                text: "Tags"
                color: theme.muted; font.pixelSize: 12
            }
            StoneField {
                visible: !!inspector.item.isMetadata
                width: parent.width; height: 42
                TextField {
                    id: fileTags
                    objectName: "libraryFolderFileTags"
                    anchors.fill: parent; anchors.margins: 8
                    text: (inspector.item.userTags || []).join(", ")
                    placeholderText: "Separate tags with commas"
                    color: theme.text; placeholderTextColor: theme.muted
                    background: Item {}
                }
            }
            Text {
                visible: !!inspector.item.isMetadata
                text: "Description"
                color: theme.muted; font.pixelSize: 12
            }
            StoneField {
                visible: !!inspector.item.isMetadata
                width: parent.width; height: 140
                TextArea {
                    id: fileDescription
                    objectName: "libraryFolderFileDescription"
                    anchors.fill: parent; anchors.margins: 8
                    text: inspector.item.description || ""
                    wrapMode: TextEdit.Wrap
                    color: theme.text
                    background: Item {}
                }
            }
            StoneButton {
                objectName: "libraryFolderFileSaveMetadata"
                visible: !!inspector.item.isMetadata
                label: "Save tags and description"
                width: parent.width; height: 40
                onActivated: inspector.appBridge.saveSelectedFolderMetadata(
                    inspector.item.associatedOwner, fileDescription.text, fileTags.text)
            }
        }
    }
    PageScrollView {
        id: issuePanel
        objectName: "libraryIssueInspector"
        visible: !!inspector.item.issue
        width: parent.width
        height: Math.max(0, inspector.height - y - recoveryFooter.height - inspector.spacing)
        contentHeight: issueContent.implicitHeight + 20
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        background: StoneField {}
        Column {
            id: issueContent
            width: issuePanel.availableWidth - 20
            x: 10; y: 10
            spacing: 10
            Row {
                width: parent.width
                spacing: 10
                Text {
                    text: inspector.item.missing ? "FILE STATUS" : "RUN STATUS"
                    color: theme.muted
                    font.pixelSize: 12
                    font.bold: true
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    text: inspector.item.status || "Interrupted"
                    color: theme.accent
                    font.pixelSize: 15
                    font.bold: true
                }
            }
            Text {
                objectName: "libraryIssueReason"
                visible: text.length > 0
                text: inspector.item.issueMessage || ""
                textFormat: Text.PlainText
                width: parent.width; wrapMode: Text.WordWrap
                color: theme.muted; font.pixelSize: 12
            }
            StoneButton {
                objectName: "libraryIssueChooseFolder"
                visible: !inspector.item.sidecarsOnly && !inspector.item.retryUnavailable
                         && inspector.issueSettings.recovery_hint === "folder"
                width: parent.width; height: 42
                emphasized: !inspector.issueSettings.folder_chosen
                label: inspector.issueSettings.folder_chosen ? "Choose a different folder" : "Choose folder"
                onActivated: inspector.chooseRetryFolder()
            }
            Text {
                objectName: "libraryIssueFolderNextStep"
                visible: !!inspector.issueSettings.folder_chosen
                text: "New folder: " + (inspector.issueSettings.output_dir || "") + "\nSelect Download to try again."
                textFormat: Text.PlainText
                width: parent.width; wrapMode: Text.WrapAnywhere
                color: theme.text; font.pixelSize: 13
            }
            StoneButton {
                objectName: "libraryIssueYoutubeAccess"
                visible: !inspector.item.sidecarsOnly && !inspector.item.retryUnavailable
                         && inspector.issueSettings.recovery_hint === "access"
                width: parent.width; height: 42
                emphasized: true
                label: "YouTube access"
                onActivated: inspector.appBridge.openYoutubeAccess()
            }
            StoneButton {
                objectName: "libraryIssueRetryWithoutArtwork"
                visible: !inspector.item.sidecarsOnly && !inspector.item.retryUnavailable
                         && inspector.issueSettings.recovery_hint === "artwork"
                width: parent.width; height: 42
                emphasized: true
                label: "Retry without artwork"
                onActivated: {
                    inspector.appBridge.setIssueRetryFlag("embed_thumbnail", false)
                    inspector.appBridge.setIssueRetryFlag("write_thumbnail", false)
                    inspector.appBridge.setIssueRetryFlag("cover_art", false)
                    inspector.appBridge.downloadSelectedIssue()
                }
            }
            StoneButton {
                objectName: "libraryIssueRetryOriginalCaptions"
                visible: inspector.captionRetries.indexOf("original") >= 0
                width: parent.width; height: 42
                label: "Retry with original captions"
                onActivated: {
                    inspector.appBridge.setIssueRetryFlag("include_captions", true)
                    inspector.appBridge.setIssueRetrySetting("translated_subtitle_language", "")
                    inspector.appBridge.downloadSelectedIssue()
                }
            }
            StoneButton {
                objectName: "libraryIssueRetryWithoutCaptions"
                visible: inspector.captionRetries.indexOf("none") >= 0
                width: parent.width; height: 42
                label: "Retry without captions"
                onActivated: {
                    inspector.appBridge.setIssueRetryFlag("include_captions", false)
                    inspector.appBridge.downloadSelectedIssue()
                }
            }
            Text {
                visible: !!inspector.item.missing
                text: inspector.issueSettings.source_editable
                      ? "The saved file was not found. Choose its source and download settings, or find the moved file."
                      : "The saved file was not found at its recorded location. Find the moved file or download it again."
                color: theme.muted; font.pixelSize: 12
                width: parent.width; wrapMode: Text.WordWrap
            }
            Text {
                visible: !!inspector.item.missing
                text: inspector.item.location || ""
                color: theme.muted; font.pixelSize: 12
                width: parent.width; wrapMode: Text.WrapAnywhere
            }
            StoneButton {
                objectName: "libraryIssueFindMovedFile"
                visible: !!inspector.item.missing
                width: parent.width; height: 40
                label: "Find moved file…"
                onActivated: inspector.appBridge.requestMissingFileRelink()
            }
            Text {
                visible: !!inspector.item.sidecarsOnly
                text: "Video saved. Repair the optional artwork or metadata without downloading the video again."
                width: parent.width; wrapMode: Text.WordWrap
                color: theme.muted; font.pixelSize: 12
            }
            Column {
                width: parent.width
                spacing: 10
                visible: !inspector.item.sidecarsOnly && !inspector.item.retryUnavailable
            Text {
                visible: !inspector.item.missing || inspector.item.canRedownload
                text: inspector.issueSettings.batch_count
                      ? inspector.issueSettings.batch_count + " SAVED LINKS  ·  FIRST LINK"
                      : "SOURCE LINK"
                color: theme.muted; font.pixelSize: 12; font.bold: true
            }
            Row {
                visible: (!inspector.item.missing || inspector.item.canRedownload)
                         && !inspector.issueSettings.source_editable
                width: parent.width
                spacing: 8
                Text {
                    text: inspector.item.source || "Source link unavailable"
                    textFormat: Text.PlainText
                    color: theme.muted
                    width: parent.width - (copyIssueUrl.visible ? 42 : 0)
                    font.pixelSize: 12
                    elide: Text.ElideMiddle
                }
                StoneButton {
                    id: copyIssueUrl
                    visible: !!inspector.item.source
                    label: "⧉"; accessibilityLabel: "Copy source URL"; size: "inline"
                    width: visible ? 34 : 0; height: 30
                    onActivated: inspector.appBridge.copyIssueSource()
                }
            }
            StoneField {
                visible: (!inspector.item.missing || inspector.item.canRedownload)
                         && !!inspector.issueSettings.source_editable
                width: parent.width; height: 40
                TextField {
                    anchors.fill: parent; anchors.margins: 9; anchors.rightMargin: 47
                    placeholderText: "Paste source video URL"
                    text: inspector.item.source || ""
                    color: theme.text; placeholderTextColor: theme.muted
                    background: Item {}
                    onTextEdited: inspector.appBridge.setIssueRetrySource(text)
                    onAccepted: inspector.appBridge.setIssueRetrySource(text)
                }
                StoneButton {
                    anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    anchors.rightMargin: 6
                    visible: !!inspector.item.source
                    label: "⧉"; accessibilityLabel: "Copy source URL"; size: "inline"
                    width: 34; height: 30
                    onActivated: inspector.appBridge.copyIssueSource()
                }
            }
            Rectangle {
                visible: !inspector.item.missing || inspector.item.canRedownload
                width: parent.width; height: 1
                color: theme.muted; opacity: 0.3
            }
            StoneButton {
                objectName: "libraryIssueSuggestedQuality"
                visible: !!inspector.issueSettings.suggested_quality && inspector.issueSettings.output_type === "MP4"
                readonly property string suggestion: inspector.issueSettings.suggested_quality || ""
                selected: inspector.issueSettings.quality === suggestion
                label: selected ? suggestion + " selected for this retry" : "Use " + suggestion + " for this retry"
                width: parent.width; height: 39
                onActivated: {
                    inspector.appBridge.setIssueRetrySetting("quality", suggestion)
                    retrySettingsToggle.expanded = true
                }
            }
            StoneButton {
                id: retrySettingsToggle
                objectName: "libraryIssueRetrySettingsHeading"
                property bool expanded: false
                property string selectionKey: ""
                label: "Retry settings  " + (expanded ? "▴" : "▾")
                visible: (!inspector.item.missing || inspector.item.canRedownload)
                         && inspector.item.status !== "Paused" && !inspector.item.sidecarsOnly
                width: parent.width; height: 30; size: "inline"
                onActivated: expanded = !expanded
            }
            Column {
                width: parent.width
                spacing: 8
                visible: retrySettingsToggle.visible && retrySettingsToggle.expanded
                         && inspector.item.status === "Partial"
                Text {
                    objectName: "libraryIssueRemaining"
                    text: "Retry checks the saved files and skips verified copies. Remaining items use the original output settings."
                    width: parent.width; wrapMode: Text.WordWrap
                    color: theme.muted; font.pixelSize: 13
                }
                StoneButton {
                    objectName: "libraryIssueRetryAccess"
                    visible: !!inspector.issueSettings.youtube_access
                    width: parent.width; height: 40
                    label: "YouTube access  ·  " + inspector.appBridge.cookieSource
                    onActivated: inspector.appBridge.openYoutubeAccess()
                }
            }
            Column {
                width: parent.width
                spacing: 8
                visible: retrySettingsToggle.visible && retrySettingsToggle.expanded
                         && inspector.item.status !== "Partial"
            Text { text: "Save to"; visible: !inspector.item.missing || inspector.item.canRedownload; color: theme.muted; font.pixelSize: 12; font.bold: true }
            OutputPathField {
                objectName: "libraryIssueOutputFolder"
                visible: !inspector.item.missing || inspector.item.canRedownload
                width: parent.width; height: 40
                path: inspector.issueSettings.output_dir || "Choose output folder…"
                interactive: true
                accessibilityLabel: "Choose output folder for this retry"
                onActivated: inspector.chooseRetryFolder()
            }
            Text { text: "Output"; visible: !inspector.item.missing || inspector.item.canRedownload; color: theme.muted; font.pixelSize: 12; font.bold: true }
            InlineSelector {
                objectName: "libraryIssueFormatSelector"
                visible: !inspector.item.missing || inspector.item.canRedownload
                enabled: !inspector.item.missing || !!inspector.issueSettings.source_editable
                buttonObjectName: "libraryIssueFormat"
                width: parent.width
                currentValue: inspector.issueSettings.output_type || ""
                buttonText: currentValue || "Choose output type…"
                options: [
                    {label: "MP4", value: "MP4"},
                    {label: "MP3", value: "MP3"},
                    {label: "Original audio", value: "Original audio"}
                ]
                onChosen: value => inspector.appBridge.setIssueRetrySetting("output_type", value)
            }

            Text {
                objectName: "libraryIssueTrack"
                text: "Audio track  ·  " + (inspector.issueSettings.audio_track || "")
                visible: !!inspector.issueSettings.audio_track
                width: parent.width; wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                color: theme.text; font.pixelSize: 13
            }
            StoneCheckBox {
                objectName: "libraryIssueIncludeCaptions"
                visible: inspector.issueSettings.output_type === "MP4"
                width: parent.width; height: 36
                text: "Include captions in this MP4"
                checked: inspector.issueSettings.include_captions !== false
                onToggled: inspector.appBridge.setIssueRetryFlag("include_captions", checked)
            }
            StoneButton {
                id: retrySubtitleButton
                objectName: "libraryIssueSubtitleButton"
                visible: inspector.issueSettings.output_type === "MP4"
                width: parent.width; height: 39
                enabled: inspector.issueSettings.include_captions !== false
                label: "Translated subtitles: " + issueSubtitleMenu.selectedLabel
                onActivated: issueSubtitleMenu.toggleFrom(this)
            }
            SubtitleLanguageMenu {
                id: issueSubtitleMenu
                objectName: "libraryIssueSubtitleMenu"
                parent: Overlay.overlay
                anchorItem: retrySubtitleButton
                choices: inspector.appBridge.subtitleLanguageChoices
                selectedCode: inspector.issueSettings.translated_subtitle_language || ""
                choicePrefix: "libraryIssueSubtitleChoice_"
                onChosen: function(code) { inspector.appBridge.setIssueRetrySetting("translated_subtitle_language", code) }
            }
            Text {
                visible: retrySubtitleButton.visible && retrySubtitleButton.enabled
                width: parent.width
                text: "MP4s also include available original-language captions."
                color: theme.muted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            Text { text: "Output mode"; visible: !inspector.item.missing || inspector.item.canRedownload; color: theme.muted; font.pixelSize: 12; font.bold: true }
            InlineSelector {
                objectName: "libraryIssueModeSelector"
                visible: !inspector.item.missing || inspector.item.canRedownload
                buttonObjectName: "libraryIssueMode"
                width: parent.width
                currentValue: inspector.issueSettings.export_mode || ""
                buttonText: currentValue ? inspector.item.modeLabel : "Choose output mode…"
                options: inspector.appBridge.exportModeOptions
                onChosen: value => {
                    inspector.appBridge.setIssueRetrySetting("export_mode", value)
                    if (value === "Manual Override")
                        revealManualTimer.restart()
                }
            }
            StoneField {
                id: issueManualSettings
                visible: (!inspector.item.missing || inspector.item.canRedownload)
                         && inspector.issueSettings.output_type === "MP4"
                         && inspector.issueSettings.export_mode === "Manual Override"
                width: parent.width
                height: manualControls.implicitHeight + 24
                Rectangle {
                    x: 10; y: 10
                    width: 3; height: parent.height - 20
                    radius: 1
                    color: theme.accent
                    opacity: 0.8
                }
                ManualMp4Settings {
                    id: manualControls
                    objectName: "libraryIssueManualMp4"
                    x: 22; y: 12
                    width: parent.width - 34
                    gridColumns: 1
                    backend: issueManualAdapter
                    colors: theme
                }
            }
            Text { text: "Quality ceiling"; visible: !inspector.item.missing || inspector.item.canRedownload; color: theme.muted; font.pixelSize: 12; font.bold: true }
            InlineSelector {
                objectName: "libraryIssueQualitySelector"
                visible: !inspector.item.missing || inspector.item.canRedownload
                buttonObjectName: "libraryIssueQuality"
                width: parent.width
                currentValue: inspector.issueSettings.quality || ""
                buttonText: currentValue || "Choose quality…"
                options: qualityOptions.map(function(value) { return {label: value, value: value} })
                onChosen: value => inspector.appBridge.setIssueRetrySetting("quality", value)
            }
            Rectangle {
                width: parent.width; height: 1
                color: theme.muted; opacity: 0.3
            }
            Column {
                id: issueOptionsSection
                visible: !inspector.item.missing || inspector.item.canRedownload
                width: parent.width
                property bool expanded: false
                spacing: 4
                StoneButton {
                    objectName: "libraryIssueOptions"
                    width: parent.width; height: 38
                    label: issueOptionsSection.expanded ? "Download options  ▴" : "Download options  ▾"
                    onActivated: issueOptionsSection.expanded = !issueOptionsSection.expanded
                }
                StoneField {
                    visible: issueOptionsSection.expanded
                    width: parent.width
                    height: optionRows.implicitHeight + 8
                    Column {
                        id: optionRows
                        x: 4; y: 4; width: parent.width - 8; spacing: 2
                        Repeater {
                            model: [
                                { key: "single_video_only", label: "Single video only" },
                                { key: "use_nvenc", label: "NVIDIA encoder" },
                                { key: "embed_thumbnail", label: "Embed thumbnail" },
                                { key: "cover_art", label: "Cover art" },
                                { key: "write_thumbnail", label: "Save thumbnail" },
                                { key: "embed_metadata", label: "Embed metadata" },
                                { key: "write_info_json", label: "Save metadata file" }
                            ]
                            StoneButton {
                                required property var modelData
                                width: parent.width; height: 36
                                objectName: "libraryIssueOption_" + modelData.key
                                // These only ever apply to MP4; a switch that does nothing would mislead.
                                visible: ["embed_thumbnail", "write_thumbnail", "embed_metadata", "write_info_json"].indexOf(modelData.key) >= 0
                                         ? inspector.issueSettings.output_type === "MP4"
                                         : modelData.key === "cover_art" ? inspector.issueSettings.output_type === "MP3" && !inspector.item.missing
                                         : modelData.key !== "use_nvenc" || inspector.issueSettings.export_mode !== "Source copy"
                                label: (inspector.issueSettings[modelData.key] ? "✓  " : "    ") + modelData.label
                                enabled: (!(inspector.item.missing || inspector.item.exactItemRetry || inspector.issueSettings.audio_track) || modelData.key !== "single_video_only")
                                         && (modelData.key !== "use_nvenc" || inspector.appBridge.nvencAvailable
                                             || !!inspector.issueSettings.use_nvenc)
                                onActivated: inspector.appBridge.setIssueRetryFlag(modelData.key, !inspector.issueSettings[modelData.key])
                            }
                        }
                    }
                }
            }
            Rectangle {
                visible: !inspector.item.missing || inspector.item.canRedownload
                width: parent.width; height: 1
                color: theme.muted; opacity: 0.3
            }
            Text {
                text: "This retry uses your current YouTube access (" + inspector.appBridge.cookieSource + "). Changes here apply only to this attempt."
                visible: !inspector.item.missing && inspector.item.status !== "Paused" && inspector.item.status !== "Partial"
                width: parent.width; wrapMode: Text.WordWrap
                color: theme.muted; font.pixelSize: 12
            }
            }
            }
            StoneButton {
                objectName: "libraryIssueDismissOptional"
                visible: !!inspector.item.sidecarsOnly
                width: parent.width; height: 40
                label: inspector.item.keepLabel || "Keep saved video"
                onActivated: inspector.appBridge.dismissOptionalIssue(inspector.recoveryActions.selectionKey)
            }
            SelectableText {
                objectName: "libraryIssueStatusText"
                text: inspector.item.sidecarsOnly ? inspector.appBridge.issueOperationStatus :
                      (inspector.appBridge.status !== "Ready" ? inspector.appBridge.status : "")
                visible: text.length > 0
                color: theme.muted; font.pixelSize: 12
                width: parent.width; wrapMode: Text.WordWrap
            }
        }
    }
    FolderDialog {
        id: issueFolderDialog
        objectName: "libraryIssueFolderDialog"
        title: "Choose output folder for this retry"
        onAccepted: inspector.appBridge.chooseIssueOutputUrl(selectedFolder)
    }
    Row {
        id: tabs
        visible: !!inspector.item.owner
        spacing: 8
        StoneButton {
            objectName: "libraryFolderItemTab"
            label: "Item"
            selected: inspector.section === "Item"
            width: 84; height: 36
            onActivated: inspector.section = "Item"
        }
        StoneButton {
            objectName: "libraryFolderDescriptionTab"
            label: "Description"
            selected: inspector.section === "Description"
            width: 140; height: 36
            onActivated: {
                inspector.section = "Description"
                Qt.callLater(function() { inspector.appBridge.attestQtLibraryVisibility() })
            }
        }
    }
    StoneField {
        id: detailsPanel
        objectName: "libraryFolderDetailsPanel"
        visible: !!inspector.item.owner
        width: parent.width
        height: inspector.section === "Item" ? itemColumn.childrenRect.height + 20 :
            // The selected-item controls above this panel are content-dependent.
            // Use the rendered panel position rather than an incomplete height sum.
            Math.max(40, inspector.targetPanelBottom - detailsPanel.y - recoveryFooter.height - inspector.spacing)
        Item {
            anchors.fill: parent
            anchors.margins: 10
            visible: inspector.section === "Item"
            Column {
                id: itemColumn
                anchors.fill: parent
                spacing: 10
                Repeater {
                    model: (inspector.item.source || []).slice(0, 1).concat((inspector.item.output || []).slice(0, 1))
                    delegate: Text {
                        required property var modelData
                        width: itemColumn.width
                        text: modelData.label + ": " + modelData.value
                        color: theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        HoverHandler { id: factHover }
                        LiquidToolTip { visible: factHover.hovered; text: parent.text }
                    }
                }
                Text { text: "Saved version"; color: theme.muted; font.pixelSize: 12; font.bold: true }
                Flow {
                    width: parent.width
                    height: childrenRect.height
                    spacing: 5
                    Repeater {
                        model: inspector.item.versions || []
                        StoneButton {
                            required property var modelData
                            label: modelData.label
                            selected: modelData.owner === inspector.item.owner
                            size: "inline"
                            width: Math.min(parent.width, implicitWidth)
                            onActivated: inspector.appBridge.chooseLibraryFolderInspectorVersion(modelData.owner)
                        }
                    }
                }
                Row {
                    width: parent.width
                    Text { text: "Tags"; color: theme.muted; font.pixelSize: 12; font.bold: true; width: parent.width - 36 }
                    StoneButton {
                        label: "⧉"; accessibilityLabel: "Copy tags"; size: "inline"
                        width: 32; height: 24
                        onActivated: inspector.appBridge.copyLibraryText(inspector.item.owner, "tags")
                    }
                }
                ScrollView {
                    id: tagsScroll
                    VerticalScrollChain { nestedScrollView: tagsScroll }
                    width: parent.width
                    height: Math.min(54, Math.max(18, tagsText.implicitHeight))
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    SelectableText {
                        id: tagsText
                        objectName: "libraryInspectorTagsText"
                        text: ((inspector.item.sourceTags || []).length ? "Source (read-only): " + inspector.item.sourceTags.join(", ") + "\n" : "") +
                              ((inspector.item.userTags || []).length ? "Your tags: " + inspector.item.userTags.join(", ") : "") || "No tags yet"
                        width: parent.width
                        color: theme.text
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                }
                Text { text: "Your note"; color: theme.muted; font.pixelSize: 12; font.bold: true }
                Text {
                    text: inspector.item.note || ""
                    color: theme.muted
                    font.pixelSize: 13
                    width: parent.width
                    wrapMode: Text.WordWrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                }
            }
        }
        Item {
            anchors.fill: parent
            anchors.margins: 10
            anchors.bottomMargin: 0
            visible: inspector.section === "Description"
            Row {
                width: parent.width
                Text {
                    objectName: "libraryFolderDescriptionHeading"
                    text: "DESCRIPTION"
                    color: theme.muted; font.pixelSize: 12; font.bold: true
                    width: parent.width - 36
                }
                StoneButton {
                    label: "⧉"; accessibilityLabel: "Copy description"; size: "inline"
                    width: 32; height: 24
                    onActivated: inspector.appBridge.copyLibraryText(inspector.item.owner, "description")
                }
            }
            ScrollView {
                id: descriptionScroll
                VerticalScrollChain { nestedScrollView: descriptionScroll }
                objectName: "libraryFolderDescriptionScroll"
                x: 0; y: 25
                width: parent.width
                height: parent.height - y
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                SelectableText {
                    objectName: "libraryFolderDescriptionText"
                    text: inspector.item.descriptionInput || ""
                    width: descriptionScroll.availableWidth
                    color: theme.text
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
    Item {
        width: parent.width
        visible: !issuePanel.visible
        height: issuePanel.visible ? 0 : Math.max(0, inspector.targetPanelBottom - y - recoveryFooter.height - inspector.spacing)
    }
    Column {
        id: recoveryFooter
        objectName: "libraryInspectorActionFooter"
        width: inspector.width
        spacing: 6
        height: implicitHeight
        StoneButton {
            objectName: "libraryIssueDownload"
            visible: !!inspector.item.issue && !inspector.item.retryUnavailable && (!inspector.item.missing || inspector.item.canRedownload)
            width: parent.width; height: 42
            label: inspector.item.retryLabel || (!inspector.item.missing && inspector.item.status === "Paused" ? "Resume" :
                   !inspector.item.missing && inspector.item.status === "Partial" ? "Retry remaining" : "Download")
            primary: enabled
            enabled: inspector.item.missing ?
                     inspector.item.canRedownload && ["Queued", "Preparing", "Downloading", "Transcoding"].indexOf(inspector.item.status) < 0 :
                     ["Failed", "Stopped", "Skipped", "Paused", "Partial"].indexOf(inspector.item.status) >= 0
            onActivated: inspector.appBridge.downloadSelectedIssue()
        }
        StoneButton {
            id: openDetails
            objectName: "libraryFolderOpenDetails"
            label: "Open details"
            width: parent.width; height: 40
            visible: !!inspector.item.owner
            enabled: !!inspector.item.owner
            onActivated: inspector.appBridge.openSelectedLibraryFolderDetail()
        }
        Flow {
            id: recoveryActionsRow
            objectName: "libraryInspectorRecoveryDetails"
            visible: !!inspector.recoveryActions.selectionKey
            width: inspector.width
            height: childrenRect.height
            spacing: 4
            StoneButton {
                objectName: "libraryInspectorOpenLocation"
                visible: !!inspector.recoveryActions.canOpenLocation
                width: Math.min(parent.width, implicitWidth)
                height: 28
                size: "inline"
                label: inspector.recoveryActions.locationLabel || "Open location"
                onActivated: inspector.appBridge.openInspectorLocation(inspector.recoveryActions.selectionKey)
            }
            StoneButton {
                objectName: "libraryInspectorDismissRun"
                // One Remove per item: when the run saved files, the button
                // below covers the run as well (it moves them, then removes it).
                visible: !!inspector.recoveryActions.dismissRunId && !inspector.recoveryActions.savedOwner
                width: Math.min(parent.width, implicitWidth)
                height: 28
                size: "inline"
                label: "Remove run"
                destructive: true
                accessibilityLabel: "Remove this run"
                onActivated: inspector.appBridge.requestRunRemoval(inspector.recoveryActions.dismissRunId)
            }
            StoneButton {
                objectName: "libraryInspectorRemoveCard"
                visible: !!inspector.recoveryActions.savedOwner
                width: Math.min(parent.width, implicitWidth)
                height: 28
                size: "inline"
                label: "Move to " + inspector.appBridge.trashName
                destructive: true
                accessibilityLabel: "Review this item's files before moving them to the " + inspector.appBridge.trashName
                onActivated: inspector.appBridge.requestInspectorLibraryRemoval(inspector.recoveryActions.selectionKey)
            }
        }

    }
}
