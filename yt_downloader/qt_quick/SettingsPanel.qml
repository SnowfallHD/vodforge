import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: panel
    objectName: "downloadSettingsPopup"
    required property var appWindow
    required property var backgroundArtwork
    readonly property alias viewport: body
    signal listRequested()
    signal accessRequested(Item anchor)
    signal translationRequested(Item anchor)
    signal mp3Requested(var option, Item anchor)
    signal coverRequested()
    signal metadataRequested()
    signal colorRequested()
    signal imageRequested()
    signal updateRequested(Item anchor)
    signal helpRequested(Item anchor)
    signal closeSharedMenus()

    readonly property var sections: [
        { key: "downloads", title: "Downloads", icon: "download",
          description: "Choose where to save media and how to open links." },
        { key: "output", title: "Video & audio", icon: "sliders",
          description: "These choices apply to new downloads." },
        { key: "metadata", title: "Metadata & files", icon: "file",
          description: "Choose what to include with your saved media." },
        { key: "appearance", title: "Appearance", icon: "palette",
          description: "Pair any theme with artwork or your own photo." },
        { key: "privacy", title: "Privacy & updates", icon: "shield-check",
          description: "Manage usage analytics and software updates." }
    ]
    property int currentSection: 0
    readonly property string section: sections[currentSection].key
    readonly property bool compact: height < 580
    readonly property bool video: appWindow.outputFormat === "MP4"
    readonly property bool mp3: appWindow.outputFormat === "MP3"
    readonly property bool original: appWindow.outputFormat === "Original audio"
    readonly property int inset: compact ? 16 : 22
    property bool invalidTags: false

    function dismissMenus() {
        qualityMenu.close()
        modeMenu.close()
        appearance.dismissMenus()
        closeSharedMenus()
    }
    function scrollToTop() {
        modeMenu.revealRequested = false
        manualScroll.stop()
        body.contentItem.cancelFlick()
        body.contentItem.contentY = body.contentItem.originY
    }
    // Only an explicit Custom selection should move this page. A restored
    // preference, opening Settings or editing a manual field must not.
    function revealManual() {
        if (!modeMenu.revealRequested || modeMenu.visible) return
        modeMenu.revealRequested = false
        if (!opened || !manual.visible || section !== "output") return
        const view = body.contentItem
        const top = manual.mapToItem(view.contentItem, 0, 0).y
        const end = view.originY + Math.max(0, view.contentHeight - view.height)
        if (top >= view.contentY && top + manual.height <= view.contentY + view.height) return
        view.cancelFlick()
        // Keep the chosen mode in view when it fits with its controls.
        const rowTop = outputRow.mapToItem(view.contentItem, 0, 0).y
        const start = top + manual.height + 24 - rowTop <= view.height ? rowTop : top
        manualScroll.to = Math.max(view.originY, Math.min(start - 12, end))
        manualScroll.restart()
    }
    NumberAnimation {
        id: manualScroll
        target: body.contentItem
        property: "contentY"
        duration: motion.expand
        easing.type: Easing.OutCubic
    }
    function selectSection(index, keyboard) {
        dismissMenus()
        if (index !== currentSection) {
            currentSection = index
            scrollToTop()
            if (motion.fade) revealPage.restart()
        }
        const tab = navigation.itemAt(index)
        if (tab && keyboard) tab.forceActiveFocus(Qt.TabFocusReason)
    }
    function validateTags() {
        invalidTags = !bridge.setExtraTags(extraTags.text)
        if (!invalidTags) return true
        selectSection(2, false)
        extraTags.forceActiveFocus(Qt.TabFocusReason)
        return false
    }
    onAboutToShow: {
        invalidTags = false
        extraTags.text = bridge.extraTags
        scrollToTop()
    }
    onOpened: Qt.callLater(function() {
        if (!panel.opened || !proButton.visible) return
        const point = proButton.mapToItem(panel.contentItem, 0, 0)
        if (point.x >= 0 && point.y >= 0 &&
            point.x + proButton.width <= panel.contentItem.width &&
            point.y + proButton.height <= panel.contentItem.height)
            bridge.recordCloudCtaSeen()
    })
    onClosed: { manualScroll.stop(); dismissMenus() }

    topMargin: modalTopMargin(20)
    bottomMargin: 18
    x: (appWindow.width - width) / 2
    y: Math.max(topMargin, (appWindow.height - height) / 2)
    width: Math.min(882, appWindow.width - 44)
    height: Math.min(616, appWindow.height - topMargin - bottomMargin)
    padding: 0
    modal: true

    component Heading: Text {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        color: theme.accent
        font.pixelSize: 13
        font.bold: true
        font.letterSpacing: 0.3
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
    component LabelText: Text {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        textFormat: Text.PlainText
        color: theme.text
        wrapMode: Text.WordWrap
        font.pixelSize: 15
    }
    component Hint: LabelText {
        color: theme.muted
        font.pixelSize: 13
        lineHeight: 1.13
    }
    component Rule: Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 1
        Layout.topMargin: panel.compact ? 2 : 7
        Layout.bottomMargin: Layout.topMargin
        color: theme.border
    }
    component Page: ColumnLayout {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        spacing: panel.compact ? 9 : 13
    }
    component SwitchRow: RowLayout {
        id: row
        required property string preference
        required property string title
        property string spoken: row.title
        property bool available: true
        Layout.fillWidth: true
        spacing: 12
        LabelText { text: row.title }
        PreferenceSwitch {
            objectName: "settingsDownloadOption_" + row.preference
            preferenceName: row.spoken
            enabled: row.available
            selected: enabled && !!bridge.downloadOptions[row.preference]
            Layout.preferredWidth: enabled ? 74 : 120
            Layout.preferredHeight: 36
            onActivated: bridge.setDownloadOption(row.preference, !selected)
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0
        ColumnLayout {
            Layout.preferredWidth: 188
            Layout.minimumWidth: 188
            Layout.fillHeight: true
            Layout.margins: 14
            Layout.bottomMargin: panel.inset
            spacing: 6
            Text {
                objectName: "settingsTitle"
                Layout.leftMargin: 12
                Layout.topMargin: panel.compact ? 3 : 9
                Layout.bottomMargin: panel.compact ? 11 : 21
                text: "Settings"
                color: theme.text
                font.pixelSize: 23
                font.bold: true
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }
            Repeater {
                id: navigation
                model: panel.sections
                StoneButton {
                    id: tab
                    required property var modelData
                    required property int index
                    objectName: "settingsSection_" + modelData.key
                    Layout.fillWidth: true
                    Layout.preferredHeight: panel.compact ? 40 : 44
                    label: modelData.title
                    selected: index === panel.currentSection
                    customFace: true
                    Accessible.role: Accessible.PageTab
                    onActivated: panel.selectSection(index, activeFocus)
                    Keys.onUpPressed: panel.selectSection((index + navigation.count - 1) % navigation.count, true)
                    Keys.onDownPressed: panel.selectSection((index + 1) % navigation.count, true)
                    Keys.onPressed: event => {
                        if (event.key === Qt.Key_Home || event.key === Qt.Key_End) {
                            panel.selectSection(event.key === Qt.Key_Home ? 0 : navigation.count - 1, true)
                            event.accepted = true
                        }
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: 9
                        color: tab.selected || tab.pressed ? theme.accent_surface :
                               tab.hovered ? theme.surface_2 : "transparent"
                        border.color: tab.activeFocus ? theme.focus : "transparent"
                        border.width: 2
                        Behavior on color { ColorAnimation { duration: motion.fade } }
                    }
                    Row {
                        anchors.left: parent.left
                        anchors.leftMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 10
                        SceneIcon {
                            name: tab.modelData.icon
                            width: 19; height: 19
                            tone: tab.selected ? theme.accent : theme.muted
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            text: tab.label
                            font.pixelSize: 14
                            font.weight: tab.selected ? Font.DemiBold : Font.Normal
                            color: tab.selected ? theme.accent : theme.text
                        }
                    }
                }
            }
            Item { Layout.fillHeight: true }
            StoneButton {
                id: proButton
                objectName: "settingsProButton"
                accessibilityLabel: "VODForge PRO"
                Layout.fillWidth: true
                Layout.preferredHeight: 40
                Row {
                    anchors.centerIn: parent
                    Text { objectName: "settingsProVod"; text: "VOD"; color: theme.accent; font.pixelSize: 15; font.bold: true }
                    Text { objectName: "settingsProForge"; text: "Forge"; color: theme.text; font.pixelSize: 15; font.bold: true }
                    Text { objectName: "settingsProSuffix"; text: " PRO"; color: theme.accent; font.pixelSize: 15; font.bold: true }
                }
                onActivated: bridge.openCloudEarlyAccess()
            }
        }
        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 1
            color: theme.border
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.fillHeight: true
            Layout.margins: panel.inset
            spacing: panel.compact ? 10 : 14
            RowLayout {
                spacing: 12
                Layout.fillWidth: true
                ColumnLayout {
                    spacing: 4
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Text {
                        objectName: "settingsPageTitle"
                        text: panel.sections[panel.currentSection].title
                        font.pixelSize: 22
                        font.bold: true
                        color: theme.text
                        Accessible.role: Accessible.Heading
                        Accessible.name: text
                    }
                    Hint {
                        objectName: "settingsSubtitle"
                        text: panel.sections[panel.currentSection].description
                        font.pixelSize: 14
                    }
                }
                ColorModeSwitch { visible: panel.section === "appearance" }
            }
            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }
            PageScrollView {
                id: body
                objectName: "settingsBodyViewport"
                onContentHeightChanged: if (modeMenu.revealRequested) Qt.callLater(panel.revealManual)
                onWheelScrolled: manualScroll.stop()
                Connections {
                    target: body.contentItem
                    function onMovementStarted() { manualScroll.stop() }
                }
                persistentScrollBar: true
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.fillHeight: true
                Layout.minimumHeight: 0
                Layout.rightMargin: -12
                contentWidth: availableWidth
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ColumnLayout {
                    id: pages
                    width: body.availableWidth
                    spacing: 0
                    NumberAnimation {
                        id: revealPage
                        target: pages
                        property: "opacity"
                        from: 0.66; to: 1
                        duration: motion.fade
                        easing.type: Easing.OutCubic
                    }
                    Page {
                        objectName: "settingsDownloadsPage"
                        visible: panel.section === "downloads"
                        Heading { text: "SAVE LOCATION" }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            OutputPathField {
                                objectName: "settingsDestination"
                                Layout.fillWidth: true; Layout.minimumWidth: 0
                                Layout.preferredHeight: 42
                                path: bridge.outputPath
                            }
                            StoneButton {
                                objectName: "settingsOutputBrowse"
                                label: "Browse"
                                Layout.preferredWidth: 108; Layout.preferredHeight: 42
                                onActivated: panel.appWindow.openOutputFolderDialog()
                            }
                        }
                        Rule {}
                        Heading { text: "BATCH AND PLAYLISTS" }
                        SwitchRow {
                            title: panel.appWindow.singleVideoLabel
                            preference: "single_video_only"
                        }
                        Hint { text: panel.appWindow.singleVideoHint }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12
                            Hint {
                                text: bridge.batchSummary
                                elide: Text.ElideRight
                                maximumLineCount: 2
                            }
                            StoneButton {
                                objectName: "settingsLoadUrlList"
                                label: "Load URL list"
                                sceneIcon: "list"
                                Layout.preferredWidth: 166; Layout.preferredHeight: 40
                                onActivated: panel.listRequested()
                            }
                        }
                        Rule {}
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12
                            ColumnLayout {
                                Layout.fillWidth: true; Layout.minimumWidth: 0
                                spacing: 5
                                Heading { text: "YOUTUBE ACCESS" }
                                Hint { text: "Manage how VODForge opens YouTube links." }
                            }
                            StoneButton {
                                objectName: "settingsYouTubeAccessButton"
                                label: bridge.cookieSource
                                accessibilityLabel: "YouTube access: " + label
                                Layout.preferredWidth: 166; Layout.preferredHeight: 40
                                onActivated: panel.accessRequested(this)
                            }
                        }
                    }
                    Page {
                        objectName: "settingsOutputPage"
                        visible: panel.section === "output"
                        Heading { text: "DOWNLOAD FORMAT" }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Repeater {
                                model: panel.appWindow.formats
                                StoneButton {
                                    required property string modelData
                                    objectName: "settingsFormat_" + modelData
                                    Layout.fillWidth: true; Layout.preferredWidth: 152; Layout.preferredHeight: 40
                                    label: modelData
                                    selected: panel.appWindow.outputFormat === modelData
                                    pressedWhenSelected: true
                                    onActivated: {
                                        panel.dismissMenus()
                                        bridge.setOutputFormat(modelData)
                                    }
                                }
                            }
                        }
                        Rule {}
                        Heading { visible: panel.video; text: "MP4 VIDEO" }
                        RowLayout {
                            id: outputRow
                            visible: panel.video
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 14
                            ColumnLayout {
                                Layout.fillWidth: true; Layout.preferredWidth: 240; Layout.minimumWidth: 0
                                Hint { text: "Resolution" }
                                StoneButton {
                                    objectName: "settingsQualityButton"
                                    label: "Up to " + panel.appWindow.resolutionChoice
                                    accessibilityLabel: "Resolution, " + label
                                    Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredHeight: 40
                                    onActivated: { qualityMenu.anchorItem = this; qualityMenu.toggleFrom(this) }
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true; Layout.preferredWidth: 240; Layout.minimumWidth: 0
                                Hint { text: "Output mode" }
                                StoneButton {
                                    objectName: "settingsOutputModeButton"
                                    label: bridge.exportModeLabel
                                    accessibilityLabel: "Output mode: " + label
                                    Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredHeight: 40
                                    onActivated: { modeMenu.anchorItem = this; modeMenu.toggleFrom(this) }
                                }
                            }
                        }
                        ManualMp4Settings {
                            id: manual
                            objectName: "settingsManualMp4"
                            Layout.topMargin: 6
                            headingColor: theme.accent
                            visible: panel.video && bridge.exportMode === "Manual Override"
                            Layout.fillWidth: true
                            backend: bridge
                            colors: theme
                        }
                        SwitchRow {
                            visible: panel.video && Qt.platform.os !== "osx" && bridge.exportMode !== "Source copy"
                            preference: "use_nvenc"
                            title: "Use NVIDIA encoder"
                            available: bridge.nvencAvailable
                        }
                        Rule { visible: panel.video }
                        RowLayout {
                            visible: panel.video
                            Layout.fillWidth: true
                            LabelText { text: "Translated subtitles" }
                            StoneButton {
                                objectName: "translatedSubtitleButton"
                                label: bridge.translatedSubtitleLabel
                                accessibilityLabel: "Translated subtitles, " + label
                                Layout.preferredWidth: 172; Layout.preferredHeight: 40
                                onActivated: panel.translationRequested(this)
                            }
                        }
                        Hint {
                            visible: panel.video
                            text: "MP4 downloads include original captions and your chosen translation when available. Your video still saves if captions are missing."
                        }
                        Heading { visible: panel.mp3; text: "MP3 AUDIO" }
                        Mp3Options {
                            visible: panel.mp3
                            Layout.fillWidth: true
                            prefix: "settings"
                            onSelectImage: panel.coverRequested()
                            onChoose: (option, anchor) => panel.mp3Requested(option, anchor)
                        }
                        Heading { visible: panel.original; text: "ORIGINAL AUDIO" }
                        LabelText {
                            visible: panel.original
                            text: "Copy the available Opus or AAC stream without re-encoding it. The provider may supply a dubbed track."
                        }
                        Heading { visible: panel.original; text: "WHAT GETS SAVED" }
                        Repeater {
                            model: panel.original ? panel.appWindow.originalAudioFacts : []
                            RowLayout {
                                required property var modelData
                                objectName: "settingsOriginalAudioFact"
                                Layout.fillWidth: true
                                spacing: 12
                                Hint { text: modelData.label; Layout.preferredWidth: 150; Layout.fillWidth: false; Layout.alignment: Qt.AlignTop }
                                LabelText { text: modelData.value; font.pixelSize: 14 }
                            }
                        }
                        Hint {
                            visible: panel.original
                            text: "Choose MP3 for a set bitrate, embedded title, or cover art."
                        }
                    }
                    Page {
                        objectName: "settingsMetadataPage"
                        visible: panel.section === "metadata"
                        LabelText { text: "Extra tags for this session" }
                        StoneField {
                            Layout.fillWidth: true; Layout.preferredHeight: 42
                            focused: extraTags.activeFocus
                            TextField {
                                id: extraTags
                                objectName: "extraTagsInput"
                                Accessible.name: "Extra tags, comma separated"
                                anchors.fill: parent
                                anchors.leftMargin: 14; anchors.rightMargin: 14
                                padding: 0; verticalAlignment: TextInput.AlignVCenter
                                color: theme.text; font.pixelSize: 14; background: Item {}
                                placeholderText: "Separate tags with commas"
                                placeholderTextColor: theme.muted
                                onEditingFinished: panel.invalidTags = !bridge.setExtraTags(text)
                                onTextEdited: panel.invalidTags = false
                            }
                        }
                        Hint {
                            objectName: "settingsExtraTagsHint"
                            color: panel.invalidTags ? theme.warning : theme.muted
                            text: panel.invalidTags ? "Use up to 64 tags of 80 characters each." :
                                  panel.original ? "Tags apply to MP4 and MP3. Original audio is saved unchanged, so tags are not added to it." :
                                  "Tags are added to embedded metadata and the compact metadata file when enabled."
                        }
                        Rule { visible: panel.video }
                        GridLayout {
                            Layout.fillWidth: true
                            visible: panel.video
                            columns: 2
                            columnSpacing: 20; rowSpacing: 7
                            Heading { text: "EMBED IN MP4" }
                            Heading { text: "SAVE ALONGSIDE MP4" }
                            SwitchRow { title: "Thumbnail"; preference: "embed_thumbnail"; spoken: "Embed thumbnail in MP4" }
                            SwitchRow { title: "Thumbnail file"; preference: "write_thumbnail" }
                            SwitchRow { title: "Metadata"; preference: "embed_metadata"; spoken: "Embed metadata in MP4" }
                            SwitchRow { title: "Info JSON file"; preference: "write_info_json" }
                        }
                        Rule {}
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12
                            Hint { text: "Inspect the link in Forge before downloading." }
                            StoneButton {
                                objectName: "settingsPreviewMetadataButton"
                                label: "Preview metadata"
                                Layout.preferredWidth: 176; Layout.preferredHeight: 40
                                onActivated: if (panel.validateTags()) panel.metadataRequested()
                            }
                        }
                    }
                    AppearanceSettings {
                        id: appearance
                        objectName: "settingsAppearancePage"
                        visible: panel.section === "appearance"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        backgroundArtwork: panel.backgroundArtwork
                        viewport: body
                        overlayParent: panel.parent
                        compact: panel.compact
                        onChooseColor: panel.colorRequested()
                        onChooseImage: panel.imageRequested()
                    }
                    Page {
                        objectName: "settingsPrivacyPage"
                        visible: panel.section === "privacy"
                        Heading { objectName: "settingsPrivacyHeading"; text: "PRIVACY" }
                        RowLayout {
                            objectName: "settingsAnalyticsRow"
                            Layout.fillWidth: true
                            LabelText { text: "Share usage analytics" }
                            PreferenceSwitch {
                                objectName: "settingsAnalyticsToggle"
                                preferenceName: "Share usage analytics"
                                label: selected ? "On" : "Off"
                                customFace: true
                                enabled: bridge.analyticsAvailable
                                selected: bridge.analyticsAllowed
                                Layout.preferredWidth: 74; Layout.preferredHeight: 36
                                onActivated: bridge.chooseAnalytics(!bridge.analyticsAllowed)
                            }
                        }
                        Hint {
                            text: bridge.analyticsAvailable ? bridge.analyticsDescription :
                                "Usage analytics are unavailable in this build."
                        }
                        StoneButton {
                            label: "Privacy details"
                            Layout.preferredWidth: 160; Layout.preferredHeight: 38
                            onActivated: bridge.openPrivacy()
                        }
                        Rule {}
                        Heading { text: "UPDATES" }
                        RowLayout {
                            Layout.fillWidth: true
                            LabelText { text: "Update automatically" }
                            PreferenceSwitch {
                                objectName: "settingsAutomaticUpdatesToggle"
                                preferenceName: "Update automatically"
                                label: selected ? "On" : "Off"
                                customFace: true
                                enabled: bridge.automaticUpdatesSupported
                                selected: bridge.automaticUpdates
                                Layout.preferredWidth: 74; Layout.preferredHeight: 36
                                onActivated: bridge.setAutomaticUpdates(!bridge.automaticUpdates)
                            }
                        }
                        Hint {
                            text: bridge.localPreviewVersion ? "Local preview " + bridge.localPreviewVersion +
                                " · Updates and online notices are paused. Your saved preferences are unchanged." :
                                bridge.automaticUpdatesSupported ? "Verified updates install when you quit. Turn off to update manually." :
                                "Automatic updates are unavailable in this app location. Update manually."
                        }
                        StoneButton {
                            objectName: "settingsCheckForUpdatesButton"
                            visible: !bridge.localPreviewVersion
                            label: "Check for updates"
                            Layout.preferredWidth: 175; Layout.preferredHeight: 40
                            onActivated: panel.updateRequested(this)
                        }
                    }
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                StoneButton {
                    objectName: "settingsHelpButton"
                    label: "Help"
                    Layout.preferredWidth: 84; Layout.preferredHeight: 40
                    onActivated: panel.helpRequested(this)
                }
                StoneButton {
                    label: "Support"
                    Layout.preferredWidth: 100; Layout.preferredHeight: 40
                    onActivated: { panel.close(); bridge.openSupport("feedback") }
                }
                Item { Layout.fillWidth: true }
                StoneButton {
                    objectName: "settingsDoneButton"
                    label: "Done"
                    primary: true
                    Layout.preferredWidth: 100; Layout.preferredHeight: 40
                    onActivated: if (panel.validateTags()) panel.close()
                }
            }
        }
    }
    OutputChoiceMenu {
        id: modeMenu
        objectName: "settingsOutputModeMenu"
        parent: panel.parent
        scrollViewport: body
        width: fieldWidth(185)
        property bool revealRequested: false
        onOpened: { revealRequested = false; qualityMenu.close() }
        onClosed: if (revealRequested) Qt.callLater(panel.revealManual)
        choices: bridge.exportModeOptions
        selectedValue: bridge.exportMode
        onChosen: function(value) {
            // The popover may close immediately with reduced motion, before
            // the layout has grown. Reselecting Custom needs no new layout.
            const unchanged = value === bridge.exportMode
            revealRequested = value === "Manual Override"
            bridge.setExportMode(value)
            if (unchanged && revealRequested) Qt.callLater(panel.revealManual)
        }
    }
    OutputChoiceMenu {
        id: qualityMenu
        objectName: "settingsQualityMenu"
        parent: panel.parent
        scrollViewport: body
        width: fieldWidth(205)
        onOpened: modeMenu.close()
        choices: panel.appWindow.resolutionChoices
        selectedValue: panel.appWindow.resolutionChoice
        onChosen: function(value) { bridge.setQuality(value) }
    }
}
