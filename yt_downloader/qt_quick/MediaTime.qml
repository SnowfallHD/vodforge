import QtQuick

QtObject {
    // A duration can exceed a day. Keep all its hours and don't round a
    // seek position forward into the next second.
    function stamp(seconds) {
        const total = Math.max(0, Math.floor(seconds || 0))
        const minutes = Math.floor(total / 60) % 60
        const tail = ("0" + total % 60).slice(-2)
        return total >= 3600 ? Math.floor(total / 3600) + ":" +
            ("0" + minutes).slice(-2) + ":" + tail : minutes + ":" + tail
    }
}
