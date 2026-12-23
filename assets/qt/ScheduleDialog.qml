import QtQuick
import QtQuick.Controls

WorkspacePage {
    id: dialog
    objectName: "scheduleDialog"
    property var app: null
    title: "자동 저장"
    preferredWidth: 680
    readonly property bool confirmationOpen: panel.confirmationOpen
    onOpened: panel.resetDraft()
    onClosed: {
        panel.closeConfirmation()
        panel.resetDraft()
    }
    formHeight: panel.implicitHeight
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
            popupParent: dialog.navigator ? dialog.navigator.popupParent : dialog.parent
        }
    }
}
