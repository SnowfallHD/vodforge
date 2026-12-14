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
    readonly property bool lastPage: page === slides.length - 1
    readonly property bool narrow: footer.width < pagination.width + 170
    readonly property real typeSize: Math.round((compact ? 13 : 14) * textScale)
    implicitHeight: Math.max(504, header.height + content.contentHeight + footer.height + 8)
    onPageChanged: { content.contentY = 0; demonstrationRequested = false }
    onReducedMotionChanged: if (reducedMotion) demonstrationRequested = false
    property bool demonstrationRequested: false
    function toggleDemo() {
        if (slide.recording && !reducedMotion)
            demonstrationRequested = !demonstrationRequested
    }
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
            sceneIcon: "close"; accessibilityLabel: "Close What’s New"; quiet: true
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
        objectName: "showcaseContent"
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
                width: parent.width
                // Keep the footer stable across pages. Fit the illustration
                // to shorter windows before asking the reader to scroll.
                height: Math.min(panel.compact ? 214 : 226,
                                 Math.max(154, content.height - (panel.compact ? 128 : 142)))
                radius: 12; border.color: theme.border
                gradient: Gradient {
                    GradientStop { position: 0; color: theme.focus_surface }
                    GradientStop { position: .55; color: theme.accent_dark }
                    GradientStop { position: 1; color: theme.focus_surface }
                }
                Loader {
                    anchors.fill: parent
                    sourceComponent: panel.slide.recording ? capture : nativePreview
                }
                Component {
                    id: capture
                    Item {
                        id: demo
                        readonly property real reserved: playDemo.visible ? 44 : 0
                        RoundedViewport {
                            id: picture
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: Math.min(parent.width - 16, (parent.height - demo.reserved - 10) * 2.4)
                            height: width / 2.4
                            y: Math.round((parent.height - height - demo.reserved) / 2 + (playDemo.visible ? 3 : 0))
                            radius: 8
                            RecordedFeaturePreview {
                                id: film
                                anchors.fill: parent
                                active: panel.visible && panel.demonstrationRequested
                                reducedMotion: panel.reducedMotion
                                recordingSource: panel.slide.recording ? assetUrl + "whats-new/" + panel.slide.recording : ""
                                posterSource: panel.slide.poster ? assetUrl + "whats-new/" + panel.slide.poster : ""
                                description: panel.slide.description || ""
                                onFinished: panel.demonstrationRequested = false
                                HoverHandler {
                                    enabled: !panel.reducedMotion
                                    cursorShape: Qt.PointingHandCursor
                                }
                                TapHandler {
                                    enabled: !panel.reducedMotion
                                    onTapped: panel.toggleDemo()
                                }
                            }
                        }
                        ShowcaseButton {
                            id: playDemo
                            anchors.top: picture.bottom
                            objectName: "showcasePlayRecording"
                            anchors.horizontalCenter: parent.horizontalCenter
                            visible: !panel.reducedMotion
                            width: 126; height: 44
                            sceneIcon: panel.demonstrationRequested ? "stop" : "play"
                            label: panel.demonstrationRequested ? "Stop demo" : "Play demo"
                            accessibilityLabel: panel.demonstrationRequested ? label : (panel.slide.playLabel || label)
                            reducedMotion: panel.reducedMotion
                            onActivated: panel.toggleDemo()
                        }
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
                Accessible.role: Accessible.Heading
                Accessible.name: text
                font.pixelSize: (panel.compact ? 20 : 25) * panel.textScale; font.weight: Font.DemiBold; color: theme.text
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 6 }
            Text {
                objectName: "releaseSlideDescription"; anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(420, parent.width); text: panel.slide.description || ""
                font.pixelSize: panel.typeSize; lineHeight: 1.22; color: theme.muted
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
        objectName: "showcaseFooter"
        anchors { bottom: parent.bottom; left: header.left; right: header.right }
        height: 62
        Rectangle { width: parent.width; height: 1; color: theme.border }
        ShowcaseButton {
            objectName: "showcasePrevious"; anchors { left: parent.left; verticalCenter: parent.verticalCenter }
            label: panel.narrow ? "" : "Back"
            width: panel.narrow ? 44 : 80
            sceneIcon: "chevron"; reverseIcon: true
            accessibilityLabel: "Previous highlight"
            visible: panel.page > 0; reducedMotion: panel.reducedMotion
            onActivated: panel.navigate(panel.page - 1)
        }
        Row {
            id: pagination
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
                        Behavior on color { ColorAnimation { duration: panel.reducedMotion ? 0 : 160; easing.type: Easing.BezierSpline; easing.bezierCurve: [.2,.75,.25,1,1,1] } }
                    }
                    onActivated: panel.navigate(index)
                }
            }
        }
        ShowcaseButton {
            objectName: "showcaseNext"; anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            primary: true; reducedMotion: panel.reducedMotion
            width: panel.narrow ? (panel.lastPage ? 58 : 44) : 80
            sceneIcon: panel.lastPage ? "" : "chevron"
            trailingIcon: true
            label: panel.lastPage ? panel.finishLabel : panel.narrow ? "" : "Next"
            accessibilityLabel: panel.lastPage ? panel.finishLabel : "Next highlight"
            onActivated: {
                if (panel.page + 1 < panel.slides.length) panel.navigate(panel.page + 1)
                else panel.finish(panel.finishLabel === "Try it")
            }
        }
    }
}
