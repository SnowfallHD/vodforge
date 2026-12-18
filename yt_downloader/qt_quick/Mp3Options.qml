import QtQuick
import QtQuick.Layouts

Column {
    id: options
    required property string prefix
    signal choose(var option, Item anchor)
    signal selectImage()
    spacing: 9
    Repeater {
        model: [
            { key: "mp3_quality", title: "Encoding quality", choices: bridge.mp3QualityOptions },
            { key: "mp3_sample_rate", title: "Sample rate", choices: bridge.mp3SampleRateOptions },
            { key: "mp3_channels", title: "Channels", choices: bridge.mp3ChannelOptions },
            { key: "mp3_cover_art_mode", title: "Cover art", choices: bridge.mp3CoverOptions }
        ]
        Column {
            required property var modelData
            width: options.width
            spacing: 2
            Text { text: modelData.title; color: theme.muted; font.pixelSize: 13; leftPadding: 8 }
            StoneButton {
                objectName: options.prefix + "Mp3Option_" + modelData.key
                label: bridge.mp3Values[modelData.key] + "  ▾"
                accessibilityLabel: modelData.title + ", " + bridge.mp3Values[modelData.key]
                width: parent.width
                height: 40
                onActivated: options.choose(modelData, this)
            }
        }
    }
    RowLayout {
        width: parent.width
        spacing: 4
        Text {
            text: "Embed title, artist and tags"
            color: theme.text
            font.pixelSize: 13
            leftPadding: 8
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        PreferenceSwitch {
            objectName: options.prefix + "Mp3Metadata"
            preferenceName: "Embed title, artist and tags"
            selected: bridge.mp3Values.mp3_embed_metadata
            Layout.preferredWidth: 64
            Layout.preferredHeight: 36
            onActivated: bridge.setMp3Metadata(!bridge.mp3Values.mp3_embed_metadata)
        }
    }
    Text {
        objectName: options.prefix + "Mp3CoverName"
        visible: bridge.mp3Values.mp3_cover_art_mode === "Custom art"
        width: parent.width
        text: bridge.mp3CoverName
        textFormat: Text.PlainText
        color: theme.muted
        font.pixelSize: 13
        elide: Text.ElideMiddle
    }
    Row {
        visible: bridge.mp3Values.mp3_cover_art_mode === "Custom art"
        width: parent.width
        spacing: 6
        StoneButton { width: parent.width - 78; height: 38; label: "Replace image"; onActivated: options.selectImage() }
        StoneButton { width: 72; height: 38; label: "Clear"; onActivated: bridge.clearMp3Cover() }
    }
}
