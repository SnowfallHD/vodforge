import QtQuick
import QtQuick.Window
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: deck
    property var appBridge
    property bool compact: false
    // One measured slot keeps active controls in the deck's header allocation.
    property Component headerActions: null
    property bool headerActionsEnabled: true
    readonly property real headerActionsAvailableWidth: Math.max(0, width - deckHeading.implicitWidth - (resumeAllButton.visible ? resumeAllButton.implicitWidth + 8 : 0) -
        (allRunsButton.visible ? allRunsButton.width : 0) - 2 * deckHeader.spacing)
    readonly property real headingTopInset: 12
    implicitHeight: deckLayout.implicitHeight + headingTopInset
    readonly property var projection: appBridge.runDeck
    // Keep interrupted work visible even after newer runs complete.
    readonly property var workRecords: (projection.records || []).filter(
        record => ["active", "queued", "completed", "terminal"].indexOf(record.kind) >= 0)
    // Qt's Array.sort does not preserve equal-priority order. Carry the
    // canonical model ordinal explicitly: terminal finish order and saved
    // history recency must survive this presentation-only bucket sort.
    readonly property var allRunsRecords: workRecords.map((record, ordinal) => ({record, ordinal})).sort((left, right) => {
        const priority = record => record.recoveryPending ? 0.25 : record.status === "Paused" ? 0.5 : ({active: 0, queued: 1, terminal: 2, completed: 3}[record.kind] ?? 4)
        return priority(left.record) - priority(right.record) || left.ordinal - right.ordinal
    }).map(entry => entry.record)
    readonly property var visibleRecords: allRunsRecords.slice(0, 4)
    readonly property string workSummary: {
        if (workRecords.length === 0) return "No runs in progress"
        const parts = []
        for (const [kind, label] of [["active", "active"], ["queued", "queued"],
                                     ["completed", "completed"],
                                     ["terminal", "interrupted"]]) {
            const count = workRecords.filter(record => record.kind === kind).length
            if (count) parts.push(count + " " + label)
        }
        return workRecords.length + " run" + (workRecords.length === 1 ? "" : "s") +
               "  •  " + parts.join("  •  ")
    }
    property int hoverFence: 0
    function retireHover() {
        hoverFence = deck.appBridge.pointerMotionSequence()
        allRunsButton.liveHover = false
        hoverClose.stop()
        allRunsPopup.close()
    }
    // False while another surface owns the pointer (a modal panel or menu);
    // the All runs list must not open behind or on top of it.
    property bool hoverAdmissible: true
    function reconcilePointerMotion() {
        if (!allRunsButton.visible || !deck.visible) { retireHover(); return }
        const overTrigger = deck.hoverAdmissible && !actionsPopup.visible &&
            deck.appBridge.isPointerOverItem(allRunsButton)
        const overPopup = allRunsPopup.visible && deck.appBridge.isPointerOverItem(allRunsPopup.contentItem.parent)
        allRunsButton.liveHover = !deck.appBridge.isPointerPressed() && overTrigger
        if (!deck.appBridge.isPointerPressed() && overTrigger) {
            hoverClose.stop()
            allRunsPopup.triggerItem = allRunsButton
            allRunsPopup.open()
        } else if (allRunsPopup.visible && !overPopup && !actionsPopup.visible) hoverClose.restart()
    }
    Connections {
        target: deck.appBridge
        function onPointerMoved(sequence) {
            if (sequence > deck.hoverFence) deck.reconcilePointerMotion()
        }
    }
    Connections {
        target: deck.Window.window
        function onWidthChanged() { deck.retireHover() }
        function onHeightChanged() { deck.retireHover() }
    }
    function showActions(record, anchor, point) {
        const trigger = anchor || allRunsButton
        if ((actionsPopup.visible && !actionsPopup.exitInProgress) ||
                (actionsPopup.triggerItem === trigger && actionsPopup.dismissedByTriggerPress)) {
            actionsPopup.toggleFrom(trigger)
            return
        }
        if (record.kind === "active" &&
                !deck.appBridge.admitRunMenu(record.runId, record.executionToken || ""))
            return
        selectedRecord = record
        actionsPopup.anchorItem = trigger
        actionsPopup.anchorPoint = point || null
        actionsPopup.toggleFrom(actionsPopup.anchorItem)
    }
    Connections {
        target: deck.appBridge
        function onRunDeckChanged() {
            if (!actionsPopup.visible || deck.selectedRecord.kind !== "active") return
            const current = (deck.projection.records || []).find(record =>
                record.kind === "active" && record.runId === deck.selectedRecord.runId &&
                record.executionToken === deck.selectedRecord.executionToken)
            if (!current) actionsPopup.close()
            else deck.selectedRecord = current
        }
    }
    function openActiveActions() { openActiveActionsFrom(null) }
    function openActiveActionsFrom(anchor) {
        for (let record of projection.records || []) {
            if (record.kind === "active") {
                showActions(record, anchor)
                return
            }
        }
    }

    ColumnLayout {
        id: deckLayout
        anchors.fill: parent
        anchors.topMargin: deck.headingTopInset
        spacing: 8
        RowLayout {
            id: deckHeader
            Layout.fillWidth: true
            Text { id: deckHeading; objectName: "runDeckHeading"; text: "RUN DECK"; color: theme.muted; font.pixelSize: 12; font.bold: true; elide: Text.ElideRight; Layout.minimumWidth: 0; Layout.fillWidth: true }
            Loader {
                id: headerActionsLoader
                objectName: "runDeckHeaderActions"
                sourceComponent: deck.headerActions
                visible: deck.headerActionsEnabled && item !== null
                Layout.preferredWidth: item ? Math.min(item.implicitWidth, deck.headerActionsAvailableWidth) : 0
                Layout.preferredHeight: item ? item.implicitHeight : 0
            }
            // Several downloads paused together (VODForge was closed with work
            // waiting): one action resumes them all, in their original order.
            StoneButton {
                id: resumeAllButton
                objectName: "resumeAllPausedButton"
                visible: (deck.appBridge.pausedCount || 0) > 1
                label: "Resume all " + (deck.appBridge.pausedCount || 0)
                size: "inline"
                Layout.preferredWidth: implicitWidth
                Layout.preferredHeight: buttonMetrics.inline.height
                Accessible.description: "Resume every paused download; they run one at a time."
                onActivated: deck.appBridge.resumeAllPaused()
            }
            // This hover trigger has one held face. Pointer presses navigate;
            // they do not introduce StoneButton's separate click-face state.
            Item {
                id: allRunsButton
                objectName: "allRunsButton"
                visible: deck.workRecords.length > 0
                readonly property string label: "All " + deck.workRecords.length +
                       (deck.workRecords.length === 1 ? " run" : " runs")
                property bool liveHover: false
                readonly property bool hovered: liveHover
                readonly property bool held: hovered || allRunsPopup.visible
                signal activated()
                implicitHeight: buttonMetrics.inline.height
                Layout.preferredWidth: 120
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: label
                Accessible.focusable: true
                Accessible.focused: activeFocus
                Accessible.onPressAction: activated()
                Image {
                    objectName: "allRunsTriggerFace"
                    opacity: Window.window && Window.window.glassControlOpacity !== undefined
                             ? Window.window.glassControlOpacity : 1.0
                    anchors.fill: parent
                    source: "image://vodforge/button/" + Math.max(1, Math.round(parent.width))
                            + "/" + Math.max(1, Math.round(parent.height)) + "/"
                            + (allRunsButton.held ? "pressed" : "normal")
                            + "/0/r" + bridge.themeRevision
                    fillMode: Image.Stretch
                    smooth: true
                }
                Text {
                    anchors.centerIn: parent
                    text: allRunsButton.label
                    color: theme.text
                    font.family: buttonFontFamily
                    font.pixelSize: buttonMetrics.inline.fontPixels
                }
                MouseArea {
                    id: allRunsMouse
                    objectName: "allRunsPointerArea"
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: allRunsButton.activated()
                    onContainsMouseChanged: {
                        if (!containsMouse) allRunsButton.liveHover = false
                    }
                }
                Keys.onReturnPressed: activated()
                Keys.onSpacePressed: activated()
                onHoveredChanged: {
                    // Never admit from cached hover: geometry changes can
                    // synthesize it while native resizing owns the pointer.
                    if (!hovered && allRunsPopup.visible) hoverClose.restart()
                }
                onActivated: {
                    deck.appBridge.select("Library")
                }
                onVisibleChanged: { if (!visible) deck.retireHover() }
            }
        }
        StoneField {
            Layout.fillWidth: true
            Layout.preferredHeight: deck.compact ? 64 : 88
            RowLayout {
                anchors.fill: parent
                anchors.margins: 9
                spacing: 8
                Text {
                    visible: deck.visibleRecords.length === 0
                    text: "Ready for a new run. Start with a URL above."
                    color: theme.muted
                    font.pixelSize: 14
                    Layout.fillWidth: true
                }
                Repeater {
                    // Keep the four visual slots alive while progress changes. A
                    // variant-list model replaces its delegates on every update,
                    // which also destroys an open menu's anchor.
                    model: Math.min(4, deck.workRecords.length)
                    RunDeckCard {
                        required property int index
                        record: deck.visibleRecords[index] || ({})
                        artworkSource: record.artwork ||
                            deck.appBridge.runDeckArtwork(record.selectionKey || "")
                        slotIndex: index
                        compact: deck.compact
                        visible: index < deck.visibleRecords.length
                        Layout.fillWidth: true
                        Layout.preferredHeight: deck.compact ? 50 : 68
                        onChosen: deck.appBridge.selectRunRecord(record.selectionKey)
                        onActionsRequested: function(anchor, point) { deck.showActions(record, anchor, point) }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Text {
                id: summaryLabel
                text: deck.workSummary
                color: theme.muted
                font.pixelSize: 12
                // The aggregate line can exceed the remaining footer width.
                // Keep it in its own slot instead of painting over the policy.
                elide: Text.ElideRight
                Layout.minimumWidth: 0
                Layout.fillWidth: true
                Accessible.name: text
                LiquidToolTip { visible: parent.truncated && summaryHover.hovered; text: parent.text; pointerX: summaryHover.point.position.x }
                HoverHandler { id: summaryHover }
            }
            Text { text: "Runs process one at a time"; color: theme.muted; font.pixelSize: 12 }
        }
    }

    property var selectedRecord: ({})
    readonly property string completedOwner: selectedRecord.kind === "completed" ? (selectedRecord.owner || "") : ""
    readonly property bool completedFileAvailable: completedOwner.length > 0 && appBridge.libraryOwnerHasSavedFile(completedOwner)
    AnchoredPopup {
        id: actionsPopup
        objectName: "runActionsPopup"
        parent: deck.parent
        preferAbove: true
        alignRight: true
        width: 225
        modal: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onClosed: {
            deck.appBridge.retireRunMenu()
            if (allRunsPopup.visible) hoverClose.restart()
        }
        ColumnLayout {
            width: actionsPopup.availableWidth
            spacing: menuMetrics.gap
            StoneButton {
                objectName: "runCompletedPlay"
                visible: deck.completedOwner.length > 0
                enabled: deck.completedFileAvailable
                label: "Play"
                Accessible.description: enabled ? "Play this saved media" : "Saved media is unavailable. Open Show in Library for recovery."
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.openLibraryOwner(deck.completedOwner); actionsPopup.close() }
            }
            StoneButton {
                objectName: "runCompletedShowInLibrary"
                visible: deck.completedOwner.length > 0
                label: "Show in Library"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { if (deck.appBridge.openLibraryDetails(deck.completedOwner)) deck.appBridge.select("Library"); actionsPopup.close() }
            }
            StoneButton {
                objectName: "runCompletedShowInFolder"
                visible: deck.completedOwner.length > 0
                enabled: deck.completedFileAvailable
                label: "Show in Folder"
                Accessible.description: enabled ? "Open this saved media folder" : "Saved media is unavailable. Open Show in Library for recovery."
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.openLibraryFolder(deck.completedOwner); actionsPopup.close() }
            }
            StoneButton {
                objectName: "deckControl0"
                property var action: deck.selectedRecord.kind === "active" ? ((deck.selectedRecord.controls || [])[0] || ({})) : ({})
                visible: !!action.label
                label: action.label || ""
                Accessible.description: action.description || ""
                LiquidToolTip { singleLine: true; visible: parent.hovered; text: parent.action.description || "" }
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    deck.appBridge.controlRun(deck.selectedRecord.runId, action.operation)
                    actionsPopup.close()
                }
            }
            StoneButton {
                objectName: "deckControl1"
                property var action: deck.selectedRecord.kind === "active" ? ((deck.selectedRecord.controls || [])[1] || ({})) : ({})
                visible: !!action.label
                label: action.label || ""
                Accessible.description: action.description || ""
                LiquidToolTip { singleLine: true; visible: parent.hovered; text: parent.action.description || "" }
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    deck.appBridge.controlRun(deck.selectedRecord.runId, action.operation)
                    actionsPopup.close()
                }
            }
            StoneButton {
                objectName: "deckControl2"
                property var action: deck.selectedRecord.kind === "active" ? ((deck.selectedRecord.controls || [])[2] || ({})) : ({})
                visible: !!action.label
                label: action.label || ""
                Accessible.description: action.description || ""
                LiquidToolTip { singleLine: true; visible: parent.hovered; text: parent.action.description || "" }
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: {
                    deck.appBridge.controlRun(deck.selectedRecord.runId, action.operation)
                    actionsPopup.close()
                }
            }
            StoneButton {
                objectName: "cancelResourceRecovery"
                visible: deck.selectedRecord.recoveryPending === true
                label: "Cancel recovery"
                Accessible.description: "Stop recovery; keep partial files and uncertain ownership in Issues & Recovery."
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.cancelResourceRecovery(deck.selectedRecord.runId); actionsPopup.close() }
            }
            StoneButton {
                visible: deck.selectedRecord.kind === "queued"
                label: "Remove from queue"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.removeQueued(deck.selectedRecord.runId); actionsPopup.close() }
            }
            StoneButton {
                visible: (deck.selectedRecord.kind === "terminal" || deck.selectedRecord.retrySidecarsOnly === true)
                objectName: "runResumeOrRetry"
                label: deck.selectedRecord.retryLabel || (deck.selectedRecord.status === "Paused" ? "Resume" : "Retry run")
                enabled: deck.selectedRecord.retryEnabled !== false
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.retryTerminal(deck.selectedRecord.runId); actionsPopup.close() }
            }
            StoneButton {
                objectName: "runShowFolder"
                visible: (deck.selectedRecord.kind === "terminal" || deck.selectedRecord.retrySidecarsOnly === true) && deck.appBridge.runHasSavedFile(deck.selectedRecord.runId || "")
                label: "Show in Folder"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.openRunFolder(deck.selectedRecord.runId); actionsPopup.close() }
            }
            StoneButton {
                objectName: "dismissTerminalRun"
                visible: (deck.selectedRecord.kind === "terminal" || deck.selectedRecord.retrySidecarsOnly === true) && deck.selectedRecord.removable !== false
                label: "Remove"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.requestRunRemoval(deck.selectedRecord.runId); actionsPopup.close() }
            }
            StoneButton {
                objectName: "runOpenIssues"
                visible: (deck.selectedRecord.kind === "terminal" || deck.selectedRecord.retrySidecarsOnly === true) || deck.selectedRecord.kind === "active"
                label: "Open Issues & Recovery"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.openRunIssues(deck.selectedRecord.runId); actionsPopup.close() }
            }
            StoneButton {
                label: "View Activity"
                Layout.fillWidth: true
                Layout.preferredHeight: menuMetrics.row
                size: "compact"
                onActivated: { deck.appBridge.select("Activity"); actionsPopup.close() }
            }
        }
    }
    AnchoredPopup {
        id: allRunsPopup
        objectName: "allRunsPopup"
        onClosed: {
            deck.hoverFence = deck.appBridge.pointerMotionSequence()
            hoverClose.stop()
        }
        parent: deck.parent
        anchorItem: allRunsButton
        preferAbove: true
        alignRight: true
        overlap: 0
        width: Math.min(480, deck.width)
        readonly property real desiredHeight: Math.min(380, Math.max(84, deck.workRecords.length * 73 + 18))
        height: desiredHeight
        // When neither side fits, shrink to the larger side rather than clamp
        // across the trigger. The ListView still exposes every run by scrolling.
        function reposition() {
            if (!visible || !anchorItem || !parent) return
            if (!anchorItem.visible) { close(); return }
            const point = anchorItem.mapToItem(parent, 0, 0)
            const above = Math.max(0, point.y)
            const below = Math.max(0, parent.height - point.y - anchorItem.height)
            const useAbove = above >= desiredHeight ||
                             (below < desiredHeight && above >= below)
            height = Math.min(desiredHeight, useAbove ? above : below)
            x = Math.max(0, Math.min(parent.width - width,
                                     point.x + anchorItem.width - width))
            y = useAbove ? point.y - height : point.y + anchorItem.height
        }
        padding: 9
        modal: false
        closePolicy: Popup.CloseOnEscape
        HoverHandler {
            id: popupHover
            objectName: "allRunsPopupHover"
            parent: allRunsPopup.contentItem.parent
            onHoveredChanged: {
                if (hovered && deck.appBridge.isPointerOverItem(allRunsPopup.contentItem.parent)) hoverClose.stop()
                else if (allRunsPopup.visible) hoverClose.restart()
            }
        }
        ListView {
            id: allRunsList
            VerticalScrollChain { scrolledItem: allRunsList }
            objectName: "allRunsScrollView"
            anchors.fill: parent
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            spacing: 5
            model: deck.allRunsRecords.length
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: RunDeckCard {
                required property int index
                objectName: "allRunsCard_" + index
                readonly property var displayedRecord: deck.allRunsRecords[index] || ({})
                record: displayedRecord
                artworkSource: displayedRecord.artwork ||
                    deck.appBridge.runDeckArtwork(displayedRecord.selectionKey || "")
                showActions: true
                width: allRunsList.width - 8
                height: 68
                onActionsRequested: function(anchor, point) { deck.showActions(record, anchor, point) }
                onChosen: {
                    deck.appBridge.selectRunRecord(record.selectionKey)
                    allRunsPopup.close()
                }
            }
        }
    }
    Timer {
        id: hoverClose
        interval: 100
        onTriggered: {
            if (!actionsPopup.visible &&
                    (deck.appBridge.isPointerPressed() || !deck.appBridge.isPointerOverItem(allRunsButton)) &&
                    !deck.appBridge.isPointerOverItem(allRunsPopup.contentItem.parent)) allRunsPopup.close()
        }
    }
}
