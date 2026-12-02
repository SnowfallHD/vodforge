import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    property bool reducedMotion: false
    property string playLabel: ""
    readonly property real one: condition.currentIndex === 0 ? 47.5315 : 47.436
    readonly property real four: condition.currentIndex === 0 ? 22.4818 : 45.9372
    property real fraction: 1
    property bool rest: true
    readonly property real elapsed: fraction * one
    readonly property real parallelProgress: Math.min(1, elapsed / four)

    function reset() { comparison.stop(); rest = true; fraction = 1 }
    function replay() {
        reset()
        if (!reducedMotion) {
            rest = false
            comparison.start()
        }
    }
    onVisibleChanged: if (!visible) reset()
    onReducedMotionChanged: if (reducedMotion) reset()
    NumberAnimation {
        id: comparison
        target: root
        property: "fraction"
        from: 0
        to: 1
        duration: 4300
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.width < 365 ? 10 : 15
        spacing: 1
        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            spacing: root.width < 365 ? 14 : 24
            Repeater {
                model: ["One connection", "→", "Parallel"]
                delegate: Column {
                    required property int index
                    required property string modelData
                    Layout.alignment: Qt.AlignVCenter
                    Text {
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: modelData
                        font.pixelSize: index === 1 ? 19 : 12
                        color: index === 1 ? theme.accent : theme.muted
                    }
                    Row {
                        anchors.horizontalCenter: parent.horizontalCenter
                        visible: index !== 1
                        spacing: 3
                        Text {
                            id: reading
                            objectName: index === 0 ? "showcaseSerialTime" : index === 2 ? "showcaseParallelTime" : ""
                            text: (index === 0 ? root.elapsed : Math.min(root.four, root.elapsed)).toFixed(1)
                            font.pixelSize: root.width < 365 ? 30 : 34
                            font.weight: Font.DemiBold
                            color: index === 0 ? theme.text : Qt.lighter(theme.accent, 1.22)
                        }
                        Text { anchors.baseline: reading.baseline; text: "s"; font.pixelSize: 16; color: reading.color }
                    }
                }
            }
        }
        Canvas {
            id: flow
            Layout.fillWidth: true
            Layout.fillHeight: true
            Accessible.role: Accessible.Graphic
            Accessible.name: "Four parts of one download join into a single file"
            Connections {
                target: root
                function onFractionChanged() { flow.requestPaint() }
                function onRestChanged() { flow.requestPaint() }
            }
            function laneY(x, endY) {
                const t = Math.max(0, Math.min(1, (x - 54) / 70, (419 - x) / 73))
                return 56 + (endY - 56) * t * t * (3 - 2 * t)
            }
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                const scale = Math.min(width / 480, height / 113)
                ctx.translate((width - 480 * scale) / 2, (height - 113 * scale) / 2)
                ctx.scale(scale, scale)
                const wire = ctx.createLinearGradient(16, 0, 465, 0)
                wire.addColorStop(0, "#82759e"); wire.addColorStop(.55, "#b5a5ff"); wire.addColorStop(1, "#8eaff5")
                const lanes = [14,41,71,98], positions = [.29,.48,.57,.72]
                ctx.lineCap = "round"
                for (let i = 0; i < lanes.length; ++i) {
                    const y = lanes[i]
                    ctx.beginPath(); ctx.moveTo(16, 56)
                    for (let x = 20; x < 465; x += 4) ctx.lineTo(x, laneY(x, y))
                    ctx.lineTo(465,56)
                    ctx.strokeStyle = wire; ctx.lineWidth = 1.7; ctx.stroke()
                    const p = root.rest ? positions[i] : root.parallelProgress >= 1 ? 1 :
                              (root.parallelProgress * (2.75 + i * .17) + i * .12) % 1
                    const head = 16 + 449 * p, tail = Math.max(16, head - 26)
                    ctx.beginPath(); ctx.moveTo(tail, laneY(tail,y))
                    for (let x = tail + 2; x < head; x += 2) ctx.lineTo(x, laneY(x,y))
                    ctx.lineTo(head, laneY(head,y))
                    ctx.strokeStyle = "#71658c"; ctx.lineWidth = 7; ctx.stroke()
                    ctx.strokeStyle = "#d2baff"; ctx.lineWidth = 3; ctx.stroke()
                    ctx.beginPath(); ctx.arc(head, laneY(head,y), 2.5, 0, Math.PI * 2)
                    ctx.fillStyle = "#f3eaff"; ctx.fill()
                }
                for (const x of [16,465]) {
                    ctx.beginPath(); ctx.arc(x,56,4,0,Math.PI*2); ctx.fill()
                }
            }
        }
        Repeater {
            model: [1, 4]
            delegate: RowLayout {
                id: run
                required property int modelData
                Layout.fillWidth: true
                spacing: 5
                Text { text: modelData; color: theme.muted; font.pixelSize: 10; Layout.preferredWidth: 12 }
                Repeater {
                    model: run.modelData
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 4
                        radius: 2
                        color: theme.border
                        Rectangle {
                            height: parent.height; radius: 2
                            width: parent.width * (run.modelData === 1 ? root.fraction : root.parallelProgress)
                            color: run.modelData === 1 ? theme.muted : theme.accent
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            ShowcaseButton {
                objectName: "showcasePlayComparison"
                label: "▸  " + root.playLabel
                accessibilityLabel: root.playLabel
                fontPixels: 11
                reducedMotion: root.reducedMotion
                onActivated: root.replay()
            }
            Item { Layout.fillWidth: true }
            ComboBox {
                id: condition
                objectName: "showcaseNetworkCondition"
                model: ["12 Mb/s per connection", "12 Mb/s shared"]
                Accessible.name: "Network condition"
                font.pixelSize: 11
                implicitWidth: root.width < 320 ? 132 : 152
                implicitHeight: bridge.touchScreenAvailable ? 44 : 32
                focusPolicy: Qt.StrongFocus
                onCurrentIndexChanged: root.reset()
                Keys.onLeftPressed: event => { currentIndex = Math.max(0, currentIndex - 1); event.accepted = true }
                Keys.onRightPressed: event => { currentIndex = Math.min(count - 1, currentIndex + 1); event.accepted = true }
                contentItem: Text {
                    leftPadding: 8; rightPadding: 18; verticalAlignment: Text.AlignVCenter
                    text: condition.displayText; color: theme.text; font: condition.font
                }
                indicator: Text { anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter; text: "⌄"; color: theme.muted }
                background: LiquidSurface {
                    fillColor: theme.surface_2
                    borderColor: condition.visualFocus ? theme.focus : theme.border
                    Rectangle {
                        anchors.fill: parent
                        radius: 8; color: "transparent"; border.width: 2; border.color: theme.focus
                        visible: condition.visualFocus
                    }
                }
            }
        }
    }
}
