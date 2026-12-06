import QtQuick.Controls

ScrollView {
    id: view
    signal wheelScrolled()
    VerticalScrollChain {
        nestedScrollView: view
        onScrolled: view.wheelScrolled()
    }
}
