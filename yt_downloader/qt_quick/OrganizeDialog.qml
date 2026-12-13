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
    x: (parent.width - width) / 2
    y: Math.max(topMargin, (parent.height - height) / 2)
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
                // Restoring focus after dismissal isn't a new open request.
                onActiveFocusChanged: {
                    if (activeFocus && focusReason !== Qt.PopupFocusReason && showCollections.visible)
                        suggestions.open()
                }
                onTextEdited: suggestions.close()
                Keys.onEscapePressed: event => {
                    if (suggestions.visible) suggestions.close()
                    else event.accepted = false
                }
                Keys.onDownPressed: event => {
                    if (!showCollections.visible) { event.accepted = false; return }
                    if (!suggestions.visible) suggestions.open()
                    suggestions.focusSelection(true)
                }
            }
            StoneButton {
                id: showCollections
                objectName: "annotationCategoryButton"
                x: parent.width - 40; y: 3; width: 36; height: 34
                visible: dialog.collections.length > 0
                label: "▾"; size: "inline"
                accessibilityLabel: "Choose an existing collection"
                onActivated: suggestions.toggleFrom(this)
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
        height: rowsHeight(Math.min(6, dialog.collections.length))
        PageScrollView {
            anchors.fill: parent
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            Column {
                width: parent.width
                spacing: menuMetrics.gap
                Repeater {
                    model: dialog.collections
                    StoneButton {
                        required property string modelData
                        width: parent.width; height: menuMetrics.row
                        size: "compact"
                        label: modelData
                        selected: collection.text === modelData
                        onActivated: { collection.text = modelData; suggestions.close() }
                    }
                }
            }
        }
    }
}
