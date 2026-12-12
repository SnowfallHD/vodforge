import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

Item {
    id: scene
    property var appBridge
    property string searchResult: ""
    function findEntry(backwards) {
        if (!query.text.length) return
        syncLog()
        loadEarlier(true)
        // A literal search keeps UTF-16 indices aligned with the Qt selection
        // even for Unicode case mappings that change the string's length.
        const expression = new RegExp(query.text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi")
        const text = logText.text
        const edge = backwards ? logText.selectionStart : logText.selectionEnd
        let match
        let chosen = -1
        let count = 0
        let first = -1
        let last = -1
        let ordinal = 0
        while ((match = expression.exec(text)) !== null) {
            if (!count) first = match.index
            last = match.index
            count++
            if (backwards ? last < edge : (chosen < 0 && last >= edge)) {
                chosen = last
                ordinal = count
            }
        }
        if (!count) {
            searchResult = "No matches"
            return
        }
        if (chosen < 0) {
            chosen = backwards ? last : first
            ordinal = backwards ? count : 1
        }
        logText.select(chosen, chosen + query.text.length)
        searchResult = ordinal + " of " + count
        const view = logViewport.contentItem
        const limit = Math.max(0, view.contentHeight - view.height)
        view.contentY = view.originY + Math.min(limit, Math.max(0,
            logText.positionToRectangle(chosen).y - view.height / 3))
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: scene.visible && scene.Window.window.menuNavigationAllowed
        onActivated: { query.forceActiveFocus(); query.selectAll() }
    }
    // Lay out a screenful of recent history first. Keep the selectable native
    // document and prepend earlier entries only when the reader reaches them.
    readonly property int pageCharacters: 8192
    property double firstOffset: -1
    property double endOffset: -1
    property bool editingDocument: false
    property bool logDirty: true
    // A hidden ScrollView can report its document's implicit size until its
    // parent lays it out. Wrap the log only after the viewport has its real size.
    readonly property bool viewportReady: width > 0 && height > 0 && logViewport.contentItem
        && Math.abs(logViewport.width - width) < 1 && logViewport.contentItem.width > 0
        && logViewport.contentItem.height > 0 && logViewport.contentItem.height <= height + 1
    onViewportReadyChanged: if (viewportReady && visible) Qt.callLater(syncLog)
    function pageStart(text, end, characters) {
        let start = Math.max(0, end - characters)
        if (!start) return 0
        const newline = text.indexOf("\n", start)
        if (newline >= 0 && newline < end - characters / 2) return newline + 1
        const character = text.charCodeAt(start)
        return character >= 0xDC00 && character <= 0xDFFF ? start - 1 : start
    }
    function syncLog() {
        if (!visible || !appBridge || !viewportReady || editingDocument) return
        const view = logViewport.contentItem
        const start = appBridge.activityLogStart
        if (!logDirty && (firstOffset <= start || logText.contentHeight > view.height)) return
        const text = appBridge.activityLog
        const end = start + text.length
        const following = firstOffset < 0 || (view.atYEnd && logText.selectionStart === logText.selectionEnd)
        editingDocument = true
        if (endOffset < start || (following && end - firstOffset > pageCharacters * 2
                                  && logText.contentHeight > view.height * 2)) {
            const offset = pageStart(text, text.length, pageCharacters)
            logText.text = text.slice(offset)
            firstOffset = start + offset
        } else {
            if (firstOffset < start) {
                logText.remove(0, start - firstOffset)
                firstOffset = start
            }
            if (endOffset < end) logText.insert(logText.length, text.slice(endOffset - start))
        }
        endOffset = end
        logDirty = false
        if (firstOffset > start && logText.contentHeight <= view.height)
            prependEarlier(text, start, false)
        if (following) {
            logText.cursorPosition = logText.length
            view.contentY = Math.max(view.originY, view.originY + view.contentHeight - view.height)
        }
        editingDocument = false
    }
    function loadEarlier(all) {
        if (editingDocument || !visible || !appBridge || firstOffset <= appBridge.activityLogStart) return
        editingDocument = true
        prependEarlier(appBridge.activityLog, appBridge.activityLogStart, all)
        editingDocument = false
    }
    function prependEarlier(text, start, all) {
        const view = logViewport.contentItem
        const end = firstOffset - start
        const previousY = view.contentY
        const anchor = logText.positionAt(2, Math.max(0, previousY))
        const anchorY = logText.positionToRectangle(anchor).y
        const cursor = logText.cursorPosition
        const other = cursor === logText.selectionStart ? logText.selectionEnd : logText.selectionStart
        // A wide window can fit several pages of long lines. Grow the batch
        // until a wheel gesture can reach earlier text, or the whole log fits.
        let offset = end
        let budget = pageCharacters
        do {
            const next = all ? 0 : pageStart(text, offset, budget)
            logText.insert(0, text.slice(next, offset))
            offset = next
            budget *= 2
        } while (offset > 0 && logText.contentHeight <= view.height)
        const added = end - offset
        logText.select(other + added, cursor + added)
        firstOffset = start + offset
        view.contentY = previousY + logText.positionToRectangle(anchor + added).y - anchorY
    }
    onVisibleChanged: { if (visible) Qt.callLater(syncLog) }
    Component.onCompleted: Qt.callLater(syncLog)
    Connections {
        target: scene.appBridge
        function onActivityLogChanged() {
            scene.logDirty = true
            scene.searchResult = ""
            if (scene.visible) Qt.callLater(scene.syncLog)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.topMargin: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 4
                Text { text: "Technical log"; color: theme.text; font.pixelSize: 30; font.bold: true }
                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    readonly property string status: scene.appBridge.status
                    text: status && status !== "Ready" ? status : "Recent events on this computer. Review entries before sharing."
                    textFormat: Text.PlainText
                    color: theme.muted
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
            }
            StoneButton {
                objectName: "activityRecovery"
                label: "Issues & Recovery"
                size: "compact"
                Layout.preferredWidth: 161
                Layout.preferredHeight: 41
                onActivated: {
                    scene.appBridge.select("Library")
                    scene.appBridge.navigateLibraryFolders("issues")
                }
            }
            StoneButton {
                objectName: "activityOpenFolder"
                label: "Open log folder"
                sceneIcon: "folder"
                size: "compact"
                Layout.preferredWidth: 171
                Layout.preferredHeight: 41
                onActivated: scene.appBridge.openActivityLogFolder()
            }
        }
        Item { Layout.preferredHeight: 2 }
        RowLayout {
            Layout.fillWidth: true
            spacing: 5
            TextField {
                id: query
                objectName: "activityFindInput"
                Layout.preferredWidth: 245
                Layout.preferredHeight: 38
                leftPadding: 14
                rightPadding: 12
                maximumLength: 256
                color: theme.text
                font.pixelSize: 14
                placeholderText: "Find in log…"
                placeholderTextColor: theme.muted
                selectionColor: theme.accent
                selectedTextColor: theme.primary_text
                Accessible.name: "Find in technical log"
                background: StoneField { focused: query.activeFocus }
                onTextChanged: scene.searchResult = ""
                Keys.onReturnPressed: function(event) { scene.findEntry(!!(event.modifiers & Qt.ShiftModifier)) }
                Keys.onEnterPressed: function(event) { scene.findEntry(!!(event.modifiers & Qt.ShiftModifier)) }
                Keys.onEscapePressed: { text = ""; logText.forceActiveFocus() }
            }
            StoneButton {
                objectName: "activityFindPrevious"
                label: "Previous"
                enabled: query.text.length > 0
                size: "compact"
                flat: true
                Layout.preferredWidth: 84
                onActivated: scene.findEntry(true)
            }
            StoneButton {
                objectName: "activityFindNext"
                label: "Next"
                enabled: query.text.length > 0
                size: "compact"
                flat: true
                Layout.preferredWidth: 65
                onActivated: scene.findEntry(false)
            }
            Text {
                objectName: "activityFindResult"
                Layout.fillWidth: true
                text: scene.searchResult
                font.pixelSize: 13
                color: theme.muted
            }
            StoneButton {
                objectName: "activityGoToEnd"
                label: "Jump to latest"
                size: "compact"
                flat: true
                visible: !logViewport.contentItem.atYEnd || logText.selectionEnd !== logText.selectionStart
                onActivated: {
                    logText.cursorPosition = logText.length
                    scene.searchResult = ""
                    const view = logViewport.contentItem
                    view.contentY = view.originY + Math.max(0, view.contentHeight - view.height)
                }
            }
        }
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: theme.border }
        PageScrollView {
            id: logViewport
            objectName: "activityLogViewport"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            onWidthChanged: if (scene.visible) Qt.callLater(scene.syncLog)
            onHeightChanged: if (scene.visible) Qt.callLater(scene.syncLog)
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Connections {
                target: logViewport.contentItem
                function onContentYChanged() {
                    if (scene.viewportReady && !scene.editingDocument && !target.atYEnd && target.contentY < target.height / 3)
                        scene.loadEarlier(false)
                }
            }
            TextArea {
                id: logText
                objectName: "activityLogText"
                readOnly: true
                selectByMouse: true
                persistentSelection: true
                selectionColor: theme.accent
                selectedTextColor: theme.primary_text
                Accessible.name: "Technical log entries"
                textFormat: TextEdit.PlainText
                onSelectedTextChanged: {
                    // The native editing menu also calls selectAll() directly.
                    if (!scene.editingDocument && length && selectionStart === 0 &&
                            selectionEnd === length && scene.firstOffset > scene.appBridge.activityLogStart) {
                        scene.loadEarlier(true)
                        selectAll()
                    }
                }
                Keys.onShortcutOverride: function(event) {
                    if (event.matches(StandardKey.SelectAll)) event.accepted = true
                }
                Keys.onPressed: function(event) {
                    if (event.matches(StandardKey.SelectAll)) {
                        scene.loadEarlier(true)
                        logText.selectAll()
                        event.accepted = true
                        return
                    }
                    if (event.matches(StandardKey.MoveToStartOfDocument) ||
                            event.matches(StandardKey.SelectStartOfDocument))
                        scene.loadEarlier(true)
                    event.accepted = false
                }
                color: theme.muted
                font.pixelSize: 14
                font.family: monoFontFamily
                wrapMode: TextArea.Wrap
                background: Item {}
                leftPadding: 0
                rightPadding: 10
                topPadding: 0
                bottomPadding: 15
            }
        }
    }
}
