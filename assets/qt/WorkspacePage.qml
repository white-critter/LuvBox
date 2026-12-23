import QtQuick
import QtQuick.Controls

// A normal page in the main window, also usable on its own in a component test.
// Its lifecycle follows navigation, independent of tray and window visibility.
Page {
    id: page
    property var navigator: null
    property int preferredWidth: 1040
    // Form pages end just below the last field. Lists use all available room.
    property real formHeight: 0
    readonly property real frameHeight: topPadding + bottomPadding
        + (header ? header.implicitHeight : 0) + (footer && footer.visible ? footer.implicitHeight : 0)
    property string subtitle: ""
    property alias banner: bannerColumn.data
    property bool standalone: false
    readonly property bool selected: navigator ? navigator.activePage === page : standalone
    signal aboutToShow()
    signal opened()
    signal closed()

    function open() {
        if (navigator)
            navigator.openPage(page)
        else
            standalone = true
    }
    function close() {
        if (!selected)
            return
        if (navigator)
            navigator.goBack()
        else
            standalone = false
    }
    onSelectedChanged: {
        if (selected) {
            aboutToShow()
            Qt.callLater(function() {
                if (page.selected)
                    page.opened()
            })
        } else {
            closed()
        }
    }
    visible: selected
    width: parent ? Math.min(preferredWidth, parent.width) : preferredWidth
    height: formHeight > 0 ? Math.min(parent ? parent.height : 600, Math.ceil(formHeight + frameHeight) + 2)
                           : (parent ? parent.height : 600)
    x: parent ? Math.round((parent.width - width) / 2) : 0
    padding: width < 660 ? Theme.gapLarge : Theme.gapSection
    spacing: 0
    Accessible.name: title
    background: Card {}
    header: Column {
        leftPadding: page.leftPadding
        rightPadding: page.rightPadding
        topPadding: caption.visible || bannerColumn.implicitHeight > 0 ? page.topPadding : 0
        spacing: Theme.gapTiny
        Label {
            id: caption
            visible: text.length > 0
            width: parent.width - parent.leftPadding - parent.rightPadding
            text: page.subtitle
            textFormat: Text.PlainText
            color: Theme.textMuted
            wrapMode: Text.Wrap
        }
        Column {
            id: bannerColumn
            width: parent.width - parent.leftPadding - parent.rightPadding
            spacing: Theme.gapTiny
        }
    }
}
