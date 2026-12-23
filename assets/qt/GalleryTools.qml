import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// On a short screen the filters, status and duplicate controls can grow
// taller than the page. Let just those rows scroll, keeping the photos
// and the selection actions accessible.
FocusScrollView {
    id: tools
    default property alias rows: column.data
    property alias rowSpacing: column.spacing
    Layout.fillWidth: true
    Layout.minimumHeight: 0
    Layout.preferredHeight: contentHeight
    Layout.maximumHeight: contentHeight
    Layout.fillHeight: true
    activeFocusOnTab: false
    clip: contentHeight > height
    contentWidth: availableWidth
    contentHeight: column.implicitHeight
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

    ColumnLayout {
        id: column
        width: tools.availableWidth
        height: implicitHeight
    }
}
