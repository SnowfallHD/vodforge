import QtQuick
import QtQuick.Layouts

Item {
    id: introduction
    required property string headline
    required property string description
    property bool compact: false
    implicitHeight: compact ? 140 : 214

    Column {
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        width: parent.width - stills.width - 22
        spacing: introduction.compact ? 10 : 14
        Text {
            objectName: "forgeStartTitle"
            width: parent.width
            text: introduction.headline
            color: theme.text
            font.pixelSize: Math.min(introduction.compact ? 34 : 45, Math.max(28, parent.width / 13.6))
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
        }
        Text {
            objectName: "forgeStartDescription"
            width: Math.min(parent.width, 540)
            text: introduction.description
            textFormat: Text.PlainText
            maximumLineCount: 3
            elide: Text.ElideRight
            color: theme.muted
            font.pixelSize: introduction.compact ? 16 : 18
            lineHeight: 1.22
            wrapMode: Text.WordWrap
        }
    }

    // Decorative local stills, never presented as items in the user's Library.
    Item {
        id: stills
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: Math.min(parent.width * 0.36, Math.max(414, Math.round(parent.width * 0.2)), parent.height * 1.9)
        height: width * 0.53
        Repeater {
            model: [
                { image: "desert-sunset", angle: -10, left: 0.04, top: 0.21 },
                { image: "forest-river", angle: 9, left: 0.36, top: 0.15 },
                { image: "alpine-lake", angle: -1, left: 0.19, top: 0.04 }
            ]
            Item {
                required property var modelData
                required property int index
                x: stills.width * modelData.left
                y: stills.height * modelData.top
                width: stills.width * 0.59
                height: width * 0.6
                rotation: modelData.angle
                Rectangle {
                    width: parent.width
                    height: parent.height
                    y: 6
                    radius: 11
                    color: "#63000000"
                }
                Rectangle {
                    anchors.fill: parent
                    radius: 11
                    color: theme.surface_2
                    border.color: theme.border
                }
                Image {
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    fillMode: Image.PreserveAspectCrop
                    smooth: true
                    mipmap: true
                    source: introduction.visible ? assetUrl + "preview_thumbnails/" + modelData.image + ".jpg" : ""
                }
            }
        }
    }
}
