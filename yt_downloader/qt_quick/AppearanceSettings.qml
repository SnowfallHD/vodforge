import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: settings
    required property Item backgroundArtwork
    required property Item viewport
    required property Item overlayParent
    required property bool compact
    readonly property var art: bridge.artworkSettings
    readonly property bool hasPhoto: art.image.toString().length > 0
    signal chooseColor()
    signal chooseImage()
    property Item returnFocus
    function editColor(anchor) { returnFocus = anchor; chooseColor() }
    function editImage(anchor) { returnFocus = anchor; chooseImage() }
    onEnabledChanged: {
        if (!enabled || !returnFocus) return
        const control = returnFocus
        returnFocus = null
        Qt.callLater(function() {
            if (settings.visible && control.visible && control.enabled)
                control.forceActiveFocus(Qt.PopupFocusReason)
        })
    }
    function dismissMenus() { themes.close(); backgrounds.close() }
    spacing: compact ? 10 : 14

    component FieldLabel: Text {
        textFormat: Text.PlainText
        font.pixelSize: 14
        color: theme.muted
    }
    component Selector: StoneButton {
        Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredHeight: 42
        leftAligned: true
        quietInset: 40
        trailingInset: 2
        SceneIcon {
            anchors.right: parent.right
            anchors.rightMargin: 14
            anchors.verticalCenter: parent.verticalCenter
            width: 13; height: 13
            name: "chevron"
            rotation: 90
            tone: theme.icon
        }
    }
    component Swatch: Rectangle {
        anchors.left: parent.left
        anchors.leftMargin: 13
        anchors.verticalCenter: parent.verticalCenter
        width: 17; height: 17
        radius: width / 2
        border.color: theme.border
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 14
        ColumnLayout {
            Layout.fillWidth: true; Layout.preferredWidth: 240; Layout.minimumWidth: 0
            FieldLabel { text: "Theme" }
            Selector {
                objectName: "settingsAppearanceThemeButton"
                label: bridge.appearanceTheme
                accessibilityLabel: "Theme, " + label
                Swatch { color: theme.accent }
                onActivated: { themes.anchorItem = this; themes.toggleFrom(this) }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.preferredWidth: 240; Layout.minimumWidth: 0
            FieldLabel { text: "Artwork" }
            Selector {
                objectName: "settingsArtworkButton"
                enabled: !settings.art.busy
                label: settings.art.label
                accessibilityLabel: "Artwork, " + label
                SceneIcon {
                    name: "picture"
                    anchors.left: parent.left
                    anchors.leftMargin: 13
                    anchors.verticalCenter: parent.verticalCenter
                    width: 18; height: 18
                    tone: theme.icon
                }
                onActivated: { backgrounds.anchorItem = this; backgrounds.toggleFrom(this) }
            }
        }
    }

    RoundedViewport {
        objectName: "appearancePreview"
        Layout.fillWidth: true; Layout.minimumWidth: 0
        Layout.preferredHeight: settings.compact ? 80 : 154
        Rectangle { anchors.fill: parent; color: theme.bg }
        Image {
            anchors.fill: parent
            source: settings.backgroundArtwork.source
            asynchronous: settings.backgroundArtwork.photo
            opacity: settings.backgroundArtwork.photo ? 0.62 : 1
            fillMode: Image.PreserveAspectCrop
        }
        // Protect the wordmark even over an all-white or all-black photo.
        Rectangle {
            id: photoShade
            visible: settings.backgroundArtwork.photo
            anchors.fill: parent
            readonly property color paper: theme.bg
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.33; color: Qt.rgba(photoShade.paper.r, photoShade.paper.g, photoShade.paper.b, 0.82) }
                GradientStop { position: 0.76; color: "transparent" }
            }
        }
        Row {
            anchors.left: parent.left
            anchors.leftMargin: 22
            anchors.verticalCenter: parent.verticalCenter
            Image {
                width: 48; height: 48
                source: assetUrl + "brand/icon-180.png"
                mipmap: true
                fillMode: Image.PreserveAspectFit
                smooth: true
            }
            Text { anchors.verticalCenter: parent.verticalCenter; text: "VOD"; color: theme.accent; font.pixelSize: 24; font.bold: true }
            Text { anchors.verticalCenter: parent.verticalCenter; text: "Forge"; color: theme.text; font.pixelSize: 24; font.bold: true }
        }
        Rectangle {
            anchors.fill: parent
            color: "transparent"
            border.color: theme.border
            radius: parent.radius
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 10
        FieldLabel { text: "Custom accent"; color: theme.text; Layout.fillWidth: true; font.pixelSize: 15 }
        Rectangle { width: 17; height: 17; radius: 9; color: bridge.customAccent; border.color: theme.border }
        FieldLabel { text: bridge.customAccent.toUpperCase(); Layout.rightMargin: 6 }
        StoneButton {
            objectName: "settingsAccentButton"
            label: "Edit color…"
            accessibilityLabel: "Edit custom accent"
            Layout.preferredWidth: 158; Layout.preferredHeight: 40
            onActivated: settings.editColor(this)
        }
    }
    Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        FieldLabel { text: "Your image"; color: theme.text; Layout.fillWidth: true; font.pixelSize: 15 }
        StoneButton {
            objectName: "removeArtworkButton"
            visible: settings.hasPhoto
            enabled: !settings.art.busy
            label: "Remove copy"
            accessibilityLabel: "Remove local background copy"
            Layout.preferredWidth: 140; Layout.preferredHeight: 40
            onActivated: settings.art.removeImage()
        }
        StoneButton {
            objectName: "chooseArtworkButton"
            label: settings.art.busy ? "Preparing…" : settings.hasPhoto ? "Replace image…" : "Choose image…"
            enabled: !settings.art.busy
            Layout.preferredWidth: 158; Layout.preferredHeight: 40
            onActivated: settings.editImage(this)
        }
    }
    FieldLabel {
        objectName: "settingsArtworkHint"
        Layout.fillWidth: true; Layout.minimumWidth: 0
        wrapMode: Text.WordWrap
        font.pixelSize: 13
        lineHeight: 1.14
        readonly property bool unreadable: settings.backgroundArtwork.photo && settings.backgroundArtwork.status === Image.Error
        color: settings.art.error || unreadable ? theme.warning : theme.muted
        text: settings.art.error || (unreadable ? "This image could not be opened. Choose another picture." :
            "VODForge saves a local copy of your JPEG, PNG or WebP. Your original stays unchanged.")
    }

    // Closing a menu restores its focus. Let that finish before another
    // dialog takes focus, including when animations are disabled.
    component ChoiceMenu: AnchoredPopup {
        property bool editing: false
        signal editorRequested(Item anchor)
        parent: settings.overlayParent
        scrollViewport: settings.viewport
        width: fieldWidth(205)
        onVisibleChanged: if (visible) focusSelection(true)
        onClosed: {
            if (!editing) return
            editing = false
            Qt.callLater(function() {
                if (settings.visible && settings.enabled)
                    editorRequested(anchorItem)
            })
        }
    }
    ChoiceMenu {
        id: themes
        objectName: "appearanceThemeMenu"
        onEditorRequested: anchor => settings.editColor(anchor)
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: bridge.appearanceThemes
                StoneButton {
                    id: option
                    required property string modelData
                    objectName: "settingsTheme_" + modelData
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    quiet: true; quietInset: 40
                    label: modelData
                    selected: bridge.appearanceTheme === modelData
                    Swatch { color: bridge.previewPalette(option.modelData, bridge.customAccent, bridge.lightMode).accent }
                    onActivated: {
                        themes.editing = modelData === "Custom accent"
                        themes.close()
                        if (modelData !== "Custom accent")
                            bridge.setAppearance(modelData, bridge.customAccent)
                    }
                }
            }
        }
    }
    ChoiceMenu {
        id: backgrounds
        objectName: "appearanceArtworkMenu"
        onEditorRequested: anchor => settings.editImage(anchor)
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: settings.art.options
                StoneButton {
                    required property var modelData
                    objectName: "settingsArtwork_" + modelData.key
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    quiet: true; quietInset: 13
                    label: modelData.label
                    selected: settings.art.choice === modelData.key
                    SceneIcon {
                        visible: parent.selected
                        anchors.right: parent.right; anchors.rightMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        width: 16; height: 16
                        tone: theme.accent; name: "check"
                    }
                    onActivated: {
                        const choice = modelData.key
                        backgrounds.close()
                        settings.art.select(choice)
                    }
                }
            }
            StoneButton {
                visible: !settings.hasPhoto
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Choose image…"
                quiet: true; quietInset: 13
                onActivated: { backgrounds.editing = true; backgrounds.close() }
            }
        }
    }
}
