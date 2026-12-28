import QtQuick
import QtQuick.Controls

// Keep confirmation separate from the button that requests the change.
FlatDialog {
    id: prompt
    property string message: ""
    property string actionText: "삭제"
    property bool destructive: true
    property bool ready: true
    property string actionName: ""
    property string cancelName: ""
    preferredWidth: 440
    onOpened: cancelButton.forceActiveFocus()
    contentItem: Label {
        text: prompt.message
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Theme.textMuted
    }
    footer: DialogButtons {
        FlatButton {
            objectName: prompt.actionName
            text: prompt.actionText
            tone: prompt.destructive ? "danger" : "primary"
            enabled: prompt.ready
            DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
        }
        FlatButton {
            id: cancelButton
            objectName: prompt.cancelName
            text: "취소"
            DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
        }
    }
}
