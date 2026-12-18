import QtQuick
import QtQuick.Controls

StonePopup {
    id: editorial
    objectName: "editorialPopup"
    property var slides: []
    property string heading: "What’s new"
    property string finishLabel: "Done"
    property int index: 0
    property bool completed: false
    property bool reducedMotion: false
    property bool compactWelcome: false
    property bool welcomeTour: false
    property bool releaseShowcase: false
    property bool startedAtWelcome: false
    signal acknowledged(bool tryIt)
    signal tourRequested()

    function finish(tryIt) {
        if (!visible || completed) return
        completed = true
        close()
        acknowledged(tryIt)
    }
    onAboutToShow: {
        index = 0
        completed = false
        startedAtWelcome = compactWelcome
    }
    onOpened: if (page.item) page.item.forceActiveFocus()
    onClosed: if (!completed) acknowledged(false)

    readonly property real heightLimit: parent.height - topMargin - bottomMargin
    width: Math.min(page.implicitWidth, parent.width - 16)
    height: Math.min(page.implicitHeight, heightLimit)
    // A maximized 1080p window needs the extra room to show recordings unscaled.
    readonly property real edge: parent.height > 960 ? 8 : 20
    // The dimmed Qt header can sit behind this modal. Only AppKit's toolbar and
    // the Windows minimize and close strip stay above it.
    readonly property var hostWindow: parent ? parent.Window.window : null
    topMargin: hostWindow && !hostWindow.nativeToolbarActive ? (hostWindow.windowStripHeight || 0) + edge : modalTopMargin(edge)
    bottomMargin: edge
    x: Math.max(0, Math.round((parent.width - width) / 2))
    y: Math.max(topMargin, Math.round((parent.height - height) / 2))
    surfaceOpacity: 0
    padding: 0
    modal: true
    closePolicy: Popup.CloseOnEscape

    // Keep the dimmer and focus in one modal while moving from the invitation
    // to the tour. Only the current surface owns artwork or a video decoder.
    Loader {
        id: page
        anchors.fill: parent
        active: editorial.visible
        sourceComponent: editorial.compactWelcome ? invitation : showcase
        onLoaded: item.forceActiveFocus()
    }
    Component {
        id: showcase
        ReleaseShowcase {
            heightLimit: editorial.heightLimit
            heading: editorial.heading
            welcomeTour: editorial.welcomeTour
            releaseShowcase: editorial.releaseShowcase
            slides: editorial.slides
            page: editorial.index
            reducedMotion: editorial.reducedMotion
            finishLabel: editorial.finishLabel
            onNavigate: function(index) { editorial.index = index }
            onFinish: function(tryIt) { editorial.finish(tryIt) }
        }
    }
    Component {
        id: invitation
        FocusScope {
            id: intro
            objectName: "welcomeSingleScreen"
            implicitWidth: 642
            implicitHeight: 478
            readonly property var copy: editorial.slides[0] || ({})
            readonly property color base: theme.panel
            readonly property real buttonWidth: Math.max(0, Math.min(172, (width - 56) / 2))
            Rectangle {
                anchors.fill: parent
                radius: 18
                color: intro.base
            }
            RoundedViewport {
                anchors.fill: parent
                radius: 18
                Image {
                    width: parent.width
                    height: Math.max(0, message.y + 31)
                    source: assetUrl + "watch-welcome-scenic.png"
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    verticalAlignment: Image.AlignVCenter
                    Accessible.ignored: true
                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            GradientStop { position: .41; color: Qt.rgba(intro.base.r, intro.base.g, intro.base.b, 0) }
                            GradientStop { position: .69; color: Qt.rgba(intro.base.r, intro.base.g, intro.base.b, .46) }
                            GradientStop { position: .97; color: intro.base }
                        }
                    }
                }
            }
            Rectangle {
                anchors.fill: parent
                radius: 18
                color: "transparent"
                border.color: Qt.lighter(theme.border, 1.25)
            }
            Image {
                width: 78
                height: width
                anchors { horizontalCenter: parent.horizontalCenter; bottom: message.top; bottomMargin: 6 }
                source: assetUrl + (bridge.lightMode ? "brand/vf-mark-light.png" : "brand/vf-mark.png")
                mipmap: true
                fillMode: Image.PreserveAspectFit
                smooth: true
                Accessible.ignored: true
            }
            Column {
                id: message
                anchors { bottom: buttons.top; bottomMargin: 26; horizontalCenter: parent.horizontalCenter }
                width: Math.max(0, Math.min(parent.width - 40, 476))
                spacing: 10
                Text {
                    objectName: "welcomeHeadline"
                    width: parent.width
                    text: intro.copy.title || ""
                    Accessible.role: Accessible.Heading
                    Accessible.name: text
                    color: theme.text
                    font.pixelSize: 32
                    font.weight: Font.DemiBold
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }
                Text {
                    objectName: "welcomeDescription"
                    width: parent.width
                    text: intro.copy.description || ""
                    color: theme.muted
                    font.pixelSize: 16
                    lineHeight: 1.24
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                }
            }
            Row {
                id: buttons
                anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 31 }
                spacing: 12
                StoneButton {
                    id: takeTour
                    objectName: "welcomeTakeTour"
                    KeyNavigation.right: start
                    label: "Take the tour"
                    sceneIcon: "play"
                    width: intro.buttonWidth
                    height: 44
                    onActivated: editorial.tourRequested()
                }
                StoneButton {
                    id: start
                    objectName: "welcomeGetStarted"
                    KeyNavigation.left: takeTour
                    label: editorial.finishLabel
                    primary: true
                    focus: true
                    width: intro.buttonWidth
                    height: 44
                    onActivated: editorial.finish(false)
                }
            }
        }
    }
}
