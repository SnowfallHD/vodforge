import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic
import QtMultimedia

Item {
    id: controls
    required property var player
    required property real volume
    property var previews: []
    property var chapters: []
    property url fallbackArtwork: ""
    readonly property var currentPreview: previews.length ? previews[0] : null
    readonly property bool previewUnavailable: currentPreview?.status === "No preview"
    property real hoverSeconds: 0
    property string controlPrefix: "player"
    property bool fullscreen: false
    property bool floating: false
    property bool compact: width < 660
    readonly property bool playing: !!player && player.playbackState === MediaPlayer.PlayingState
    readonly property bool controlsShown: presentationAvailable && (interactionHeld ||
        (fullscreen ? !idle : surfaceHovered || keyboardFeedback.running))
    signal playPauseRequested()
    signal seekRequested(real seconds)
    signal volumeRequested(real value)
    signal fullscreenRequested()
    signal floatingRequested()
    signal optionsRequested(var anchor)
    property bool originalCaptionsAvailable: false
    property bool originalCaptionsEnabled: false
    property var subtitleTracks: []
    property int subtitleIndex: -1
    property string captionStatus: ""
    signal captionsRequested()
    signal subtitlesRequested(var anchor)
    signal previewRequested(real seconds)
    signal previewPresented(string image, bool available)
    function observePreview() {
        if (!controls.visible || !hoverPreview.visible || !previews.length) return
        const current = previews[0]
        if (current.image && hoverPreviewImage.status === Image.Ready &&
                hoverPreviewImage.source.toString() === current.image)
            previewPresented(current.image, true)
        else if (!current.image && current.status === "No preview")
            previewPresented("", false)
    }

    property bool presentationAvailable: true
    property bool surfaceHovered: false
    property bool menuOpen: false
    readonly property var hostWindow: Window.window
    readonly property bool keyboardEngaged: focusInside(hostWindow ? hostWindow.activeFocusItem : null)
    readonly property bool interactionHeld: seek.pressed || volumeSlider.pressed || menuOpen || keyboardEngaged
    readonly property bool canRest: fullscreen && presentationAvailable && playing &&
        !interactionHeld && !transportHover.hovered && !hoverPreview.visible
    property bool idle: false
    property bool allowShortcuts: false
    readonly property bool shortcutsActive: presentationAvailable && allowShortcuts && !!player && !menuOpen &&
        !!hostWindow && hostWindow.active && (!hostWindow.activeFocusItem ||
        hostWindow.activeFocusItem === hostWindow.contentItem)
    readonly property int edgeInset: Math.max(6, Math.min(18, 18 + Math.floor((width - minimumControlsWidth) / 2)))
    readonly property real minimumControlsWidth: playControl.width + backControl.width + forwardControl.width
        + muteControl.width + 5 * 3 + 50 + compactTimeMetrics.advanceWidth
        + captionsControl.width + subtitlesControl.width + optionsControl.width + floatingControl.width + fullscreenControl.width
        + 4 * 3 + 48
    TextMetrics {
        id: compactTimeMetrics
        font: timeLabel.font
        text: {
            const position = Math.floor((controls.player ? controls.player.position : 0) / 1000)
            return Math.floor(position / 60) + ":" + ("0" + position % 60).slice(-2)
        }
    }
    function focusInside(item) {
        while (item) {
            if (item === controls) return true
            item = item.parent
        }
        return false
    }
    function reveal() {
        idle = false
        if (canRest) idleTimer.restart()
        else idleTimer.stop()
    }
    onCanRestChanged: reveal()
    Timer {
        id: idleTimer
        objectName: "playerIdleTimer"
        interval: 2400
        onTriggered: if (controls.canRest) controls.idle = true
    }
    HoverHandler { id: transportHover }
    function viaKeyboard(button) {
        if (!button.enabled) return
        reveal()
        if (!fullscreen) keyboardFeedback.restart()
        button.activated()
    }
    Timer { id: keyboardFeedback; interval: 1600 }
    objectName: controlPrefix === "player" ? "embeddedPlayerOverlay" : "presentationPlayerOverlay"
    height: 104
    visible: controlsShown || (fullscreen && opacity > 0)
    opacity: controlsShown ? 1 : 0
    Behavior on opacity {
        enabled: controls.fullscreen || controls.controlsShown
        NumberAnimation { duration: motion.fade; easing.type: Easing.OutCubic }
    }
    onPreviewsChanged: Qt.callLater(observePreview)
    onPresentationAvailableChanged: if (!presentationAvailable) keyboardFeedback.stop()

    component TransportButton: StoneButton {
        id: action
        width: 38; height: 36
        property string keyHint: ""
        property string hint: accessibilityLabel
        sceneIconTone: selected || hovered || pressed ? theme.accent : theme.icon
        Shortcut {
            sequence: action.keyHint
            autoRepeat: action.keyHint === "Left" || action.keyHint === "Right"
            enabled: !!action.keyHint && controls.shortcutsActive && action.enabled
            onActivated: controls.viaKeyboard(action)
        }
        HoverHandler { id: hintHover }
        LiquidToolTip {
            objectName: action.objectName + "Tip"
            delay: 430
            preferAbove: true
            visible: action.visible && !action.pressed && hintHover.hovered &&
                     controls.controlsShown && !controls.menuOpen
            text: action.hint + (action.keyHint ? "  ·  " + action.keyHint : "")
        }
    }

    component Thumb: Rectangle {
        required property var slider
        width: 10; height: 10; radius: 5
        x: slider.visualPosition * (slider.width - width)
        y: (slider.height - height) / 2
        color: "white"
        border.color: theme.focus
        border.width: slider.visualFocus ? 2 : 0
        scale: slider.pressed ? 1.6 : slider.hovered || slider.visualFocus ? 1.3 : 1
        Behavior on scale { NumberAnimation { duration: motion.fade; easing.type: Easing.OutCubic } }
    }

    // The single lower scrim belongs to the video overlay, as in the native player.
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: "#00000000" }
            GradientStop { position: 1; color: "#dd000000" }
        }
    }
    Text {
        objectName: "playerCurrentChapterTitle"
        x: 18; y: 0
        width: parent.width - 36
        text: chapterTrack.currentChapter
        textFormat: Text.PlainText
        color: "white"
        font.pixelSize: 11
        elide: Text.ElideRight
        HoverHandler { id: chapterTitleHover }
        LiquidToolTip {
            objectName: "playerChapterTitleTooltip"
            visible: chapterTitleHover.hovered && !controls.menuOpen && !!chapterTrack.currentChapter
            text: chapterTrack.currentChapter
            width: Math.min(360, controls.width - 24)
            preferAbove: true
        }
    }
    Basic.Slider {
        id: seek
        objectName: "playerOverlaySeek"
        Accessible.name: "Playback position"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: controls.edgeInset
        anchors.rightMargin: controls.edgeInset
        y: 18
        height: 22
        from: 0
        to: Math.max(1, controls.player ? controls.player.duration : 0)
        value: controls.player ? controls.player.position : 0
        padding: 0
        focusPolicy: Qt.TabFocus
        onMoved: controls.seekRequested(value / 1000)
        background: ChapterSeekTrack {
            id: chapterTrack
            objectName: "playerChapterTrack"
            position: seek.visualPosition
            duration: seek.to / 1000
            chapters: controls.player && controls.player.duration > 0 ? controls.chapters : []
        }
        handle: Thumb { slider: seek }
    }
    MouseArea {
        id: seekHover
        objectName: "playerSeekHover"
        x: seek.x; y: 12
        width: seek.width
        height: 34
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
        function track(xPosition) {
            controls.hoverSeconds = Math.max(0, Math.min(1, (xPosition - 5) / Math.max(1, width - 10))) *
                                    ((controls.player ? controls.player.duration : 0) / 1000)
            controls.previewRequested(controls.hoverSeconds)
        }
        onEntered: track(mouseX)
        onPositionChanged: function(mouse) { track(mouse.x) }
    }
    Rectangle {
        id: hoverPreview
        HoverHandler { id: previewHover }
        objectName: "playerSeekPreview"
        onVisibleChanged: Qt.callLater(controls.observePreview)
        visible: !controls.menuOpen && roomAbove >= 22 && (seekHover.containsMouse || previewHover.hovered) &&
                 !!controls.player && controls.player.duration > 0
        // The stage clips its content, so on a short player the preview must fit
        // in the room above the controls instead of being cut off at the top.
        readonly property real fullHeight: chapterTrack.chapterAt(controls.hoverSeconds) ? 132 : 112
        readonly property real roomAbove: Math.max(0, controls.y - 4)
        width: 160; height: Math.min(fullHeight, roomAbove + 9); radius: 7
        x: Math.max(4, Math.min(controls.width - width - 4, seekHover.x + seekHover.mouseX - width / 2))
        y: -height + 9
        color: "#f009090d"
        border.width: 1
        border.color: theme.accent
        Image {
            id: hoverPreviewImage
            onStatusChanged: Qt.callLater(controls.observePreview)
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 4
            height: Math.max(0, 85 - (hoverPreview.fullHeight - hoverPreview.height))
            visible: height >= 24 && !controls.previewUnavailable
            source: controls.previewUnavailable ? "" : (controls.currentPreview?.image || controls.fallbackArtwork)
            fillMode: Image.PreserveAspectFit
            smooth: true
        }
        Text {
            anchors.centerIn: hoverPreviewImage
            visible: controls.previewUnavailable && hoverPreviewImage.height >= 24
            text: qsTr("Preview unavailable")
            color: theme.muted
            font.pixelSize: 12
        }
        Text {
            objectName: "playerHoverChapterTitle"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.margins: 6
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 25
            text: chapterTrack.chapterAt(controls.hoverSeconds)
            textFormat: Text.PlainText
            visible: !!text
            color: "white"
            font.pixelSize: 11
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 5
            text: Math.floor(controls.hoverSeconds / 60) + ":" +
                  ("0" + Math.floor(controls.hoverSeconds % 60)).slice(-2)
            color: "white"
            font.pixelSize: 13
        }
    }
    Row {
        id: leftActions
        objectName: "playerOverlayLeftActions"
        anchors.left: parent.left
        anchors.leftMargin: controls.edgeInset
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 14
        spacing: compact ? 3 : 8
        TransportButton {
            id: playControl
            objectName: "playerOverlayPlay"
            readonly property bool ended: !!controls.player && controls.player.mediaStatus === MediaPlayer.EndOfMedia
            readonly property bool failed: !!controls.player && controls.player.error > MediaPlayer.NoError
            sceneIcon: failed || ended ? "replay" : controls.playing ? "pause" : "play"
            accessibilityLabel: failed ? "Retry playback" : ended ? "Replay" : controls.playing ? "Pause" : "Play"
            keyHint: "Space"
            onActivated: controls.playPauseRequested()
        }
        TransportButton {
            id: backControl
            keyHint: "Left"
            objectName: "playerOverlayBack10"
            sceneIcon: "backward"; accessibilityLabel: "Jump back 10 seconds"
            onActivated: controls.seekRequested(Math.max(0, (controls.player ? controls.player.position : 0) / 1000 - 10))
        }
        TransportButton {
            id: forwardControl
            keyHint: "Right"
            objectName: "playerOverlayForward10"
            sceneIcon: "forward"; accessibilityLabel: "Jump forward 10 seconds"
            onActivated: controls.seekRequested(((controls.player ? controls.player.position : 0) / 1000) + 10)
        }
        TransportButton {
            id: muteControl
            keyHint: "M"
            objectName: "playerOverlayMute"
            sceneIcon: controls.volume <= 0 ? "muted" : "volume"
            accessibilityLabel: controls.volume <= 0 ? "Unmute" : "Mute"
            property real previousVolume: 0.8
            onActivated: {
                if (controls.volume > 0) { previousVolume = controls.volume; controls.volumeRequested(0) }
                else controls.volumeRequested(previousVolume)
            }
        }
        Basic.Slider {
            id: volumeSlider
            objectName: "playerOverlayVolume"
            Accessible.name: "Volume"
            width: controls.compact ? 50 : 86
            height: 36
            from: 0; to: 1; value: controls.volume
            padding: 0
            focusPolicy: Qt.TabFocus
            onMoved: controls.volumeRequested(value)
            background: PlayerTrack { position: volumeSlider.visualPosition }
            handle: Thumb { slider: volumeSlider }
        }
        Text {
            id: timeLabel
            objectName: "playerOverlayTime"
            anchors.verticalCenter: parent.verticalCenter
            text: {
                const position = Math.floor((controls.player ? controls.player.position : 0) / 1000)
                const duration = Math.floor((controls.player ? controls.player.duration : 0) / 1000)
                function clock(value) { return Math.floor(value / 60) + ":" + ("0" + value % 60).slice(-2) }
                return clock(position) + (controls.compact ? "" : " / " + clock(duration))
            }
            color: "white"
            font.pixelSize: 13
        }
    }
    Row {
        id: rightActions
        objectName: "playerOverlayRightActions"
        anchors.right: parent.right
        anchors.rightMargin: controls.edgeInset
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 14
        spacing: compact ? 3 : 8
        TransportButton {
            id: captionsControl
            objectName: controls.controlPrefix === "player" ? "playerCaptionsButton" : "presentationCaptionsButton"
            sceneIcon: "captions"
            enabled: controls.originalCaptionsAvailable
            selected: controls.originalCaptionsEnabled
            readonly property string stateLabel: selected ? "On" : "Off"
            accessibilityLabel: enabled ? "Captions: " + stateLabel : "Original captions unavailable. " + hint
            hint: enabled ? "Original-language captions: " + stateLabel :
                controls.captionStatus || (controls.subtitleTracks.length ?
                "Original track unknown. Choose a saved track in Sub." : "No saved captions")
            onActivated: controls.captionsRequested()
        }
        TransportButton {
            id: subtitlesControl
            objectName: controls.controlPrefix === "player" ? "playerSubtitlesButton" : "presentationSubtitlesButton"
            // Keep the short label readable instead of eliding it into baseline dots.
            width: 44; label: "Sub"
            readonly property string choice: controls.subtitleTracks.find(row => row.index === controls.subtitleIndex)?.label || "Off"
            readonly property string kind: controls.originalCaptionsAvailable ? "Translated subtitles" : "Subtitles"
            enabled: controls.subtitleTracks.length > 0
            selected: controls.subtitleIndex >= 0
            accessibilityLabel: enabled ? kind + ": " + choice : kind + " unavailable"
            hint: enabled ? accessibilityLabel : controls.originalCaptionsAvailable ?
                "No translated subtitles saved in this video" : (controls.captionStatus || "No saved subtitles")
            onActivated: controls.subtitlesRequested(this)
        }
        TransportButton {
            id: optionsControl
            objectName: "playerOverlayOptions"
            sceneIcon: "settings"
            accessibilityLabel: "Playback options"
            onActivated: controls.optionsRequested(this)
        }
        TransportButton {
            id: floatingControl
            objectName: "playerOverlayFloating"
            sceneIcon: controls.floating ? "dock" : "floating"
            accessibilityLabel: controls.floating ? "Return to main window" : "Watch in floating window"
            onActivated: controls.floatingRequested()
        }
        TransportButton {
            id: fullscreenControl
            keyHint: "F"
            objectName: "playerOverlayFullscreen"
            sceneIcon: controls.fullscreen ? "exit-fullscreen" : "fullscreen"
            accessibilityLabel: controls.fullscreen ? "Exit full screen" : "Full screen"
            onActivated: controls.fullscreenRequested()
        }
    }
}
