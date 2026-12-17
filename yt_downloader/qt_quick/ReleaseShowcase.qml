import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FocusScope {
    id: panel
    required property string heading
    required property bool welcomeTour
    required property bool releaseShowcase
    required property var slides
    required property int page
    required property bool reducedMotion
    required property string finishLabel
    required property real heightLimit
    signal navigate(int page)
    signal finish(bool tryIt)
    readonly property var slide: slides[page] || ({})
    // Keep the movie, opening poster and reduced-motion image on the same platform.
    function mediaUrl(name) {
        if (!name) return ""
        return assetUrl + slide.mediaFolder + (Qt.platform.os === "windows" ? "/windows/" : "/") + name
    }
    readonly property bool compact: width <= 410
    readonly property real captureRatio: 16 / 9
    readonly property real desktopInset: 19
    // Recordings are 1280 by 720. Show every recorded pixel when the window has
    // room, so a standard-density display does not shrink their text.
    readonly property real captureWidth: Math.max(704, Math.floor(1280 / Screen.devicePixelRatio))
    readonly property real inset: compact ? 11 : desktopInset
    readonly property real textScale: Math.max(1, Qt.application.font.pointSize / 13)
    readonly property bool lastPage: page === slides.length - 1
    readonly property bool stacked: footer.width < pagination.width + 124
    readonly property bool narrow: !stacked && footer.width < pagination.width + 170
    readonly property real typeSize: Math.round((compact ? 13 : 14) * textScale)
    // Reserve the same space on every slide. Fit a full window into the
    // remaining height, leaving the footer fixed if larger text needs to scroll.
    // Width must not depend on whether pagination has wrapped at that width.
    readonly property real reservedHeight: Math.ceil(header.height) + 62 + 7 + (welcomeTour ? 147 : 135)
    readonly property real availableRecordingWidth: Math.floor((heightLimit - reservedHeight) * captureRatio)
    // Borrow a little spare room from the copy rather than scale a recording
    // by a few pixels, which softens every letter in it.
    readonly property real recordingWidth: availableRecordingWidth + 14 * captureRatio >= captureWidth ?
        captureWidth : availableRecordingWidth
    implicitWidth: releaseShowcase || welcomeTour
                   ? Math.max(354, recordingWidth + 2 * desktopInset)
                   : 490
    implicitHeight: (slide.recording ? Math.round((width - 2 * inset) / captureRatio) : 242) + reservedHeight + (stacked ? pagination.height : 0)
    onPageChanged: {
        content.cancelFlick()
        content.contentY = 0
        if (!page && previous.activeFocus) next.forceActiveFocus()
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
        height: Math.max(53, headingText.implicitHeight + 18)
        spacing: 6
        Image { id: logo; source: assetUrl + (bridge.lightMode ? "brand/vf-mark-light.png" : "brand/vf-mark.png"); Layout.preferredWidth: 27; Layout.preferredHeight: 27; fillMode: Image.PreserveAspectFit; mipmap: true }
        Text {
            text: "VODForge"; font.pixelSize: 14 * panel.textScale; font.bold: true; color: theme.text
            visible: logo.Layout.preferredWidth + implicitWidth + headingText.implicitWidth + versionLabel.implicitWidth
                     + closeButton.Layout.preferredWidth + 5 * header.spacing <= header.width
        }
        Item { Layout.fillWidth: true }
        Text {
            id: headingText; objectName: "showcaseHeading"
            text: panel.heading; font.pixelSize: 13 * panel.textScale; font.weight: Font.DemiBold; color: theme.text
        }
        Text {
            id: versionLabel; objectName: "showcaseContext"
            text: panel.welcomeTour ? "· " + (panel.page + 1) + " of " + panel.slides.length :
                  panel.releaseShowcase ? "· " + bridge.showcaseVersion : ""
            visible: !!text; font.pixelSize: 12 * panel.textScale; color: theme.muted
        }
        ShowcaseButton {
            id: closeButton
            objectName: "showcaseClose"
            sceneIcon: "close"; iconSize: 18; accessibilityLabel: "Close " + panel.heading; quiet: true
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
                id: art
                objectName: "showcaseArt"
                width: parent.width
                height: panel.slide.recording ? Math.round(width / panel.captureRatio) : (panel.compact ? 214 : 226)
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
                    RoundedViewport {
                        radius: 12
                        RecordedFeaturePreview {
                            anchors.fill: parent
                            active: panel.visible && content.contentY < body.y + art.height
                            reducedMotion: panel.reducedMotion
                            recordingSource: panel.mediaUrl(panel.slide.recording)
                            posterSource: panel.mediaUrl(panel.slide.poster)
                            stillSource: panel.mediaUrl(panel.slide.still)
                            description: panel.slide.description || ""
                        }
                        Rectangle {
                            anchors.fill: parent
                            radius: 12; color: "transparent"; border.color: theme.border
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
                font.pixelSize: (panel.compact ? 20 : panel.welcomeTour && panel.width < 500 ? 22 : 25) * panel.textScale; font.weight: Font.DemiBold; color: theme.text
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 6 }
            Text {
                objectName: "releaseSlideDescription"; anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(panel.welcomeTour ? 474 : 420, parent.width); text: panel.slide.description || ""
                font.pixelSize: panel.typeSize; lineHeight: 1.22; color: theme.muted
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
            Item { visible: note.visible; width: 1; height: 8 }
            Text {
                id: note; objectName: "showcaseNote"; anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(panel.welcomeTour ? 510 : 370, parent.width); text: panel.slide.note || ""; visible: text.length > 0
                font.pixelSize: (panel.welcomeTour ? 12 : 11) * panel.textScale; color: theme.muted
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            }
        }
    }
    Item {
        id: footer
        objectName: "showcaseFooter"
        anchors { bottom: parent.bottom; left: header.left; right: header.right }
        height: panel.stacked ? 62 + pagination.height : 62
        Rectangle { width: parent.width; height: 1; color: theme.border }
        ShowcaseButton {
            id: previous
            objectName: "showcasePrevious"; anchors { left: parent.left; bottom: parent.bottom; bottomMargin: 9 }
            label: panel.narrow ? "" : "Back"
            width: panel.narrow ? 44 : 80
            sceneIcon: "chevron"; reverseIcon: true
            accessibilityLabel: panel.welcomeTour ? "Previous step" : "Previous highlight"
            visible: panel.page > 0; reducedMotion: panel.reducedMotion
            onActivated: panel.navigate(panel.page - 1)
        }
        Row {
            id: pagination
            objectName: "showcasePagination"
            visible: panel.slides.length > 1
            anchors.horizontalCenter: parent.horizontalCenter
            y: panel.stacked ? 5 : (parent.height - height) / 2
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
            id: next
            objectName: "showcaseNext"; anchors { right: parent.right; bottom: parent.bottom; bottomMargin: 9 }
            focus: true
            primary: true; reducedMotion: panel.reducedMotion
            width: panel.narrow ? (panel.lastPage ? 58 : 44) : 80
            sceneIcon: panel.lastPage ? "" : "chevron"
            trailingIcon: true
            label: panel.lastPage ? panel.finishLabel : panel.narrow ? "" : "Next"
            accessibilityLabel: panel.lastPage ? panel.finishLabel : panel.welcomeTour ? "Next step" : "Next highlight"
            onActivated: {
                if (panel.page + 1 < panel.slides.length) panel.navigate(panel.page + 1)
                else panel.finish(panel.finishLabel === "Try it")
            }
        }
    }
}
