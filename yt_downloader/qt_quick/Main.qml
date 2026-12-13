import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtMultimedia

Window {
    id: window
    RunStatusTone { id: runStatusTone }
    readonly property string playlistScope: bridge && !bridge.batchLoaded && !bridge.composerResume ?
            bridge.playlistScope(urlInput.text) : ""
    readonly property bool reviewWholeList: playlistScope === "list" ||
            (playlistScope === "video" && !bridge.downloadOptions.single_video_only)

    readonly property bool hasLink: urlInput.text.trim().length > 0
    readonly property bool pasteReady: !hasLink && !bridge.composerResume && !bridge.batchLoaded
    readonly property string sourceProblem: hasLink && !bridge.batchLoaded && !bridge.composerResume ?
        bridge.sourceProblem(urlInput.text) : ""
    readonly property bool forgeIdle: !selectedForgeRun.kind
    readonly property bool savedSelection: selectedForgeRun.kind === "completed"
    readonly property bool forgeShowsActivity: ["active", "queued", "terminal"].indexOf(selectedForgeRun.kind) >= 0
    readonly property string outputSummary: bridge.composerResume ? (bridge.pausedOutput.label || "") :
        outputFormat === "MP3" ? "MP3  ·  " + bridge.mp3Values.mp3_quality :
        outputFormat === "Original audio" ? "Original audio  ·  No conversion" :
        (window.width >= 920 ? "MP4  ·  " : "") + bridge.exportModeLabel + "  ·  Up to " + (bridge.quality.indexOf("4K") >= 0 ? "4K" : bridge.quality.split(" ")[0])

    function submitComposer() {
        if (pasteReady) {
            const link = bridge.pasteLink()
            if (link) urlInput.text = link
            urlInput.forceActiveFocus()
        } else if (sourceProblem) {
            urlInput.forceActiveFocus()
            bridge.operationFeedback(sourceProblem)
        } else if (reviewWholeList) playlistPicker.review(true)
        else if (playlistScope === "video") bridge.submitThisVideo(urlInput.text, window.outputFormat)
        else bridge.submit(urlInput.text, window.outputFormat)
    }

    readonly property bool menuNavigationAllowed: !playerScene.transcriptDialog.visible && !playlistPicker.visible && !fileReviewDialog.visible && !analyticsPopup.visible && !editorialPopup.visible &&
            !noticePopup.visible && !helpMenu.visible && !supportPopup.visible && !supportReasonMenu.visible &&
            !supportDiagnostics.visible && !failureReportPopup.visible && !libraryItemPopup.visible &&
            !fileActionPopup.visible && !libraryRemovalPopup.visible &&
            !collectionPopup.visible && !collectionTargetPopup.visible &&
            !annotationPopup.visible && !settingsPopup.visible &&
            !updatePopup.visible && !accessPopup.visible &&
            !localConversionPopup.visible && !localProfilePopup.visible &&
            !formatMenu.visible && !optionsMenu.visible && !mp3ChoiceMenu.visible && !outputDetailsPopup.visible &&
            !settingsQualityMenu.visible && !settingsOutputModeMenu.visible && !translatedSubtitleMenu.visible &&
            !(outputFolderDialog && outputFolderDialog.visible) && !urlListDialog.visible
    // Native panels use the application's standard editing menu selectors.
    Loader {
        // A native macOS menu has no in-window visual allocation.
        width: 0
        height: 0
        active: Qt.platform.os === "osx"
        sourceComponent: Component {
            ApplicationMenuBar {
                appWindow: window
                controller: bridge
                navigationAllowed: window.menuNavigationAllowed
                onOutputFolderRequested: window.openOutputFolderDialog()
                onUrlListRequested: urlListDialog.open()
                onSettingsRequested: settingsPopup.open()
            }
        }
    }

    visible: false
    width: 1100
    height: 740
    x: 30
    y: 30
    minimumWidth: 820
    // Reserve the activity dial and deck heading at the smallest dashboard size.
    minimumHeight: 584 + mainFrame.headerHeight
    title: "VODForge"
    flags: Qt.platform.os === "windows" ? Qt.Window | Qt.WindowSystemMenuHint |
           Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint |
           Qt.WindowCloseButtonHint | Qt.FramelessWindowHint :
           Qt.platform.os === "osx" ? Qt.Window | Qt.ExpandedClientAreaHint |
               Qt.NoTitleBarBackgroundHint : Qt.Window
    // Cocoa reapplies the Qt flags on fullscreen entry AND exit. Keep header
    // integration here rather than only in the startup AppKit style mutation.
    // Qt retains normal geometry; retain maximized state separately so exiting
    // fullscreen does not turn a previously maximized window into a normal one.
    property int applicationRestoreVisibility: Window.Windowed
    onVisibilityChanged: function(visibility) {
        if (visibility === Window.Windowed || visibility === Window.Maximized)
            applicationRestoreVisibility = visibility
    }
    function restoreApplicationWindow() {
        if (applicationRestoreVisibility === Window.Maximized) showMaximized()
        else showNormal()
    }
    function toggleApplicationFullscreen() {
        if (visibility === Window.FullScreen) restoreApplicationWindow()
        else showFullScreen()
    }
    Shortcut {
        objectName: "mainFullscreenToggle"
        sequence: "F11"
        context: Qt.WindowShortcut
        enabled: Qt.platform.os === "windows"
        onActivated: window.toggleApplicationFullscreen()
    }
    Shortcut {
        objectName: "mainFullscreenEscape"
        sequence: "Escape"
        context: Qt.WindowShortcut
        enabled: window.visibility === Window.FullScreen && window.menuNavigationAllowed
        onActivated: window.restoreApplicationWindow()
    }
    WindowsFrame { id: mainFrame; appWindow: window }
    readonly property real integratedHeaderHeight: nativeToolbarActive ? nativeToolbar.toolbarHeight
                                                                      : focusHeader.y + focusHeader.height
    color: Qt.platform.os === "osx" ? "transparent" : theme.bg
    // macOS default: the header is real AppKit toolbar items (mac_toolbar_header.py).
    // AppKit draws and moves them; this scene keeps every action and state.
    property var nativeToolbar: null
    readonly property bool nativeToolbarActive: nativeToolbar !== null
    property real backgroundOpacity: 1.0
    readonly property color glassSurfaceColor: theme.bg
    readonly property real glassControlOpacity: backgroundOpacity < 1.0 ? 0.64 : 1.0
    // Qt's folder helper retains its directory after the first show. A new
    // public dialog instance applies the current destination on every opening.
    readonly property var outputFolderDialog: outputFolderDialogLoader.item
    // Enabled only by the existing isolated, bounded native QA trace.
    property bool pickerTimelineEnabled: false
    signal pickerTimelinePhase(int phase)
    function tracePickerPhase(phase) {
        if (pickerTimelineEnabled) pickerTimelinePhase(phase)
    }
    // Defer the native folder panel while the fullscreen menu bar moves.
    property bool outputFolderOpenPending: false
    Timer {
        id: pickerOpenDeadline
        interval: 1000
        onTriggered: { window.tracePickerPhase(9); window.completePendingOutputFolderOpen() }
    }
    // AppKit toolbar header: no packet stream, so sample AppKit's chrome while
    // waiting. A modal panel opened while the menu bar moves stalls its slide.
    property var pickerChromeLast: null
    property real pickerChromeChangedAt: 0
    function pickerChromeBusy(c) { return c.fullscreen && (c.transition !== 0 || c.revealed > 0.5) }
    Timer {
        id: pickerChromePoll
        interval: 16
        repeat: true
        onTriggered: {
            if (!window.outputFolderOpenPending || !window.nativeToolbar) { stop(); return }
            const c = window.nativeToolbar.chromeState()
            const last = window.pickerChromeLast
            if (!last || last.transition !== c.transition || Math.abs(last.revealed - c.revealed) > 0.25 ||
                    Math.abs(last.x - c.x) > 0.25)
                window.pickerChromeChangedAt = Date.now()
            window.pickerChromeLast = c
            if (!window.pickerChromeBusy(c) && Date.now() - window.pickerChromeChangedAt >= 80) {
                stop()
                window.tracePickerPhase(8)
                window.completePendingOutputFolderOpen()
            }
        }
    }
    function completePendingOutputFolderOpen() {
        if (!outputFolderOpenPending) return
        outputFolderOpenPending = false
        pickerOpenDeadline.stop()
        pickerChromePoll.stop()
        presentOutputFolderDialog()
    }
    function openOutputFolderDialog() {
        if (outputFolderOpenPending || (outputFolderDialog && outputFolderDialog.visible)) return
        if (nativeToolbar) {
            const chrome = nativeToolbar.chromeState()
            if (pickerChromeBusy(chrome)) {
                outputFolderOpenPending = true
                pickerChromeLast = chrome
                pickerChromeChangedAt = Date.now()
                tracePickerPhase(7)
                pickerOpenDeadline.restart()
                pickerChromePoll.start()
                return
            }
            presentOutputFolderDialog()
            return
        }
        presentOutputFolderDialog()
    }
    function presentOutputFolderDialog() {
        if (outputFolderDialog && outputFolderDialog.visible) return
        tracePickerPhase(0) // request / before destruction
        outputFolderDialogLoader.active = false
        tracePickerPhase(1) // destruction returned / before construction
        outputFolderDialogLoader.active = true
        tracePickerPhase(2) // construction returned
        outputFolderDialog.currentFolder = bridge.outputFolderUrl
        tracePickerPhase(3) // folder assignment returned / before native open
        outputFolderDialog.open()
        tracePickerPhase(4) // native open returned
    }
    // Another dialog keeps the screen until it closes; the update waits for it.
    readonly property var updateOfferBlockers: [editorialPopup, outputDetailsPopup,
        playerScene.transcriptDialog,
        noticePopup, supportPopup, supportDiagnostics, failureReportPopup, analyticsPopup,
        outputFolderRecoveryPopup, youtubeAccessRecoveryPopup, missingMediaPopup, relinkPopup, fileActionPopup,
        libraryRemovalPopup, collectionPopup, collectionTargetPopup, annotationPopup,
        settingsPopup, accessPopup, localConversionPopup]
    property bool updateOfferPending: false
    function offerUpdate() {
        if (updatePopup.visible) { updateOfferPending = false; return }
        if (!(bridge.updateAvailable || bridge.updateManualAvailable || bridge.updateRecovery)) { updateOfferPending = false; return }
        for (const blocker of updateOfferBlockers) {
            if (blocker && blocker.visible) { updateOfferPending = true; return }
        }
        updateOfferPending = false
        updatePopup.open()
    }
    Timer {
        // Re-check after a blocking dialog closes; stops once the offer is shown.
        interval: 400; repeat: true
        running: window.updateOfferPending
        onTriggered: window.offerUpdate()
    }
    function closeDownloadSettings() {
        optionsMenu.close()
        settingsPopup.close()
    }
    property real playerVolume: 0.8
    readonly property var currentEditingItem: activeFocusItem
    readonly property bool editingText: currentEditingItem instanceof TextInput ||
                                       currentEditingItem instanceof TextEdit
    function retireHiddenSceneFocus() {
        const item = window.activeFocusItem
        // A route can hide an editor without Qt releasing its keyboard focus.
        // Retire only that hidden owner; shared visible editors/popups keep focus.
        if (item && !item.visible) {
            // Clear hidden focus scopes too: focusing the window otherwise
            // restores their remembered child after the editor is retired.
            let owner = item
            while (owner && !owner.visible) {
                owner.focus = false
                owner = owner.parent
            }
            window.contentItem.forceActiveFocus(Qt.OtherFocusReason)
        }
    }
    property string pendingRelinkOwner: ""
    property string missingAction: ""
    property var mediaPlayer: playerLoader.item
    // Browsing changes the main page. An explicit pop-out keeps the only
    // live video surface until the viewer docks it again. Details can also
    // leave Watch temporarily without changing the Back destination.
    property bool browseWhilePlaying: false
    readonly property bool miniPlayerActive: playerScene.presentationMode === "embedded" &&
        (browseWhilePlaying || (bridge.selection !== "Watch" && bridge.playbackUrl.toString().length > 0))
    property int miniPlayerCorner: 3
    function expandMiniPlayer() {
        browseWhilePlaying = false
        bridge.select("Watch")
    }
    readonly property var selectedForgeRun: bridge.forgeSelection
    readonly property var libraryCategories: bridge.libraryCategories
    // Pending choices refresh live; selected-run facts retain their job snapshot.
    // Read once here for both the full and compact details.
    readonly property var forgeSelectedFacts: (bridge.outputFormat, bridge.exportMode, bridge.quality,
                                               bridge.outputPath, bridge.downloadOptions, bridge.nvencAvailable,
                                               bridge.manualValues, bridge.mp3Values, bridge.cookieSource,
                                               bridge.cookieBrowser, bridge.extraTags, bridge.batchSummary,
                                               bridge.forgeSelectedFacts)
    readonly property string selectedForgeToneStatus:
        window.showingForgePreview && bridge.forgePreview.phase === "failed" ?
            "Failed" : (window.selectedForgeRun.status || "")
    readonly property bool showingForgePreview: selectedForgeRun.kind === "preview"
    readonly property var previewFacts: showingForgePreview && bridge.forgePreview.canStart ?
            bridge.previewMedia(bridge.quality, bridge.exportMode) : ({})
    readonly property string forgeDisplayType: selectedForgeRun.type || window.outputFormat
    readonly property bool playerSurfaceBound: mediaPlayer && mediaPlayer.videoOutput === playerScene.activeVideoSurface
    property int pendingPlaybackGeneration: -1
    // The shared diagnostics owner receives only these bounded scene counts.
    // Source URLs stay inside QML and are never sent to telemetry.
    property var presentationDiagnosticSnapshot: ({})
    function refreshPresentationDiagnosticSnapshot() {
        const counts = {
            artworkExpected: 0, artworkDisplayed: 0, artworkUnavailable: 0,
            pending: 0, artworkPending: 0, missing: 0, missingRoles: [], rendered: 0,
            visible: window.visible, eligible: bridge.savedCount, matching: 0
        }
        const projection = bridge.selection === "Library"
            ? libraryBrowseScene.projection
            : bridge.selection === "Watch" ? watchBrowseScene.projection : ({})
        counts.matching = (projection.media || projection.videos || []).length
            + (projection.groups || []).length
        const repeaters = {
            libraryGroupRepeater: true, libraryMediaRepeater: true,
            libraryFolderList: true, watchGroupRepeater: true,
            watchMediaRepeater: true
        }
        function inspect(item) {
            if (!item || !item.visible) return
            const name = String(item.objectName || "")
            if (repeaters[name] && typeof item.count === "number")
                counts.rendered += item.count
            if (typeof item.source !== "undefined"
                    && typeof item.status !== "undefined"
                    && (typeof item.paintedWidth !== "undefined" || item.presentationRole === "control")
                    && item.width > 0 && item.height > 0) {
                const source = String(item.source || "")
                if (source.length > 0) {
                    const role = item.presentationRole ||
                        (source.indexOf("image://vodforge/") === 0
                            ? (source.indexOf("/backdrop/") >= 0 ? "surface" : "control")
                            : source.indexOf(assetUrl) === 0 ? "surface" : "artwork")
                    if (role === "artwork") counts.artworkExpected++
                    if (item.status === Image.Ready) {
                        if (role === "artwork" && item.presentationPaintedReady !== false)
                            counts.artworkDisplayed++
                    } else if (item.status === Image.Error) {
                        counts.missing++
                        counts.missingRoles.push(role)
                        if (role === "artwork") counts.artworkUnavailable++
                    } else if (item.status === Image.Loading) {
                        counts.pending++
                        if (role === "artwork") counts.artworkPending++
                    }
                }
            }
            const children = item.children || []
            for (let index = 0; index < children.length; index++)
                inspect(children[index])
        }
        inspect(window.contentItem)
        presentationDiagnosticSnapshot = counts
    }
    property bool closePending: false
    function finishPendingClose() {
        if (closePending && !bridge.running && !bridge.localRunning && !bridge.libraryFileRunning)
            Qt.callLater(window.close)
    }
    // Closing pauses queued downloads (VODForge never restarts waiting work by
    // itself), so say so before it happens instead of after the next launch.
    property bool closeConfirmed: false
    function closeWarning() {
        const waiting = bridge.waitingCount
        const running = bridge.running
        if (!running && waiting === 0) return ""
        const many = waiting === 1 ? "1 download is" : waiting + " downloads are"
        const state = running && waiting ? "A download is running and " + many + " waiting."
            : running ? "A download is running."
            : many.charAt(0).toUpperCase() + many.slice(1) + " waiting."
        const what = running && waiting ? "they are all" : running || waiting === 1 ? "it is" : "they are"
        const resume = running + waiting > 1 ? "Resume all" : "Resume"
        return state + " If you close VODForge now, " + what + " paused" +
               (running ? ", and the running download may need to start over" : "") +
               ". Next time, choose " + resume + " to continue."
    }
    onClosing: function(close) {
        if (!closeConfirmed && !closePending) {
            const warning = closeWarning()
            if (warning) {
                close.accepted = false
                closeConfirmPopup.message = warning
                closeConfirmPopup.open()
                return
            }
        }
        if (bridge.running || bridge.localRunning || bridge.libraryFileRunning) {
            closePending = true
            bridge.beginShutdown()
            close.accepted = false
        }
    }

    Component {
        id: mediaPlayerComponent
        MediaPlayer {
            objectName: "watchMediaPlayer"
            property int generation: 0
            audioOutput: AudioOutput { volume: window.playerVolume }
            videoOutput: window.miniPlayerActive ? miniVideoSurface : playerScene.activeVideoSurface
            function reportProgress() {
                var status = "Ready"
                if (error !== MediaPlayer.NoError) status = "Failed"
                else if (mediaStatus === MediaPlayer.EndOfMedia) status = "Ended"
                else if (playbackState === MediaPlayer.PlayingState) status = "Playing"
                else if (playbackState === MediaPlayer.PausedState) status = "Paused"
                bridge.observePlayback(position / 1000, duration / 1000, status, generation, error)
            }
            onPositionChanged: reportProgress()
            onDurationChanged: reportProgress()
            onPlaybackStateChanged: reportProgress()
            onMediaStatusChanged: reportProgress()
            onErrorChanged: reportProgress()
            onActiveSubtitleTrackChanged: playerScene.captionTrackChanged()
        }
    }
    Loader {
        id: playerLoader
        sourceComponent: mediaPlayerComponent
        onLoaded: {
            if (window.pendingPlaybackGeneration < 0) return
            item.generation = window.pendingPlaybackGeneration
            window.pendingPlaybackGeneration = -1
            item.source = bridge.playbackUrl
            item.play()
        }
    }
    Connections {
        target: bridge
        function onRunningChanged() { window.finishPendingClose() }
        function onLocalChanged() { window.finishPendingClose() }
        function onFileActionChanged() { window.finishPendingClose() }
        function onSelectionChanged() {
            // Visibility bindings must settle before testing the outgoing owner.
            Qt.callLater(window.retireHiddenSceneFocus)
        }
        function onOperationFeedback(message) {
            operationNotice.message = message
            operationNotice.open()
            operationNoticeTimer.restart()
        }
        function onOutputFolderRecoveryRequested(message) {
            outputFolderRecoveryPopup.message = message
            outputFolderRecoveryPopup.open()
        }
        function onYoutubeAccessRecoveryRequested(details) {
            youtubeAccessRecoveryPopup.details = details
            youtubeAccessRecoveryPopup.open()
        }
        function onAnalyticsPromptRequested() { analyticsPopup.open() }
        function onFailureReportRequested(title) {
            failureReportPopup.failedTitle = title
            failureReportPopup.open()
        }
        function onUpdateOfferRequested() { window.offerUpdate() }
        function onSupportRequested() {
            supportPopup.reason = "Select one…"
            supportPopup.stars = 0
            supportPopup.reply = false
            supportPopup.includeDiagnostics = false
            supportPopup.includeVideoUrl = false
            supportPopup.includeOutputFolder = false
            supportMessage.text = ""
            supportEmail.text = ""
            supportName.text = ""
            supportPopup.open()
            const kind = bridge.supportKind
            Qt.callLater(function() { if (supportPopup.visible && bridge.supportKind === kind) bridge.helpPanelShown(kind) })
        }
        function onEditorialRequested() {
            editorialPopup.open()
            Qt.callLater(function() { if (editorialPopup.visible) bridge.helpPanelShown("editorial") })
        }
        function onNoticeRequested() { if (!updatePopup.visible) noticePopup.open(); else bridge.dismissNotice(false) }
        function onFileActionRequested() { fileActionPopup.open() }
        function onLibraryRemovalRequested() { libraryRemovalPopup.open() }
        function onSourceAccepted() {
            urlInput.text = ""
            operationNoticeTimer.stop()
            operationNotice.close()
        }
        function onSourcePrepared(url) { urlInput.text = url }
        function onMissingMediaRequested() { missingMediaPopup.open() }
        function onFileRelinkRequested(owner) {
            window.pendingRelinkOwner = owner
            relinkFileDialog.open()
        }
        function onPlaybackRequested(generation) {
            // Retire the old provider object before a queued item opens. Any
            // late signal carries the old generation and cannot advance it.
            window.pendingPlaybackGeneration = generation
            window.browseWhilePlaying = false
            playerLoader.sourceComponent = null
            playerScene.clearVideoFrames()
            miniVideoSurface.clearOutput()
            playerLoader.sourceComponent = mediaPlayerComponent
        }
        function onPlaybackUrlChanged() {
            if (bridge.playbackUrl.toString().length > 0) return
            window.browseWhilePlaying = false
            window.pendingPlaybackGeneration = -1
            if (window.mediaPlayer) window.mediaPlayer.stop()
            playerLoader.sourceComponent = null
            playerScene.clearVideoFrames()
            miniVideoSurface.clearOutput()
        }
        function onPlaybackSeekRequested(position) {
            if (window.mediaPlayer) mediaPlayer.setPosition(position * 1000)
        }
    }
    FileReviewDialog {
        id: fileReviewDialog
        onLocationsRequested: relinkPopup.open()
    }
    RelinkDialog { id: relinkPopup }
    PlaylistPicker {
        id: playlistPicker
        onReportRequested: function(source) { fileReviewDialog.reviewPlaylist(source) }
        sourceLink: urlInput.text
        outputFormat: window.outputFormat
    }
    EditorialPopup {
        id: editorialPopup
        parent: window.contentItem
        slides: bridge.editorialSlides
        reducedMotion: bridge.reducedMotion
        heading: bridge.editorialHeading
        finishLabel: bridge.editorialFinishLabel
        releaseShowcase: bridge.releaseShowcase
        compactWelcome: bridge.compactWelcome
        onAcknowledged: function(tryIt) {
            const readyToPaste = bridge.compactWelcome && editorialPopup.completed
            bridge.dismissEditorial(tryIt)
            if (tryIt) settingsPopup.open()
            if (readyToPaste) Qt.callLater(function() {
                if (editorialPopup.visible || !window.menuNavigationAllowed) return
                window.activateHome("Forge")
                urlInput.forceActiveFocus()
            })
        }
    }
    StonePopup {
        id: outputDetailsPopup
        objectName: "forgeOutputDetailsPopup"
        parent: window.contentItem
        width: Math.min(650, window.width - 56)
        topMargin: modalTopMargin(32)
        bottomMargin: 32
        height: Math.min(window.height - topMargin - bottomMargin, 530, Math.max(280, selectedDetails.implicitHeight + 124))
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        padding: 24
        modal: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: detailsViewport.contentItem.contentY = 0
        ColumnLayout {
            anchors.fill: parent
            spacing: 14
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: window.savedSelection ? "File details" : "Output details"
                    color: theme.text
                    font.pixelSize: 23
                    font.bold: true
                    Layout.fillWidth: true
                }
                StoneButton {
                    label: "Done"
                    objectName: "forgeCloseOutputDetails"
                    Layout.preferredWidth: 88
                    onActivated: outputDetailsPopup.close()
                }
            }
            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }
            PageScrollView {
                id: detailsViewport
                objectName: "forgeOutputDetailsScroll"
                Layout.fillWidth: true
                Layout.fillHeight: true
                implicitHeight: 0
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ForgeSourceDetails {
                    id: selectedDetails
                    width: Math.max(0, detailsViewport.availableWidth - 14)
                    appBridge: bridge
                    outputFormat: window.outputFormat
                    displayType: window.forgeDisplayType
                    preview: window.showingForgePreview
                    selectedFacts: window.forgeSelectedFacts
                }
            }
        }
    }
    Timer {
        interval: 700
        running: true
        repeat: true
        onTriggered: {
            const ready = window.active && !window.closePending && window.menuNavigationAllowed &&
                          !window.Overlay.overlay.visible
            bridge.checkEditorial(ready && !window.editingText,
                                  ready && urlInput.activeFocus && urlInput.text.length === 0)
        }
    }
    AnchoredPopup {
        id: helpMenu
        onOpened: bridge.helpMenuShown()
        onClosed: bridge.helpMenuClosed()
        objectName: "helpMenu"
        parent: window.contentItem
        preferAbove: true
        width: 235
        Column {
            id: helpMenuContent
            width: parent.width
            spacing: menuMetrics.gap
            StoneButton {
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Support"
                onActivated: { bridge.prepareHelpAction("feedback"); helpMenu.close(); window.closeDownloadSettings(); bridge.openSupport("feedback") }
            }
            StoneButton {
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Write a review"
                onActivated: { bridge.prepareHelpAction("review"); helpMenu.close(); window.closeDownloadSettings(); bridge.openSupport("review") }
            }
            StoneButton {
                objectName: "helpWhatsNew"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                visible: bridge.whatsNewAvailable
                label: "What’s new"
                onActivated: { bridge.prepareHelpAction("menu"); helpMenu.close(); window.closeDownloadSettings(); bridge.openWhatsNew() }
            }
            StoneButton {
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Welcome tour"
                onActivated: { bridge.prepareHelpAction("welcome"); helpMenu.close(); window.closeDownloadSettings(); bridge.openWelcomeTour() }
            }
            StoneButton {
                objectName: "helpPrivacyAccess"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Request my data"
                onActivated: { helpMenu.close(); bridge.requestPrivacyAction("access") }
            }
            StoneButton {
                objectName: "helpPrivacyDeletion"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Request data deletion"
                onActivated: { helpMenu.close(); bridge.requestPrivacyAction("deletion") }
            }
        }
    }
    StonePopup {
        // A short message published on getvodforge.com; shown once.
        id: noticePopup
        objectName: "noticePopup"
        parent: window.contentItem
        property bool linkChosen: false
        width: Math.min(430, window.width - 36)
        height: noticeLayout.implicitHeight + 2 * padding
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        padding: 22
        modal: true
        closePolicy: Popup.CloseOnEscape
        onOpened: linkChosen = false
        onClosed: bridge.dismissNotice(linkChosen)
        ColumnLayout {
            id: noticeLayout
            anchors.fill: parent
            spacing: 14
            Text {
                objectName: "noticeTitle"
                text: bridge.noticeTitle
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 20
                font.bold: true
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }
            Text {
                objectName: "noticeBody"
                text: bridge.noticeBody
                textFormat: Text.PlainText
                color: theme.muted
                font.pixelSize: 14
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: 10
                StoneButton {
                    objectName: "noticeClose"
                    label: "Close"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    onActivated: noticePopup.close()
                }
                StoneButton {
                    objectName: "noticeLink"
                    visible: bridge.noticeLinkLabel !== ""
                    label: bridge.noticeLinkLabel
                    emphasized: true
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    onActivated: { noticePopup.linkChosen = true; noticePopup.close() }
                }
            }
        }
    }
    StonePopup {
        id: failureReportPopup
        objectName: "failureReportPopup"
        property string failedTitle: ""
        modal: false
        focus: !urlInput.activeFocus
        x: Math.max(0, window.width - width - 16)
        y: Math.max(0, window.height - height - 16)
        width: Math.min(370, window.width - 24)
        padding: 16
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onClosed: bridge.dismissFailureReport()
        contentItem: ColumnLayout {
            spacing: 8
            Text {
                text: "Report a failed download?"
                color: theme.text; font.pixelSize: 18; font.bold: true
                Layout.fillWidth: true; wrapMode: Text.WordWrap
            }
            Text {
                visible: failureReportPopup.failedTitle.length > 0
                text: failureReportPopup.failedTitle; textFormat: Text.PlainText
                color: theme.text; font.pixelSize: 14
                Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
            }
            Text {
                text: "You can send feedback and choose what to include."
                color: theme.muted; font.pixelSize: 14
                Layout.fillWidth: true; wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                StoneButton {
                    objectName: "failureReportDismiss"; label: "Dismiss"
                    Layout.preferredWidth: 88; Layout.preferredHeight: 36
                    onActivated: failureReportPopup.close()
                }
                StoneButton {
                    objectName: "failureReportOpen"; label: "Report…"; emphasized: true
                    Layout.preferredWidth: 98; Layout.preferredHeight: 36
                    onActivated: {
                        if (!bridge.openFailureReport()) return
                        supportPopup.reason = "Download problem"
                        supportMessage.text = "One or more videos in my download failed to export."
                        failureReportPopup.close()
                    }
                }
            }
        }
    }
    StonePopup {
        id: supportPopup
        objectName: "supportPopup"
        property string reason: "Select one…"
        property int stars: 0
        property bool reply: false
        property bool includeDiagnostics: false
        property bool includeVideoUrl: false
        property bool includeOutputFolder: false
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(580, window.width - 18)
        height: Math.min(supportLayout.implicitHeight + 2 * padding, window.height - topMargin - bottomMargin)
        padding: 18
        modal: true
        closePolicy: bridge.supportBusy ? Popup.NoAutoClose : Popup.CloseOnEscape
        onClosed: bridge.closeSupport()
        ColumnLayout {
            id: supportLayout
            anchors.fill: parent
            spacing: 9
            Text {
                text: bridge.supportKind === "feedback" ? "Support" : "How’s VODForge working for you?"
                color: theme.text; font.pixelSize: 24; font.bold: true
                Layout.fillWidth: true; wrapMode: Text.WordWrap
            }
            Text {
                text: bridge.supportKind === "feedback" ?
                      "Send a focused report directly to VODForge. This does not enable analytics." :
                      "Your honest rating helps us improve VODForge."
                color: theme.muted; font.pixelSize: 14
                Layout.fillWidth: true; wrapMode: Text.WordWrap
            }
            PageScrollView {
                id: supportBody
                objectName: "supportBody"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredHeight: supportFields.implicitHeight
                Layout.minimumHeight: Math.min(160, supportFields.implicitHeight)
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ColumnLayout {
                    id: supportFields
                    objectName: "supportFields"
                    width: supportBody.availableWidth
                    spacing: 8
                    StoneButton {
                        visible: bridge.supportKind === "feedback"
                        label: supportPopup.reason + "  ▾"
                        Layout.fillWidth: true; Layout.preferredHeight: 40
                        enabled: !bridge.supportBusy && !bridge.supportSent
                        onActivated: { supportReasonMenu.anchorItem = this; supportReasonMenu.toggleFrom(this) }
                    }
                    RowLayout {
                        visible: bridge.supportKind === "review"
                        Layout.fillWidth: true
                        Repeater {
                            model: 5
                            StoneButton {
                                required property int index
                                label: index < supportPopup.stars ? "★" : "☆"
                                accessibilityLabel: (index + 1) + " stars"
                                selected: index < supportPopup.stars
                                Layout.preferredWidth: 48; Layout.preferredHeight: 42
                                enabled: !bridge.supportBusy && !bridge.supportSent
                                onActivated: supportPopup.stars = index + 1
                            }
                        }
                    }
                    Text {
                        text: bridge.supportKind === "feedback" ? "Message" : "Comment (optional)"
                        color: theme.text; font.pixelSize: 14
                    }
                    TextArea {
                        id: supportMessage
                        objectName: "supportMessage"
                        Layout.fillWidth: true; Layout.preferredHeight: 112
                        color: theme.text; font.pixelSize: 15
                        wrapMode: TextEdit.Wrap
                        enabled: !bridge.supportBusy && !bridge.supportSent
                        background: StoneField {}
                    }
                    Text {
                        text: supportMessage.text.length + " / " + (bridge.supportKind === "feedback" ? 2000 : 1000)
                        color: theme.muted; font.pixelSize: 12
                        Layout.alignment: Qt.AlignRight
                    }
                    StoneCheckBox {
                        objectName: "supportReplyConsent"
                        visible: bridge.supportKind === "feedback"
                        text: "I’d like a reply"
                        checked: supportPopup.reply
                        Layout.preferredWidth: 190; Layout.preferredHeight: 32
                        enabled: !bridge.supportBusy && !bridge.supportSent
                        onToggled: supportPopup.reply = checked
                    }
                    TextField {
                        id: supportEmail
                        visible: bridge.supportKind === "feedback" && supportPopup.reply
                        Layout.fillWidth: true; Layout.preferredHeight: 40
                        placeholderText: "Reply email (optional)"
                        placeholderTextColor: theme.muted; color: theme.text
                        enabled: !bridge.supportBusy && !bridge.supportSent
                        background: StoneField {}
                    }
                    Text {
                        visible: bridge.supportKind === "review"
                        text: "Display name (optional; otherwise Anonymous)"
                        color: theme.muted; font.pixelSize: 13
                    }
                    TextField {
                        id: supportName
                        visible: bridge.supportKind === "review"
                        Layout.fillWidth: true; Layout.preferredHeight: 40
                        placeholderText: "Display name"
                        placeholderTextColor: theme.muted; color: theme.text
                        enabled: !bridge.supportBusy && !bridge.supportSent
                        background: StoneField {}
                    }
                    Text {
                        visible: bridge.supportKind === "review"
                        text: "Your rating, comment, and display name may appear publicly on the VODForge website. Leave your name blank to appear as Anonymous."
                        color: theme.muted; font.pixelSize: 13
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                    }
                    StoneCheckBox {
                        objectName: "supportDiagnosticsConsent"
                        visible: bridge.supportKind === "feedback"
                        text: "Include recent diagnostics"
                        checked: supportPopup.includeDiagnostics
                        Layout.fillWidth: true; Layout.preferredHeight: 32
                        enabled: !!bridge.supportContext.diagnostics && !bridge.supportBusy && !bridge.supportSent
                        onToggled: supportPopup.includeDiagnostics = checked
                    }
                    Text {
                        visible: bridge.supportKind === "feedback" && !bridge.supportContext.diagnostics
                        text: "No recent failed-run diagnostics available."
                        color: theme.muted; font.pixelSize: 12
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                    }
                    StoneButton {
                        visible: bridge.supportKind === "feedback" && !!bridge.supportContext.diagnostics
                        label: "Review diagnostics"
                        size: "inline"
                        Layout.preferredWidth: 165
                        onActivated: supportDiagnostics.toggleFrom(this)
                    }
                    StoneCheckBox {
                        objectName: "supportVideoUrlConsent"
                        visible: bridge.supportKind === "feedback" && !!bridge.supportContext.videoUrl
                        text: "Include YouTube source link"
                        checked: supportPopup.includeVideoUrl
                        Layout.preferredWidth: 245; Layout.preferredHeight: 32
                        enabled: !bridge.supportBusy && !bridge.supportSent
                        onToggled: supportPopup.includeVideoUrl = checked
                    }
                    StoneCheckBox {
                        objectName: "supportOutputFolderConsent"
                        visible: bridge.supportKind === "feedback" && !!bridge.supportContext.outputFolder
                        text: "Include output folder path"
                        checked: supportPopup.includeOutputFolder
                        Layout.fillWidth: true; Layout.preferredHeight: 32
                        enabled: supportPopup.includeDiagnostics && !bridge.supportBusy && !bridge.supportSent
                        onToggled: supportPopup.includeOutputFolder = checked
                    }
                    Text {
                        visible: bridge.supportKind === "feedback" && (!!bridge.supportContext.outputFolder || !!bridge.supportContext.videoUrl)
                        text: "Source links and folder names can identify your content. Review your selected attachments before sending."
                        color: theme.muted; font.pixelSize: 12
                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                    }
                }
            }
            Text {
                text: bridge.supportStatus
                color: theme.muted; font.pixelSize: 13
                Layout.fillWidth: true; wrapMode: Text.WordWrap
            }
            RowLayout {
                Layout.fillWidth: true
                StoneButton {
                    label: bridge.supportSent ? "Done" : bridge.supportKind === "feedback" ? "Cancel" : "No thanks"
                    Layout.preferredWidth: 98; Layout.preferredHeight: 40
                    enabled: !bridge.supportBusy
                    onActivated: supportPopup.close()
                }
                Item { Layout.fillWidth: true }
                StoneButton {
                    visible: !bridge.supportSent
                    objectName: "supportSubmit"
                    label: bridge.supportKind === "feedback" ? "Send feedback" : "Submit public review"
                    emphasized: true
                    Layout.preferredWidth: bridge.supportKind === "feedback" ? 150 : 195
                    Layout.preferredHeight: 40
                    enabled: !bridge.supportBusy
                    onActivated: bridge.submitSupport({
                        reason: supportPopup.reason,
                        stars: supportPopup.stars,
                        message: supportMessage.text,
                        reply: supportPopup.reply,
                        email: supportEmail.text,
                        diagnostics: supportPopup.includeDiagnostics,
                        videoUrl: supportPopup.includeVideoUrl,
                        outputFolder: supportPopup.includeOutputFolder,
                        name: supportName.text
                    })
                }
            }
        }
    }
    AnchoredPopup {
        id: supportReasonMenu
        parent: window.contentItem
        preferAbove: true
        width: fieldWidth(240)
        scrollViewport: supportBody
        Column {
            width: parent.width; spacing: menuMetrics.gap
            Repeater {
                model: ["Download problem", "Playback problem", "Interface problem", "Suggestion", "Other"]
                StoneButton {
                    required property string modelData
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    label: modelData
                    selected: modelData === supportPopup.reason
                    onActivated: { supportPopup.reason = modelData; supportReasonMenu.close() }
                }
            }
        }
    }
    StonePopup {
        id: supportDiagnostics
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(580, window.width - 24)
        height: Math.min(430, window.height - 24)
        padding: 16; modal: true
        ColumnLayout {
            anchors.fill: parent
            Text { text: "Review diagnostics"; color: theme.text; font.pixelSize: 22; font.bold: true }
            PageScrollView {
                id: diagnosticsBody
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                Text {
                    objectName: "supportAttachmentPreview"
                    text: bridge.supportAttachmentPreview(supportPopup.includeDiagnostics, supportPopup.includeVideoUrl, supportPopup.includeOutputFolder)
                    color: theme.text; font.pixelSize: 14
                    width: diagnosticsBody.availableWidth; wrapMode: Text.WrapAnywhere
                }
            }
            StoneButton { label: "Done"; Layout.alignment: Qt.AlignRight; Layout.preferredWidth: 82; onActivated: supportDiagnostics.close() }
        }
    }
    StonePopup {
        id: analyticsPopup
        objectName: "analyticsConsentPopup"
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(840, window.width - 40)
        height: analyticsContent.implicitHeight + topPadding + bottomPadding
        padding: 20
        modal: true
        closePolicy: Popup.NoAutoClose
        ColumnLayout {
            id: analyticsContent
            anchors.fill: parent
            spacing: 20
            Text { text: "Help improve VODForge"; color: theme.text; font.pixelSize: 21; font.bold: true; Layout.alignment: Qt.AlignHCenter }
            Text {
                text: bridge.analyticsDescription
                color: theme.text
                font.pixelSize: 15
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
            }
            GridLayout {
                objectName: "analyticsBenefits"
                Layout.alignment: Qt.AlignHCenter
                columns: analyticsPopup.availableWidth >= 760 ? 4 : 2
                columnSpacing: 16; rowSpacing: 20
                Repeater {
                    model: bridge.analyticsBenefits
                    delegate: ColumnLayout {
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        spacing: 9
                        SceneIcon {
                            objectName: "analyticsBenefitIcon_" + index
                            name: modelData.icon; tone: theme.accent
                            Layout.preferredWidth: 36; Layout.preferredHeight: 36
                            Layout.alignment: Qt.AlignHCenter
                        }
                        Text {
                            objectName: "analyticsBenefitLabel_" + index
                            text: modelData.label; color: theme.muted
                            font.pixelSize: 13
                            Layout.alignment: Qt.AlignHCenter
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                StoneButton { label: "Privacy details"; Layout.preferredWidth: 160; Layout.preferredHeight: 38; onActivated: bridge.openPrivacy() }
                Item { Layout.fillWidth: true }
                // A failed save still applies the choice for this session, and its
                // message shows under the link box, which this pop-up covers.
                StoneButton { objectName: "analyticsDecline"; label: "No thanks"; Layout.preferredWidth: 115; Layout.preferredHeight: 40; onActivated: { bridge.chooseAnalytics(false); analyticsPopup.close() } }
                StoneButton { objectName: "analyticsAccept"; label: "Share analytics"; Layout.preferredWidth: 150; Layout.preferredHeight: 40; onActivated: { bridge.chooseAnalytics(true); analyticsPopup.close() } }
            }
        }
    }
    StonePopup {
        id: outputFolderRecoveryPopup
        objectName: "outputFolderRecoveryPopup"
        property string message: ""
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(520, window.width - 30)
        height: 220
        padding: 18
        modal: true
        Text {
            anchors.top: parent.top
            width: parent.width
            height: parent.height - 58
            text: outputFolderRecoveryPopup.message
            color: theme.text
            font.pixelSize: 16
            wrapMode: Text.WordWrap
        }
        RowLayout {
            anchors.bottom: parent.bottom
            width: parent.width
            StoneButton {
                objectName: "outputFolderRecoveryChoose"
                label: "Choose folder"
                emphasized: true
                Layout.preferredWidth: 150
                Layout.preferredHeight: 40
                onActivated: {
                    outputFolderRecoveryPopup.close()
                    window.openOutputFolderDialog()
                }
            }
            Item { Layout.fillWidth: true }
            StoneButton {
                label: "Later"
                Layout.preferredWidth: 84
                Layout.preferredHeight: 40
                onActivated: outputFolderRecoveryPopup.close()
            }
        }
    }
    StonePopup {
        id: youtubeAccessRecoveryPopup
        objectName: "youtubeAccessRecoveryPopup"
        property var details: ({})
        // Opaque enough that the Forge details behind it don't show through.
        readonly property var steps: details.steps || []
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(500, window.width - 30)
        height: Math.min(window.height - topMargin - bottomMargin, accessRecoveryContent.implicitHeight + topPadding + bottomPadding)
        padding: 22
        modal: true
        ColumnLayout {
            id: accessRecoveryContent
            anchors.fill: parent
            spacing: 0
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Rectangle {
                    Layout.preferredWidth: 34
                    Layout.preferredHeight: 34
                    Layout.alignment: Qt.AlignTop
                    radius: 17
                    color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.16)
                    border.color: Qt.rgba(theme.warning.r, theme.warning.g, theme.warning.b, 0.55)
                    Text { anchors.centerIn: parent; text: "!"; color: theme.warning; font.pixelSize: 18; font.bold: true }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Text {
                        objectName: "youtubeAccessRecoveryTitle"
                        text: youtubeAccessRecoveryPopup.details.title || ""
                        color: theme.text
                        font.pixelSize: 18
                        font.bold: true
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text {
                        objectName: "youtubeAccessRecoverySummary"
                        text: youtubeAccessRecoveryPopup.details.summary || ""
                        visible: text.length > 0
                        color: theme.muted
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text {
                        objectName: "youtubeAccessRecoveryKept"
                        text: youtubeAccessRecoveryPopup.details.kept || ""
                        visible: text.length > 0
                        color: theme.muted
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.topMargin: 18
                Layout.bottomMargin: 14
                Layout.preferredHeight: 1
                color: theme.border
                visible: youtubeAccessRecoveryPopup.steps.length > 0
            }
            Text {
                text: "To fix it"
                visible: youtubeAccessRecoveryPopup.steps.length > 0
                color: theme.muted
                font.pixelSize: 12
                font.bold: true
                font.capitalization: Font.AllUppercase
                font.letterSpacing: 0.6
                Layout.bottomMargin: 10
            }
            Repeater {
                objectName: "youtubeAccessRecoverySteps"
                model: youtubeAccessRecoveryPopup.steps
                delegate: RowLayout {
                    required property string modelData
                    required property int index
                    Layout.fillWidth: true
                    Layout.bottomMargin: 10
                    spacing: 12
                    Rectangle {
                        Layout.preferredWidth: 22
                        Layout.preferredHeight: 22
                        Layout.alignment: Qt.AlignTop
                        radius: 11
                        color: "transparent"
                        border.color: theme.accent
                        Text { anchors.centerIn: parent; text: index + 1; color: theme.accent; font.pixelSize: 12; font.bold: true }
                    }
                    Text {
                        text: modelData
                        color: theme.text
                        font.pixelSize: 15
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                        Layout.topMargin: 1
                    }
                }
            }
            Rectangle {
                objectName: "youtubeAccessRecoveryTip"
                visible: (youtubeAccessRecoveryPopup.details.tip || "").length > 0
                Layout.fillWidth: true
                Layout.topMargin: 4
                Layout.preferredHeight: tipText.implicitHeight + 20
                radius: 8
                color: Qt.rgba(theme.text.r, theme.text.g, theme.text.b, 0.05)
                border.color: theme.border
                Text {
                    id: tipText
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    text: youtubeAccessRecoveryPopup.details.tip || ""
                    color: theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 20
                Item { Layout.fillWidth: true }
                StoneButton {
                    label: "Later"
                    Layout.preferredWidth: 84
                    Layout.preferredHeight: 40
                    onActivated: youtubeAccessRecoveryPopup.close()
                }
                StoneButton {
                    id: youtubeAccessRecoveryOpen
                    objectName: "youtubeAccessRecoveryOpen"
                    label: "Open YouTube access"
                    emphasized: true
                    Layout.preferredWidth: 190
                    Layout.preferredHeight: 40
                    onActivated: {
                        youtubeAccessRecoveryPopup.close()
                        accessPopup.returnToSettings = false
                        accessPopup.returnToOptions = false
                        accessPopup.open()
                    }
                }
            }
        }
    }
    Loader {
        id: outputFolderDialogLoader
        sourceComponent: Component {
            FolderDialog {
                objectName: "outputFolderDialog"
                onVisibleChanged: window.tracePickerPhase(visible ? 5 : 6)
                title: "Choose output folder"
                currentFolder: bridge.outputFolderUrl
                onAccepted: bridge.chooseOutputUrl(selectedFolder)
            }
        }
    }
    ComposerNotice {
        id: operationNotice
        attached: bridge.selection === "Forge"
        objectName: "operationNotice"
        parent: window.contentItem
        reducedMotion: bridge.reducedMotion
        availableWidth: Math.max(120, Math.min(440, window.width - 30))
        x: bridge.selection === "Forge"
            ? Math.max(10, Math.min(window.width - width - 10,
                forgeNoticeLayer.x + forgeComposerShell.x + (forgeComposerShell.width - width) / 2))
            : Math.max(10, (window.width - width) / 2)
        y: bridge.selection === "Forge"
            ? forgeNoticeLayer.y + forgeComposerShell.y + forgeComposerShell.height
            : window.height - height - 18
    }
    Timer { id: operationNoticeTimer; interval: 3500; onTriggered: operationNotice.close() }
    FolderDialog {
        id: libraryMoveFolderDialog
        title: "Move saved media to"
        onAccepted: {
            if (bridge.startFileActions("move", window.pendingFileOwners, selectedFolder)) {
                fileActionPopup.open()
            }
        }
    }
    FileDialog {
        id: localAudioDialog
        title: "Choose MP3 audio"
        nameFilters: ["MP3 audio (*.mp3)"]
        onAccepted: bridge.setLocalAudioUrl(selectedFile)
    }
    FileDialog {
        id: localImageDialog
        title: "Choose still image"
        nameFilters: ["Images (*.jpg *.jpeg *.png *.webp)"]
        onAccepted: bridge.setLocalImageUrl(selectedFile)
    }
    FileDialog {
        id: mp3CoverDialog
        title: "Choose MP3 cover image"
        nameFilters: ["Images (*.jpg *.jpeg *.png *.webp)"]
        onAccepted: bridge.setMp3CoverUrl(selectedFile)
    }
    FileDialog {
        id: urlListDialog
        title: "Choose VODForge URL list"
        nameFilters: ["Text files (*.txt)", "All files (*)"]
        onAccepted: bridge.loadBatchUrl(selectedFile)
    }
    FileDialog {
        id: libraryImportDialog
        title: "Add media to Library"
        fileMode: FileDialog.OpenFiles
        nameFilters: ["Video and audio (*.mp4 *.mp3 *.m4a *.aac *.wav *.flac *.ogg *.opus)"]
        onAccepted: bridge.importMedia(selectedFiles)
    }
    FileDialog {
        id: cookieFileDialog
        title: "Choose YouTube cookies.txt"
        nameFilters: ["Cookie text files (*.txt)", "All files (*)"]
        onAccepted: bridge.setCookieFileUrl(selectedFile)
    }
    FileDialog {
        id: relinkFileDialog
        title: "Find this saved media file"
        nameFilters: ["Video and audio (*.mp4 *.mp3 *.m4a *.aac *.wav *.flac *.ogg *.opus *.webm *.mkv *.mov)", "All files (*)"]
        onAccepted: {
            if (bridge.beginRelink(window.pendingRelinkOwner, selectedFile)) {
                missingMediaPopup.close()
                libraryItemPopup.close()
                relinkPopup.open()
            }
        }
    }
    FolderDialog {
        id: missingFolderDialog
        title: "Choose a download folder for this saved item"
        onAccepted: {
            var accepted = window.missingAction === "redownload"
                ? bridge.redownloadMissingTo(selectedFolder)
                : bridge.openMissingInForge(selectedFolder)
            if (accepted) missingMediaPopup.close()
        }
    }
    ColorDialog {
        id: accentColorDialog
        title: "Choose VODForge accent color"
        selectedColor: bridge.customAccent
        onAccepted: bridge.setAppearance("Custom accent", selectedColor.toString())
    }

    Image {
        id: artwork
        objectName: "fullCoverArtwork"
        opacity: window.backgroundOpacity
        property string presentationRole: "surface"
        anchors.fill: parent
        source: "image://vodforge/backdrop/r" + bridge.themeRevision
        fillMode: Image.PreserveAspectCrop
        smooth: true
        cache: true
    }

    Rectangle {
        anchors.fill: parent
        visible: window.backgroundOpacity < 1.0
        color: Qt.rgba(0.12, 0.26, 0.40, 0.02)
    }

    readonly property real gutter: 12 + 8 * Math.max(0, Math.min(1, (width - 920) / 40))
    property bool compactHeight: height < 690
    property int rowGap: compactHeight ? 8 : 14
    readonly property string forgeDensity: width < 920 || height < 690 ? "compact" :
        width < 1080 || height < 760 ? "balanced" : "wide"
    // Insets follow the frame continuously. Density may change which controls
    // fit, but must never remove working width when the frame grows taller.
    // Keep the accepted 1100x740 insets and bounded narrow-window spacing.
    readonly property real forgeHorizontalPad: Math.max((width - 1320) / 2,
        20 + 22 * Math.max(0, Math.min(1, (width - 920) / 180)))
    readonly property real forgeTopPad: 18 + 8 * Math.max(0, Math.min(1, (height - 640) / 100))
    property string outputFormat: bridge.outputFormat
    // Both legacy 4K labels have the same selector. Keep either saved value
    // valid and show one matching choice, without rewriting existing jobs.
    readonly property var resolutionChoices: qualityOptions.filter(choice => choice !== "Best available up to 4K")
    readonly property string resolutionChoice: bridge.quality === "Best available up to 4K" ? "2160p / 4K" : bridge.quality
    // Original audio copies the delivered stream without encoding or adding tags.
    readonly property var originalAudioFacts: [
        { label: "File type", value: "Opus (.opus) or AAC (.m4a), as the source has it" },
        { label: "Bitrate", value: "Same as the source" },
        { label: "Re-encoding", value: "None" },
        { label: "Title and cover art", value: "Not added" },
        { label: "Thumbnail and info files", value: "Not saved" }
    ]
    property string selectedSavedOwner: ""
    property var pendingFileOwners: []

    Component {
        id: forgeActiveActionsComponent
        Item {
            id: activeActions
            objectName: "forgeActiveHeaderActions"
            readonly property real inlineWidth: (activeControl0.action.label ? activeControl0.implicitWidth : 0) +
                (activeControl1.action.label ? activeControl1.implicitWidth : 0) +
                (activeControl2.action.label ? activeControl2.implicitWidth : 0) +
                Math.max(0, bridge.runControls.length - 1) * 8
            readonly property bool showInline: !window.compactHeight && inlineWidth <= forgeRunDeck.headerActionsAvailableWidth
            implicitWidth: showInline ? inlineWidth : activeActionsButton.implicitWidth
            implicitHeight: buttonMetrics.inline.height
            Row {
                anchors.right: parent.right
                height: parent.height
                spacing: 8
                visible: activeActions.showInline
                StoneButton {
                    id: activeControl0
                    objectName: "forgeControl0"
                    property var action: (bridge.runControls || [])[0] || ({})
                    visible: !!action.label
                    label: action.label || ""
                    Accessible.description: action.description || ""
                    LiquidToolTip { singleLine: true; visible: parent.hovered; text: parent.action.description || "" }
                    size: "inline"
                    width: Math.min(implicitWidth, forgeRunDeck.headerActionsAvailableWidth); height: parent.height
                    onActivated: {
                        if (action.operation === "cancel") bridge.cancel()
                        else if (action.operation === "skip_item") bridge.skipItem()
                        else bridge.skipSource()
                    }
                }
                StoneButton {
                    id: activeControl1
                    objectName: "forgeControl1"
                    property var action: (bridge.runControls || [])[1] || ({})
                    visible: !!action.label
                    label: action.label || ""
                    Accessible.description: action.description || ""
                    LiquidToolTip { singleLine: true; visible: parent.hovered; text: parent.action.description || "" }
                    size: "inline"
                    width: Math.min(implicitWidth, forgeRunDeck.headerActionsAvailableWidth); height: parent.height
                    onActivated: {
                        if (action.operation === "cancel") bridge.cancel()
                        else if (action.operation === "skip_item") bridge.skipItem()
                        else bridge.skipSource()
                    }
                }
                StoneButton {
                    id: activeControl2
                    objectName: "forgeControl2"
                    property var action: (bridge.runControls || [])[2] || ({})
                    visible: !!action.label
                    label: action.label || ""
                    Accessible.description: action.description || ""
                    LiquidToolTip { singleLine: true; visible: parent.hovered; text: parent.action.description || "" }
                    size: "inline"
                    width: Math.min(implicitWidth, forgeRunDeck.headerActionsAvailableWidth); height: parent.height
                    onActivated: {
                        if (action.operation === "cancel") bridge.cancel()
                        else if (action.operation === "skip_item") bridge.skipItem()
                        else bridge.skipSource()
                    }
                }
            }
            StoneButton {
                id: activeActionsButton
                objectName: "forgeRunActionsButton"
                anchors.right: parent.right
                visible: !activeActions.showInline
                label: "Run actions"
                size: "inline"
                width: Math.min(implicitWidth, parent.width); height: parent.height
                onActivated: forgeRunDeck.openActiveActionsFrom(this)
            }
        }
    }

    Item {
        id: forgeNoticeLayer
        parent: window.contentItem
        x: forgeViewport.x + forgeViewport.parent.x - 8
        y: forgeViewport.y + forgeViewport.parent.y - 8
        width: forgeViewport.width + 16
        height: forgeViewport.height + 8
        clip: true
        visible: bridge.selection === "Forge"
    }
    Item {
        id: forgeComposerShell
        objectName: "forgeComposerShell"
        parent: forgeNoticeLayer
        visible: bridge.selection === "Forge"
        x: forgeCommandRow.x
        y: forgeCommandRow.y - forgeViewport.contentItem.contentY
        width: forgeCommandRow.width + 16
        height: forgeLocalRow.y + forgeLocalRow.height - forgeCommandRow.y + 16
        Canvas {
            anchors.left: parent.left
            anchors.top: parent.top
            width: parent.width
            height: parent.height + operationNotice.height
            property real shellHeight: forgeComposerShell.height
            property real reveal: operationNotice.reveal
            property real noticeWidth: operationNotice.width
            property color surfaceColor: Qt.rgba(window.glassSurfaceColor.r,
                window.glassSurfaceColor.g, window.glassSurfaceColor.b, window.glassControlOpacity)
            property color edgeColor: theme.border
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onShellHeightChanged: requestPaint()
            onRevealChanged: requestPaint()
            onNoticeWidthChanged: requestPaint()
            onSurfaceColorChanged: requestPaint()
            onEdgeColorChanged: requestPaint()
            onPaint: window.paintComposerShell(getContext("2d"), width, height, shellHeight,
                                               reveal, noticeWidth, surfaceColor, edgeColor, false)
        }
    }
    // The notice's tab hangs below the composer, over the hero area. Paint that
    // part again above the page (and under the notice text, z 100) so the hero
    // title never shows through the notice.
    Item {
        id: forgeNoticeDropLayer
        objectName: "forgeNoticeDropLayer"
        parent: window.contentItem
        z: 99
        x: forgeNoticeLayer.x; y: forgeNoticeLayer.y
        width: forgeNoticeLayer.width; height: forgeNoticeLayer.height
        clip: true
        visible: forgeNoticeLayer.visible && operationNotice.visible
        Canvas {
            objectName: "forgeNoticeDrop"
            x: forgeComposerShell.x; y: forgeComposerShell.y
            width: forgeComposerShell.width
            height: forgeComposerShell.height + operationNotice.height
            property real shellHeight: forgeComposerShell.height
            property real reveal: operationNotice.reveal
            property real noticeWidth: operationNotice.width
            property color surfaceColor: Qt.rgba(window.glassSurfaceColor.r,
                window.glassSurfaceColor.g, window.glassSurfaceColor.b, window.glassControlOpacity)
            property color edgeColor: theme.border
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onShellHeightChanged: requestPaint()
            onRevealChanged: requestPaint()
            onNoticeWidthChanged: requestPaint()
            onSurfaceColorChanged: requestPaint()
            onEdgeColorChanged: requestPaint()
            onPaint: window.paintComposerShell(getContext("2d"), width, height, shellHeight,
                                               reveal, noticeWidth, surfaceColor, edgeColor, true)
        }
    }
    // One outline for the composer and the notice tab below it. dropOnly paints
    // just the tab (everything below the composer's bottom edge).
    function paintComposerShell(c, width, height, shellHeight, reveal, noticeWidth, surfaceColor, edgeColor, dropOnly) {
        c.clearRect(0, 0, width, height)
        const w = width - 1, h = shellHeight - 0.5, r = 16
        const drop = operationNotice.height * reveal
        const half = noticeWidth * (0.30 + 0.70 * reveal) / 2
        const left = width / 2 - half, right = width / 2 + half
        const turn = Math.min(8, drop / 2)
        c.save()
        if (dropOnly) { c.beginPath(); c.rect(0, h + 0.5, width, height); c.clip() }
        c.beginPath(); c.moveTo(r, 0.5); c.lineTo(w-r, 0.5)
        c.quadraticCurveTo(w, 0.5, w, r); c.lineTo(w, h-r)
        c.quadraticCurveTo(w, h, w-r, h)
        c.lineTo(right+turn, h)
        c.quadraticCurveTo(right, h, right, h+turn)
        c.lineTo(right, h+drop-turn)
        c.quadraticCurveTo(right, h+drop, right-turn, h+drop)
        c.lineTo(left+turn, h+drop)
        c.quadraticCurveTo(left, h+drop, left, h+drop-turn)
        c.lineTo(left, h+turn)
        c.quadraticCurveTo(left, h, left-turn, h)
        c.lineTo(r, h); c.quadraticCurveTo(0.5, h, 0.5, h-r)
        c.lineTo(0.5, r); c.quadraticCurveTo(0.5, 0.5, r, 0.5)
        c.closePath(); c.fillStyle = surfaceColor; c.fill()
        c.strokeStyle = edgeColor; c.lineWidth = 1; c.stroke()
        c.restore()
    }

    // Native toolbar header (macOS). The windowed titlebar is transparent, so
    // paint the same header surface the Qt header used behind AppKit's items.
    Rectangle {
        objectName: "nativeToolbarSurface"
        visible: window.nativeToolbarActive
        width: window.width
        height: window.nativeToolbarActive ? window.nativeToolbar.toolbarHeight : 0
        color: window.glassSurfaceColor
    }
    // Scene stand-ins for AppKit controls that anchor Qt popups.
    Item {
        id: nativeSettingsAnchor
        objectName: "nativeSettingsAnchor"
        visible: window.nativeToolbarActive
        x: window.nativeToolbarActive ? window.nativeToolbar.settingsAnchor.x : 0
        y: window.nativeToolbarActive ? window.nativeToolbar.settingsAnchor.y : 0
        width: window.nativeToolbarActive ? window.nativeToolbar.settingsAnchor.width : 0
        height: window.nativeToolbarActive ? window.nativeToolbar.settingsAnchor.height : 0
    }
    Item {
        id: nativeXAnchor
        objectName: "nativeXAnchor"
        visible: window.nativeToolbarActive
        x: window.nativeToolbarActive ? window.nativeToolbar.xAnchor.x : 0
        y: window.nativeToolbarActive ? window.nativeToolbar.xAnchor.y : 0
        width: window.nativeToolbarActive ? window.nativeToolbar.xAnchor.width : 0
        height: window.nativeToolbarActive ? window.nativeToolbar.xAnchor.height : 0
        LiquidToolTip {
            objectName: "nativeXToolTip"
            visible: window.nativeToolbarActive && window.nativeToolbar.xHovered && window.menuNavigationAllowed
            text: "VODForge on X"
        }
    }
    function activateHome(name) {
        const keepPlaying = window.miniPlayerActive || playerScene.presentationMode !== "embedded" ||
            (window.mediaPlayer && window.mediaPlayer.playbackState === MediaPlayer.PlayingState)
        window.browseWhilePlaying = !!keepPlaying
        bridge.selectHome(name, !!keepPlaying)
    }
    function syncNativeToolbar() {
        // Read the object itself: derived bindings may not have updated yet.
        if (!nativeToolbar) return
        const watch = bridge.selection === "Watch"
        nativeToolbar.setSelection(bridge.selection)
        nativeToolbar.setInteractive(menuNavigationAllowed)
        nativeToolbar.setSearch(watch || bridge.selection === "Library",
            watch ? "Search saved videos…" : "Search your library…",
            bridge.activeSearch,
            watch ? "Search saved videos" : "Search library")
    }
    function applyNativeToolbarTheme() {
        if (!nativeToolbar) return
        nativeToolbar.applyTheme({ accent: theme.accent, text: theme.text, muted: theme.muted,
            icon: theme.icon, selection: theme.selection, surface: window.glassSurfaceColor })
        syncNativeToolbar()
    }
    onNativeToolbarChanged: { applyNativeToolbarTheme(); watchNativeDimmers() }
    // Repeat Qt's modal dim on the AppKit toolbar: read the dimmers Qt's overlay
    // actually shows (each popup may choose its own), never a guessed color.
    property var nativeDimWatched: []
    function watchNativeDimmers() {
        const overlay = window.Overlay.overlay
        if (!nativeToolbar || !overlay) return
        const watched = nativeDimWatched.filter(item => !!item)
        for (let i = 0; i < overlay.children.length; i++) {
            const child = overlay.children[i]
            if (watched.indexOf(child) >= 0) continue
            watched.push(child)
            child.visibleChanged.connect(requestNativeDimSync)
            child.opacityChanged.connect(requestNativeDimSync)
            child.widthChanged.connect(requestNativeDimSync)
            child.heightChanged.connect(requestNativeDimSync)
        }
        nativeDimWatched = watched
        requestNativeDimSync()
    }
    // A new dimmer can be visible before it is sized; read it once settled.
    function requestNativeDimSync() {
        if (window && typeof syncNativeDim === "function") Qt.callLater(syncNativeDim)
    }
    function syncNativeDim() {
        if (!window) return  // signal delivered during window teardown
        const overlay = window.Overlay.overlay
        if (!nativeToolbar || !overlay) return
        const layers = []
        for (let i = 0; i < overlay.children.length; i++) {
            const child = overlay.children[i]
            if (!child.visible || child.color === undefined || child.opacity <= 0 ||
                    child.width < overlay.width - 1 || child.height < overlay.height - 1)
                continue
            const alpha = child.color.a * child.opacity
            if (alpha > 0.001) layers.push(Qt.rgba(child.color.r, child.color.g, child.color.b, alpha))
        }
        nativeToolbar.setDim(layers)
    }
    Connections {
        target: window.Overlay.overlay
        enabled: window.nativeToolbarActive
        function onChildrenChanged() { window.watchNativeDimmers() }
        function onWidthChanged() { window.requestNativeDimSync() }
        function onHeightChanged() { window.requestNativeDimSync() }
    }
    onMenuNavigationAllowedChanged: if (nativeToolbar) nativeToolbar.setInteractive(menuNavigationAllowed)
    Connections {
        target: bridge
        enabled: window.nativeToolbarActive
        function onSelectionChanged() { window.syncNativeToolbar() }
        function onActiveSearchChanged() { window.syncNativeToolbar() }
        function onThemeRevisionChanged() { window.applyNativeToolbarTheme() }
    }
    Connections {
        target: window.nativeToolbar
        ignoreUnknownSignals: true
        // A press on AppKit's toolbar never reaches Qt. Apply the same outcome a
        // Qt header press had: it dismisses the modal Settings popup and is
        // consumed, and any other modal surface blocks header navigation.
        function onNavActivated(name) {
            if (settingsPopup.visible) { settingsPopup.close(); return }
            if (window.menuNavigationAllowed) window.activateHome(name)
        }
        function onXActivated() {
            if (settingsPopup.visible) { settingsPopup.close(); return }
            if (window.menuNavigationAllowed) bridge.openSocialAccount()
        }
        function onSettingsActivated() {
            if (settingsPopup.visible || window.menuNavigationAllowed)
                settingsPopup.toggleFrom(nativeSettingsAnchor)
        }
        function onSearchEdited(text) { bridge.setActiveSearch(text) }
        function onSearchFocusedChanged() {
            if (!window.nativeToolbar.searchFocused) return
            settingsPopup.close()
            bridge.recordSearchFocus()
        }
    }

        Item {
            id: focusHeader
            objectName: "focusHeader"
            visible: !window.nativeToolbarActive
            x: window.gutter
            y: 5 + mainFrame.headerHeight
            width: window.width - 2 * window.gutter
            height: stacked ? 100 : 44
            z: 50
            // One original window: mainFullscreenEscape is the sole owner.
            // Keep the compact lockup until the expanded brand and minimum
            // search field fit. A fixed 960px switch briefly wrapped this row,
            // then unwrapped it a few pixels later, shrinking Watch in between.
            readonly property bool compact: layoutWidth < 960 || layoutWidth <
                layoutInset + 150 + navWidth +
                ((bridge.selection === "Library" || bridge.selection === "Watch") ? 193 : 0) + 88
            // In-window header (Windows, Linux, and macOS only if the AppKit
            // toolbar cannot load). macOS keeps its traffic-light inset.
            readonly property real layoutInset: Qt.platform.os === "osx" ? 82 : 0
            readonly property real layoutWidth: window.width - 2 * window.gutter
            readonly property real brandWidth: layoutInset + (compact ? 46 : 150)
            readonly property int searchWidth: Math.max(compact ? 124 : 185,
                Math.min(compact ? 186 : 285,
                    layoutWidth - layoutInset - (compact ? 46 : 150) - navWidth - 98))
            readonly property int navWidth: navigationRow.implicitWidth
            readonly property int utilityWidth:
                (bridge.selection === "Library" || bridge.selection === "Watch"
                    ? searchWidth + 8 : 0) + 72
            readonly property bool stacked: layoutInset + (compact ? 46 : 150) + navWidth + utilityWidth + 8 > layoutWidth

            // One background owner: AppKit's unified native row spans its
            // traffic-light lane and this transparent Qt content aperture.
            // Do not paint a second rounded surface around just this item.
            MouseArea {
                id: headerDragArea
                objectName: "headerDragArea"
                anchors.fill: parent
                // Blank gutters and layout spacing above the divider drag too.
                anchors.leftMargin: -window.gutter
                anchors.rightMargin: -window.gutter
                anchors.bottomMargin: -2
                z: -1
                property bool awaitingSystemMove: false
                onReleased: awaitingSystemMove = false
                onCanceled: awaitingSystemMove = false
                onPressed: function(mouse) {
                    // Cocoa can deliver the Qt press while currentEvent is an
                    // application event. Retry only during this held gesture.
                    const moved = window.startSystemMove()
                    awaitingSystemMove = !moved
                    // The OS can consume release; relinquish QML ownership.
                    if (moved) mouse.accepted = false
                }
                onPositionChanged: function(mouse) {
                    if (!awaitingSystemMove || !pressed || !(mouse.buttons & Qt.LeftButton)) return
                    if (window.startSystemMove()) {
                        awaitingSystemMove = false
                        // The OS may consume release after a retry too. Retire
                        // the QML press so the next press is independently heard.
                        visible = false
                        Qt.callLater(function() { headerDragArea.visible = true })
                    }
                }
            }

            Row {
                id: brandRow
                objectName: "brandRow"
                x: focusHeader.layoutInset
                y: Math.round((44 - height) / 2)
                // Canonical lockup: 13px gap at 191px painted mark height.
                // Account for this mark export's 8px transparent right edge.
                spacing: (36 * 400 / 410) * 13 / 191 - 36 * 8 / 410
                Image {
                    objectName: "brandMark"
                    source: assetUrl + "brand/vf-mark.png"
                    width: 36 * 468 / 410; height: 36
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                }
                Row {
                    visible: !focusHeader.compact
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 0
                    Text {
                        objectName: "brandVodText"
                        text: "VOD"
                        color: theme.accent
                        font.pixelSize: 19
                        font.bold: true
                    }
                    Text {
                        objectName: "brandForgeText"
                        text: "Forge"
                        color: "#ffffff"
                        font.pixelSize: 19
                        font.bold: true
                    }
                }
            }
            Row {
                id: navigationRow
                objectName: "navigationRow"
                x: focusHeader.stacked ? 0 : focusHeader.brandWidth + (focusHeader.compact ? 4 : 3)
                y: focusHeader.stacked ? 56 : 0
                spacing: 10
                Repeater {
                    model: ["Forge", "Library", "Watch", "Activity"]
                    StoneButton {
                        required property string modelData
                        objectName: "navigationButton_" + modelData
                        persistentMaterial: false
                        pressedWhenSelected: true
                        labelFontWeight: Font.Normal
                        labelTone: selected ? theme.accent : hovered ? theme.text : theme.muted
                        label: modelData
                        selected: bridge.selection === modelData
                        sceneIcon: modelData === "Forge" ? "download" :
                            modelData === "Library" ? "folder" :
                            modelData === "Watch" ? "play" : "activity"
                        // Same Canvas and invariant token as Library's Archive emblems.
                        sceneIconTone: selected ? theme.selection : theme.icon
                        width: Math.max(86, implicitWidth)
                        height: implicitHeight
                        onActivated: window.activateHome(modelData)
                    }
                }
            }
            Row {
                id: utilitiesRow
                objectName: "utilitiesRow"
                anchors.right: parent.right
                y: 1
                spacing: 8
                StoneField {
                    objectName: "globalSearchField"
                    visible: bridge.selection === "Library" || bridge.selection === "Watch"
                    width: focusHeader.searchWidth
                    height: 40
                    focused: searchInput.activeFocus
                    TextField {
                        id: searchInput
                        objectName: "headerSearchInput"
                        Accessible.name: bridge.selection === "Watch" ? "Search saved videos" : "Search library"
                        anchors.fill: parent
                        anchors.leftMargin: 15
                        anchors.rightMargin: 12
                        placeholderText: width < 198 ? "Search…" : bridge.selection === "Watch" ? "Search saved videos…" : "Search your library…"
                        text: bridge.activeSearch
                        color: theme.text
                        placeholderTextColor: theme.muted
                        background: Item {}
                        font.pixelSize: 15
                        onTextEdited: bridge.setActiveSearch(text)
                        onActiveFocusChanged: if (activeFocus) bridge.recordSearchFocus()
                    }
                }
                StoneButton {
                    id: headerXButton
                    objectName: "headerXButton"
                    sceneIcon: "x"
                    quiet: true
                    accessibilityLabel: "VODForge on X"
                    width: 28; height: 40
                    onActivated: bridge.openSocialAccount()
                    LiquidToolTip {
                        x: (headerXButton.width - width) / 2
                        y: headerXButton.height + 6
                        visible: headerXButton.hovered
                        text: "VODForge on X"
                    }
                }
                StoneButton {
                    objectName: "headerSettingsButton"
                    icon: "image://vodforge/icon/settings.png/r" + bridge.themeRevision
                    accessibilityLabel: "Settings"
                    width: 36; height: 40
                    onActivated: settingsPopup.toggleFrom(this)
                }
            }
        }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: window.gutter
        anchors.rightMargin: window.gutter
        anchors.topMargin: 5 + mainFrame.headerHeight
        // Wide windows earn a slightly deeper bottom inset, but not at compact
        // heights: the minimum height is sized for 10 px, and the extra 4 px
        // would push the Run Deck's last pixel row off a 1100x584 window.
        anchors.bottomMargin: 10 + (window.compactHeight ? 0 :
            4 * Math.max(0, Math.min(1, (window.width - 920) / 40)))
        spacing: 2

        Item {
            objectName: "headerGeometrySlot"
            Layout.fillWidth: true
            Layout.preferredHeight: window.nativeToolbarActive
                ? Math.max(0, window.nativeToolbar.toolbarHeight - 5 - mainFrame.headerHeight)
                : focusHeader.height
        }

        Rectangle {
            objectName: "focusHeaderDivider"
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            Layout.topMargin: 0
            color: theme.border
        }

        ScrollView {
            id: forgeViewport
            objectName: "forgeViewport"
            Component.onCompleted: {
                // Internal activity/details panes retain their own scrolling;
                // a trackpad must not drag the static dashboard as a page.
                contentItem.interactive = false
                Qt.callLater(bridge.restorePausedComposer)
            }
            implicitHeight: 0
            implicitWidth: 0
            visible: bridge.selection === "Forge"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumWidth: 0
            Layout.leftMargin: window.forgeHorizontalPad
            Layout.rightMargin: window.forgeHorizontalPad
            Layout.topMargin: window.forgeTopPad - 2
            clip: true
            contentWidth: availableWidth
            contentHeight: forgeScene.height
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical.policy: ScrollBar.AlwaysOff
            ColumnLayout {
            id: forgeScene
            objectName: "forgeScene"
            width: forgeViewport.availableWidth
            // Forge is a dashboard, not an outer scrolling document. Let the
            // bounded live pane yield height before pushing the deck offscreen.
            height: forgeViewport.availableHeight
            spacing: window.compactHeight ? 6 : 8

            ForgeIntroduction {
                objectName: "forgeIntroduction"
                visible: window.forgeIdle
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: window.compactHeight ? 124 : 164
                Layout.maximumHeight: window.compactHeight ? 180 : 290
                compact: window.compactHeight
                headline: bridge.composerResume ? "Resume your download" :
                        bridge.batchLoaded ? "Save a list of links" :
                        window.sourceProblem ? "Check the link" :
                        window.playlistScope ? "Choose what to save" :
                        window.hasLink ? "Review your link" : "Save video or audio"
                description: bridge.composerResume ? "Continue from your saved settings." :
                        bridge.batchLoaded ? bridge.batchSummary :
                        window.sourceProblem ? window.sourceProblem :
                        window.playlistScope === "video" ? "Save just this video, choose a few, or review the entire playlist." :
                        window.playlistScope === "list" ? "Choose individual videos or review the whole playlist before downloading." :
                        window.hasLink ? "Check the title and creator with Preview, or start the download now." :
                        "Paste one link or pick videos from a playlist."
            }

            RowLayout {
                id: forgeCommandRow
                objectName: "forgeCommandRow"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredHeight: 48
                spacing: 8
                StoneField {
                    objectName: "forgeUrlField"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 48
                    Layout.rightMargin: 4
                    focused: urlInput.activeFocus
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 16
                        anchors.rightMargin: 9
                        Image {
                            source: "image://vodforge/icon/link-2.png/r" + bridge.themeRevision
                            Layout.preferredWidth: 25
                            Layout.preferredHeight: 20
                            fillMode: Image.PreserveAspectFit
                        }
                        TextField {
                            id: urlInput
                            objectName: "forgeUrlInput"
                            Layout.fillWidth: true
                            placeholderText: "Paste a video or playlist link"
                            Accessible.name: "Video or playlist link"
                            selectByMouse: true
                            color: theme.text
                            placeholderTextColor: theme.muted
                            background: Item {}
                            font.pixelSize: 16
                            onAccepted: window.submitComposer()
                            onTextChanged: { if (bridge) bridge.sourceInputChanged(text) }
                        }
                        Rectangle {
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: 26
                            color: theme.border
                        }
                        StoneButton {
                            objectName: "forgeFormatButton"
                            enabled: !bridge.composerResume
                            label: bridge.composerResume ? (bridge.pausedOutput.format || "") : window.outputFormat + "  ▾"
                            Layout.preferredWidth: Math.max(92, implicitWidth)
                            Layout.preferredHeight: 38
                            onActivated: { formatMenu.anchorItem = this; formatMenu.toggleFrom(this) }
                        }
                    }
                }
                StoneButton {
                    objectName: "forgeDownloadButton"
                    label: window.pasteReady ? "Paste link" : bridge.composerResume ? "Resume" : window.reviewWholeList ? "Review all" :
                           window.playlistScope === "video" ? (bridge.running ? "Queue video" : "This video") :
                           bridge.running ? "Queue" : "Download"
                    emphasized: true
                    enabled: !window.sourceProblem
                    primary: !window.pasteReady || !window.savedSelection
                    Layout.preferredWidth: 131
                    Layout.preferredHeight: 44
                    onActivated: window.submitComposer()
                }
                StoneButton {
                    objectName: "forgeOptionsButton"
                    label: bridge.composerResume ? "New link" : "Options"
                    Layout.preferredWidth: 106
                    Layout.preferredHeight: 46
                    onActivated: {
                        if (bridge.composerResume) {
                            urlInput.clear()
                            urlInput.forceActiveFocus()
                        } else optionsMenu.toggleFrom(this)
                    }
                }
            }

            RowLayout {
                id: forgeLocalRow
                objectName: "forgeLocalRow"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredHeight: 44
                spacing: window.forgeDensity === "compact" ? 4 : 9
                RowLayout {
                    id: forgeComposerAuxRow
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 9
                    Layout.leftMargin: 6
                    Text {
                        objectName: "forgeOutputSummary"
                        text: window.outputSummary
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 14
                        Layout.preferredWidth: Math.ceil(implicitWidth) + 3
                        Layout.maximumWidth: Layout.preferredWidth
                        Layout.minimumWidth: 0
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        color: theme.border
                        Layout.preferredWidth: 1
                        Layout.preferredHeight: 16
                    }
                    OutputPathField {
                        id: forgeDestination
                        objectName: "forgeDestinationField"
                        Layout.preferredWidth: window.forgeDensity === "compact" ? 152 : 186
                        Layout.minimumWidth: 110
                        Layout.preferredHeight: 34
                        path: bridge.composerResume ? (bridge.pausedOutput.folder || "") : bridge.outputPath
                        shortName: true
                        interactive: !bridge.composerResume
                        accessibilityLabel: "Choose output folder. " + path
                        onActivated: window.openOutputFolderDialog()
                    }
                    Item { Layout.fillWidth: true; Layout.preferredWidth: 1 }
                }
                StoneButton {
                    objectName: "forgePreviewButton"
                    label: "Preview"
                    visible: window.hasLink && !window.sourceProblem && !bridge.batchLoaded && !bridge.composerResume && !window.playlistScope
                    enabled: bridge.forgePreview.phase !== "loading"
                    emphasized: true
                    Layout.preferredHeight: 40
                    onActivated: bridge.previewMetadata(urlInput.text, window.outputFormat)
                }
                StoneButton {
                    id: choosePlaylistButton
                    objectName: "forgeChoosePlaylist"
                    label: "Choose videos"
                    visible: window.playlistScope.length > 0
                    emphasized: true
                    Layout.preferredHeight: 40
                    onActivated: playlistPicker.review(false)
                }
                StoneButton {
                    objectName: "forgeAlternateScope"
                    visible: window.playlistScope === "video"
                    label: window.reviewWholeList ? (bridge.running ? "Queue video" : "This video") : "Review all"
                    Layout.preferredHeight: 40
                    onActivated: {
                        if (window.reviewWholeList) bridge.submitThisVideo(urlInput.text, window.outputFormat)
                        else playlistPicker.review(true)
                    }
                }
                StoneButton {
                    objectName: "forgeLoadListButton"
                    label: bridge.batchLoaded ? "List loaded" : "Load list"
                    sceneIcon: window.width < 920 && window.hasLink ? "" : "list"
                    selected: bridge.batchLoaded
                    Accessible.checkable: true
                    Accessible.onToggleAction: Accessible.pressAction()
                    Accessible.checked: bridge.batchLoaded
                    Layout.preferredHeight: 40
                    visible: true
                    LiquidToolTip { visible: parent.hovered; text: bridge.batchLoaded ? "Clear this list" : "Open a text file of links" }
                    onActivated: bridge.batchLoaded ? bridge.clearBatchList() : urlListDialog.open()
                }
                StoneButton {
                    objectName: "forgeCreateVideoButton"
                    visible: !choosePlaylistButton.visible && !window.forgeIdle
                    label: "Create video"
                    sceneIcon: "videos"
                    Layout.preferredHeight: 40
                    onActivated: localConversionPopup.toggleFrom(this)
                }
            }

            RowLayout {
                objectName: "forgeLocalStart"
                visible: window.forgeIdle
                Layout.fillWidth: true
                Layout.topMargin: window.compactHeight ? 34 : 42
                spacing: 12
                Text {
                    text: "From this computer"
                    color: theme.muted
                    font.pixelSize: 15
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                    color: theme.border
                }
                StoneButton {
                    objectName: "forgeImportButton"
                    label: "Import media"
                    sceneIcon: "folder"
                    onActivated: libraryImportDialog.open()
                    LiquidToolTip { visible: parent.hovered; text: "Add files to your Library in their current location" }
                }
                StoneButton {
                    objectName: "forgeStartCreateVideo"
                    label: "Create video"
                    sceneIcon: "videos"
                    onActivated: localConversionPopup.toggleFrom(this)
                    LiquidToolTip { visible: parent.hovered; text: "Pair a still image with an MP3" }
                }
            }

            Text {
                objectName: "forgeStartupRecoveryNotice"
                Layout.fillWidth: true
                visible: text.length > 0
                text: [bridge.startupRunRecoveryNotice, !window.forgeIdle ? window.sourceProblem : ""].filter(Boolean).join("\n")
                color: theme.warning
                font.pixelSize: 14
                wrapMode: Text.WordWrap
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }

            Item {
                id: forgeSelectedMedia
                // Size the artwork from the space the page assigns. Feeding its
                // aspect ratio back into that allocation creates a layout loop.
                readonly property int gap: window.compactHeight ? 16 : 28
                readonly property bool prominent: (window.savedSelection && !forgeLivePane.technical) || window.showingForgePreview
                visible: !window.forgeIdle
                Layout.fillWidth: true
                Layout.fillHeight: prominent
                Layout.minimumHeight: prominent ? (window.compactHeight ? 124 : 164) : (window.compactHeight ? 70 : 96)
                Layout.preferredHeight: prominent ? 244 : (window.compactHeight ? 70 : 128)
                Layout.maximumHeight: prominent ? 332 : Number.POSITIVE_INFINITY
                Layout.topMargin: window.compactHeight ? 6 : 18
                Item {
                    objectName: "forgeHeroArtwork"
                    id: forgeArtwork
                    anchors.verticalCenter: parent.verticalCenter
                    width: forgeSelectedMedia.prominent ?
                        Math.min(forgeScene.width * 0.44, 508, Math.max(192, (forgeSelectedMedia.height - 12) * 16 / 9)) :
                        (window.compactHeight ? 120 : 170)
                    height: width * 9 / 16
                    ArtworkImage {
                        objectName: "forgeHeroMediaImage"
                        anchors.fill: parent
                        source: window.selectedForgeRun.artwork || ""
                        cover: true
                        inset: 0
                    }
                    Rectangle {
                        anchors.fill: parent
                        visible: !window.selectedForgeRun.artwork
                        radius: 9
                        color: theme.surface_2
                        border.color: theme.border
                    }
                    Image {
                        anchors.centerIn: parent
                        width: window.compactHeight ? 48 : 68
                        height: width
                        visible: !window.selectedForgeRun.artwork
                        source: assetUrl + "brand/icon-180.png"
                        fillMode: Image.PreserveAspectFit
                        smooth: true
                    }
                    Rectangle {
                        objectName: "forgeHeroDurationBadge"
                        visible: !!window.selectedForgeRun.duration
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.rightMargin: 6
                        anchors.bottomMargin: 6
                        width: durationText.implicitWidth + 8
                        height: durationText.implicitHeight + 2
                        color: "#08090a"
                        Text {
                            id: durationText
                            anchors.centerIn: parent
                            text: window.selectedForgeRun.duration || ""
                            color: "#ffffff"
                            font.pixelSize: 10
                            font.bold: true
                        }
                    }
                }
                ColumnLayout {
                    anchors.left: forgeArtwork.right
                    anchors.leftMargin: forgeSelectedMedia.gap
                    anchors.right: forgePercentage.visible ? forgePercentage.left : parent.right
                    anchors.rightMargin: forgePercentage.visible ? forgeSelectedMedia.gap : 0
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: window.compactHeight ? 4 : 8
                    Text {
                        id: forgeSelectedTitle
                        objectName: "forgeSelectedTitle"
                        Accessible.name: text
                        HoverHandler { id: forgeTitleHover }
                        LiquidToolTip { objectName: "forgeSelectedTitleTip"; visible: forgeTitleHover.hovered && forgeSelectedTitle.truncated; text: forgeSelectedTitle.text; pointerX: forgeTitleHover.point.position.x }
                        text: window.selectedForgeRun.title || ""
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: forgeSelectedMedia.prominent && forgeSelectedMedia.height >= (window.compactHeight ? 152 : 192) ? 2 : 1
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        elide: Text.ElideRight
                        color: theme.text
                        font.pixelSize: forgeSelectedMedia.prominent ? (window.compactHeight ? 26 : 32) :
                                (window.compactHeight ? 21 : 24)
                        font.bold: true
                    }
                    Text {
                        objectName: "forgeSelectedStatus"
                        text: window.previewFacts.audio || window.selectedForgeRun.status || ""
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        elide: Text.ElideRight
                        color: runStatusTone.colorFor(window.selectedForgeRun.kind,
                                                      window.selectedForgeToneStatus, theme)
                        font.pixelSize: window.compactHeight ? 13 : 15
                    }
                    Item {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        readonly property bool withPlaylist: !!savedPlaylist.playlist && forgeSelectedMedia.prominent
                        visible: !!runDetails.text || withPlaylist
                        implicitHeight: Math.max(runDetails.implicitHeight, withPlaylist ? savedPlaylist.implicitHeight : 0)
                        Text {
                            id: runDetails
                            textFormat: Text.PlainText
                            visible: text.length > 0
                            objectName: "forgeRunDescription"
                            text: window.previewFacts.transfer ?
                                [bridge.forgePreview.creator, window.previewFacts.transfer].filter(Boolean).join("  ·  ") :
                                [window.selectedForgeRun.detail,
                                   window.forgeShowsActivity ? window.selectedForgeRun.outputLabel : ""].filter(Boolean).join("  ·  ")
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, Math.max(0, parent.width - (parent.withPlaylist ? savedPlaylist.width + 6 : 0)))
                            elide: Text.ElideRight
                            color: theme.muted
                            font.pixelSize: window.compactHeight ? 13 : 15
                        }
                        StoneButton {
                            id: savedPlaylist
                            objectName: "forgeOpenPlaylist"
                            readonly property string playlist: window.savedSelection ? window.forgeSelectedFacts.playlistTitle || "" : ""
                            visible: parent.withPlaylist
                            sceneIcon: "list"
                            label: "Playlist  ·  " + playlist
                            accessibilityLabel: "Open saved playlist " + playlist
                            size: "compact"
                            emphasized: true
                            anchors.verticalCenter: parent.verticalCenter
                            x: runDetails.width > 0 ? runDetails.width + 6 : 0
                            width: Math.min(implicitWidth, parent.width * (runDetails.text ? 0.62 : 1))
                            onActivated: bridge.openSavedPlaylist(window.selectedForgeRun.owner)
                            LiquidToolTip { visible: parent.hovered; text: parent.accessibilityLabel }
                        }
                    }
                    Text {
                        objectName: "savedMediaSummary"
                        visible: forgeSelectedMedia.prominent && window.savedSelection && text.length > 0
                        // A playlist and its only recorded folder often share a name.
                        text: window.savedSelection && window.forgeSelectedFacts.summary !== savedPlaylist.playlist
                              ? (window.forgeSelectedFacts.summary || "") : ""
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        elide: Text.ElideMiddle
                        color: theme.muted
                        font.pixelSize: window.compactHeight ? 13 : 15
                        HoverHandler { id: summaryHover }
                        LiquidToolTip { visible: summaryHover.hovered && parent.truncated; text: parent.text }
                    }
                    RowLayout {
                        visible: window.showingForgePreview
                        StoneButton {
                            visible: window.pasteReady && bridge.forgePreview.canStart
                            label: "Save as " + bridge.forgePreview.type
                            Layout.preferredHeight: 40
                            onActivated: bridge.startPreviewDownload()
                        }
                        StoneButton {
                            objectName: "forgeTrackButton"
                            label: "Audio track  ▾"
                            accessibilityLabel: "Choose an audio track. " + (window.previewFacts.audio || "")
                            visible: (window.previewFacts.choices || []).length > 0
                            Layout.preferredHeight: 40
                            selected: !!window.previewFacts.track
                            onActivated: {
                                previewTrackMenu.anchorItem = this
                                previewTrackMenu.previewOwner = window.previewFacts.owner
                                previewTrackMenu.toggleFrom(this)
                            }
                            LiquidToolTip { visible: parent.hovered && !previewTrackMenu.visible; text: "Choose a language for this video. Original audio copies the chosen stream without conversion." }
                        }
                        StoneButton {
                            objectName: "forgeClosePreview"
                            label: "Close preview"
                            Layout.preferredHeight: 40
                            onActivated: bridge.dismissSourcePreview()
                        }
                    }
                }
                Text {
                    id: forgePercentage
                    objectName: "forgeSelectedProgressLabel"
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    visible: window.selectedForgeRun.kind === "active" || (window.showingForgePreview && bridge.forgePreview.phase === "failed")
                    text: window.showingForgePreview ?
                          (bridge.forgePreview.phase === "failed" ? "Failed" : "…") :
                          runStatusTone.progressLabel(window.selectedForgeRun.kind,
                                                      window.selectedForgeRun.status,
                                                      window.selectedForgeRun.progress)
                    color: runStatusTone.colorFor(window.selectedForgeRun.kind,
                                                  window.selectedForgeToneStatus, theme)
                    font.pixelSize: window.selectedForgeRun.kind === "terminal" ?
                                        (window.compactHeight ? 18 : 22) :
                                        (window.compactHeight ? 28 : 34)
                }
            }

            RunProgress {
                objectName: "forgeSelectedProgress"
                visible: window.selectedForgeRun.kind === "active" || window.selectedForgeToneStatus === "Paused"
                Layout.fillWidth: true
                Layout.preferredHeight: 5
                kind: window.selectedForgeRun.kind || ""
                status: window.selectedForgeToneStatus
                progress: window.selectedForgeRun.progress || 0
            }

            RowLayout {
                id: forgeSelectedActionRow
                // Reserve readable selected-run context before admitting the
                // full horizontal action strip. No height-driven wrap.
                readonly property real inlineActionWidth: window.selectedForgeRun.kind === "completed" ?
                    84 + 142 + 136 + 16 + (window.selectedForgeRun.retrySidecarsOnly === true ? 136 + 150 + 80 + 24 : 0) :
                    window.selectedForgeRun.kind === "terminal" ? 82 + 150 + 80 + 16 + (bridge.runHasSavedFile(window.selectedForgeRun.runId || "") ? 144 : 0) : 0
                readonly property bool useOverflow: forgeViewport.availableWidth < inlineActionWidth + 282
                visible: !window.forgeIdle && !window.showingForgePreview
                Layout.fillWidth: true
                Layout.minimumHeight: 32
                spacing: 8
                StoneButton {
                    objectName: "forgeDetailsButton"
                    label: window.savedSelection ? "File details" : "Output details"
                    size: "inline"
                    emphasized: true
                    Layout.preferredWidth: 126
                    onActivated: outputDetailsPopup.toggleFrom(this)
                }
                ActivityDetailsToggle {
                    objectName: "forgeActivityDetails"
                    technical: forgeLivePane.technical
                    onDetailRequested: function(value) {
                        forgeLivePane.technical = value
                        if (value) bridge.openTechnicalDetails()
                    }
                }
                Item { Layout.fillWidth: true }
                Item {
                    id: forgeAdaptiveActions
                    objectName: "forgeAdaptiveActions"
                    readonly property bool hasActions: forgeCompletedActions.owner.length > 0 || window.selectedForgeRun.kind === "terminal"
                    visible: forgeSelectedActionRow.useOverflow && hasActions
                    implicitWidth: forgeAdaptivePrimary.width + 8 + forgeMoreActions.implicitWidth
                    implicitHeight: 28
                    width: implicitWidth
                    height: implicitHeight
                    Item {
                        id: forgeAdaptivePrimary
                        objectName: "forgeAdaptivePrimary"
                        width: window.selectedForgeRun.kind === "completed" ? forgePlayControl.width + 8 + forgeLibraryControl.width : forgeRetryControl.width + 8 + forgeIssuesControl.width
                        height: 32
                    }
                    StoneButton {
                        id: forgeMoreActions
                        objectName: "forgeMoreActions"
                        x: forgeAdaptivePrimary.width + 8
                        label: "More actions"
                        size: "inline"
                        onActivated: { forgeSecondaryPopup.anchorItem = this; forgeSecondaryPopup.toggleFrom(this) }
                    }
                }
                Row {
                    id: forgeCompletedActions
                    objectName: "forgeCompletedActions"
                    readonly property string owner: window.selectedForgeRun.kind === "completed" ?
                                                        (window.selectedForgeRun.owner || "") : ""
                    visible: owner.length > 0
                    spacing: 8
                    StoneButton {
                        id: forgePlayControl
                        objectName: "forgeCompletedPlay"
                        Connections { target: forgePlayControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgePlayControl; property: "x"; value: 0; when: forgeSelectedActionRow.useOverflow && forgePlayControl.primaryAction }
                        Binding { target: forgePlayControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgePlayControl.primaryAction }
                        readonly property bool primaryAction: true
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeCompletedActions) : forgeCompletedActions
                        readonly property bool available: forgeCompletedActions.owner.length > 0
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        enabled: bridge.libraryOwnerHasSavedFile(forgeCompletedActions.owner)
                        deepHover: true
                        label: "Play"; primary: window.pasteReady; size: "inline"
                        width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : 84
                        onActivated: bridge.openLibraryOwner(forgeCompletedActions.owner)
                    }
                    StoneButton {
                        id: forgeLibraryControl
                        objectName: "forgeCompletedShowInLibrary"
                        Connections { target: forgeLibraryControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgeLibraryControl; property: "x"; value: forgePlayControl.width + 8; when: forgeSelectedActionRow.useOverflow && forgeLibraryControl.primaryAction }
                        Binding { target: forgeLibraryControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeLibraryControl.primaryAction }
                        readonly property bool primaryAction: true
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeCompletedActions) : forgeCompletedActions
                        readonly property bool available: forgeCompletedActions.owner.length > 0
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        deepHover: true
                        label: "Show in Library"; size: "inline"
                        width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : 142
                        onActivated: { if (bridge.openLibraryDetails(forgeCompletedActions.owner)) bridge.select("Library") }
                    }
                    StoneButton {
                        id: forgeFolderControl
                        objectName: "forgeCompletedShowInFolder"
                        Connections { target: forgeFolderControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgeFolderControl; property: "x"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeFolderControl.primaryAction }
                        Binding { target: forgeFolderControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeFolderControl.primaryAction }
                        readonly property bool primaryAction: false
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeCompletedActions) : forgeCompletedActions
                        readonly property bool available: forgeCompletedActions.owner.length > 0
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        enabled: bridge.libraryOwnerHasSavedFile(forgeCompletedActions.owner)
                        deepHover: true
                        label: "Show in Folder"; size: "inline"
                        width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : 136
                        onActivated: bridge.openLibraryFolder(forgeCompletedActions.owner)
                    }
                }
                Row {
                    id: forgeFailedActions
                    objectName: "forgeFailedActions"
                    visible: window.selectedForgeRun.kind === "terminal" || window.selectedForgeRun.retrySidecarsOnly === true
                    spacing: 8
                    StoneButton {
                        id: forgeRetryControl
                        objectName: "forgeFailedRetry"
                        Connections { target: forgeRetryControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgeRetryControl; property: "x"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeRetryControl.primaryAction }
                        Binding { target: forgeRetryControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeRetryControl.primaryAction }
                        readonly property bool primaryAction: window.selectedForgeRun.kind !== "completed"
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeFailedActions) : forgeFailedActions
                        readonly property bool available: window.selectedForgeRun.kind === "terminal" || window.selectedForgeRun.retrySidecarsOnly === true
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        label: window.selectedForgeRun.retryLabel || (window.selectedForgeRun.status === "Paused" ? "Resume" : "Retry")
                        enabled: window.selectedForgeRun.retryEnabled !== false
                        size: "inline"; width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : window.selectedForgeRun.retrySidecarsOnly === true ? 136 : 82; deepHover: true
                        onActivated: {
                            if (window.selectedForgeRun.status === "Paused" || window.selectedForgeRun.retrySidecarsOnly === true) { bridge.retryTerminal(window.selectedForgeRun.runId); return }
                            forgeRetryPopup.runId = window.selectedForgeRun.runId
                            forgeRetryPopup.anchorItem = this
                            forgeRetryPopup.toggleFrom(this)
                        }
                    }
                    StoneButton {
                        id: forgeIssuesControl
                        objectName: "forgeFailedIssues"
                        Connections { target: forgeIssuesControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgeIssuesControl; property: "x"; value: forgeRetryControl.width + 8; when: forgeSelectedActionRow.useOverflow && forgeIssuesControl.primaryAction }
                        Binding { target: forgeIssuesControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeIssuesControl.primaryAction }
                        readonly property bool primaryAction: window.selectedForgeRun.kind !== "completed"
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeFailedActions) : forgeFailedActions
                        readonly property bool available: window.selectedForgeRun.kind === "terminal" || window.selectedForgeRun.retrySidecarsOnly === true
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        label: window.selectedForgeRun.reviewLabel || "Issues & Recovery"
                        emphasized: !!window.selectedForgeRun.reviewLabel
                        size: "inline"; width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : 150; deepHover: true
                        onActivated: {
                            const run = window.selectedForgeRun
                            if (run.recoveryHint === "access") {
                                accessPopup.returnToSettings = false
                                accessPopup.returnToOptions = false
                                accessPopup.open()
                            } else if (run.recoveryHint === "update") {
                                updatePopup.open()
                                bridge.checkForUpdates()
                            } else if (run.recoveryHint === "preview") {
                                bridge.reviewFailedTrack(run.runId, urlInput.text)
                            } else if (run.reviewLabel && run.recoveryHint !== "source") {
                                bridge.openRunRetrySettings(run.runId)
                            } else bridge.openRunIssues(run.runId)
                        }
                    }
                    StoneButton {
                        id: forgeFailedFolderControl
                        objectName: "forgeFailedFolder"
                        Connections { target: forgeFailedFolderControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgeFailedFolderControl; property: "x"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeFailedFolderControl.primaryAction }
                        Binding { target: forgeFailedFolderControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeFailedFolderControl.primaryAction }
                        readonly property bool primaryAction: false
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeFailedActions) : forgeFailedActions
                        label: "Show in Folder"; size: "inline"; width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : 136; deepHover: true
                        readonly property bool available: window.selectedForgeRun.kind === "terminal" && bridge.runHasSavedFile(window.selectedForgeRun.runId || "")
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        onActivated: bridge.openRunFolder(window.selectedForgeRun.runId)
                    }
                    StoneButton {
                        id: forgeRemoveControl
                        objectName: "forgeFailedRemove"
                        Connections { target: forgeRemoveControl; function onActivated() { forgeSecondaryPopup.close() } }
                        Binding { target: forgeRemoveControl; property: "x"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeRemoveControl.primaryAction }
                        Binding { target: forgeRemoveControl; property: "y"; value: 0; when: forgeSelectedActionRow.useOverflow && forgeRemoveControl.primaryAction }
                        readonly property bool primaryAction: false
                        parent: forgeSelectedActionRow.useOverflow ?
                            (primaryAction ? forgeAdaptivePrimary : forgeFailedActions) : forgeFailedActions
                        readonly property bool available: (window.selectedForgeRun.kind === "terminal" || window.selectedForgeRun.retrySidecarsOnly === true) &&
                            window.selectedForgeRun.removable !== false
                        visible: available && (!forgeSelectedActionRow.useOverflow || primaryAction)
                        label: "Remove"; size: "inline"; width: forgeSelectedActionRow.useOverflow ? (primaryAction ? Math.min(implicitWidth, 190) : forgeSecondaryActions.width) : 80; deepHover: true
                        enabled: !bridge.fileActionBusy
                        onActivated: bridge.requestRunRemoval(window.selectedForgeRun.runId)
                    }
                }
            }

            PageScrollView {
                id: forgeLivePane
                objectName: "forgeActivityViewport"
                property bool technical: false
                visible: window.forgeShowsActivity || (window.savedSelection && technical)
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredHeight: window.compactHeight ? 92 : 144
                Layout.minimumHeight: 32
                Layout.topMargin: 4
                implicitHeight: 0
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ActivityLines {
                    objectName: "forgeActivityLines"
                    width: forgeLivePane.availableWidth
                    technical: forgeLivePane.technical
                    activityText: !forgeLivePane.visible ? "" :
                            forgeLivePane.technical ? bridge.forgeActivity.technical : bridge.forgeActivity.friendly
                }
            }

            Item {
                Layout.fillHeight: true
                Layout.preferredHeight: forgeSelectedMedia.prominent ? 12 : 0
                visible: !forgeLivePane.visible
            }

            RunDeck {
                id: forgeRunDeck
                objectName: "forgeRunDeck"
                visible: workRecords.length > 0
                appBridge: bridge
                compact: window.compactHeight
                headerActions: forgeActiveActionsComponent
                headerActionsEnabled: bridge.running
                hoverAdmissible: window.menuNavigationAllowed
                Layout.fillWidth: true
                Layout.preferredHeight: implicitHeight
                Layout.minimumHeight: implicitHeight
            }
        }
        }

        LibraryScene {
            id: libraryBrowseScene
            onPlaylistRequested: function(source) { playlistPicker.review(true, source) }
            visible: bridge.selection === "Library"
            Layout.fillWidth: true
            Layout.fillHeight: true
            appBridge: bridge
            onAnnotationRequested: function(index) {
                if (bridge.openAnnotation(index)) annotationPopup.open()
            }
            onAnnotationOwnerRequested: function(owner) {
                if (bridge.openAnnotationOwner(owner)) annotationPopup.openFromLibrary(owner)
            }
            onActionsRequested: function(owner, anchor, scrollViewport, point) {
                window.selectedSavedOwner = owner
                libraryItemPopup.anchorItem = anchor
                libraryItemPopup.anchorPoint = point || null
                libraryItemPopup.scrollViewport = scrollViewport
                libraryItemPopup.toggleFrom(anchor)
            }
            onCollectionRequested: {
                collectionPopup.selectionPreset = []
                collectionPopup.open()
            }
            onSelectionActionRequested: function(action, owners) {
                if (!owners.length) return
                if (action === "check") {
                    fileReviewDialog.review(owners)
                } else if (action === "collection") {
                    var annotationOwners = bridge.collectionOwnersForArchiveSelection(owners)
                    if (annotationOwners.length) {
                        collectionTargetPopup.selectedOwners = annotationOwners
                        collectionTargetPopup.open()
                    }
                } else if (action === "move") {
                    window.pendingFileOwners = owners.slice()
                    libraryMoveFolderDialog.open()
                } else if (action === "delete") {
                    if (bridge.startFileActions("delete", owners, Qt.url("")))
                        fileActionPopup.open()
                }
            }
            onImportRequested: libraryImportDialog.open()
        }
        WatchScene {
            id: watchBrowseScene
            objectName: "watchBrowseScene"
            onImportRequested: libraryImportDialog.open()
            visible: bridge.selection === "Watch" &&
                     (bridge.playbackUrl.toString().length === 0 || window.browseWhilePlaying)
            Layout.fillWidth: true
            Layout.fillHeight: true
            appBridge: bridge
        }
        PlayerScene {
            id: playerScene
            objectName: "watchPlayerScene"
            allowShortcuts: window.menuNavigationAllowed && !window.editingText &&
                !(window.nativeToolbar && window.nativeToolbar.searchFocused)
            visible: bridge.selection === "Watch" && bridge.playbackUrl.toString().length > 0 &&
                     !window.browseWhilePlaying
            Layout.fillWidth: true
            Layout.fillHeight: true
            appBridge: bridge
            player: window.mediaPlayer
            volume: window.playerVolume
            onCloseRequested: {
                playerScene.presentationMode = "embedded"
                if (window.mediaPlayer && window.mediaPlayer.playbackState === MediaPlayer.PlayingState) {
                    window.browseWhilePlaying = true
                    bridge.returnToPlaybackOrigin()
                } else {
                    bridge.closePlayback()
                }
            }
            onVolumeRequested: function(value) { window.playerVolume = value }
            onRetryRequested: function(generation) {
                const keepBrowsing = window.browseWhilePlaying
                if (bridge.retryPlayback(generation)) window.browseWhilePlaying = keepBrowsing
            }
            onEditDetailsRequested: function(owner) {
                if (bridge.openAnnotationOwner(owner)) annotationPopup.open()
            }
        }
        ActivityScene {
            visible: bridge.selection === "Activity"
            Layout.fillWidth: true
            Layout.fillHeight: true
            appBridge: bridge
        }
    }

    Item {
        id: miniPlayer
        objectName: "miniPlayer"
        parent: window.contentItem
        z: 100
        width: 272
        height: 182
        visible: window.miniPlayerActive && bridge.playbackUrl.toString().length > 0
        function snap() {
            x = window.miniPlayerCorner % 2 ? window.width - width - 16 : 16
            y = window.miniPlayerCorner >= 2 ? window.height - height - 16 : 62
        }
        onVisibleChanged: { if (visible) Qt.callLater(snap) }
        Connections {
            target: window
            function onWidthChanged() { if (miniPlayer.visible) miniPlayer.snap() }
            function onHeightChanged() { if (miniPlayer.visible) miniPlayer.snap() }
        }
        HoverHandler { id: miniHover }
        StoneField { anchors.fill: parent }
        VideoOutput {
            id: miniVideoSurface
            objectName: "miniVideoSurface"
            x: 6; y: 6; width: parent.width - 12; height: 145
            fillMode: VideoOutput.PreserveAspectFit
            endOfStreamPolicy: VideoOutput.KeepLastFrame
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.OpenHandCursor
            drag.target: miniPlayer
            drag.minimumX: 8
            drag.maximumX: window.width - miniPlayer.width - 8
            drag.minimumY: 56
            drag.maximumY: window.height - miniPlayer.height - 8
            onClicked: window.expandMiniPlayer()
            onReleased: {
                if (!miniPlayer.visible) return
                window.miniPlayerCorner = (miniPlayer.y + miniPlayer.height / 2 < window.height / 2 ? 0 : 2) +
                    (miniPlayer.x + miniPlayer.width / 2 < window.width / 2 ? 0 : 1)
                miniPlayer.snap()
            }
        }
        Text {
            x: 10; y: 155; width: parent.width - 20
            text: bridge.playerScene.title || "Playing video"
            color: theme.text; font.pixelSize: 12; elide: Text.ElideRight
        }
        Row {
            visible: miniHover.hovered
            x: 10; y: 10; spacing: 5
            StoneButton {
                objectName: "miniPlayerPause"
                sceneIcon: window.mediaPlayer && window.mediaPlayer.playbackState === MediaPlayer.PlayingState ? "pause" : "play"
                accessibilityLabel: sceneIcon === "pause" ? "Pause mini player" : "Play mini player"
                width: 32; height: 30
                onActivated: playerScene.togglePlayback()
            }
        }
        StoneButton {
            objectName: "miniPlayerClose"
            visible: miniHover.hovered
            x: parent.width - width - 10; y: 10
            label: "×"; accessibilityLabel: "Close mini player"
            width: 32; height: 30
            onActivated: {
                bridge.closePlayback(true)
            }
        }
    }

    StonePopup {
        id: missingMediaPopup
        objectName: "missingMediaPopup"
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(620, window.width - 30)
        height: 280
        padding: 18
        modal: true
        ColumnLayout {
            anchors.fill: parent; spacing: 12
            Text {
                text: bridge.missingMedia.heading || ""
                color: theme.text; font.pixelSize: 22; font.bold: true
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }
            Text {
                id: missingMediaExplanation
                text: bridge.missingMedia.message || ""
                color: theme.muted; font.pixelSize: 14
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Text {
                text: bridge.missingMedia.detail || ""
                textFormat: Text.PlainText
                color: theme.muted; font.pixelSize: 13
                Layout.fillWidth: true; elide: Text.ElideMiddle
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Layout.fillWidth: true
                StoneButton {
                    label: "Find this file…"; emphasized: true
                    Layout.preferredWidth: 160; Layout.preferredHeight: 40
                    onActivated: {
                        window.pendingRelinkOwner = bridge.missingMedia.owner
                        relinkFileDialog.open()
                    }
                }
                StoneButton {
                    visible: bridge.missingMedia.primaryAction === "redownload" || bridge.missingMedia.primaryAction === "open_forge"
                    label: bridge.missingMedia.primaryLabel || "Review in Forge"
                    Accessible.description: missingMediaExplanation.text
                    Layout.preferredWidth: Math.min(250, implicitWidth + 12)
                    Layout.preferredHeight: 40
                    onActivated: {
                        window.missingAction = bridge.missingMedia.primaryAction
                        if (bridge.missingMedia.requiresFolder === "yes") {
                            missingFolderDialog.open()
                        } else {
                            var accepted = window.missingAction === "redownload"
                                ? bridge.redownloadMissingTo()
                                : bridge.openMissingInForge()
                            if (accepted) missingMediaPopup.close()
                        }
                    }
                }
                Item { Layout.fillWidth: true }
                StoneButton { label: "Done"; Layout.preferredWidth: 84; Layout.preferredHeight: 40; onActivated: missingMediaPopup.close() }
            }
        }
    }
    AnchoredPopup {
        id: libraryItemPopup
        objectName: "librarySavedActionsPopup"
        onOpened: bridge.recordLibraryUsage("menu_opened")
        parent: window.contentItem
        preferAbove: true
        alignRight: true
        width: 260
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        ColumnLayout {
            width: parent.width
            spacing: menuMetrics.gap
            StoneButton {
                label: "Open folder"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { bridge.openLibraryFolder(window.selectedSavedOwner); libraryItemPopup.close() }
            }
            StoneButton {
                label: "Check file…"
                objectName: "libraryCheckOneFile"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    libraryItemPopup.close()
                    fileReviewDialog.review([window.selectedSavedOwner])
                }
            }
            StoneButton {
                label: "Copy media path"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { bridge.copyLibraryPath(window.selectedSavedOwner); libraryItemPopup.close() }
            }
            StoneButton {
                label: "Find this file…"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    window.pendingRelinkOwner = window.selectedSavedOwner
                    libraryItemPopup.close()
                    relinkFileDialog.open()
                }
            }
            StoneButton {
                label: "Edit notes, tags & category"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    if (bridge.openAnnotationOwner(window.selectedSavedOwner)) {
                        libraryItemPopup.close()
                        annotationPopup.openFromLibrary(window.selectedSavedOwner)
                    }
                }
            }
            StoneButton {
                label: "Remove Library card"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    if (bridge.prepareLibraryRemoval(window.selectedSavedOwner)) {
                        libraryItemPopup.close()
                        libraryRemovalPopup.open()
                    }
                }
            }
            StoneButton {
                label: "Move media to…"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    window.pendingFileOwners = [window.selectedSavedOwner]
                    libraryItemPopup.close()
                    libraryMoveFolderDialog.open()
                }
            }
            StoneButton {
                label: "Move media to " + bridge.trashName
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    libraryItemPopup.close()
                    if (bridge.startFileAction("delete", window.selectedSavedOwner, Qt.url(""))) {
                        fileActionPopup.open()
                    }
                }
            }
        }
    }
    StonePopup {
        id: fileActionPopup
        objectName: "libraryFileActionPopup"
        onAboutToHide: bridge.dismissFileActionReview()
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(490, window.width - 40)
        height: Math.min(window.height - topMargin - bottomMargin,
                fileActionContent.implicitHeight + topPadding + bottomPadding)
        padding: 18
        modal: true
        closePolicy: bridge.fileActionBusy ? Popup.NoAutoClose : Popup.CloseOnEscape
        ColumnLayout {
            id: fileActionContent
            anchors.fill: parent
            spacing: 12
            Text {
                id: fileActionHeading
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: bridge.fileActionRecovery ? "Review interrupted file change" :
                    bridge.fileActionName === "move" ? "Move saved media" :
                    bridge.fileActionName === "remove_run" ? "Remove run" : "Move to " + bridge.trashName
                color: theme.text
                font.pixelSize: 21
                font.bold: true
            }
            PageScrollView {
                id: fileActionBody
                objectName: "fileActionBodyScroll"
                Layout.fillWidth: true
                // Long reports scroll inside the same shared shell; footer stays visible.
                Layout.preferredHeight: Math.min(fileActionBodyContent.implicitHeight,
                    Math.max(48, window.height - 40 - fileActionPopup.topPadding -
                        fileActionPopup.bottomPadding - fileActionHeading.implicitHeight -
                        fileActionFooter.implicitHeight -
                        (fileActionReviewRow.visible ? fileActionReviewRow.implicitHeight : 0) -
                        fileActionContent.spacing * (fileActionReviewRow.visible ? 3 : 2)))
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                Column {
                    id: fileActionBodyContent
                    width: fileActionBody.availableWidth
                    spacing: 14
                    SelectableText {
                        id: fileActionMessage
                        objectName: "fileActionBodyMessage"
                        width: parent.width
                        text: bridge.fileActionSummary
                        color: theme.muted
                        font.pixelSize: 15
                    }
                    Text {
                        visible: bridge.fileActionPaths.length > 0
                        text: "Verified owned files"
                        color: theme.text; font.pixelSize: 15; font.bold: true
                    }
                    Repeater {
                        model: bridge.fileActionPaths
                        Column {
                            required property string modelData
                            required property int index
                            objectName: "fileActionPathBlock_" + index
                            width: fileActionBodyContent.width
                            spacing: 6
                            Text {
                                objectName: "fileActionPathName_" + index
                                width: parent.width
                                text: modelData.split(/[\\/]/).pop()
                                color: theme.text; font.pixelSize: 14; font.bold: true
                                wrapMode: Text.Wrap
                            }
                            SelectableText {
                                objectName: "fileActionPath_" + index
                                width: parent.width
                                text: modelData
                                color: theme.text; font.pixelSize: 13
                                wrapMode: TextEdit.Wrap
                            }
                            Rectangle {
                                width: parent.width; height: 1
                                color: theme.border
                            }
                        }
                    }
                }
            }
            RowLayout {
                id: fileActionReviewRow
                visible: !!bridge.fileActionReviewOwner
                Layout.fillWidth: true
                StoneButton {
                    objectName: "fileActionFindFile"
                    label: "Find saved file…"
                    Layout.fillWidth: true
                    onActivated: {
                        window.pendingRelinkOwner = bridge.fileActionReviewOwner
                        fileActionPopup.close()
                        relinkFileDialog.open()
                    }
                }
                StoneButton {
                    objectName: "fileActionForgetCard"
                    label: "Remove Library card"
                    Layout.fillWidth: true
                    onActivated: {
                        if (bridge.prepareLibraryRemoval(bridge.fileActionReviewOwner)) {
                            fileActionPopup.close()
                            libraryRemovalPopup.open()
                        }
                    }
                }
            }
            RowLayout {
                id: fileActionFooter
                Layout.fillWidth: true
                StoneButton {
                    objectName: "fileActionConfirmButton"
                    visible: bridge.fileActionEligible
                    label: bridge.fileActionName === "move" ? "Move verified media" : bridge.fileActionName === "remove_run" ? "Remove run" : "Move to " + bridge.trashName
                    Layout.fillWidth: true
                    Layout.preferredHeight: 40
                    onActivated: bridge.confirmFileAction()
                }
                StoneButton {
                    visible: bridge.fileActionRecovery && bridge.fileActionCanFinish
                    label: "Finish move"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 40
                    onActivated: bridge.recoverFileAction(true)
                }
                StoneButton {
                    visible: bridge.fileActionRecovery
                    label: "Keep files as is"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 40
                    onActivated: bridge.recoverFileAction(false)
                }
                Item { Layout.fillWidth: true }
                StoneButton {
                    objectName: "fileActionDismissButton"
                    label: bridge.fileActionName === "move" && bridge.fileActionEligible ? "Cancel" : "Close"
                    enabled: !bridge.fileActionBusy
                    Layout.preferredWidth: 90
                    Layout.preferredHeight: 40
                    onActivated: fileActionPopup.close()
                }
            }
        }
    }
    StonePopup {
        id: closeConfirmPopup
        objectName: "closeConfirmation"
        property string message: ""
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(420, window.width - 32)
        height: closeConfirmColumn.implicitHeight + 32
        padding: 16
        modal: true
        closePolicy: Popup.CloseOnEscape
        ColumnLayout {
            id: closeConfirmColumn
            anchors.fill: parent
            spacing: 12
            Text {
                text: "Close VODForge?"
                color: theme.text
                font.pixelSize: 19
                font.bold: true
            }
            Text {
                objectName: "closeConfirmationMessage"
                text: closeConfirmPopup.message
                color: theme.muted
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                StoneButton {
                    objectName: "closeConfirmationKeepOpen"
                    label: "Keep open"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    onActivated: closeConfirmPopup.close()
                }
                StoneButton {
                    objectName: "closeConfirmationClose"
                    label: "Close anyway"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    onActivated: {
                        window.closeConfirmed = true
                        closeConfirmPopup.close()
                        Qt.callLater(window.close)
                    }
                }
            }
        }
    }
    StonePopup {
        id: libraryRemovalPopup
        objectName: "libraryRemovalConfirmation"
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: 380
        height: 174
        padding: 16
        modal: true
        closePolicy: Popup.CloseOnEscape
        onClosed: bridge.cancelLibraryRemoval()
        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            Text {
                text: "Remove this Library card?"
                color: theme.text
                font.pixelSize: 19
                font.bold: true
            }
            Text {
                text: "The media file and folder stay on your computer."
                color: theme.muted
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                StoneButton {
                    label: "Cancel"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    onActivated: libraryRemovalPopup.close()
                }
                StoneButton {
                    label: "Remove card"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 42
                    onActivated: { bridge.confirmLibraryRemoval(); libraryRemovalPopup.close() }
                }
            }
        }
    }
    StonePopup {
        id: collectionPopup
        objectName: "libraryCollectionPopup"
        property var selectionPreset: []
        property var selectedOwners: []
        property string pickerMode: "videos"
        property string pickerSearch: ""
        function toggleOwners(owners) {
            const next = selectedOwners.slice()
            const allSelected = owners.every(owner => next.indexOf(owner) >= 0)
            for (const owner of owners) {
                const index = next.indexOf(owner)
                if (allSelected && index >= 0) next.splice(index, 1)
                else if (!allSelected && index < 0) next.push(owner)
            }
            selectedOwners = next
        }
        onOpened: {
            selectedOwners = selectionPreset.slice()
            pickerMode = "videos"
            pickerSearch = ""
            collectionName.text = ""
            collectionName.forceActiveFocus()
        }
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(680, window.width - 40)
        topMargin: modalTopMargin(20)
        bottomMargin: 20
        height: Math.min(620, window.height - topMargin - bottomMargin)
        padding: 20
        modal: true
        ColumnLayout {
            anchors.fill: parent
            spacing: 12
            Text { text: "Create a collection"; color: theme.text; font.pixelSize: 23; font.bold: true }
            Text {
                text: "Choose individual media or select every item in a playlist or channel."
                color: theme.muted
                font.pixelSize: 14
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            StoneField {
                Layout.fillWidth: true
                Layout.preferredHeight: 42
                focused: collectionName.activeFocus
                TextField {
                    id: collectionName
                    objectName: "collectionNameInput"
                    Accessible.name: "Collection name"
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    padding: 0
                    verticalAlignment: TextInput.AlignVCenter
                    placeholderText: "Collection name"
                    placeholderTextColor: theme.muted
                    font.pixelSize: 15
                    color: theme.text
                    background: Item {}
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: ["videos", "playlists", "channels"]
                    StoneButton {
                        required property string modelData
                        label: modelData === "videos" ? "Media" : modelData === "playlists" ? "Playlists" : "Channels"
                        selected: collectionPopup.pickerMode === modelData
                        Layout.fillWidth: true
                        Layout.preferredHeight: 36
                        onActivated: collectionPopup.pickerMode = modelData
                    }
                }
            }
            StoneField {
                Layout.fillWidth: true
                Layout.preferredHeight: 38
                focused: collectionSearch.activeFocus
                TextField {
                    id: collectionSearch
                    objectName: "collectionPickerSearch"
                    Accessible.name: "Search media or groups"
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    padding: 0
                    verticalAlignment: TextInput.AlignVCenter
                    placeholderText: "Search media or groups…"
                    placeholderTextColor: theme.muted
                    font.pixelSize: 15
                    text: collectionPopup.pickerSearch
                    onTextEdited: collectionPopup.pickerSearch = text
                    color: theme.text
                    background: Item {}
                }
            }
            ListView {
                id: collectionPickerList
                VerticalScrollChain { scrolledItem: collectionPickerList }
                objectName: "collectionPickerList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 5
                model: collectionPopup.visible ? (bridge.collectionPicker[collectionPopup.pickerMode] || []).filter(
                    row => row.title.toLowerCase().indexOf(collectionPopup.pickerSearch.toLowerCase()) >= 0 ||
                           (row.creator || "").toLowerCase().indexOf(collectionPopup.pickerSearch.toLowerCase()) >= 0
                ) : []
                delegate: StoneButton {
                    id: pickerCard
                    required property var modelData
                    readonly property var owners: collectionPopup.pickerMode === "videos" ? [modelData.owner] : modelData.owners
                    objectName: "collectionPickerCard"
                    width: collectionPickerList.width
                    height: 72
                    label: ""
                    accessibilityLabel: (collectionPopup.pickerMode === "videos" ? "Select media " : "Select all in ") + modelData.title
                    selected: owners.every(owner => collectionPopup.selectedOwners.indexOf(owner) >= 0)
                    onActivated: collectionPopup.toggleOwners(owners)
                    ArtworkImage {
                        objectName: "collectionPickerArtwork"
                        x: pickerCard.artworkFaceInset
                        y: pickerCard.artworkFaceInset
                        width: 86
                        height: pickerCard.height - 2 * pickerCard.artworkFaceInset
                        cover: true
                        inset: 0
                        source: bridge.mediaArtwork(pickerCard.modelData.artworkOwner)
                    }
                    Column {
                        x: 103
                        y: 11
                        width: parent.width - 150
                        spacing: 5
                        Text { width: parent.width; text: pickerCard.modelData.title; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight }
                        Text {
                            width: parent.width
                            textFormat: Text.PlainText
                            text: collectionPopup.pickerMode === "videos" ?
                                pickerCard.modelData.creator + " · " + (pickerCard.modelData.playlist || "No playlist") +
                                (pickerCard.modelData.exportCount > 1 ? " · " + pickerCard.modelData.exportCount + " exports" : "") :
                                "Select all " + pickerCard.modelData.count + " saved item" + (pickerCard.modelData.count === 1 ? "" : "s")
                            color: theme.muted; font.pixelSize: 12; elide: Text.ElideRight
                        }
                    }
                    Text {
                        x: parent.width - 38; y: 21; width: 25
                        text: pickerCard.selected ? "✓" : "○"
                        color: pickerCard.selected ? theme.accent : theme.muted
                        font.pixelSize: 22
                    }
                }
            }
            Text { text: collectionPopup.selectedOwners.length + " selected"; color: theme.muted; font.pixelSize: 13; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                StoneButton { label: "Cancel"; Layout.preferredWidth: 95; Layout.preferredHeight: 40; onActivated: collectionPopup.close() }
                StoneButton {
                    label: "Save"
                    enabled: collectionName.text.trim().length > 0 && collectionPopup.selectedOwners.length > 0
                    primary: enabled
                    Layout.preferredWidth: 95
                    Layout.preferredHeight: 40
                    onActivated: {
                        if (bridge.createCollection(collectionName.text, collectionPopup.selectedOwners))
                            collectionPopup.close()
                    }
                }
            }
        }
    }
    StonePopup {
        id: collectionTargetPopup
        objectName: "libraryCollectionTargetPopup"
        property var selectedOwners: []
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(420, window.width - 40)
        topMargin: modalTopMargin(20)
        bottomMargin: 20
        height: Math.min(430, window.height - topMargin - bottomMargin)
        padding: 16
        modal: true
        ColumnLayout {
            anchors.fill: parent
            spacing: 10
            Text { text: "Add to collection"; color: theme.text; font.pixelSize: 21; font.bold: true }
            Text { text: collectionTargetPopup.selectedOwners.length + " selected item(s)"; color: theme.muted; font.pixelSize: 13 }
            ListView {
                id: collectionTargetList
                VerticalScrollChain { scrolledItem: collectionTargetList }
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 5
                model: window.libraryCategories.slice(1)
                delegate: StoneButton {
                    required property string modelData
                    width: collectionTargetList.width
                    height: 44
                    label: modelData
                    onActivated: {
                        if (bridge.addToCollection(modelData, collectionTargetPopup.selectedOwners))
                            collectionTargetPopup.close()
                    }
                }
            }
            Text {
                visible: collectionTargetList.count === 0
                text: "No collections yet. Create one for these items."
                color: theme.muted
                font.pixelSize: 13
            }
            StoneButton {
                label: "Create new collection…"
                Layout.fillWidth: true
                Layout.preferredHeight: 42
                onActivated: {
                    collectionPopup.selectionPreset = collectionTargetPopup.selectedOwners.slice()
                    collectionTargetPopup.close()
                    collectionPopup.open()
                }
            }
        }
    }
    StonePopup {
        id: annotationPopup
        objectName: "libraryAnnotationPopup"
        function openFromLibrary(owner) {
            open()
            // Carry a visible draft only for the item being organized.
            // Cancelling here leaves the inline editor untouched.
            noteInput.text = libraryBrowseScene.noteForEdit(owner, bridge.annotationValues.note || "")
        }
        // Each opening gets a fresh draft. Choosing a suggestion assigns
        // text directly, so a cancelled category must never survive reopening.
        onAboutToShow: {
            const saved = bridge.annotationValues
            categoryInput.text = saved.category || ""
            tagsInput.text = saved.tags || ""
            noteInput.text = saved.note || ""
        }
        onClosed: annotationCategoryMenu.close()
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(570, window.width - 40)
        topMargin: modalTopMargin(20)
        bottomMargin: 20
        height: Math.min(560, window.height - topMargin - bottomMargin)
        padding: 18
        modal: true
        ColumnLayout {
            anchors.fill: parent
            spacing: 9
            Text { text: "Organize Library item"; color: theme.text; font.pixelSize: 21; font.bold: true }
            Text { text: "Your notes, tags, and category are saved privately."; color: theme.muted; font.pixelSize: 14 }
            Text { text: "Category"; color: theme.muted; font.pixelSize: 13 }
            StoneField {
                Layout.fillWidth: true; Layout.preferredHeight: 40
                TextField {
                    id: categoryInput
                    objectName: "annotationCategoryInput"
                    // A mouse-focus open leaves editing focus in this field.
                    // Escape dismisses its suggestions before the whole dialog.
                    Keys.onEscapePressed: event => {
                        if (annotationCategoryMenu.visible) annotationCategoryMenu.close()
                        else event.accepted = false
                    }
                    anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 46
                    padding: 0; verticalAlignment: TextInput.AlignVCenter
                    placeholderText: "Optional category"
                    color: theme.text; placeholderTextColor: theme.muted
                    font.pixelSize: 15; background: Item {}
                    onActiveFocusChanged: {
                        // Closing the list restores focus here. That return is
                        // not a fresh request to open it again.
                        if (activeFocus && focusReason !== Qt.PopupFocusReason &&
                                window.libraryCategories.length > 1) {
                            annotationCategoryMenu.anchorItem = parent
                            annotationCategoryMenu.open()
                        }
                    }
                }
                StoneButton {
                    id: annotationCategoryButton
                    objectName: "annotationCategoryButton"
                    x: parent.width - 40; y: 3; width: 36; height: 34
                    // No saved categories yet: nothing to choose, so no list.
                    visible: window.libraryCategories.length > 1
                    label: "▾"; size: "inline"
                    onActivated: { annotationCategoryMenu.anchorItem = parent; annotationCategoryMenu.toggleFrom(this) }
                }
            }
            Text { visible: (bridge.annotationValues.sourceTags || []).length > 0; text: "Source tags (read-only)"; color: theme.muted; font.pixelSize: 13 }
            PageScrollView {
                objectName: "annotationSourceTagsScroll"
                visible: (bridge.annotationValues.sourceTags || []).length > 0
                Layout.fillWidth: true
                Layout.preferredHeight: visible ? Math.min(84, annotationSourceTagsFlow.implicitHeight) : 0
                contentWidth: availableWidth
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                Flow {
                    id: annotationSourceTagsFlow
                    width: parent.width
                    height: childrenRect.height
                    spacing: 6
                    Repeater {
                        model: bridge.annotationValues.sourceTags || []
                        StoneButton {
                            objectName: "annotationSourceTagChip"
                            required property string modelData
                            label: modelData
                            accessibilityLabel: "Source tag " + modelData + " (read-only)"
                            size: "inline"
                            width: Math.min(annotationSourceTagsFlow.width, implicitWidth)
                        }
                    }
                }
            }
            Text { text: "Your tags (comma separated)"; color: theme.muted; font.pixelSize: 13 }
            StoneField {
                Layout.fillWidth: true; Layout.preferredHeight: 40
                TextField {
                    id: tagsInput
                    anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                    padding: 0; verticalAlignment: TextInput.AlignVCenter
                    placeholderText: "Optional tags"
                    color: theme.text; placeholderTextColor: theme.muted
                    font.pixelSize: 15; background: Item {}
                }
            }
            Text { text: "Private note"; color: theme.muted; font.pixelSize: 13 }
            NoteEditor {
                id: noteInput
                inputName: "annotationNoteInput"
                Layout.fillWidth: true
                Layout.fillHeight: true
            }
            Text { text: bridge.status; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                StoneButton { label: "Cancel"; Layout.preferredWidth: 82; Layout.preferredHeight: 40; onActivated: annotationPopup.close() }
                StoneButton {
                    label: "Save"
                    primary: true
                    Layout.preferredWidth: 82; Layout.preferredHeight: 40
                    onActivated: { if (bridge.saveAnnotation(noteInput.text, tagsInput.text, categoryInput.text)) annotationPopup.close() }
                }
            }
        }
    }
    AnchoredPopup {
        id: annotationCategoryMenu
        objectName: "annotationCategoryMenu"
        // Focus can open the list before the arrow has ever been activated.
        triggerItem: annotationCategoryButton
        parent: window.contentItem
        width: fieldWidth(200)
        height: Math.min(250, rowsHeight(window.libraryCategories.slice(1).length))
        PageScrollView {
            anchors.fill: parent
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Column {
                width: parent.width
                spacing: menuMetrics.gap
                Repeater {
                    model: window.libraryCategories.slice(1)
                    StoneButton {
                        required property string modelData
                        width: parent.width; height: menuMetrics.row
                        size: "compact"
                        label: modelData
                        onActivated: { categoryInput.text = modelData; annotationCategoryMenu.close() }
                    }
                }
            }
        }
    }
    StonePopup {
        id: settingsPopup
        objectName: "downloadSettingsPopup"
        onClosed: { translatedSubtitleMenu.close(); mp3ChoiceMenu.close(); settingsQualityMenu.close(); settingsOutputModeMenu.close(); appearanceThemeMenu.close(); helpMenu.close() }
        function observeVisiblePro() {
            if (!opened || !proButton.visible) return
            const point = proButton.mapToItem(contentItem, 0, 0)
            if (point.x >= 0 && point.y >= 0 &&
                point.x + proButton.width <= contentItem.width &&
                point.y + proButton.height <= contentItem.height)
                bridge.recordCloudCtaSeen()
        }
        onOpened: {
            optionsMenu.close()
            Qt.callLater(observeVisiblePro)
        }
        x: Math.max(0, (window.width - width) / 2)
        // Derive both bounds from the intended inset. Qt can reposition a
        // popup mid-resize, so its transient y must not drive its height.
        topMargin: modalTopMargin(66)
        y: topMargin
        width: Math.min(820, window.width - 70)
        height: Math.min(752, window.height - topMargin - bottomMargin)
        padding: 18
        modal: true
        ColumnLayout {
            anchors.fill: parent
            spacing: 7
            RowLayout {
                Layout.fillWidth: true
                Text { objectName: "settingsTitle"; text: "Settings"; color: theme.text; font.pixelSize: 21; font.bold: true; Layout.fillWidth: true }
                StoneButton {
                    id: proButton
                    objectName: "settingsProButton"
                    label: ""
                    accessibilityLabel: "VODForge PRO"
                    Layout.preferredWidth: 150
                    Layout.preferredHeight: 40
                    Row {
                        anchors.centerIn: parent
                        spacing: 0
                        Text { objectName: "settingsProVod"; text: "VOD"; color: theme.accent; font.family: buttonFontFamily; font.pixelSize: buttonMetrics.default.fontPixels }
                        Text { objectName: "settingsProForge"; text: "Forge"; color: theme.text; font.family: buttonFontFamily; font.pixelSize: buttonMetrics.default.fontPixels }
                        Text { objectName: "settingsProSuffix"; text: " PRO"; color: theme.accent; font.family: buttonFontFamily; font.pixelSize: buttonMetrics.default.fontPixels }
                    }
                    onActivated: bridge.openCloudEarlyAccess()
                }
            }
            Text { objectName: "settingsSubtitle"; Layout.minimumWidth: 0; Layout.fillWidth: true; wrapMode: Text.WordWrap; text: "These choices apply to new downloads and are saved as you change them."; color: theme.muted; font.pixelSize: 14 }
            PageScrollView {
                id: settingsBody
                objectName: "settingsBodyViewport"
                Layout.minimumWidth: 0
                contentWidth: availableWidth
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ColumnLayout {
                    width: settingsBody.availableWidth
                    spacing: 16
                    GridLayout {
                        objectName: "settingsColumns"
                        Layout.fillWidth: true
                        columns: settingsBody.availableWidth >= 760 ? 2 : 1
                        columnSpacing: 16
                        rowSpacing: 18
                        ColumnLayout {
                            objectName: "settingsLeftColumn"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 360
                            Layout.alignment: Qt.AlignTop
                            spacing: 12
                    Text { text: "SAVE LOCATION"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    RowLayout {
                        Layout.fillWidth: true
                        StoneField {
                            Layout.fillWidth: true; Layout.preferredHeight: 42
                            HoverHandler { id: settingsDestinationHover }
                            LiquidToolTip { visible: settingsDestinationHover.hovered; text: bridge.outputPath }
                            Text { anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14; verticalAlignment: Text.AlignVCenter; text: bridge.outputPath; color: theme.text; elide: Text.ElideMiddle; font.pixelSize: 14 }
                        }
                        StoneButton { objectName: "settingsOutputBrowse"; label: "Browse"; Layout.preferredWidth: 95; Layout.preferredHeight: 40; LiquidToolTip { visible: parent.hovered; text: bridge.outputPath } onActivated: window.openOutputFolderDialog() }
                    }
                    Text { text: "BATCH AND PLAYLISTS"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    RowLayout {
                        Layout.fillWidth: true
                        StoneButton { objectName: "settingsLoadUrlList"; label: "Load URL list"; Layout.preferredWidth: 154; Layout.preferredHeight: 40; onActivated: urlListDialog.open() }
                        Text { text: bridge.batchSummary; color: theme.muted; font.pixelSize: 13; elide: Text.ElideRight; Layout.fillWidth: true }
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.preferredHeight: 39
                        Text { text: "Prefer a single video for mixed links"; color: theme.text; font.pixelSize: 14; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                        PreferenceSwitch {
                            objectName: "settingsDownloadOption_single_video_only"
                            preferenceName: "Prefer a single video for links that also include a playlist"
                            selected: bridge.downloadOptions.single_video_only
                            Layout.preferredWidth: 74; Layout.preferredHeight: 36
                            onActivated: bridge.setDownloadOption("single_video_only", !bridge.downloadOptions.single_video_only)
                        }
                    }
                    Text { text: "YOUTUBE ACCESS"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    StoneButton { objectName: "settingsYouTubeAccessButton"; label: "YouTube access: " + bridge.cookieSource; Layout.fillWidth: true; Layout.preferredHeight: 40; onActivated: { accessPopup.returnToSettings = true; accessPopup.returnToOptions = false; settingsPopup.close(); accessPopup.toggleFrom(this) } }
                    Text { text: "METADATA"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    Text { text: "Extra tags (comma-separated)"; color: theme.muted; font.pixelSize: 13 }
                    StoneField {
                        Layout.fillWidth: true; Layout.preferredHeight: 42
                        TextField {
                            id: extraTagsInput
                            objectName: "extraTagsInput"
                            anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                            padding: 0; verticalAlignment: TextInput.AlignVCenter
                            color: theme.text; font.pixelSize: 14; background: Item {}
                            text: bridge.extraTags
                            onEditingFinished: {
                                if (!bridge.setExtraTags(text)) text = bridge.extraTags
                            }
                        }
                    }
                    Text { objectName: "settingsExtraTagsHint"; text: window.outputFormat === "Original audio" ? "Tags apply to MP4 and MP3. Original audio is saved unchanged, so tags are not added to it." : "Tags are added to embedded metadata and the compact metadata file when enabled."; color: theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        }
                        ColumnLayout {
                            objectName: "settingsRightColumn"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 360
                            Layout.alignment: Qt.AlignTop
                            spacing: 12
                    Text { visible: window.outputFormat === "MP4"; text: "MP4 VIDEO"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    RowLayout {
                        visible: window.outputFormat === "MP4"
                        Layout.fillWidth: true
                        StoneButton {
                            id: settingsQualityButton
                            objectName: "settingsQualityButton"
                            label: "Up to " + window.resolutionChoice
                            Layout.fillWidth: true; Layout.preferredHeight: 40
                            onActivated: { settingsQualityMenu.anchorItem = this; settingsQualityMenu.toggleFrom(this) }
                        }
                        StoneButton {
                            id: settingsOutputModeButton
                            objectName: "settingsOutputModeButton"
                            label: "Output mode: " + bridge.exportModeLabel
                            Layout.fillWidth: true; Layout.preferredHeight: 40
                            onActivated: { settingsOutputModeMenu.anchorItem = this; settingsOutputModeMenu.toggleFrom(this) }
                        }
                    }
                    ManualMp4Settings {
                        objectName: "settingsManualMp4"
                        headingColor: theme.accent
                        visible: window.outputFormat === "MP4" && bridge.exportMode === "Manual Override"
                        Layout.fillWidth: true
                        backend: bridge
                        colors: theme
                    }
                    RowLayout {
                        visible: window.outputFormat === "MP4"
                        Layout.fillWidth: true
                        Text { text: "Translated subtitles"; color: theme.muted; font.pixelSize: 14; Layout.fillWidth: true }
                        StoneButton {
                            id: translatedSubtitleButton
                            objectName: "translatedSubtitleButton"
                            label: bridge.translatedSubtitleLabel
                            Layout.preferredWidth: 90; Layout.preferredHeight: 38
                            onActivated: { translatedSubtitleMenu.anchorItem = this; translatedSubtitleMenu.toggleFrom(this) }
                        }
                    }
                    Text {
                        visible: window.outputFormat === "MP4"
                        text: "For future downloads, save original captions and the selected provider translation when available."
                        color: theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text { visible: window.outputFormat === "MP4"; text: "MP4 OPTIONS"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    Repeater {
                model: [
                    { key: "use_nvenc", heading: "ENCODING", label: "Use NVIDIA encoder" },
                    { key: "embed_thumbnail", heading: "EMBED IN MP4", label: "Thumbnail" },
                    { key: "embed_metadata", heading: "", label: "Metadata" },
                    { key: "write_thumbnail", heading: "SAVE ALONGSIDE MP4", label: "Thumbnail file" },
                    { key: "write_info_json", heading: "", label: "Info JSON file" }
                ]
                ColumnLayout {
                    required property var modelData
                    // Source copy never invokes a video encoder.
                    visible: window.outputFormat === "MP4" &&
                             !(modelData.key === "use_nvenc" && (Qt.platform.os === "osx" || bridge.exportMode === "Source copy"))
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        visible: modelData.heading.length > 0
                        text: modelData.heading
                        color: theme.accent; font.pixelSize: 12; font.bold: true
                        Layout.preferredHeight: visible ? 18 : 0
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 39
                        Text { text: modelData.label; color: theme.text; font.pixelSize: 15; Layout.fillWidth: true }
                        PreferenceSwitch {
                            enabled: modelData.key !== "use_nvenc" || bridge.nvencAvailable
                            objectName: "settingsDownloadOption_" + modelData.key
                            preferenceName: modelData.label
                            selected: enabled && bridge.downloadOptions[modelData.key]
                            Layout.preferredWidth: enabled ? 74 : 108
                            Layout.preferredHeight: 36
                            onActivated: bridge.setDownloadOption(modelData.key, !bridge.downloadOptions[modelData.key])
                        }
                    }
                }
                    }
                    Text { visible: window.outputFormat === "MP3"; text: "MP3 AUDIO"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    Mp3Options {
                        visible: window.outputFormat === "MP3"
                        Layout.fillWidth: true
                        prefix: "settings"
                        onSelectImage: mp3CoverDialog.open()
                        onChoose: function(option, anchor) { mp3ChoiceMenu.showChoices(option, anchor, settingsBody) }
                    }
                    Text {
                        visible: window.outputFormat === "Original audio"
                        text: "ORIGINAL AUDIO"
                        color: theme.accent; font.pixelSize: 13; font.bold: true
                    }
                    Text {
                        visible: window.outputFormat === "Original audio"
                        text: "Copy the available Opus or AAC stream without re-encoding it. The provider may supply a dubbed track."
                        color: theme.text; font.pixelSize: 15
                        wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }
                    Text {
                        visible: window.outputFormat === "Original audio"
                        text: "WHAT GETS SAVED"
                        color: theme.accent; font.pixelSize: 12; font.bold: true
                    }
                    Repeater {
                        model: window.outputFormat === "Original audio" ? window.originalAudioFacts : []
                        RowLayout {
                            required property var modelData
                            objectName: "settingsOriginalAudioFact"
                            Layout.fillWidth: true
                            spacing: 12
                            Text { text: modelData.label; color: theme.muted; font.pixelSize: 13; Layout.preferredWidth: 150; Layout.alignment: Qt.AlignTop }
                            Text { text: modelData.value; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                        }
                    }
                    Text {
                        visible: window.outputFormat === "Original audio"
                        text: "Choose MP3 for a set bitrate, embedded title, or cover art."
                        color: theme.muted; font.pixelSize: 13
                        wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }
                        }
                    }
                    Text { text: "APPEARANCE"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: "Theme"; color: theme.muted; font.pixelSize: 13 }
                        StoneButton {
                            objectName: "settingsAppearanceThemeButton"
                            label: bridge.appearanceTheme + "  ▾"
                            Layout.fillWidth: true; Layout.preferredHeight: 40
                            onActivated: { appearanceThemeMenu.anchorItem = this; appearanceThemeMenu.toggleFrom(this) }
                        }
                        Text { text: "Custom accent"; color: theme.muted; font.pixelSize: 13 }
                        StoneField {
                            Layout.preferredWidth: 146; Layout.preferredHeight: 40
                            TextField {
                                id: accentInput
                                anchors.fill: parent; anchors.leftMargin: 12; anchors.rightMargin: 12
                                padding: 0; verticalAlignment: TextInput.AlignVCenter
                                color: theme.text; font.pixelSize: 14; background: Item {}
                                text: bridge.customAccent
                                onEditingFinished: {
                                    if (!bridge.setAppearance(bridge.appearanceTheme, text)) text = bridge.customAccent
                                }
                            }
                        }
                        StoneButton { label: "Choose"; Layout.preferredWidth: 90; Layout.preferredHeight: 40; onActivated: accentColorDialog.open() }
                    }
                    Text { text: "Choose Custom accent to use a #RRGGBB color. Appearance updates immediately."; color: theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 10
                    Text { text: "UPDATES"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    RowLayout {
                        Layout.fillWidth: true
                        Text { text: "Update automatically"; color: theme.text; font.pixelSize: 15; Layout.fillWidth: true }
                        StoneButton {
                            objectName: "settingsAutomaticUpdatesToggle"
                            enabled: bridge.automaticUpdatesSupported
                            label: bridge.automaticUpdates ? "On" : "Off"
                            selected: bridge.automaticUpdates
                            Layout.preferredWidth: 74; Layout.preferredHeight: 36
                            onActivated: bridge.setAutomaticUpdates(!bridge.automaticUpdates)
                        }
                    }
                    Text {
                        text: bridge.localPreviewVersion ? "Local preview " + bridge.localPreviewVersion + " · Updates and online notices are paused. Your saved preferences are unchanged." :
                              bridge.automaticUpdatesSupported ? "Verified updates install when you quit. Turn off to update manually." :
                              "Automatic updates are unavailable in this app location. Update manually."
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text { objectName: "settingsPrivacyHeading"; text: "PRIVACY"; color: theme.accent; font.pixelSize: 13; font.bold: true }
                    RowLayout {
                        objectName: "settingsAnalyticsRow"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 40
                        Text { text: "Share usage analytics"; color: theme.text; font.pixelSize: 15; Layout.fillWidth: true }
                        StoneButton {
                            objectName: "settingsAnalyticsToggle"
                            label: bridge.analyticsAllowed ? "On" : "Off"
                            selected: bridge.analyticsAllowed
                            enabled: bridge.analyticsAvailable
                            Layout.preferredWidth: 74
                            Layout.preferredHeight: 36
                            onActivated: bridge.chooseAnalytics(!bridge.analyticsAllowed)
                        }
                    }

                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                StoneButton {
                    objectName: "settingsPreviewMetadataButton"
                    label: "Preview metadata"
                    Layout.preferredWidth: 170
                    Layout.preferredHeight: 40
                    onActivated: {
                        // A refusal's message shows under the URL box, which
                        // Settings covers, so close Settings either way.
                        const started = bridge.previewMetadata(urlInput.text, window.outputFormat)
                        window.closeDownloadSettings()
                        if (!started) urlInput.forceActiveFocus()
                    }
                }
                StoneButton { label: "Support"; Layout.preferredWidth: 104; Layout.preferredHeight: 40; onActivated: { window.closeDownloadSettings(); bridge.openSupport("feedback") } }
                StoneButton {
                    id: settingsHelpButton
                    label: "Help"
                    accessibilityLabel: "Help"
                    Layout.preferredWidth: 100; Layout.preferredHeight: 40
                    onActivated: { helpMenu.anchorItem = this; helpMenu.toggleFrom(this) }
                }
                StoneButton { objectName: "settingsCheckForUpdatesButton"; visible: !bridge.localPreviewVersion; label: "Check for updates"; Layout.preferredWidth: 165; Layout.preferredHeight: 40; onActivated: { window.closeDownloadSettings(); updatePopup.toggleFrom(this); bridge.checkForUpdates() } }
                Item { Layout.fillWidth: true }
                StoneButton {
                    objectName: "settingsDoneButton"
                    label: "Done"; primary: true; Layout.preferredWidth: 86; Layout.preferredHeight: 40
                    onActivated: { if (bridge.setExtraTags(extraTagsInput.text)) window.closeDownloadSettings() }
                }
            }
        }
    }
    AnchoredPopup {
        id: appearanceThemeMenu
        objectName: "appearanceThemeMenu"
        parent: window.contentItem
        scrollViewport: settingsBody
        preferAbove: true
        width: fieldWidth(230)
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: bridge.appearanceThemes
                StoneButton {
                    required property string modelData
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    label: modelData
                    selected: bridge.appearanceTheme === modelData
                    onActivated: {
                        bridge.setAppearance(modelData, bridge.customAccent)
                        appearanceThemeMenu.close()
                    }
                }
            }
        }
    }
    StonePopup {
        id: updatePopup
        objectName: "updatePopup"
        property bool explicitDeferral: false
        readonly property bool inProgress: bridge.updateBusy || bridge.updateRestartPending
        readonly property string heading: bridge.updateRecovery ? "Update needs attention" :
            bridge.updateCheckFailed ? "Update check unavailable" :
            bridge.updateBusy ? (bridge.updateStage === "check" ? "Checking for updates" :
                bridge.updateStage === "downloading_repair" ? "Repairing VODForge" : "Downloading update") :
            bridge.updateRestartPending ? (bridge.updateReady ? "Waiting to restart" : "Restarting VODForge") :
            bridge.updateAvailable ? "Update available" : "VODForge updates"
        onOpened: { explicitDeferral = false; bridge.updateOfferShown() }
        onClosed: bridge.updateOfferClosed(explicitDeferral)
        Connections {
            target: bridge
            function onUpdateChanged() { if (updatePopup.visible) bridge.updateOfferShown() }
        }
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(500, window.width - 40)
        height: updateContent.implicitHeight + topPadding + bottomPadding
        padding: 22
        modal: true
        closePolicy: Popup.CloseOnEscape
        ColumnLayout {
            id: updateContent
            anchors.fill: parent
            spacing: 20
            RowLayout {
                Layout.fillWidth: true
                spacing: 16
                Image {
                    objectName: "updateAppIcon"
                    source: assetUrl + "brand/icon-180.png"
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    Layout.alignment: Qt.AlignTop
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 7
                    Text {
                        objectName: "updateHeading"
                        text: updatePopup.heading
                        color: theme.text
                        font.pixelSize: 20
                        font.bold: true
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text {
                        objectName: "updateBody"
                        text: bridge.updateBusy && bridge.updateStage === "check" ?
                            "Looking for the latest VODForge release." : bridge.updateStatus
                        color: theme.muted
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Text {
                        visible: bridge.updateBusy && bridge.updateStage !== "check"
                        text: bridge.updateAutomaticDownload ?
                            "It installs when you quit VODForge. Choose Install now to restart sooner." :
                            "VODForge will restart after verification, once active work is idle."
                        color: theme.muted
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                }
            }
            ProgressBar {
                id: updateProgress
                objectName: "updateProgress"
                visible: bridge.updateBusy
                indeterminate: true
                Layout.fillWidth: true
                Layout.preferredHeight: 5
                padding: 0
                background: StoneField {}
                contentItem: Item {
                    clip: true
                    Rectangle {
                        width: parent.width * 0.3
                        height: parent.height
                        radius: 2.5
                        color: theme.accent
                        x: -width + (parent.width + width) * updateProgress.phase
                    }
                }
                property real phase: 0
                NumberAnimation on phase {
                    from: 0; to: 1; duration: 1300
                    loops: Animation.Infinite
                    running: updateProgress.visible
                }
                Accessible.name: "Update in progress"
            }
            RowLayout {
                objectName: "updateFooter"
                Layout.fillWidth: true
                spacing: 10
                StoneButton {
                    objectName: "updateDownloadPage"
                    visible: !updatePopup.inProgress && (bridge.updateRecovery || bridge.updateCheckFailed || bridge.updateManualAvailable)
                    label: "Download page"
                    Layout.preferredWidth: 140
                    Layout.preferredHeight: 40
                    onActivated: bridge.openDownloadPage()
                }
                Item { Layout.fillWidth: true }
                StoneButton {
                    objectName: "updateDismiss"
                    label: updatePopup.inProgress ? "Hide" :
                        bridge.updateAvailable || bridge.updateManualAvailable || bridge.updateRecovery ? "Later" : "Close"
                    Layout.preferredWidth: 84
                    Layout.preferredHeight: 40
                    onActivated: {
                        updatePopup.explicitDeferral = !updatePopup.inProgress
                        updatePopup.close()
                    }
                }
                StoneButton {
                    objectName: "updatePrimary"
                    visible: (!updatePopup.inProgress && !bridge.updateManualAvailable) || bridge.updateAutomaticDownload
                    label: bridge.updateRecovery ? "Repair VODForge" :
                        bridge.updateReady || bridge.updateAutomaticDownload ? "Install now" :
                        bridge.updateAvailable ? "Download update" : "Check again"
                    emphasized: true
                    Layout.preferredWidth: 155
                    Layout.preferredHeight: 40
                    onActivated: {
                        if (bridge.updateRecovery) bridge.repairUpdate()
                        else if (bridge.updateReady || bridge.updateAutomaticDownload) bridge.installUpdateNow()
                        else if (bridge.updateAvailable) bridge.downloadUpdate()
                        else bridge.checkForUpdates()
                    }
                }
            }
        }
    }
    StonePopup {
        id: accessPopup
        objectName: "youtubeAccessPopup"
        property bool returnToSettings: false
        property bool returnToOptions: false
        onClosed: {
            if (returnToSettings) {
                returnToSettings = false
                const reopenOptions = returnToOptions
                returnToOptions = false
                Qt.callLater(function() { if (window.visible) { if (reopenOptions) optionsMenu.open(); else settingsPopup.open() } })
            }
        }
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(560, window.width - 40)
        height: 410
        padding: 18
        modal: true
        ColumnLayout {
            anchors.fill: parent
            spacing: 10
            Text { text: "YouTube access"; color: theme.text; font.pixelSize: 21; font.bold: true }
            Text {
                text: "Public needs no account. For restricted videos, choose a signed-in browser or a cookies.txt file."
                color: theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Repeater {
                    model: ["Public", "Browser", "cookies.txt"]
                    StoneButton {
                        required property string modelData
                        label: modelData
                        selected: bridge.cookieSource === modelData
                        Layout.fillWidth: true; Layout.preferredHeight: 39
                        onActivated: bridge.setCookieSource(modelData)
                    }
                }
            }
            Flow {
                visible: bridge.cookieSource === "Browser"
                Layout.fillWidth: true
                Layout.preferredHeight: visible ? implicitHeight : 0
                spacing: 6
                Repeater {
                    model: bridge.cookieBrowserOptions
                    StoneButton {
                        required property string modelData
                        label: modelData
                        selected: bridge.cookieBrowser === modelData
                        width: 115; height: 37
                        onActivated: bridge.setCookieBrowser(modelData)
                    }
                }
            }
            RowLayout {
                visible: bridge.cookieSource === "cookies.txt"
                Layout.fillWidth: true
                Text { text: bridge.cookieFileName; color: theme.muted; font.pixelSize: 14; elide: Text.ElideMiddle; Layout.fillWidth: true }
                StoneButton { label: "Choose file"; Layout.preferredWidth: 108; Layout.preferredHeight: 38; onActivated: cookieFileDialog.open() }
            }
            Text {
                objectName: "youtubeAccessExplanation"
                text: bridge.cookieSource === "Browser" ? "VODForge reads this browser’s sign-in store for the run." + (bridge.cookieBrowserLimitation ? " " + bridge.cookieBrowserLimitation : "") :
                      bridge.cookieSource === "cookies.txt" ? "The selected file is used for this session. Its contents are not stored in settings." :
                      "No account information is used."
                color: theme.muted; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                StoneButton { label: "Done"; Layout.preferredWidth: 84; Layout.preferredHeight: 40; onActivated: accessPopup.close() }
            }
        }
    }
    StonePopup {
        id: localConversionPopup
        objectName: "localConversionPopup"
        onClosed: localProfilePopup.close()
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        width: Math.min(500, window.width - 40)
        height: Math.min(window.height - topMargin - bottomMargin, localConversionContent.implicitHeight + topPadding + bottomPadding)
        padding: 18
        modal: true
        closePolicy: bridge.localRunning ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
        ColumnLayout {
            id: localConversionContent
            anchors.fill: parent
            spacing: 10
            Text { text: "Create video from local audio"; color: theme.text; font.pixelSize: 21; font.bold: true }
            Text { text: "Choose an MP3 and a still image. The MP4 saves to your output folder."; color: theme.muted; font.pixelSize: 14; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            RowLayout {
                Layout.fillWidth: true
                StoneField {
                    objectName: "localAudioPickerField"
                    Layout.fillWidth: true; Layout.preferredHeight: 42
                    interactive: !bridge.localRunning
                    onActivated: localAudioDialog.open()
                    Text { anchors.fill: parent; anchors.margins: 12; text: bridge.localAudio || "Choose MP3 audio"; color: theme.text; font.pixelSize: 14; elide: Text.ElideMiddle; verticalAlignment: Text.AlignVCenter }
                }
                StoneButton { label: "Browse"; Layout.preferredWidth: 85; Layout.preferredHeight: 40; enabled: !bridge.localRunning; onActivated: localAudioDialog.open() }
            }
            RowLayout {
                Layout.fillWidth: true
                StoneField {
                    objectName: "localImagePickerField"
                    Layout.fillWidth: true; Layout.preferredHeight: 42
                    interactive: !bridge.localRunning
                    onActivated: localImageDialog.open()
                    Text { anchors.fill: parent; anchors.margins: 12; text: bridge.localImage || "Choose still image"; color: theme.text; font.pixelSize: 14; elide: Text.ElideMiddle; verticalAlignment: Text.AlignVCenter }
                }
                StoneButton { label: "Browse"; Layout.preferredWidth: 85; Layout.preferredHeight: 40; enabled: !bridge.localRunning; onActivated: localImageDialog.open() }
            }
            RowLayout {
                Layout.fillWidth: true
                Text { text: "Profile"; color: theme.muted; font.pixelSize: 14 }
                Item { Layout.fillWidth: true }
                StoneButton { label: bridge.localProfile + "  ▾"; Layout.preferredWidth: 295; Layout.preferredHeight: 38; enabled: !bridge.localRunning; onActivated: { localProfilePopup.anchorItem = this; localProfilePopup.toggleFrom(this) } }
            }
            Text { text: bridge.localProgress || bridge.status; color: theme.muted; font.pixelSize: 14; elide: Text.ElideRight; Layout.fillWidth: true }
            Item { Layout.fillHeight: true }
            RowLayout {
                Layout.fillWidth: true
                Layout.rightMargin: 12
                Layout.bottomMargin: 8
                Item { Layout.fillWidth: true }
                StoneButton { label: "Close"; Layout.preferredWidth: 82; Layout.preferredHeight: 40; enabled: !bridge.localRunning; onActivated: localConversionPopup.close() }
                StoneButton { label: bridge.localRunning ? "Stop" : "Create MP4"; emphasized: !bridge.localRunning; Layout.preferredWidth: 110; Layout.preferredHeight: 40; onActivated: bridge.localRunning ? bridge.cancelLocalConversion() : bridge.startLocalConversion() }
            }
        }
    }
    AnchoredPopup {
        id: forgeSecondaryPopup
        objectName: "forgeSecondaryPopup"
        parent: window.contentItem
        preferAbove: true
        width: 230
        Column {
            id: forgeSecondaryActions
            objectName: "forgeSecondaryActions"
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: [forgeFolderControl, forgeRetryControl, forgeIssuesControl, forgeFailedFolderControl, forgeRemoveControl]
                StoneButton {
                    required property var modelData
                    objectName: modelData.objectName + "Overflow"
                    visible: modelData.available && !modelData.primaryAction
                    label: modelData.label
                    enabled: modelData.enabled
                    size: "compact"
                    width: forgeSecondaryActions.width
                    height: menuMetrics.row
                    onActivated: { modelData.activated(); forgeSecondaryPopup.close() }
                }
            }
        }
        property string selectedKey: window.selectedForgeRun.selectionKey || ""
        onSelectedKeyChanged: close()
    }
    AnchoredPopup {
        id: forgeRetryPopup
        objectName: "forgeRetryPopup"
        property string runId: ""
        parent: window.contentItem
        preferAbove: true
        width: 252
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Text {
                objectName: "forgeRetryContext"
                visible: window.selectedForgeRun.status === "Failed"
                text: "Current access  ·  " + bridge.cookieSource
                textFormat: Text.PlainText
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                width: parent.width; height: 28
                color: theme.muted
                font.pixelSize: 13
            }
            StoneButton {
                objectName: "forgeRetrySameSettings"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Same output settings"
                onActivated: { const run = forgeRetryPopup.runId; forgeRetryPopup.close(); bridge.retryTerminal(run) }
            }
            StoneButton {
                objectName: "forgeRetryChangeSettings"
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Change settings"
                onActivated: { const run = forgeRetryPopup.runId; forgeRetryPopup.close(); bridge.openRunRetrySettings(run) }
            }
            StoneButton {
                visible: !!window.selectedForgeRun.reviewLabel
                width: parent.width; height: menuMetrics.row
                size: "compact"
                label: "Issues & Recovery"
                onActivated: { const run = forgeRetryPopup.runId; forgeRetryPopup.close(); bridge.openRunIssues(run) }
            }
        }
    }
    AnchoredPopup {
        id: localProfilePopup
        parent: window.contentItem
        preferAbove: true
        width: fieldWidth(320)
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: localVideoProfiles
                StoneButton {
                    required property string modelData
                    width: parent.width; height: menuMetrics.row
                    size: "compact"
                    label: modelData
                    selected: bridge.localProfile === modelData
                    onActivated: { bridge.setLocalProfile(modelData); localProfilePopup.close() }
                }
            }
        }
    }
    AnchoredPopup {
        id: formatMenu
        objectName: "forgeFormatPopup"
        parent: window.contentItem
        width: fieldWidth(170)
        Column {
            width: parent.width
            spacing: menuMetrics.gap
            Repeater {
                model: ["MP4", "MP3", "Original audio"]
                StoneButton {
                    required property string modelData
                    width: parent.width
                    height: menuMetrics.row
                    size: "compact"
                    label: modelData
                    selected: window.outputFormat === modelData
                    onActivated: {
                        bridge.setOutputFormat(modelData)
                        formatMenu.close()
                    }
                }
            }
        }
    }
    StonePopup {
        id: optionsMenu
        objectName: "optionsMenu"
        x: Math.max(0, (window.width - width) / 2)
        y: Math.max(0, (window.height - height) / 2)
        readonly property bool customTarget: window.outputFormat === "MP4" && bridge.exportMode === "Manual Override"
        property real customReveal: customTarget ? 1 : 0
        Behavior on customReveal {
            NumberAnimation { duration: motion.expand ? motion.expand + 40 : 0; easing.type: Easing.OutCubic }
        }
        readonly property real columnMinimum: 250
        readonly property real columnGap: 16
        readonly property real baseWidth: Math.min(window.outputFormat === "MP4" ? 3 * columnMinimum + 2 * columnGap + 16 : 2 * columnMinimum + columnGap + 16, window.width - 40)
        // Custom adds a fourth column. Let the four columns narrow (to 232) before
        // restacking Settings below: restacking mid-animation relocates a whole
        // column in one frame, and at a 1100pt window the full 250 missed by 4pt.
        readonly property real expandedColumnMinimum: 232
        readonly property real expandedColumn: Math.max(expandedColumnMinimum,
            Math.min(columnMinimum, (window.width - 40 - 3 * columnGap - 16) / 4))
        readonly property real expandedWidth: Math.min(4 * expandedColumn + 3 * columnGap + 16, window.width - 40)
        // Decide from the target state, never mid-animation progress, so a
        // necessary restack happens once, at the start of either direction.
        readonly property bool sideBySideExtras: window.outputFormat !== "MP4" || !customTarget ||
            window.width - 40 >= 4 * expandedColumnMinimum + 3 * columnGap + 16
        width: baseWidth + (expandedWidth - baseWidth) * customReveal
        readonly property real customColumnWidth: window.outputFormat !== "MP4"
            ? (availableWidth - columnGap) / 2 : sideBySideExtras
            ? (availableWidth - columnGap * (2 + customReveal)) / (3 + customReveal)
            : (availableWidth - columnGap) / 2
        // Collapsed is always side by side; when restacked for Custom, Settings
        // hides its 27pt heading and 8pt gap, which must not shrink this target.
        topMargin: modalTopMargin(20)
        bottomMargin: 20
        readonly property real heightLimit: Math.min(window.height - topMargin - bottomMargin, 540)
        readonly property real collapsedHeight: Math.min(heightLimit,
            Math.max(composerQuickChoices.height,
                composerQuickExtras.implicitHeight + (sideBySideExtras ? 0 : 27 + composerQuickExtras.spacing)) + 16)
        readonly property real expandedHeight: Math.min(heightLimit,
            Math.max(composerManualControls.implicitHeight, composerOptionsContent.implicitHeight,
                composerQuickExtras.implicitHeight) + 16)
        height: collapsedHeight + Math.max(0, expandedHeight - collapsedHeight) * customReveal
        // Stretch one cached material through the liquid transition instead of
        // generating a large border and blurred shadow at every animation frame.
        materialWidth: customReveal > 0 && customReveal < 1 ? expandedWidth : width
        materialHeight: customReveal > 0 && customReveal < 1 ? expandedHeight : height
        padding: 8
        topPadding: 8
        StoneButton {
            objectName: "composerOptionsCloseButton"
            x: optionsMenu.availableWidth - width
            y: 0
            z: 2
            width: 28; height: 28
            label: "×"
            accessibilityLabel: "Close options"
            onActivated: optionsMenu.close()
        }
        onOpened: settingsPopup.close()
        onClosed: { translatedSubtitleMenu.close(); mp3ChoiceMenu.close() }
        modal: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        Overlay.modal: Rectangle { color: "#9915151c" }
        Item {
            id: customOptionsColumn
            objectName: "customOptionsColumn"
            width: optionsMenu.customColumnWidth * optionsMenu.customReveal
            height: optionsMenu.availableHeight
            clip: true
            visible: optionsMenu.customReveal > 0
            opacity: optionsMenu.customReveal
            ScrollView {
                id: composerManualScroll
                objectName: "composerManualScroll"
                VerticalScrollChain { nestedScrollView: composerManualScroll }
                contentWidth: availableWidth
                anchors.fill: parent
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ManualMp4Settings {
                    id: composerManualControls
                    objectName: "composerManualMp4"
                    width: optionsMenu.customColumnWidth
                    gridColumns: 1
                    backend: bridge
                    colors: theme
                    headingColor: theme.accent
                }
            }
        }
        ScrollView {
            id: composerOptionsScroll
            objectName: "composerOptionsScroll"
            VerticalScrollChain { nestedScrollView: composerOptionsScroll }
            contentWidth: availableWidth
            x: customOptionsColumn.width + 16 * optionsMenu.customReveal
            width: optionsMenu.availableWidth - x - (optionsMenu.sideBySideExtras ? composerExtrasScroll.width + optionsMenu.columnGap : 0)
            height: optionsMenu.availableHeight
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Item {
                id: composerOptionsContent
                width: composerOptionsScroll.availableWidth
                implicitHeight: Math.max(composerQuickChoices.height,
                    !optionsMenu.sideBySideExtras ? composerQuickExtras.y + composerQuickExtras.implicitHeight : 0,
                    composerCustomSummary.visible ? composerCustomSummary.y + composerCustomSummary.implicitHeight : 0)
        Row {
            id: composerQuickChoices
            objectName: "composerQuickChoices"
            width: parent.width
            height: window.outputFormat === "MP4" ? Math.max(modeOptions.implicitHeight, resolutionOptions.implicitHeight) : composerAudioOptions.implicitHeight
            spacing: 16
            Column {
                id: modeOptions
                objectName: "composerOutputModes"
                visible: window.outputFormat === "MP4"
                width: (parent.width - 16) / 2
                spacing: 3
                Text { text: "OUTPUT MODE"; color: theme.accent; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1; height: 32; leftPadding: 8; verticalAlignment: Text.AlignVCenter }
                Repeater {
                    model: bridge.exportModeOptions
                    OutputChoice {
                        required property var modelData
                        width: parent.width; height: 40
                        label: modelData.label
                        selected: bridge.exportMode === modelData.value
                        onActivated: {
                            bridge.setExportMode(modelData.value)
                        }
                    }
                }
                Text {
                    objectName: "composerModePurpose"
                    width: parent.width
                    leftPadding: 8; rightPadding: 8; topPadding: 10
                    text: bridge.describeExportMode(bridge.exportMode)
                    color: theme.muted
                    font.pixelSize: 13
                    lineHeight: 1.18
                    wrapMode: Text.WordWrap
                }
            }
            Column {
                id: resolutionOptions
                objectName: "composerQualities"
                visible: window.outputFormat === "MP4"
                width: (parent.width - 16) / 2
                spacing: 3
                Text { text: "QUALITY LIMIT"; color: theme.accent; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1; height: 32; leftPadding: 8; verticalAlignment: Text.AlignVCenter }
                Repeater {
                    model: window.resolutionChoices
                    OutputChoice {
                        required property string modelData
                        width: parent.width; height: 40
                        label: modelData
                        selected: window.resolutionChoice === modelData
                        onActivated: bridge.setQuality(modelData)
                    }
                }
                Text {
                    objectName: "composerQualityPurpose"
                    width: parent.width
                    leftPadding: 8; rightPadding: 8; topPadding: 10
                    text: "Save up to this resolution. The source may offer less."
                    color: theme.muted
                    font.pixelSize: 13
                    lineHeight: 1.18
                    wrapMode: Text.WordWrap
                }
            }
            Column {
                id: composerAudioOptions
                objectName: "composerAudioOptions"
                visible: window.outputFormat !== "MP4"
                width: parent.width
                spacing: 8
                Item {
                    width: parent.width; height: 27
                    Text {
                        objectName: "composerAudioFormatHeading"
                        text: window.outputFormat === "MP3" ? "MP3 ENCODING" : "ORIGINAL AUDIO"
                        color: theme.accent; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1
                        width: parent.width; height: 32; leftPadding: 8
                        verticalAlignment: Text.AlignVCenter
                    }
                }
                Text {
                    objectName: "composerOriginalAudioLead"
                    visible: window.outputFormat === "Original audio"
                    width: parent.width
                    leftPadding: 8; rightPadding: 8
                    text: "Copy the audio stream without a second encode. The source may supply a dubbed track."
                    color: theme.text; font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
                Repeater {
                    model: window.outputFormat === "Original audio" ? window.originalAudioFacts : []
                    Column {
                        required property var modelData
                        objectName: "composerOriginalAudioFact"
                        width: parent.width
                        leftPadding: 8; rightPadding: 8
                        spacing: 1
                        Text { width: parent.width - 16; text: modelData.label; color: theme.muted; font.pixelSize: 12 }
                        Text { width: parent.width - 16; text: modelData.value; color: theme.text; font.pixelSize: 13; wrapMode: Text.WordWrap }
                    }
                }
                Mp3Options {
                    visible: window.outputFormat === "MP3"
                    width: parent.width
                    prefix: "composer"
                    onSelectImage: mp3CoverDialog.open()
                    onChoose: function(option, anchor) { mp3ChoiceMenu.showChoices(option, anchor, composerOptionsScroll) }
                }
            }
        }
                Column {
                    id: composerQuickExtras
                    objectName: "composerQuickExtras"
                    parent: optionsMenu.sideBySideExtras ? composerExtrasSlot : composerOptionsContent
                    y: optionsMenu.sideBySideExtras ? 0 : composerQuickChoices.height + (composerQuickChoices.visible ? 12 : 0)
                    width: parent.width
                    spacing: 8
                    // A narrow window must restack this column; fade it into its
                    // new place instead of letting it appear there in one frame.
                    NumberAnimation {
                        id: composerExtrasRestackFade
                        target: composerQuickExtras
                        property: "opacity"
                        from: 0; to: 1
                        duration: motion.expand
                        easing.type: Easing.OutCubic
                    }
                    Connections {
                        target: optionsMenu
                        function onSideBySideExtrasChanged() {
                            if (optionsMenu.visible && !bridge.reducedMotion) composerExtrasRestackFade.restart()
                        }
                    }
                    Item {
                        visible: optionsMenu.sideBySideExtras
                        width: parent.width
                        // Match the other headings' 32px row + 3px gap while
                        // retaining the settings controls' existing 8px gaps.
                        height: 27
                        Text {
                            objectName: "composerSettingsHeading"
                            text: "SETTINGS"; color: theme.accent
                            font.pixelSize: 12; font.bold: true; font.letterSpacing: 1
                            width: parent.width; height: 32; leftPadding: 8
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                    Loader {
                        width: parent.width
                        height: item ? item.implicitHeight : 0
                        sourceComponent: composerAccessGroup
                    }
                    Rectangle { visible: window.outputFormat === "MP4"; width: parent.width; height: 1; color: theme.border }
                    Repeater {
                        model: [
                            { key: "use_nvenc", label: "NVIDIA encoder" },
                            { key: "embed_thumbnail", label: "Embed thumbnail" },
                            { key: "embed_metadata", label: "Embed metadata" },
                            { key: "write_thumbnail", label: "Save thumbnail file" },
                            { key: "write_info_json", label: "Save metadata file" }
                        ]
                        RowLayout {
                            required property var modelData
                            visible: window.outputFormat === "MP4" && !(modelData.key === "use_nvenc" && (Qt.platform.os === "osx" || bridge.exportMode === "Source copy"))
                            width: parent.width; height: visible ? 34 : 0
                            Text { text: modelData.label; color: theme.text; font.pixelSize: 13; Layout.fillWidth: true }
                            PreferenceSwitch {
                                objectName: "composerDownloadOption_" + modelData.key
                                enabled: modelData.key !== "use_nvenc" || bridge.nvencAvailable
                                preferenceName: modelData.label
                                selected: enabled && bridge.downloadOptions[modelData.key]
                                Layout.preferredWidth: enabled ? 74 : 108; Layout.preferredHeight: 36
                                onActivated: bridge.setDownloadOption(modelData.key, !bridge.downloadOptions[modelData.key])
                            }
                        }
                    }
                    Rectangle { visible: window.outputFormat === "MP4"; width: parent.width; height: 1; color: theme.border }
                    StoneButton {
                        objectName: "composerTranslatedSubtitleButton"
                        visible: window.outputFormat === "MP4"
                        width: parent.width; height: visible ? 40 : 0
                        label: "Translated subtitles: " + bridge.translatedSubtitleLabel
                        onActivated: { translatedSubtitleMenu.anchorItem = this; translatedSubtitleMenu.toggleFrom(this) }
                    }
                    // Original audio is copied unchanged, so tags have nowhere to go.
                    Text { visible: window.outputFormat !== "Original audio"; width: parent.width; text: "Extra metadata tags"; color: theme.muted; font.pixelSize: 12 }
                    StoneField {
                        objectName: "composerExtraTagsField"
                        visible: window.outputFormat !== "Original audio"
                        width: parent.width; height: 38
                        TextField {
                            objectName: "composerExtraTagsInput"
                            anchors.fill: parent
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            placeholderText: "Separate tags with commas"
                            placeholderTextColor: theme.muted
                            font.pixelSize: 13
                            background: null
                            color: theme.text; selectionColor: theme.accent; selectedTextColor: theme.bg
                            text: bridge.extraTags
                            onEditingFinished: { if (!bridge.setExtraTags(text)) text = bridge.extraTags }
                        }
                    }
                    StoneButton {
                        objectName: "composerAllSettingsButton"
                        width: parent.width; height: 40
                        label: "All settings"
                        onActivated: settingsPopup.open()
                    }
                }
                Column {
                    id: composerCustomSummary
                    objectName: "composerCustomSummary"
                    y: composerQuickChoices.height + (optionsMenu.sideBySideExtras ? 12 : composerQuickExtras.implicitHeight + 24)
                    visible: optionsMenu.customReveal > 0
                    opacity: optionsMenu.customReveal
                    width: parent.width
                    spacing: 10
                    Rectangle { width: parent.width; height: 1; color: theme.border }
                    Text { text: "YOUR CUSTOM OUTPUT"; color: theme.accent; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1 }
                    Text {
                        objectName: "composerCustomSummaryValues"
                        width: parent.width
                        wrapMode: Text.WordWrap
                        color: theme.text
                        font.pixelSize: 14
                        text: bridge.quality + "  •  " + (bridge.manualValues.manual_rate_control === "Quality"
                            ? "CRF " + bridge.manualValues.manual_crf
                            : bridge.manualValues.manual_video_bitrate + " kbps video") + "\n"
                            + bridge.manualValues.manual_audio_codec + "  •  " + bridge.manualValues.manual_audio_bitrate
                            + " kbps  •  " + bridge.manualValues.manual_channels + "\n"
                            + "Encoding speed: " + bridge.manualValues.manual_preset
                    }
                    Text {
                        width: parent.width
                        wrapMode: Text.WordWrap
                        color: theme.muted
                        font.pixelSize: 13
                        text: bridge.manualValues.manual_rate_control === "Quality"
                            ? "Quality adjusts the bitrate to the picture. A lower CRF keeps more detail and usually makes a larger file."
                            : "CBR targets your chosen video bitrate. Raise it to preserve more detail, or lower it for smaller files."
                    }
                    Text {
                        width: parent.width
                        wrapMode: Text.WordWrap
                        color: theme.muted
                        font.pixelSize: 12
                        text: "Resolution is limited by the source. Slower encoding can improve compression but takes longer."
                    }
                }
            }
        }
        // The same control definition is composed in its active column;
        // no live control crosses the two clipped scroll content owners.
        Component {
            id: composerAccessGroup
            Column {
                objectName: "composerAccessControls"
                width: parent ? parent.width : 0
                spacing: 8
                StoneButton {
                    objectName: "composerYouTubeAccessButton"
                    width: parent.width - (optionsMenu.sideBySideExtras || window.outputFormat !== "MP4" ? 36 : 0); height: 40
                    label: "YouTube access: " + bridge.cookieSource
                    onActivated: { accessPopup.returnToSettings = true; accessPopup.returnToOptions = true; optionsMenu.close(); accessPopup.toggleFrom(this) }
                }
                RowLayout {
                    width: parent.width; height: 38
                    Text { text: "Prefer a single video"; color: theme.text; font.pixelSize: 13; Layout.fillWidth: true }
                    PreferenceSwitch {
                        objectName: "composerDownloadOption_single_video_only"
                        preferenceName: "Prefer a single video for links that also include a playlist"
                        LiquidToolTip { visible: parent.hovered; text: "When a link includes a video and a playlist, lead with This video. You can still review the list." }
                        selected: bridge.downloadOptions.single_video_only
                        Layout.preferredWidth: 74; Layout.preferredHeight: 36
                        onActivated: bridge.setDownloadOption("single_video_only", !bridge.downloadOptions.single_video_only)
                    }
                }
            }
        }
        ScrollView {
            id: composerExtrasScroll
            objectName: "composerExtrasScroll"
            VerticalScrollChain { nestedScrollView: composerExtrasScroll }
            visible: optionsMenu.sideBySideExtras
            x: optionsMenu.availableWidth - width
            width: !visible ? 0 : window.outputFormat !== "MP4"
                ? (optionsMenu.availableWidth - optionsMenu.columnGap) / 2
                : (optionsMenu.availableWidth - customOptionsColumn.width - optionsMenu.columnGap * optionsMenu.customReveal - 2 * optionsMenu.columnGap) / 3
            height: optionsMenu.availableHeight
            contentWidth: availableWidth
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Item {
                id: composerExtrasSlot
                width: composerExtrasScroll.availableWidth
                implicitHeight: composerQuickExtras.implicitHeight
            }
        }
    }
    OutputChoiceMenu {
        id: mp3ChoiceMenu
        objectName: "mp3ChoiceMenu"
        parent: window.contentItem
        property var option: ({key:"", choices:[]})
        width: fieldWidth(272)
        choices: option.choices
        selectedValue: bridge.mp3Values[option.key] || ""
        function showChoices(option, anchor, viewport) {
            mp3ChoiceMenu.option = option
            mp3ChoiceMenu.scrollViewport = viewport
            mp3ChoiceMenu.anchorItem = anchor
            mp3ChoiceMenu.toggleFrom(anchor)
        }
        onChosen: function(value) {
            if (option.key === "mp3_cover_art_mode" && value === "Custom art" && !bridge.mp3CoverAvailable)
                mp3CoverDialog.open()
            else bridge.setMp3Value(option.key, value)
        }
    }
    OutputChoiceMenu {
        id: settingsOutputModeMenu
        objectName: "settingsOutputModeMenu"
        parent: window.contentItem
        scrollViewport: settingsBody
        width: fieldWidth(185)
        onOpened: settingsQualityMenu.close()
        choices: bridge.exportModeOptions
        selectedValue: bridge.exportMode
        onChosen: function(value) { bridge.setExportMode(value) }
    }
    OutputChoiceMenu {
        id: settingsQualityMenu
        objectName: "settingsQualityMenu"
        parent: window.contentItem
        scrollViewport: settingsBody
        width: fieldWidth(205)
        onOpened: settingsOutputModeMenu.close()
        choices: window.resolutionChoices
        selectedValue: window.resolutionChoice
        onChosen: function(value) { bridge.setQuality(value) }
    }
    SubtitleLanguageMenu {
        id: previewTrackMenu
        objectName: "forgePreviewTrackMenu"
        property string previewOwner: ""
        parent: window.contentItem
        width: Math.min(408, window.width - 32)
        choices: window.previewFacts.choices || []
        selectedCode: window.previewFacts.track || ""
        choicePrefix: "previewTrack_"
        onChosen: function(code) { bridge.choosePreviewAudio(previewOwner, code) }
    }
    SubtitleLanguageMenu {
        id: translatedSubtitleMenu
        objectName: "translatedSubtitleMenu"
        parent: window.contentItem
        scrollViewport: optionsMenu.visible
            ? (optionsMenu.sideBySideExtras ? composerExtrasScroll : composerOptionsScroll)
            : settingsBody
        choices: bridge.subtitleLanguageChoices
        selectedCode: bridge.translatedSubtitleLanguage
        choicePrefix: "translatedSubtitleChoice_"
        onChosen: function(code) { bridge.setTranslatedSubtitleLanguage(code) }
    }

}
