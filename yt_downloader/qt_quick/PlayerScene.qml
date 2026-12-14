import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Effects
import QtMultimedia

Item {
    id: scene
    property var appBridge
    MediaTime { id: mediaTime }
    property var player
    readonly property var playbackAction: {
        if (player?.error > MediaPlayer.NoError) return {icon: "replay", label: "Retry playback"}
        if (player?.mediaStatus === MediaPlayer.EndOfMedia) return {icon: "replay", label: "Replay"}
        if (player?.playbackState === MediaPlayer.PlayingState) return {icon: "pause", label: "Pause"}
        return {icon: "play", label: "Play"}
    }
    property bool allowShortcuts: false
    property bool nativePanelOpen: false
    signal retryRequested(int generation)
    property real volume: 0.8
    property real lastAudibleVolume: 0.8
    onVolumeChanged: if (volume > 0) lastAudibleVolume = volume
    property alias videoSurface: videoSurface
    property string presentationMode: "embedded"
    property bool videoFill: false
    property string previousPresentationMode: "embedded"
    property string fullscreenReturnMode: "embedded"
    property bool changingPresentationWindow: false
    property bool fullscreenEntered: false
    property int presentationEpoch: 0
    property string displayedOwner: ""
    property bool restoreFillAfterCaptions: false
    property int requestedCaptionTrack: -2
    readonly property var subtitleSession: appBridge.playbackCaptions || null
    readonly property var captionState: subtitleSession ? subtitleSession.state : ({originalAvailable: false, originalEnabled: false, subtitleTracks: [], subtitleIndex: -1, message: "No saved captions available"})
    readonly property bool captionsActive: captionState.originalEnabled || captionState.subtitleIndex >= 0
    readonly property var captionText: {
        const state = captionState
        return subtitleSession ? subtitleSession.textAt(player ? player.position : 0) : ({original: "", translation: ""})
    }
    component PlaybackControls: PlayerOverlay {
        required property CaptionTracks trackMenu
        anchors.bottom: parent.bottom
        menuOpen: playerOptions.visible || trackMenu.visible
        chapters: scene.appBridge.playbackChapters
        player: scene.player
        playbackAction: scene.playbackAction
        volume: scene.volume
        previews: scene.appBridge.playbackPreviews
        fallbackArtwork: scene.projection.artwork || ""
        onPlayPauseRequested: scene.togglePlayback()
        onSeekRequested: function(seconds) { scene.seekTo(seconds) }
        onVolumeRequested: function(value) { scene.volumeRequested(value) }
        onMuteRequested: scene.volumeRequested(scene.volume > 0 ? 0 : scene.lastAudibleVolume)
        onFullscreenRequested: fullscreen ? scene.exitPresentation() : scene.setPresentation("fullscreen")
        onFloatingRequested: scene.setPresentation(floating ? "embedded" : "floating")
        onOptionsRequested: function(anchor) { scene.showOptions(anchor) }
        originalCaptionsAvailable: scene.captionState.originalAvailable
        originalCaptionsEnabled: scene.captionState.originalEnabled
        subtitleTracks: scene.captionState.subtitleTracks
        subtitleIndex: scene.captionState.subtitleIndex
        captionStatus: scene.captionState.message
        onCaptionsRequested: scene.toggleOriginalCaptions()
        onSubtitlesRequested: function(anchor) {
            trackMenu.anchorItem = anchor
            trackMenu.toggleFrom(anchor)
        }
        onPreviewRequested: function(seconds) { scene.appBridge.hoverPlaybackPreview(seconds) }
        onPreviewPresented: function(image, available) { scene.appBridge.playbackPreviewPresented(image, available) }
    }
    component TrackMenu: CaptionTracks {
        playbackGeneration: scene.captionState.generation ?? -1
        tracks: scene.captionState.subtitleTracks
        selectedIndex: scene.captionState.subtitleIndex
        onTrackRequested: function(index) { scene.selectCaption(index) }
    }
    // The video surface already owns click/tap and the transport owns keyboard
    // playback. Mirror its next action without introducing a second hit target.
    component PlaybackCue: Rectangle {
        required property Item transport
        required property real viewportHeight
        objectName: transport.controlPrefix + "CenterCue"
        anchors.centerIn: parent
        width: Math.round(Math.min(76, Math.max(40, viewportHeight * .115)))
        height: width
        radius: width / 2
        color: "#a6100e17"
        border.color: "#48ffffff"
        border.width: 1
        Accessible.ignored: true
        visible: opacity > 0 && transport.presentationAvailable
        opacity: transport.showCenterAction ? 1 : 0
        Behavior on opacity {
            NumberAnimation { duration: motion.fade; easing.type: Easing.OutCubic }
        }
        SceneIcon {
            anchors.centerIn: parent
            width: Math.round(parent.width * .50)
            height: width
            tone: "white"
            name: scene.playbackAction.icon
            prominent: true
        }
    }
    component PlayerCaptions: Text {
        required property Item transport
        required property real viewportHeight
        property real letterboxOffset: 0
        property real clearance: transport.controlsShown ? transport.height + 6 :
            Math.max(14, Math.round(viewportHeight * 0.045))
        Behavior on clearance {
            enabled: visible
            NumberAnimation { duration: motion.fade; easing.type: Easing.OutCubic }
        }
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: letterboxOffset + clearance
        width: Math.max(1, transport.width - 32)
        height: Math.max(1, viewportHeight - clearance - 8)
        text: [scene.captionText.original, scene.captionText.translation]
            .filter(function(value) { return value.length > 0 }).join("\n\n")
        textFormat: Text.PlainText
        visible: transport.presentationAvailable && !!text
        color: "white"
        style: Text.Outline
        styleColor: "#09090d"
        font.pixelSize: Math.min(34, Math.max(18, Math.round(width / 52)))
        font.weight: Font.Medium
        minimumPixelSize: 13
        fontSizeMode: Text.Fit
        wrapMode: Text.Wrap
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignBottom
        elide: Text.ElideRight
    }
    onCaptionsActiveChanged: captionTrackChanged()
    readonly property alias transcriptDialog: transcript
    onVisibleChanged: if (!visible && transcript.visible) transcript.close()
    TranscriptDialog {
        id: transcript
        session: scene.subtitleSession
        captions: scene.captionState
        timeLabel: mediaTime.stamp
        canSeek: !!scene.player && scene.player.seekable && scene.player.duration > 0
        onSeekRequested: function(seconds) { scene.seekTo(seconds) }
    }

    readonly property var activeVideoSurface: presentationMode === "embedded" ? videoSurface : presentationVideo
    readonly property string activeSurfaceName: activeVideoSurface.objectName
    readonly property var projection: appBridge.playerScene
    readonly property bool wide: width >= 1080
    // Sample Qt's displayed geometry after layout settles; directly binding
    // the stage ratio to contentRect creates a geometry dependency loop.
    property real displayedVideoAspect: 16 / 9
    readonly property real videoAspect: displayedVideoAspect
    function refreshDisplayedAspect() {
        const output = activeVideoSurface
        if (output.sourceRect.width <= 0 || output.sourceRect.height <= 0 ||
                output.contentRect.width <= 0 || output.contentRect.height <= 0) return
        const aspect = output.contentRect.width / output.contentRect.height
        if (isFinite(aspect) && aspect > 0 && Math.abs(displayedVideoAspect - aspect) > 0.0001)
            displayedVideoAspect = aspect
    }
    onActiveVideoSurfaceChanged: Qt.callLater(refreshDisplayedAspect)
    Connections {
        target: scene.activeVideoSurface
        function onContentRectChanged() { Qt.callLater(scene.refreshDisplayedAspect) }
        function onSourceRectChanged() { Qt.callLater(scene.refreshDisplayedAspect) }
    }
    Connections {
        target: scene.player
        ignoreUnknownSignals: true
        function onVideoOutputChanged() { scene.scheduleRetainedFrame() }
    }
    Connections {
        target: scene.player && scene.player.videoOutput ? scene.player.videoOutput.videoSink : null
        function onVideoFrameChanged() {
            scene.appBridge.retainPlaybackFrame(scene.player.videoOutput, scene.displayedOwner)
        }
    }
    readonly property real stageMaxHeight: Math.max(180, height - 145)
    readonly property real stageHeightLimit: stageMaxHeight
    readonly property real stageWidthLimit: stageHeightLimit * Math.max(16 / 9, videoAspect)
    function eligibleCards(rows) {
        const seen = {}
        return (rows || []).filter(function(row) {
            if (!row || !row.owner || row.owner === projection.owner || seen[row.owner]) return false
            seen[row.owner] = true
            return true
        })
    }
    readonly property var primaryRelated: eligibleCards(projection.upNext)
    readonly property var recentCards: eligibleCards(projection.recent)
    readonly property bool relatedFallback: primaryRelated.length === 0
    readonly property var relatedCards: relatedFallback ? recentCards : primaryRelated
    readonly property bool relatedLoading: projection.loading === true || !projection.owner
    // Keep the same two-column composition through every supported width.
    // The rail grows continuously; the primary frame receives the remainder.
    readonly property real preferredRelatedSideWidth: Math.min(360, Math.max(270, viewport.availableWidth * 0.27))
    readonly property bool hasRelatedSide: true
    readonly property real relatedSideWidth: preferredRelatedSideWidth
    signal closeRequested()
    signal volumeRequested(real value)
    signal editDetailsRequested(string owner)

    function clearVideoFrames() {
        videoSurface.clearOutput()
        presentationVideo.clearOutput()
    }
    function setPresentation(mode) {
        if (["embedded", "fullscreen", "floating"].indexOf(mode) < 0 ||
                (mode !== "embedded" && projection.kind !== "video"))
            return
        if (mode === presentationMode) return
        presentationMode = mode
        appBridge.recordPresentation(mode === "embedded" ? "returned" : mode)
    }
    function exitPresentation() {
        if (presentationMode === "fullscreen") {
            presentationMode = fullscreenReturnMode
            appBridge.recordPresentation(fullscreenReturnMode === "embedded" ? "returned" : "floating")
        } else setPresentation("embedded")
    }
    function handleTransitionShortcut(escapeOnly) {
        // During a Space transition this event arrives before Qt can give
        // the open menu first refusal. Preserve ordinary popup behavior.
        const menu = presentationCaptionMenu.visible ? presentationCaptionMenu :
            playerOptions.visible ? playerOptions : null
        if (menu) {
            if (escapeOnly) menu.close()
            return
        }
        if (presentationMode === "fullscreen") exitPresentation()
        else if (!escapeOnly && appBridge.playbackUrl.toString().length) setPresentation("fullscreen")
    }
    function scheduleNativeFullscreenExit() {
        const epoch = presentationEpoch
        const owner = displayedOwner
        // Defer until native setVisibility completes; bind to this owner/state.
        Qt.callLater(function() {
            if (scene.presentationEpoch === epoch && scene.displayedOwner === owner &&
                    scene.presentationMode === "fullscreen" &&
                    presentationWindow.visibility === Window.Windowed) {
                if (presentationWindow.pendingSpaceEntry) {
                    // A fast F during native exit made Qt report fullscreen
                    // before AppKit could accept it. Retry once after exit.
                    presentationWindow.pendingSpaceEntry = false
                    presentationWindow.showFullScreen()
                } else scene.exitPresentation()
            }
        })
    }
    function scheduleEmbeddedRetirement() {
        const epoch = presentationEpoch
        const owner = displayedOwner
        Qt.callLater(function() {
            if (scene.presentationEpoch === epoch && scene.displayedOwner === owner &&
                    scene.presentationMode === "embedded") {
                presentationWindow.hide()
                scene.appBridge.syncPresentationWindow(presentationWindow, scene)
            }
        })
    }
    function scheduleRetainedFrame() {
        const epoch = presentationEpoch
        const owner = displayedOwner
        const surface = player?.videoOutput
        if (!surface) return
        Qt.callLater(function() {
            if (scene.presentationEpoch === epoch && scene.displayedOwner === owner &&
                    scene.player?.videoOutput === surface)
                scene.appBridge.restorePlaybackFrame(surface, owner)
        })
    }
    function captionTrackChanged() {
        if (!player) return
        // Both text renderers share this player's clock; suppress Qt's single track.
        if (player.activeSubtitleTrack >= 0) player.activeSubtitleTrack = -1
        if (captionsActive && videoFill) {
            videoFill = false
            restoreFillAfterCaptions = true
            appBridge.recordPresentation("caption_fit_applied")
        } else if (!captionsActive && restoreFillAfterCaptions) {
            videoFill = true
            restoreFillAfterCaptions = false
            appBridge.recordPresentation("caption_fill_restored")
        }
    }
    function toggleOriginalCaptions() {
        if (subtitleSession) subtitleSession.toggleOriginal()
    }
    function selectCaption(index) {
        if (subtitleSession) subtitleSession.selectSubtitle(index)
    }
    function toggleFill() {
        if (!videoFill && captionsActive) {
            appBridge.recordPresentation("caption_fill_unavailable")
            return
        }
        videoFill = !videoFill
        if (!videoFill) restoreFillAfterCaptions = false
        appBridge.recordPresentation(videoFill ? "fill" : "fit")
    }
    function togglePlayback() {
        if (!player) return
        if (player.error !== MediaPlayer.NoError) retryRequested(player.generation)
        else if (player.playbackState === MediaPlayer.PlayingState) player.pause()
        else player.play()
    }
    function seekTo(seconds) {
        if (player) appBridge.manualPlaybackSeek(Math.max(0, Math.min(seconds, player.duration / 1000)))
    }
    function showOptions(anchor) { playerOptions.anchorItem = anchor; playerOptions.toggleFrom(anchor) }
    onPlayerChanged: {
        requestedCaptionTrack = -2
        restoreFillAfterCaptions = false
    }
    onPresentationModeChanged: {
        presentationEpoch += 1
        const leavingFullscreen = previousPresentationMode === "fullscreen"
        if (presentationMode === "fullscreen")
            fullscreenReturnMode = previousPresentationMode === "floating" ? "floating" : "embedded"
        fullscreenEntered = presentationMode === "fullscreen" && presentationWindow.visibility === Window.FullScreen
        previousPresentationMode = presentationMode
        playerOptions.close()
        captionsMenu.close()
        transcript.close()
        presentationCaptionMenu.close()
        changingPresentationWindow = true
        presentationWindow.pendingSpaceExit = false
        presentationWindow.pendingSpaceEntry = false
        if (presentationMode !== "embedded") presentationWindow.opacity = 1
        if (presentationMode === "fullscreen") {
            appBridge.syncPresentationWindow(presentationWindow, scene)
            if (fullscreenReturnMode === "embedded" && Qt.platform.pluginName === "cocoa")
                presentationWindow.alignWithStage()
            if (!fullscreenEntered) {
                presentationWindow.showFullScreen()
                if (Qt.platform.pluginName === "cocoa")
                    presentationWindow.pendingSpaceEntry = !appBridge.syncPresentationWindow(presentationWindow, scene)
            }
        } else {
            if (presentationMode === "floating")
                presentationWindow.naturalSizePending = !videoFill && !(leavingFullscreen && fullscreenReturnMode === "floating")
            presentationWindow.returnFromPresentation(leavingFullscreen)
        }
        changingPresentationWindow = false
        scheduleRetainedFrame()
    }
    onProjectionChanged: {
        const owner = projection.owner || ""
        if (owner !== displayedOwner) {
            displayedOwner = owner
            videoFill = false
            restoreFillAfterCaptions = false
            presentationWindow.naturalSizePending = true
            if (presentationMode === "fullscreen" && fullscreenEntered &&
                    presentationWindow.visibility === Window.Windowed)
                scheduleNativeFullscreenExit()
        }
        if (projection.kind !== "video" && presentationMode !== "embedded")
            presentationMode = "embedded"
    }

    Window {
        id: presentationWindow
        objectName: "watchPresentationWindow"
        visible: false
        width: 780
        height: 480
        minimumWidth: Math.ceil(presentationOverlay.minimumControlsWidth)
        minimumHeight: presentationOverlay.height + playerFrame.headerHeight +
            (scene.captionsActive ? 114 : 0)
        readonly property int integratedHeaderHeight: playerFrame.headerHeight
        property bool pendingSpaceExit: false
        property bool pendingSpaceEntry: false
        // A transient window and its owner can both be active. Only one
        // content item has keyboard focus. Accept an immediate Escape at the
        // origin while a new presentation is still waiting for that focus.
        property bool awaitingFocus: false
        Connections {
            target: presentationWindow.contentItem
            function onActiveFocusChanged() {
                if (!presentationWindow.contentItem.activeFocus) return
                presentationWindow.awaitingFocus = false
                if (presentationWindow.coversPopup) Qt.callLater(presentationWindow.raisePopupOwner)
            }
        }
        property int frameTop: 0
        // Popups live in the main window's overlay, below a separate pinned
        // window. Yield only where they intersect. A tooltip (no focus) or a
        // menu next to the video must not make the picture disappear.
        readonly property bool coversPopup: {
            if (scene.presentationMode !== "floating" || !visible || visibility === Window.Minimized)
                return false
            // Native sheets are outside the Qt overlay. Only the system
            // knows their final bounds, so defer to them until they close.
            if (scene.nativePanelOpen) return true
            const owner = scene.Window.window
            const overlay = scene.Overlay.overlay
            if (!owner || !overlay || !overlay.visible) return false
            const left = x - owner.x
            const top = y - owner.y
            const items = overlay.visibleChildren
            for (let i = 0; i < items.length; ++i) {
                const panel = items[i]
                if (panel.focus && panel.width > 0 && panel.height > 0 &&
                        left < panel.x + panel.width && left + width > panel.x &&
                        top - frameTop < panel.y + panel.height && top + height > panel.y)
                    return true
            }
            return false
        }
        onCoversPopupChanged: if (coversPopup) Qt.callLater(raisePopupOwner)
        function raisePopupOwner() {
            const owner = scene.Window.window
            if (!coversPopup || !owner) return
            if (scene.nativePanelOpen) { lower(); return }
            if (Qt.application.state !== Qt.ApplicationActive) return
            // Changing the level alone preserves the old front-to-back order.
            owner.raise()
            owner.requestActivate()
        }
        function returnFromPresentation(leavingFullscreen) {
            if (pendingSpaceExit || visibility === Window.FullScreen || scene.presentationMode === "floating")
                showNormal()
            // During entry, AppKit can refuse showNormal() even though Qt
            // immediately says Windowed. Keep drawing until the late entry
            // signal, then ask again on the next turn of the event loop.
            const stillFullscreen = scene.appBridge.syncPresentationWindow(presentationWindow, scene)
            pendingSpaceExit = leavingFullscreen && stillFullscreen
            if (pendingSpaceExit) return
            if (scene.presentationMode === "embedded") {
                // AppKit captured the outgoing video in showNormal(). It can
                // order this window back in briefly after Qt has hidden it.
                if (leavingFullscreen && Qt.platform.pluginName === "cocoa") opacity = 0
                hide()
                scene.scheduleEmbeddedRetirement()
            } else Qt.callLater(applyNaturalInitialSize)
        }
        function finishSpaceExit() {
            if (pendingSpaceExit && scene.presentationMode !== "fullscreen")
                returnFromPresentation(true)
        }
        function alignWithStage() {
            // The Space animation returns to the window's pre-fullscreen frame.
            if (visible || !stageViewport.visible || stageViewport.width < 1 || stageViewport.height < 1) return
            const center = stageViewport.mapToGlobal(stageViewport.width / 2, stageViewport.height / 2)
            width = Math.max(minimumWidth, Math.round(stageViewport.width))
            height = Math.max(minimumHeight, Math.round(stageViewport.height))
            x = Math.round(center.x - width / 2)
            y = Math.round(center.y - height / 2)
        }
        function enforceMinimumSize() {
            if (width < minimumWidth) width = minimumWidth
            if (height < minimumHeight) height = minimumHeight
        }
        onWidthChanged: Qt.callLater(enforceMinimumSize)
        onHeightChanged: Qt.callLater(enforceMinimumSize)
        onMinimumWidthChanged: Qt.callLater(enforceMinimumSize)
        onMinimumHeightChanged: Qt.callLater(enforceMinimumSize)
        property bool naturalSizePending: true
        property bool naturalSizeLimited: false
        readonly property real displayedAspect: {
            const rect = presentationVideo.contentRect
            return presentationVideo.sourceRect.width > 0 && rect.width > 0 && rect.height > 0
                ? rect.width / rect.height : 16 / 9
        }
        function applyNaturalInitialSize() { naturalSizeTimer.restart() }
        Timer {
            id: naturalSizeTimer
            interval: 16
            onTriggered: presentationWindow.settleNaturalInitialSize()
        }
        function settleNaturalInitialSize() {
            if (!visible || pendingSpaceExit || scene.presentationMode !== "floating" || scene.videoFill ||
                    !naturalSizePending || presentationVideo.sourceRect.width <= 0) return
            naturalSizePending = false
            const geometry = scene.appBridge.initialPlayerGeometry(presentationWindow, displayedAspect)
            if (geometry.width > 0 && geometry.height > 0) {
                frameTop = geometry.frameTop || 0
                naturalSizeLimited = geometry.overflow
                width = geometry.width
                height = geometry.height
                x = geometry.x
                y = geometry.y
            } else {
                const naturalWidth = Math.max(minimumWidth, minimumHeight * displayedAspect, width)
                width = Math.round(naturalWidth)
                height = Math.round(naturalWidth / displayedAspect)
            }
        }
        onVisibleChanged: {
            awaitingFocus = visible && !contentItem.activeFocus
            if (visible && !pendingSpaceExit && !scene.changingPresentationWindow && scene.presentationMode === "embedded")
                scene.scheduleEmbeddedRetirement()
        }
        Connections {
            target: presentationWindow
            function onWindowStateChanged(state) {
                // Window state is delivered even when the close button has
                // already hidden this window and visibility cannot change.
                if (presentationWindow.pendingSpaceExit && (state & Qt.WindowFullScreen))
                    Qt.callLater(presentationWindow.finishSpaceExit)
            }
        }
        onVisibilityChanged: function(visibility) {
            if (pendingSpaceExit) return
            if (scene.presentationMode === "embedded") {
                if (visible && !scene.changingPresentationWindow) scene.scheduleEmbeddedRetirement()
                return
            }
            if (scene.presentationMode === "floating" && visibility === Window.FullScreen &&
                    !scene.changingPresentationWindow) {
                // The native green button entered fullscreen from a pop-out.
                scene.setPresentation("fullscreen")
                return
            }
            if (scene.presentationMode !== "fullscreen") return
            if (visibility === Window.FullScreen) scene.fullscreenEntered = true
            else if (visibility === Window.Windowed && scene.fullscreenEntered &&
                     !scene.changingPresentationWindow) {
                // A synchronous hide can be undone by the outer native call.
                scene.scheduleNativeFullscreenExit()
            }
        }
        color: "black"
        title: scene.projection.title || "VODForge Player"
        // Windows adds default decorations only for a bare Qt.Window. Adding
        // the on-top hint requires requesting the native controls explicitly.
        flags: Qt.Window | Qt.WindowTitleHint | Qt.WindowSystemMenuHint |
               Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint |
               Qt.WindowCloseButtonHint |
               (Qt.platform.os === "windows" ? Qt.FramelessWindowHint : 0) |
               (scene.presentationMode === "floating" && !coversPopup ? Qt.WindowStaysOnTopHint : 0)
        WindowsFrame { id: playerFrame; appWindow: presentationWindow }
        onClosing: scene.setPresentation("embedded")
        Shortcut {
            sequence: "Escape"
            autoRepeat: false
            enabled: presentationWindow.visible && (presentationWindow.contentItem.activeFocus ||
                (presentationWindow.awaitingFocus && !scene.Overlay.overlay.visible))
            onActivated: scene.exitPresentation()
        }
        VideoOutput {
            id: presentationVideo
            objectName: "watchPresentationVideoSurface"
            anchors.fill: parent
            anchors.topMargin: playerFrame.headerHeight
            fillMode: scene.videoFill ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
            endOfStreamPolicy: VideoOutput.KeepLastFrame
            onContentRectChanged: Qt.callLater(presentationWindow.applyNaturalInitialSize)
            Connections {
                target: presentationVideo.videoSink
                function onVideoFrameChanged() { Qt.callLater(presentationWindow.applyNaturalInitialSize) }
            }
            PlaybackCue {
                transport: presentationOverlay
                viewportHeight: presentationVideo.height
            }
            TapHandler {
                enabled: scene.presentationMode !== "embedded"
                onTapped: {
                    presentationWindow.contentItem.forceActiveFocus(Qt.MouseFocusReason)
                    scene.togglePlayback()
                }
            }
        }
        HoverHandler {
            id: presentationHover
            property point lastPosition: Qt.point(-1, -1)
            cursorShape: presentationOverlay.idle ? Qt.BlankCursor : undefined
            onHoveredChanged: if (hovered && presentationOverlay.fullscreen) presentationOverlay.reveal()
            onPointChanged: {
                // Qt also updates the hover point when video frames repaint.
                if (lastPosition.x === point.position.x && lastPosition.y === point.position.y) return
                lastPosition = point.position
                if (hovered && presentationOverlay.fullscreen) presentationOverlay.reveal()
            }
        }
        PlayerCaptions {
            objectName: "presentationCaptionText"
            transport: presentationOverlay
            viewportHeight: presentationWindow.height - playerFrame.headerHeight
        }
        PlaybackControls {
            id: presentationOverlay
            anchors.left: parent.left
            anchors.right: parent.right
            controlPrefix: "presentation"
            presentationAvailable: scene.presentationMode !== "embedded"
            allowShortcuts: presentationWindow.contentItem.activeFocus && !presentationWindow.pendingSpaceExit
            surfaceHovered: presentationHover.hovered
            trackMenu: presentationCaptionMenu
            fullscreen: scene.presentationMode === "fullscreen"
            floating: scene.presentationMode === "floating"
        }
        TrackMenu {
            id: presentationCaptionMenu
            objectName: "presentationCaptionsMenu"
            parent: presentationWindow.contentItem
        }
    }

    PageScrollView {
        id: viewport
        objectName: "playerViewport"
        anchors.fill: parent
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        Column {
            width: viewport.availableWidth
            spacing: 16

            RowLayout {
                width: parent.width
                height: Math.max(65, implicitHeight)
                spacing: 16
                StoneButton {
                    label: "← Back"
                    size: "inline"
                    Layout.preferredWidth: 72
                    onActivated: scene.closeRequested()
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 3
                    SelectableText {
                        objectName: "playerTitleText"
                        text: scene.projection.title || "Saved media"
                        color: theme.text
                        font.pixelSize: 25
                        font.bold: true
                        wrapMode: TextEdit.Wrap
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                    }
                    SelectableText {
                        text: (scene.projection.creator || "") + (scene.projection.category ? " · " + scene.projection.category : "")
                        color: theme.muted
                        font.pixelSize: 14
                        wrapMode: TextEdit.Wrap
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                    }
                }
                StoneButton {
                    objectName: "playerOpenPlaylist"
                    visible: !!scene.projection.playlistTitle
                    sceneIcon: "list"
                    label: scene.width < 995 ? "" : "Playlist"
                    accessibilityLabel: "Open saved playlist " + (scene.projection.playlistTitle || "")
                    size: "compact"
                    onActivated: scene.appBridge.openSavedPlaylist(scene.projection.owner)
                    LiquidToolTip { visible: parent.hovered; text: parent.accessibilityLabel }
                }
                StoneButton {
                    objectName: "playerOpenTranscript"
                    visible: !!scene.captionState.readable?.length && scene.presentationMode === "embedded"
                    label: "Transcript"
                    sceneIcon: "search"
                    size: "compact"
                    Layout.preferredWidth: 133
                    onActivated: transcript.open()
                }
                StoneButton {
                    label: "View in Library"
                    size: "inline"
                    Layout.preferredWidth: 150
                    onActivated: scene.appBridge.openWatchDetails(scene.projection.owner)
                }
            }

            RowLayout {
                // A tall source keeps its own aspect inside a wider transport.
                width: Math.min(parent.width, scene.stageWidthLimit + scene.relatedSideWidth + spacing)
                x: 0
                spacing: 24
                Column {
                    id: stageColumn
                    objectName: "playerStageColumn"
                    Layout.alignment: Qt.AlignTop
                    Layout.fillWidth: true
                    Layout.preferredWidth: Math.max(1, parent.width - scene.relatedSideWidth - parent.spacing)
                    Layout.minimumWidth: 0
                    spacing: 10

                    Item {
                        id: stageViewport
                        objectName: "playerStageViewport"
                        width: Math.min(parent.width, scene.stageWidthLimit)
                        height: Math.max(1, Math.min(scene.stageHeightLimit, width / Math.min(scene.videoAspect, 16 / 9)))
                        clip: true
                        layer.enabled: GraphicsInfo.api !== GraphicsInfo.Software
                        layer.effect: MultiEffect {
                            maskEnabled: true
                            maskSource: ShaderEffectSource {
                                sourceItem: Rectangle {
                                    width: stageViewport.width
                                    height: stageViewport.height
                                    radius: 11
                                    color: "white"
                                }
                            }
                        }
                        Rectangle { anchors.fill: parent; color: "#09090d" }
                        HoverHandler { id: embeddedHover }
                        MouseArea {
                            anchors.fill: parent
                            enabled: scene.presentationMode === "embedded"
                            onClicked: {
                                scene.Window.window.contentItem.forceActiveFocus(Qt.MouseFocusReason)
                                scene.togglePlayback()
                            }
                        }
                        Item {
                            id: mediaStage
                            objectName: "playerMediaStage"
                            x: (parent.width - width) / 2
                            y: (parent.height - height) / 2
                            height: Math.min(parent.height, parent.width / scene.videoAspect)
                            width: scene.videoAspect >= 16 / 9 || parent.width / scene.videoAspect <= parent.height
                                ? parent.width : parent.height * scene.videoAspect
                            // The picture can be narrower than the controls or shorter
                            // than the captions. Only the outer viewport clips them.
                            readonly property real letterbox: (height - parent.height) / 2
                            // AppKit can reveal the main window's last painted
                            // frame before Qt draws the return from fullscreen.
                            // Keep that frame in place under the moving video.
                            // A visit to Watch in a separate Space still offers
                            // the return button. Only one sink receives frames.
                            readonly property bool behindFullscreen: Qt.platform.pluginName === "cocoa" &&
                                scene.presentationMode === "fullscreen" && scene.fullscreenReturnMode === "embedded" &&
                                (scene.changingPresentationWindow || presentationWindow.contentItem.activeFocus) &&
                                videoSurface.sourceRect.width > 0
                            VideoOutput {
                                id: videoSurface
                                objectName: "watchVideoSurface"
                                visible: scene.presentationMode === "embedded" || mediaStage.behindFullscreen
                                endOfStreamPolicy: VideoOutput.KeepLastFrame
                                x: (parent.width - width) / 2
                                y: (parent.height - height) / 2
                                width: stageViewport.width
                                height: stageViewport.height
                                fillMode: scene.videoFill ? VideoOutput.PreserveAspectCrop : VideoOutput.PreserveAspectFit
                            }
                            PlaybackCue {
                                transport: embeddedOverlay
                                viewportHeight: stageViewport.height
                            }
                            PlayerCaptions {
                                objectName: "embeddedCaptionText"
                                transport: embeddedOverlay
                                viewportHeight: stageViewport.height
                                letterboxOffset: mediaStage.letterbox
                            }
                            Rectangle {
                                objectName: "inlinePlaybackElsewhere"
                                anchors.centerIn: parent
                                width: stageViewport.width
                                height: stageViewport.height
                                visible: scene.presentationMode !== "embedded" && !mediaStage.behindFullscreen
                                color: "#09090d"
                                ArtworkImage {
                                    anchors.fill: parent
                                    source: parent.visible ? (scene.projection.artwork || "") : ""
                                    cover: true
                                    inset: 0
                                    opacity: 0.54
                                }
                                StoneButton {
                                    objectName: "inlinePlaybackReturn"
                                    anchors.centerIn: parent
                                    width: Math.min(parent.width - 24, 240)
                                    height: 42
                                    label: scene.presentationMode === "fullscreen" && scene.fullscreenReturnMode === "embedded"
                                        ? "Exit fullscreen" : "Exit external player"
                                    accessibilityLabel: label + "; return playback to Watch"
                                    onActivated: scene.setPresentation("embedded")
                                }
                            }
                            PlaybackControls {
                                id: embeddedOverlay
                                presentationAvailable: scene.presentationMode === "embedded" && scene.visible
                                allowShortcuts: scene.allowShortcuts
                                width: stageViewport.width
                                x: (parent.width - width) / 2
                                anchors.bottomMargin: mediaStage.letterbox
                                surfaceHovered: embeddedHover.hovered
                                trackMenu: captionsMenu
                            }
                        }
                    }
                    Text {
                        width: parent.width
                        text: "This saved media could not be played. Check that the file is still available, then try again."
                        color: theme.muted
                        font.pixelSize: 14
                        visible: scene.player && scene.player.error !== MediaPlayer.NoError
                        wrapMode: Text.WordWrap
                    }
                }

                Column {
                    id: relatedSide
                    objectName: "playerRelatedSide"
                    visible: scene.hasRelatedSide
                    Layout.preferredWidth: scene.relatedSideWidth
                    Layout.minimumWidth: scene.relatedSideWidth
                    Layout.maximumWidth: scene.relatedSideWidth
                    Layout.alignment: Qt.AlignTop
                    spacing: 9
                    Text {
                        text: "MORE TO WATCH"
                        color: theme.muted
                        font.pixelSize: 12
                        font.bold: true
                    }
                    Column {
                        objectName: "playerRelatedEmptyState"
                        visible: scene.relatedCards.length === 0
                        width: parent.width
                        spacing: 10
                        Repeater {
                            objectName: "playerSidePlaceholderRepeater"
                            model: scene.relatedLoading ? 2 : 0
                            WatchPlaceholderCard {
                                width: relatedSide.width
                                height: width * 9 / 16 + 34
                            }
                        }
                        Text {
                            width: parent.width
                            text: scene.relatedLoading ? "Loading saved media…" : "Add something to watch"
                            color: theme.text
                            font.pixelSize: 16
                            font.bold: true
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            width: parent.width
                            text: scene.relatedLoading ? "Your local suggestions will appear here." : "Save another video in Forge to build your watch list."
                            color: theme.muted
                            font.pixelSize: 13
                            wrapMode: Text.WordWrap
                        }
                        StoneButton {
                            objectName: "playerRelatedAddMedia"
                            visible: !scene.relatedLoading
                            label: "Open Forge"
                            width: Math.min(160, parent.width)
                            onActivated: scene.appBridge.selectHome("Forge")
                        }
                    }
                    Repeater {
                        model: scene.relatedCards.slice(0, 4)
                        MediaCard {
                            id: relatedCard
                            required property var modelData
                            required property int index
                            objectName: "playerRelatedCard_" + index
                            width: relatedSide.width
                            height: 83
                            accessibilityLabel: "Play " + modelData.title
                            onActivated: scene.appBridge.playPlayerRelated(modelData.owner)
                            readonly property bool allowHints: scene.allowShortcuts && !viewport.contentItem.moving &&
                                !playerOptions.visible && !captionsMenu.visible
                            function observeRelated() {
                                if (visible && scene.visible && scene.projection.owner)
                                    scene.appBridge.recordRelatedShown(scene.projection.owner)
                            }
                            Component.onCompleted: Qt.callLater(observeRelated)
                            onVisibleChanged: Qt.callLater(observeRelated)

                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: relatedCard.artworkFaceInset
                                spacing: 9
                                Item {
                                    Layout.preferredWidth: Math.min(102, Math.round(relatedCard.width * 0.30))
                                    Layout.preferredHeight: Math.round(width * 9 / 16)
                                    ArtworkImage {
                                        anchors.fill: parent
                                        source: relatedCard.modelData.artwork || ""
                                        pending: source.toString().length === 0 &&
                                            scene.appBridge.sizedMediaArtworkState(relatedCard.modelData.owner, 244, 138) === "pending"
                                        inset: 0
                                    }
                                    Rectangle {
                                        anchors.centerIn: parent
                                        width: 27; height: width; radius: width / 2
                                        color: "#ba121019"
                                        opacity: (relatedCard.hovered && !details.hovered) || relatedCard.activeFocus ? 1 : 0
                                        Behavior on opacity { NumberAnimation { duration: motion.fade } }
                                        SceneIcon { anchors.centerIn: parent; width: 14; height: 14; name: "play"; tone: "white" }
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 4
                                    CardCaption {
                                        hintsEnabled: relatedCard.allowHints
                                        Layout.fillWidth: true; Layout.minimumWidth: 0
                                        text: relatedCard.modelData.title
                                        color: theme.text; font.pixelSize: 13; font.bold: true
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 2
                                    }
                                    CardCaption {
                                        hintsEnabled: relatedCard.allowHints
                                        Layout.fillWidth: true; Layout.minimumWidth: 0
                                        text: relatedCard.modelData.creator
                                        color: theme.muted; font.pixelSize: 12
                                    }
                                }
                                StoneButton {
                                    id: details
                                    objectName: "playerRelatedDetails_" + relatedCard.index
                                    Layout.preferredWidth: 36; Layout.preferredHeight: 36
                                    flat: true
                                    sceneIcon: "info"
                                    accessibilityLabel: "Details for " + relatedCard.modelData.title
                                    onActivated: scene.appBridge.detailsPlayerRelated(relatedCard.modelData.owner)
                                    LiquidToolTip {
                                        visible: details.hovered && !details.pressed && relatedCard.allowHints
                                        text: "View in Library"
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Column {
                objectName: "playerRecentRail"
                visible: scene.recentCards.length > 0
                width: parent.width
                spacing: 8
                Text { text: "RECENTLY ADDED"; color: theme.muted; font.pixelSize: 12; font.bold: true }
                ScrollView {
                    id: recentRail
                    width: parent.width
                    height: 164
                    clip: true
                    ScrollBar.vertical.policy: ScrollBar.AlwaysOff
                    ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                    RailWheelHandler {
                        horizontalView: recentRail
                        verticalView: viewport
                    }
                    Row {
                        spacing: 12
                        Repeater {
                            objectName: "playerRecentRepeater"
                            model: scene.recentCards.slice(0, 8)
                            PlayerThumbnailCard {
                                appBridge: scene.appBridge
                                hintsEnabled: scene.allowShortcuts && !viewport.contentItem.moving &&
                                    !recentRail.contentItem.moving && !playerOptions.visible && !captionsMenu.visible
                            }
                        }
                    }
                }
            }

            Column {
                objectName: "watchChapters"
                visible: scene.appBridge.playbackChapters.length > 0
                width: parent.width
                spacing: 8
                Row {
                    width: parent.width
                    Text { text: "CHAPTERS"; color: theme.muted; font.pixelSize: 12; font.bold: true; width: parent.width - 36 }
                    CopyButton {
                        objectName: "playerCopyChaptersButton"
                        appBridge: scene.appBridge; owner: scene.projection.owner || ""
                        accessibilityLabel: "Copy all chapter timestamps and titles"
                        copyAction: function(owner) { return scene.appBridge.copyPlayerChapters(owner) }
                    }
                }
                ScrollView {
                    id: chapterRail
                    objectName: "playerChapterRail"
                    width: parent.width
                    height: 104
                    clip: true
                    ScrollBar.vertical.policy: ScrollBar.AlwaysOff
                    ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                    RailWheelHandler { horizontalView: chapterRail; verticalView: viewport }
                    Row {
                        spacing: 12
                        Repeater {
                            model: scene.appBridge.playbackChapters
                            StoneField {
                                required property var modelData
                                required property int index
                                objectName: "playerChapterCard_" + index
                                width: Math.min(300, chapterRail.width)
                                height: 84
                                RowLayout {
                                    anchors.fill: parent; anchors.margins: 10; spacing: 10
                                    SelectableText {
                                        objectName: "playerChapterText_" + parent.parent.index
                                        text: mediaTime.stamp(modelData.start_time) +
                                            "  " + (modelData.title || "Untitled chapter")
                                        color: theme.text; font.pixelSize: 14
                                        Layout.fillWidth: true; Layout.minimumWidth: 0
                                        Layout.maximumHeight: 64
                                        clip: true
                                    }
                                    StoneButton {
                                        objectName: "playerChapterSeek_" + parent.parent.index
                                        label: "▶"; accessibilityLabel: "Seek to chapter " + (modelData.title || "Untitled chapter")
                                        size: "inline"; Layout.preferredWidth: 32
                                        onActivated: scene.appBridge.seekPlaybackChapter(parent.parent.index)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Column {
                width: parent.width
                spacing: 8
                Row {
                    width: parent.width
                    Text { text: "ABOUT THIS MEDIA"; color: theme.muted; font.pixelSize: 12; font.bold: true; width: parent.width - 36 }
                    StoneButton {
                        objectName: "playerCopyDescriptionButton"
                        label: "⧉"; accessibilityLabel: "Copy description"; size: "inline"
                        width: 32; height: 24
                        onActivated: scene.appBridge.copyLibraryText(scene.projection.owner, "description")
                    }
                }
                SelectableText {
                    objectName: "playerDescriptionText"
                    text: scene.projection.description || "No description saved for this media."
                    color: theme.text
                    width: parent.width
                    font.pixelSize: 14
                    wrapMode: Text.WordWrap
                }
            }
            Column {
                width: parent.width
                spacing: 8
                Row {
                    width: parent.width
                    Text { text: "YOUR DETAILS"; color: theme.muted; font.pixelSize: 12; font.bold: true; width: parent.width - 36 }
                    StoneButton {
                        objectName: "playerCopyTagsButton"
                        label: "⧉"; accessibilityLabel: "Copy tags"; size: "inline"
                        width: 32; height: 24
                        onActivated: scene.appBridge.copyLibraryText(scene.projection.owner, "tags")
                    }
                }
                Repeater {
                    model: [
                        {label: "Collection", value: scene.projection.category || ""},
                        {label: "Source tags", value: (scene.projection.sourceTags || []).join(", "), hint: "Read-only originals"},
                        {label: "Your tags", value: (scene.projection.userTags || []).join(", ")},
                        {label: "Your note", value: scene.projection.note || ""}
                    ]
                    Column {
                        required property var modelData
                        objectName: "playerPersonalGroup_" + modelData.label
                        visible: modelData.label !== "Collection" || modelData.value.length > 0
                        width: parent.width; spacing: 6
                        Rectangle { width: parent.width; height: 1; color: theme.border }
                        Text { text: modelData.label + (modelData.hint ? " · " + modelData.hint : ""); color: theme.muted; font.pixelSize: 12; font.bold: true }
                        SelectableText {
                            objectName: "playerPersonalValue_" + modelData.label
                            text: modelData.value || "None saved"
                            width: parent.width; color: modelData.value ? theme.text : theme.muted
                            font.pixelSize: 14
                        }
                        Item { width: 1; height: 6 }
                    }
                }
                StoneButton {
                    label: "Edit your details"
                    width: 165
                    height: 40
                    onActivated: scene.editDetailsRequested(scene.projection.owner)
                }
            }
            Row {
                width: parent.width
                spacing: 18
                Repeater {
                    model: [
                        { title: "SOURCE DETAILS", facts: scene.projection.source || [] },
                        { title: "OUTPUT DETAILS", facts: scene.projection.output || [] }
                    ]
                    Column {
                        required property var modelData
                        width: (parent.width - parent.spacing) / 2
                        spacing: 8
                        Text { text: modelData.title; color: theme.muted; font.pixelSize: 12; font.bold: true }
                        Repeater {
                            model: modelData.facts
                            RowLayout {
                                required property var modelData
                                width: parent.width
                                Text { text: modelData.label; color: theme.muted; font.pixelSize: 14; Layout.preferredWidth: 160 }
                                SelectableText { text: modelData.value; color: theme.text; font.pixelSize: 14; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true; Layout.minimumWidth: 0 }
                                StoneButton {
                                    visible: modelData.label === "Source URL" && !!modelData.value
                                    label: "⧉"
                                    accessibilityLabel: "Copy source URL"
                                    size: "inline"
                                    Layout.preferredWidth: visible ? 34 : 0
                                    Layout.preferredHeight: 30
                                    onActivated: scene.appBridge.copyPlayerSourceUrl(scene.projection.owner)
                                }
                            }
                        }
                    }
                }
            }
            Item { width: 1; height: 14 }
        }
    }
    TrackMenu {
        id: captionsMenu
        objectName: "playerCaptionsMenu"
        parent: scene
        scrollViewport: viewport
    }
    AnchoredPopup {
        id: playerOptions
        property bool showFitReason: false
        onAboutToShow: showFitReason = false
        objectName: "playerOptionsMenu"
        parent: scene.presentationMode === "embedded" ? scene : presentationWindow.contentItem
        scrollViewport: scene.presentationMode === "embedded" ? viewport : null
        preferAbove: true
        alignRight: true
        width: 244
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            StoneButton {
                objectName: "playerFitButton"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Fit entire video"
                selected: !scene.videoFill
                onActivated: { if (scene.videoFill) scene.toggleFill(); playerOptions.close() }
            }
            StoneButton {
                objectName: "playerFillButton"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Fill frame (crop)"
                selected: scene.videoFill
                enabled: !scene.player || scene.player.activeSubtitleTrack < 0
                onActivated: {
                    if (!scene.videoFill) scene.toggleFill()
                    if (scene.captionsActive) playerOptions.showFitReason = true
                    else playerOptions.close()
                }
            }
            Text {
                objectName: "playerFitExplanation"
                visible: playerOptions.showFitReason && scene.captionsActive
                width: parent.width
                padding: 5
                text: "Turn off captions and subtitles to crop the video."
                font.pixelSize: 13
                color: theme.text
                wrapMode: Text.WordWrap
            }
        }
    }
}
