import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FocusScope {
    id: panel
    required property var slides
    required property int page
    required property bool reducedMotion
    required property string finishLabel
    signal navigate(int page)
    signal finish(bool tryIt)
    readonly property var slide: slides[page] || ({})
    readonly property bool compact: width <= 410
    readonly property real inset: compact ? 11 : 19
    readonly property real textScale: Math.max(1, Qt.application.font.pointSize / 13)
    readonly property real typeSize: Math.round((compact ? 13 : 14) * textScale)
    implicitHeight: Math.max(504, header.height + content.contentHeight + footer.height + 8)
    onPageChanged: { content.contentY = 0; demonstrationRequested = false }
    onReducedMotionChanged: if (reducedMotion) demonstrationRequested = false
    property bool demonstrationRequested: false
    Keys.onLeftPressed: event => { if (page > 0) navigate(page - 1); event.accepted = true }
    Keys.onRightPressed: event => { if (page + 1 < slides.length) navigate(page + 1); event.accepted = true }

    Rectangle {
        anchors.fill: parent
        radius: 18
        border.color: Qt.lighter(theme.border, 1.20)
        gradient: Gradient {
            GradientStop { position: 0; color: theme.surface_2 }
            GradientStop { position: 1; color: theme.panel }
        }
    }
    RowLayout {
        id: header
        objectName: "showcaseHeader"
        anchors { top: parent.top; left: parent.left; right: parent.right; leftMargin: panel.inset; rightMargin: panel.inset }
        height: Math.max(53, heading.implicitHeight + 18)
        spacing: 6
        Image { id: logo; source: assetUrl + "brand/vf-mark.png"; Layout.preferredWidth: 27; Layout.preferredHeight: 27; fillMode: Image.PreserveAspectFit }
        Text {
            text: "VODForge"; font.pixelSize: 14 * panel.textScale; font.bold: true; color: theme.text
            visible: logo.Layout.preferredWidth + implicitWidth + heading.implicitWidth + versionLabel.implicitWidth
                     + closeButton.Layout.preferredWidth + 5 * header.spacing <= header.width
        }
        Item { Layout.fillWidth: true }
        Text { id: heading; text: "What’s new"; font.pixelSize: 13 * panel.textScale; font.weight: Font.DemiBold; color: theme.text }
        Text { id: versionLabel; text: "· " + bridge.showcaseVersion; font.pixelSize: 12 * panel.textScale; color: theme.muted }
        ShowcaseButton {
            id: closeButton
            objectName: "showcaseClose"
            label: "×"; accessibilityLabel: "Close What’s New"; fontPixels: 19; quiet: true
            Layout.preferredWidth: bridge.touchScreenAvailable ? 44 : 32
            reducedMotion: panel.reducedMotion
            onActivated: panel.finish(false)
        }
    }
    Rectangle {
        anchors { left: header.left; right: header.right; bottom: header.bottom }
        height: 1; color: theme.border
    }
    Flickable {
        id: content
        VerticalScrollChain { scrolledItem: content }
        anchors { left: header.left; right: header.right; top: header.bottom; bottom: footer.top; bottomMargin: 7 }
        clip: true
        contentWidth: width
        contentHeight: body.implicitHeight + 16
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollBar.vertical: ScrollBar { policy: content.contentHeight > content.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
        Column {
            id: body
            y: 16
            width: content.width
            spacing: 0
            Rectangle {
                objectName: "showcaseArt"
                width: parent.width; height: panel.compact ? 214 : 226
                radius: 12; border.color: theme.border
                gradient: Gradient {
                    GradientStop { position: 0; color: theme.focus_surface }
                    GradientStop { position: .55; color: theme.accent_dark }
                    GradientStop { position: 1; color: theme.focus_surface }
                }
                Loader {
                    anchors.fill: parent
                    sourceComponent: panel.slide.preview === "parallel-downloads" ? comparison :
                                     panel.slide.recording ? capture : nativePreview
                }
                Component {
                    id: comparison
                    ParallelTransferPreview { reducedMotion: panel.reducedMotion; playLabel: panel.slide.playLabel || "" }
                }
                Component {
                    id: capture
                    ColumnLayout {
                        spacing: 2
                        Item { Layout.fillHeight: true }
                        RecordedFeaturePreview {
                            id: film
                            Layout.alignment: Qt.AlignHCenter
                            Layout.preferredWidth: Math.min(365, body.width - 24)
                            Layout.preferredHeight: Math.min(164, Layout.preferredWidth * (panel.slide.preview === "playlist-selection" ? 424/940 : 268/750))
                            active: panel.visible && panel.demonstrationRequested
                            reducedMotion: panel.reducedMotion
                            recordingSource: panel.slide.recording ? assetUrl + "whats-new/" + panel.slide.recording : ""
                            posterSource: panel.slide.poster ? assetUrl + "whats-new/" + panel.slide.poster : ""
                            description: panel.slide.description || ""
                            onFinished: panel.demonstrationRequested = false
                        }
                        ShowcaseButton {
                            objectName: "showcasePlayRecording"
                            Layout.alignment: Qt.AlignHCenter
                            fontPixels: 11
                            label: "▸  " + (panel.slide.playLabel || "")
                            accessibilityLabel: panel.slide.playLabel || ""
                            reducedMotion: panel.reducedMotion
                            enabled: !panel.demonstrationRequested
                            onActivated: { if (!panel.reducedMotion) panel.demonstrationRequested = true }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }
                Component {
                    id: nativePreview
                    FeaturePreview {
                        previewKey: panel.slide.preview || ""
                        anchors.centerIn: parent
                        width: Math.min(parent.width, preferredWidth); height: Math.min(parent.height, preferredHeight)
                    }
                }
            }
            Item { width: 1; height: 17 }
            Text {
                objectName: "releaseSlideTitle"; width: parent.width; text: panel.slide.title || ""
                font.pixelSize: (panel.compact ? 20 : 25) * panel.textScale; font.weight: Font.DemiBold; color: theme.text
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 6 }
            Text {
                objectName: "releaseSlideDescription"; anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(420, parent.width); text: panel.slide.description || ""
                font.pixelSize: panel.typeSize; lineHeight: 1.20; color: theme.muted
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
            Item { visible: note.visible; width: 1; height: 8 }
            Text {
                id: note; anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(370, parent.width); text: panel.slide.note || ""; visible: text.length > 0
                font.pixelSize: 11 * panel.textScale; color: theme.muted
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
        }
    }
    Item {
        id: footer
        anchors { bottom: parent.bottom; left: header.left; right: header.right }
        height: 62
        Rectangle { width: parent.width; height: 1; color: theme.border }
        ShowcaseButton {
            objectName: "showcasePrevious"; anchors { left: parent.left; verticalCenter: parent.verticalCenter }
            label: panel.compact ? "Back" : "← Back"; accessibilityLabel: "Previous highlight"
            visible: panel.page > 0; reducedMotion: panel.reducedMotion
            onActivated: panel.navigate(panel.page - 1)
        }
        Row {
            objectName: "showcasePagination"
            anchors.centerIn: parent
            Repeater {
                model: panel.slides
                delegate: StoneButton {
                    id: dot
                    required property int index
                    required property var modelData
                    objectName: "showcaseDot" + index
                    width: bridge.touchScreenAvailable ? 44 : 25; height: bridge.touchScreenAvailable ? 44 : 32
                    customFace: true
                    selected: panel.page === index
                    accessibilityLabel: modelData.title + ", " + (index + 1) + " of " + panel.slides.length
                    Rectangle {
                        anchors.fill: parent
                        radius: 7; color: "transparent"
                        border.width: dot.activeFocus ? 2 : 0; border.color: theme.focus
                    }
                    Rectangle {
                        objectName: "showcaseMark" + dot.index
                        anchors.centerIn: parent
                        width: dot.selected ? 16 : 6; height: 6; radius: 3
                        color: dot.selected ? Qt.lighter(theme.accent, 1.15) : Qt.darker(theme.subtle, 1.08)
                        Behavior on width { NumberAnimation { duration: panel.reducedMotion ? 0 : 160; easing.type: Easing.BezierSpline; easing.bezierCurve: [.2,.75,.25,1,1,1] } }
                        Behavior on color { ColorAnimation { duration: panel.reducedMotion ? 0 : 160 } }
                    }
                    onActivated: panel.navigate(index)
                }
            }
        }
        ShowcaseButton {
            objectName: "showcaseNext"; anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            primary: true; reducedMotion: panel.reducedMotion
            width: Math.max(74, implicitWidth)
            label: panel.page === panel.slides.length - 1 ? panel.finishLabel : panel.compact ? "Next" : "Next →"
            onActivated: {
                if (panel.page + 1 < panel.slides.length) panel.navigate(panel.page + 1)
                else panel.finish(panel.finishLabel === "Try it")
            }
        }
    }
}
