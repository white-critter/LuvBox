import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A date shown as text that opens a calendar. It only displays the applied
// value; the owner stores a chosen or cleared date and passes it back in `text`.
Rectangle {
    id: field
    property string text: ""
    property string placeholder: "날짜"
    property string accessibleLabel: "날짜"
    property bool pickerOpen: false
    signal pickRequested()
    signal cleared()
    readonly property bool highlighted: activeFocus || pickerOpen
    readonly property bool clearHovered: text.length > 0 && mouse.containsMouse && mouse.mouseX >= width - 26
    activeFocusOnTab: true
    implicitHeight: Theme.inputHeight
    radius: Theme.radiusControl
    color: Theme.field
    border.width: highlighted ? 2 : 1
    border.color: highlighted ? Theme.focus : (mouse.containsMouse ? Theme.lineStrong : Theme.line)
    Accessible.role: Accessible.Button
    Accessible.name: text.length > 0 ? accessibleLabel + " " + text : accessibleLabel + " 선택"
    Accessible.onPressAction: pickRequested()
    Keys.onReturnPressed: pickRequested()
    Keys.onEnterPressed: pickRequested()
    Keys.onSpacePressed: pickRequested()
    Keys.onDeletePressed: if (text.length > 0) cleared()
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Backspace && field.text.length > 0) {
            field.cleared()
            event.accepted = true
        }
    }

    RowLayout {
        anchors.fill: parent
        // Leave room for all ten digits and separators even with the clear button.
        anchors.leftMargin: Theme.gapSmall
        anchors.rightMargin: 6
        spacing: Theme.gapTiny
        ThemeCanvas {
            objectName: "dateCalendarIcon"
            visible: field.width >= 136 || !field.text
            Layout.preferredWidth: 14
            Layout.preferredHeight: 14
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                ctx.strokeStyle = Theme.textMuted
                ctx.lineWidth = 1.4
                ctx.strokeRect(1, 2.5, 12, 10.5)
                ctx.beginPath()
                ctx.moveTo(1, 6)
                ctx.lineTo(13, 6)
                ctx.moveTo(4, 1)
                ctx.lineTo(4, 3.5)
                ctx.moveTo(10, 1)
                ctx.lineTo(10, 3.5)
                ctx.stroke()
            }
        }
        Label {
            objectName: "dateValue"
            Layout.fillWidth: true
            text: field.text.length > 0 ? field.text : field.placeholder
            color: field.text.length > 0 ? Theme.text : Theme.textFaint
            font.pixelSize: Theme.fontSmall
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
        Rectangle {
            visible: field.text.length > 0
            Layout.preferredWidth: 20
            Layout.preferredHeight: 20
            radius: Theme.radiusCard
            color: field.clearHovered ? Theme.raisedHover : "transparent"
            Label {
                anchors.centerIn: parent
                text: "×"
                color: field.clearHovered ? Theme.text : Theme.textMuted
                font.pixelSize: Theme.fontBody
                font.bold: true
            }
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        // A click does not take the keys: once the calendar closes they are back where they
        // were (in the gallery, with the pictures). Tab reaches the field for the keyboard.
        onClicked: event => {
            if (field.text.length > 0 && event.x >= field.width - 26)
                field.cleared()
            else
                field.pickRequested()
        }
    }
}
