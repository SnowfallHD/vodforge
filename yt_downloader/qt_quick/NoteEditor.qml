import QtQuick
import QtQuick.Controls

StoneField {
    id: editor
    property alias text: area.text
    property alias inputName: area.objectName
    property int editorSize: 15
    property int inset: 9
    focused: area.activeFocus

    // A direct TextArea child lets ScrollView follow the caret as the note grows.
    PageScrollView {
        anchors.fill: parent
        anchors.margins: editor.inset
        contentWidth: availableWidth
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        TextArea {
            id: area
            padding: 0
            rightPadding: 14
            wrapMode: TextEdit.Wrap
            textFormat: TextEdit.PlainText
            Accessible.name: "Private note"
            placeholderText: "Add a note for yourself"
            color: theme.text
            placeholderTextColor: theme.muted
            font.pixelSize: editor.editorSize
            background: Item {}
        }
    }
}
