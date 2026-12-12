import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

StoneField {
    id: field
    property string path: ""
    property bool shortName: false
    readonly property string folderName: path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || path
    focused: activeFocus
    implicitHeight: 34
    HoverHandler { id: pathHover }
    LiquidToolTip {
        id: pathTooltip
        objectName: "outputPathTooltip"
        parent: field
        x: (field.width - width) / 2
        y: field.height + 6
        margins: 16
        padding: 10
        visible: pathHover.hovered && !!field.path
        text: field.path
        width: Math.min(420, Math.max(80, field.Window.window ? field.Window.window.width - 32 : 420))
        height: Math.min(implicitHeight, field.Window.window ? field.Window.window.height - 32 : 480)
        contentItem: Flickable {
            objectName: "outputPathTooltipViewport"
            opacity: Math.max(0, (pathTooltip.reveal - 0.6) / 0.4)
            implicitHeight: fullPathText.implicitHeight
            contentHeight: fullPathText.implicitHeight
            contentWidth: width
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Text {
                id: fullPathText
                objectName: "outputPathTooltipText"
                width: parent.width
                text: field.path
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 13
                wrapMode: Text.WrapAnywhere
            }
        }
    }
    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 8
        Image {
            source: "image://vodforge/icon/folder.png/r" + bridge.themeRevision
            Layout.preferredWidth: 18
            Layout.preferredHeight: 18
            fillMode: Image.PreserveAspectFit
        }
        Text {
            objectName: "outputPathText"
            text: field.shortName ? field.folderName : field.path
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 15
            elide: Text.ElideLeft
            maximumLineCount: 1
            Layout.fillWidth: true
        }
    }
}
