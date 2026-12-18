import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StonePopup {
    id: dialog
    objectName: "libraryAnnotationPopup"
    required property var appBridge
    required property var collections
    readonly property var saved: appBridge.annotationValues
    readonly property bool edited: note.text !== (saved.note || "") ||
        tags.text !== (saved.tags || "") || collection.text !== (saved.category || "")
    property string editError: ""

    function openWithNote(draft) {
        open()
        note.text = draft
    }
    onAboutToShow: {
        editError = ""
        suggestions.query = ""
        collection.text = saved.category || ""
        tags.text = saved.tags || ""
        note.text = saved.note || ""
    }
    onClosed: suggestions.close()
    modal: true
    closePolicy: Popup.CloseOnEscape | (edited ? Popup.NoAutoClose : Popup.CloseOnPressOutside)
    width: Math.min(570, parent.width - 40)
    topMargin: modalTopMargin(20)
    bottomMargin: 20
    height: Math.min(560, parent.height - topMargin - bottomMargin)
    x: Math.round((parent.width - width) / 2)
    y: Math.max(topMargin, Math.round((parent.height - height) / 2))
    padding: 18

    ColumnLayout {
        anchors.fill: parent
        spacing: 9
        Text {
            text: "Organize"
            color: theme.text; font.pixelSize: 21; font.bold: true
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }
        Text {
            objectName: "annotationTitle"
            Layout.fillWidth: true; Layout.minimumWidth: 0
            text: dialog.saved.title || "Saved media"
            textFormat: Text.PlainText
            color: theme.muted; font.pixelSize: 14
            elide: Text.ElideRight
            HoverHandler { id: titleHover }
            LiquidToolTip { visible: titleHover.hovered && parent.truncated; text: parent.text }
        }
        Text { text: "Collection"; color: theme.muted; font.pixelSize: 13 }
        StoneField {
            Layout.fillWidth: true; Layout.preferredHeight: 40
            focused: collection.activeFocus
            TextField {
                id: collection
                objectName: "annotationCategoryInput"
                Accessible.name: "Collection"
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: showCollections.visible ? 46 : 14
                padding: 0; verticalAlignment: TextInput.AlignVCenter
                placeholderText: showCollections.visible ? "Choose a collection or enter a new name" : "Enter a new collection name"
                color: theme.text; placeholderTextColor: theme.muted
                font.pixelSize: 15; background: Item {}
                // The editor keeps the caret while its choices are visible.
                selectByMouse: true
                hoverEnabled: true
                onActiveFocusChanged: {
                    if (!activeFocus) suggestions.close()
                    else if (focusReason !== Qt.PopupFocusReason) suggestions.browse()
                }
                onPressed: if (showCollections.visible && (!suggestions.visible || suggestions.exitInProgress))
                    suggestions.open()
                onTextEdited: {
                    if (!showCollections.visible) return
                    suggestions.query = text.trim()
                    suggestions.resetCursor()
                    suggestions.open()
                }
                Keys.onEscapePressed: event => {
                    if (suggestions.visible && !suggestions.exitInProgress) suggestions.close()
                    else event.accepted = false
                }
                Keys.onDownPressed: event => suggestions.step(event, 1)
                Keys.onUpPressed: event => suggestions.step(event, -1)
                onAccepted: if (suggestions.visible) suggestions.choose(results.currentIndex)
            }
            StoneButton {
                id: showCollections
                objectName: "annotationCategoryButton"
                x: parent.width - 40; y: 3; width: 36; height: 34
                visible: dialog.collections.length > 0
                flat: true
                SceneIcon {
                    anchors.centerIn: parent
                    width: 14; height: 14
                    name: "chevron"
                    tone: theme.icon
                    rotation: suggestions.visible && !suggestions.exitInProgress ? -90 : 90
                }
                accessibilityLabel: "Choose an existing collection"
                onActivated: {
                    if (suggestions.toggleFrom(this)) {
                        collection.forceActiveFocus(Qt.PopupFocusReason)
                        suggestions.query = ""
                        suggestions.resetCursor()
                    }
                }
            }
        }
        Text {
            visible: sourceText.text.length > 0
            text: "Source tags (read-only)"
            color: theme.muted; font.pixelSize: 13
        }
        PageScrollView {
            objectName: "annotationSourceTagsScroll"
            visible: sourceText.text.length > 0
            Layout.fillWidth: true
            readonly property int lines: Math.max(1, sourceText.lineCount)
            readonly property int shown: Math.min(lines, dialog.height < 530 ? 2 : 3)
            Layout.preferredHeight: Math.ceil(sourceText.contentHeight * shown / lines)
            contentWidth: availableWidth
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical.policy: lines > shown ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
            SelectableText {
                id: sourceText
                objectName: "annotationSourceTags"
                rightPadding: 14
                text: (dialog.saved.sourceTags || []).join(", ")
                wrapMode: TextEdit.Wrap
                font.pixelSize: 14
            }
        }
        Text { text: "Your tags (comma separated)"; color: theme.muted; font.pixelSize: 13 }
        StoneField {
            Layout.fillWidth: true; Layout.preferredHeight: 40
            focused: tags.activeFocus
            TextField {
                id: tags
                objectName: "annotationTagsInput"
                Accessible.name: "Your tags, comma separated"
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                padding: 0; verticalAlignment: TextInput.AlignVCenter
                placeholderText: "Optional tags"
                color: theme.text; placeholderTextColor: theme.muted
                font.pixelSize: 15; background: Item {}
            }
        }
        Text { text: "Private note"; color: theme.muted; font.pixelSize: 13 }
        NoteEditor {
            id: note
            inputName: "annotationNoteInput"
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
        Text {
            objectName: "annotationError"
            visible: !!dialog.editError
            text: dialog.editError
            textFormat: Text.PlainText
            color: theme.warning; font.pixelSize: 13
            wrapMode: Text.Wrap
            Layout.fillWidth: true; Layout.minimumWidth: 0
        }
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: dialog.edited ? "Unsaved changes" : "Changes stay on this device"
                color: theme.muted; font.pixelSize: 13
                Layout.fillWidth: true
            }
            StoneButton { label: "Cancel"; Layout.preferredWidth: 86; Layout.preferredHeight: 40; onActivated: dialog.close() }
            StoneButton {
                objectName: "annotationSave"
                label: "Save"
                primary: true
                Layout.preferredWidth: 86; Layout.preferredHeight: 40
                onActivated: {
                    if (dialog.appBridge.saveAnnotation(note.text, tags.text, collection.text)) dialog.close()
                    else dialog.editError = dialog.appBridge.status
                }
            }
        }
    }
    AnchoredPopup {
        id: suggestions
        objectName: "annotationCategoryMenu"
        triggerItem: showCollections
        anchorItem: collection.parent
        parent: dialog.parent
        width: fieldWidth(200)
        overlap: -4
        focus: false
        // Repositioning the caret is still part of the same edit.
        closePolicy: Popup.CloseOnEscape | (collection.hovered ? Popup.NoAutoClose : Popup.CloseOnPressOutside)
        property string query: ""
        readonly property string folded: query.toLocaleLowerCase()
        readonly property var matches: {
            if (!folded) return dialog.collections
            const prefixes = [], others = []
            for (const name of dialog.collections) {
                const index = name.toLocaleLowerCase().indexOf(folded)
                if (index === 0) prefixes.push(name)
                else if (index > 0) others.push(name)
            }
            return prefixes.concat(others)
        }
        readonly property bool offerNew: !!folded && !matches.some(
            name => name.toLocaleLowerCase() === folded)
        readonly property int rowCount: matches.length + (offerNew ? 1 : 0)
        readonly property int shownRows: 5
        height: rowsHeight(Math.min(shownRows, rowCount))

        function resetCursor() {
            results.currentIndex = -1
            results.positionViewAtBeginning()
        }
        function browse() {
            if (!showCollections.visible) return
            query = ""
            resetCursor()
            open()
        }
        function step(event, direction) {
            if (!showCollections.visible || collection.inputMethodComposing) {
                event.accepted = false
                return
            }
            if (!visible || exitInProgress) browse()
            const i = results.currentIndex
            results.currentIndex = i < 0 && direction < 0 ? rowCount - 1 : (i + direction + rowCount) % rowCount
            results.positionViewAtIndex(results.currentIndex, ListView.Contain)
        }
        function choose(index) {
            if (index >= 0 && index < rowCount)
                collection.text = index < matches.length ? matches[index] : query
            collection.forceActiveFocus(Qt.PopupFocusReason)
            close()
        }
        onClosed: query = ""
        ListView {
            id: results
            objectName: "annotationCategoryResults"
            anchors.fill: parent
            clip: true
            spacing: menuMetrics.gap
            model: suggestions.rowCount
            currentIndex: -1
            highlightMoveDuration: 0
            boundsBehavior: Flickable.StopAtBounds
            VerticalScrollChain { scrolledItem: results }
            ScrollBar.vertical: ScrollBar {
                id: resultScroll
                policy: results.count > suggestions.shownRows ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            }
            delegate: StoneButton {
                required property int index
                readonly property bool creating: index === suggestions.matches.length
                readonly property bool current: !creating && collection.text === label
                width: results.width - (results.count > suggestions.shownRows ? resultScroll.width + 2 : 0)
                height: menuMetrics.row
                size: "compact"
                quiet: true
                quietInset: 10
                activeFocusOnTab: false
                sceneIcon: creating ? "plus" : current ? "check" : "folder"
                label: creating ? "Use “" + suggestions.query + "”" : suggestions.matches[index] || ""
                selected: ListView.isCurrentItem
                pressedWhenSelected: true
                onActivated: suggestions.choose(index)
            }
        }
    }
}
