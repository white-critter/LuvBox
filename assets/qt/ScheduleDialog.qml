import QtQuick
import QtQuick.Controls

FlatDialog {
    id: dialog
    objectName: "scheduleDialog"
    property var app: null
    title: "자동 저장"
    preferredWidth: 540
    // As tall as the panel needs, inside the window.
    readonly property int chromeHeight: topPadding + bottomPadding
        + (header && header.implicitHeight > 0 ? header.implicitHeight + spacing : 0)
        + (footer && footer.implicitHeight > 0 ? footer.implicitHeight + spacing : 0)
    height: Math.min(Math.max(240, panel.implicitHeight + chromeHeight + 6),
                     parent ? Math.max(200, parent.height - 32) : 560)
    onOpened: {
        panel.resetDraft()
        closeButton.forceActiveFocus()
    }
    onClosed: {
        panel.closeConfirmation()
        panel.resetDraft()
    }
    contentItem: FocusScrollView {
        id: scroll
        clip: true
        contentWidth: availableWidth
        focusHint: panel.focusedHint
        // Keep the folder label at one width when validation or refresh
        // changes the panel height, so wrapping cannot toggle the scrollbar.
        rightPadding: 14
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical.policy: contentHeight > height + 2 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
        // Created with the window: the save screen's summary needs the schedule status at start.
        SchedulePanel {
            id: panel
            width: scroll.availableWidth
            app: dialog.app
            popupParent: dialog.parent
        }
    }
    footer: DialogButtons {
        FlatButton {
            id: closeButton
            text: "닫기"
            DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
        }
        onRejected: dialog.close()
    }
}
