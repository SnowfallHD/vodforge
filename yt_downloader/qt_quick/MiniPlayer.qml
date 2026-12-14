import QtQuick
import QtQuick.Layouts
import QtMultimedia

FloatingSurface {
    id: mini
    objectName: "miniPlayer"
    required property var appWindow
    required property var playbackAction
    required property string title
    // Window-wide pointer queries also need the shield provided by handle.
    readonly property bool shieldsPointer: visible
    readonly property alias videoSurface: video
    signal playbackRequested()
    signal expandRequested()
    signal closeRequested()
    property int corner: 3
    readonly property int edgeMargin: 16
    readonly property int topInset: Math.max(62, appWindow.integratedHeaderHeight + 10)
    width: 272
    height: 193
    focused: handle.drag.active

    // Start in the right place on first paint. Only animate a deliberate
    // move, never admission, a live resize or a drag under the cursor.
    function snap(animate) {
        settle.stop()
        if (!visible || !appWindow) return
        const left = corner % 2 ? appWindow.width - width - edgeMargin : edgeMargin
        const top = corner >= 2 ? appWindow.height - height - edgeMargin : topInset
        if (animate && motion.expand && (x !== left || y !== top)) {
            moveX.to = left
            moveY.to = top
            settle.start()
        } else {
            x = left
            y = top
        }
    }
    ParallelAnimation {
        id: settle
        objectName: "miniPlayerSettle"
        NumberAnimation { id: moveX; target: mini; property: "x"; duration: motion.expand; easing.type: Easing.OutCubic }
        NumberAnimation { id: moveY; target: mini; property: "y"; duration: motion.expand; easing.type: Easing.OutCubic }
    }
    Component.onCompleted: snap(false)
    onVisibleChanged: snap(false)
    onTopInsetChanged: if (visible && !handle.pressed) snap(false)
    Connections {
        target: mini.appWindow
        function onWidthChanged() { if (mini.visible && !handle.pressed) mini.snap(false) }
        function onHeightChanged() { if (mini.visible && !handle.pressed) mini.snap(false) }
    }
    Rectangle {
        anchors.fill: video
        color: "black"
    }
    VideoOutput {
        id: video
        objectName: "miniVideoSurface"
        x: 6; y: 6; width: mini.width - 12; height: 146
        fillMode: VideoOutput.PreserveAspectFit
        endOfStreamPolicy: VideoOutput.KeepLastFrame
    }
    MouseArea {
        id: handle
        anchors.fill: parent
        // The same area that catches clicks must also shield covered card hints.
        hoverEnabled: true
        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
        drag.target: mini
        drag.minimumX: 8
        drag.maximumX: mini.appWindow.width - mini.width - 8
        drag.minimumY: mini.topInset - 6
        drag.maximumY: mini.appWindow.height - mini.height - 8
        onPressed: settle.stop()
        onClicked: mini.expandRequested()
        onCanceled: mini.snap(false)
        onReleased: {
            if (!mini.visible || !drag.active) return
            mini.corner = (mini.y + mini.height / 2 < mini.appWindow.height / 2 ? 0 : 2) +
                (mini.x + mini.width / 2 < mini.appWindow.width / 2 ? 0 : 1)
            mini.snap(true)
        }
    }

    component MiniButton: StoneButton {
        id: action
        Layout.preferredWidth: 34
        Layout.preferredHeight: 32
        size: "compact"
        LiquidToolTip {
            visible: action.hovered && !action.pressed && mini.appWindow.menuNavigationAllowed
            preferAbove: true
            text: action.accessibilityLabel
        }
    }
    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: video.bottom
        anchors.bottom: parent.bottom
        anchors.leftMargin: 5
        anchors.rightMargin: 5
        spacing: 3
        MiniButton {
            objectName: "miniPlayerPause"
            sceneIcon: mini.playbackAction.icon
            accessibilityLabel: mini.playbackAction.label + (sceneIcon === "replay" ? "" : " mini player")
            onActivated: mini.playbackRequested()
        }
        Text {
            id: caption
            objectName: "miniPlayerTitle"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.leftMargin: 3
            text: mini.title
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 13
            font.weight: Font.Medium
            elide: Text.ElideRight
            HoverHandler { id: titleHover }
            LiquidToolTip {
                visible: caption.truncated && titleHover.hovered && !handle.pressed && mini.appWindow.menuNavigationAllowed
                preferAbove: true
                text: mini.title
            }
        }
        MiniButton {
            objectName: "miniPlayerExpand"
            sceneIcon: "dock"
            accessibilityLabel: "Return to Watch"
            onActivated: mini.expandRequested()
        }
        MiniButton {
            objectName: "miniPlayerClose"
            sceneIcon: "close"
            accessibilityLabel: "Close mini player"
            onActivated: mini.closeRequested()
        }
    }
}
