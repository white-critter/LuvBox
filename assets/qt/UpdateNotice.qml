import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The same dialog handles automatic checks and checks started in settings.
// Delay a new notice while another decision or a context menu has focus.
FlatDialog {
    id: notice
    objectName: "updateNotice"
    property var app: null
    readonly property var updates: app && app.updates ? app.updates : null
    readonly property string phase: updates ? updates.state : "idle"
    readonly property bool saving: !!app && !!app.download && app.download.running
    readonly property bool busyWork: saving || (!!app && (app.operationBusy
        || (!!app.management && app.management.mutating)
        || (!!app.localManagement && app.localManagement.mutating)))
    property bool canPresent: true
    readonly property bool requested: !!updates && updates.noticeVisible
    readonly property bool present: canPresent && requested
    signal restartRequested()

    title: "업데이트"
    preferredWidth: 520
    bottomPadding: Theme.gapSection
    closePolicy: phase === "downloading" ? Popup.NoAutoClose : Popup.CloseOnEscape
    function syncNotice() {
        if (!requested) {
            if (visible)
                close()
        } else if (present && !visible) {
            open()
        }
    }
    function focusAction() {
        if (!visible)
            return
        // Enter held across a state change must never install, cancel or restart.
        laterButton.forceActiveFocus()
    }
    Component.onCompleted: Qt.callLater(syncNotice)
    onRequestedChanged: Qt.callLater(syncNotice)
    onPresentChanged: Qt.callLater(syncNotice)
    onPhaseChanged: {
        notesView.contentY = 0
        Qt.callLater(focusAction)
    }
    onOpened: {
        notesView.contentY = 0
        focusAction()
    }
    onRejected: if (updates && requested && phase !== "downloading") updates.dismiss()

    contentItem: ColumnLayout {
        spacing: Theme.gap
        Label {
            objectName: "updateNoticeTitle"
            Layout.fillWidth: true
            text: {
                if (!notice.updates)
                    return ""
                if (notice.phase === "downloading")
                    return notice.updates.status
                if (notice.phase === "ready")
                    return notice.updates.version + " 준비 완료"
                if (notice.phase === "failed")
                    return notice.updates.error
                return "새 버전이 나왔어요 · " + notice.updates.version
            }
            color: notice.phase === "failed" ? Theme.error : Theme.text
            font.pixelSize: Theme.fontSection
            font.bold: true
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Label {
            objectName: "updateNoticeHint"
            Layout.fillWidth: true
            visible: text.length > 0
            text: {
                if (!notice.updates)
                    return ""
                if (notice.phase === "ready")
                    return notice.saving ? "저장이 끝나면 다시 시작하세요."
                        : (notice.busyWork ? "진행 중인 작업이 끝나면 다시 시작하세요." : "다시 시작하면 적용돼요.")
                if (notice.phase === "downloading")
                    return "창만 닫아도 업데이트는 계속됩니다. 설정에서 진행 상황을 볼 수 있어요."
                if (notice.phase === "available" && !notice.updates.canInstall)
                    return "다운로드 페이지에서 LuvBox.exe를 받으세요."
                if (notice.phase === "available")
                    return "지금 버전 " + notice.updates.currentVersion
                return ""
            }
            color: Theme.textMuted
            font.pixelSize: Theme.fontSmall
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Item {
            objectName: "updateProgress"
            Layout.fillWidth: true
            implicitHeight: 4
            visible: notice.phase === "downloading" && !!notice.updates && notice.updates.version.length > 0
            Accessible.role: Accessible.ProgressBar
            Accessible.name: "업데이트 받는 중"
            Rectangle {
                anchors.fill: parent
                radius: height / 2
                color: Theme.line
            }
            Rectangle {
                height: parent.height
                radius: height / 2
                color: Theme.accent
                width: parent.width * (notice.updates ? Math.max(0, Math.min(1, notice.updates.progress)) : 0)
                Behavior on width { NumberAnimation { duration: 120 } }
            }
        }

        Flickable {
            id: notesView
            objectName: "updateNotes"
            readonly property bool scrollable: contentHeight > height + 1
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(notesText.implicitHeight, Math.max(72, Math.min(228, (notice.parent ? notice.parent.height : 480) - 244)))
            visible: notice.phase === "available" && notesText.text.length > 0
            clip: true
            contentHeight: notesText.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            activeFocusOnTab: scrollable
            Accessible.role: Accessible.Pane
            Accessible.name: qsTr("변경 사항")
            Accessible.focusable: scrollable
            Keys.onPressed: event => {
                if (!notesView.scrollable)
                    return
                let offset = 0
                switch (event.key) {
                case Qt.Key_Up: offset = -32; break
                case Qt.Key_Down: offset = 32; break
                case Qt.Key_PageUp: offset = -notesView.height; break
                case Qt.Key_PageDown: offset = notesView.height; break
                case Qt.Key_Home: offset = -notesView.contentHeight; break
                case Qt.Key_End: offset = notesView.contentHeight; break
                default: return
                }
                notesWheel.reset()
                notesView.cancelFlick()
                notesView.contentY = Math.max(0, Math.min(notesView.contentHeight - notesView.height,
                                                          notesView.contentY + offset))
                event.accepted = true
            }
            ScrollBar.vertical: ScrollBar {
                policy: notesView.scrollable ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                onPressedChanged: if (pressed) notesWheel.reset()
            }
            SmoothWheel {
                id: notesWheel
                flickable: notesView
            }
            Rectangle {
                parent: notesView
                anchors.fill: parent
                visible: notesView.activeFocus
                z: 1
                color: "transparent"
                radius: Theme.radiusSmall
                border.color: Theme.focus
                border.width: 2
                Accessible.ignored: true
            }
            Label {
                id: notesText
                x: Theme.gapSmall
                width: notesView.width - x - 14
                text: notice.updates ? notice.updates.notes : ""
                color: Theme.textMuted
                font.pixelSize: Theme.fontSmall
                lineHeight: 1.25
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
            }
        }
        RowLayout {
            id: actions
            objectName: "updateActions"
            Layout.fillWidth: true
            Layout.topMargin: Theme.gapSmall
            spacing: Theme.gapSmall
            Item { Layout.fillWidth: true }
            FlatButton {
                objectName: "updateCancelButton"
                visible: notice.phase === "downloading"
                text: notice.updates && notice.updates.version ? "받기 취소" : "확인 취소"
                onClicked: notice.updates.cancel()
            }
            FlatButton {
                objectName: "updateReleasePageButton"
                visible: notice.phase === "failed"
                    || (notice.phase === "available" && !!notice.updates && !notice.updates.canInstall)
                text: "다운로드 페이지"
                Accessible.name: "다운로드 페이지 열기"
                onClicked: notice.updates.openReleasePage()
            }
            FlatButton {
                id: laterButton
                objectName: "updateLaterButton"
                tone: "ghost"
                text: notice.phase === "downloading" ? "창만 닫기" : notice.phase === "failed" ? "닫기" : "나중에"
                onClicked: notice.updates.dismiss()
            }
            FlatButton {
                objectName: "updateInstallButton"
                visible: (notice.phase === "available" || notice.phase === "failed")
                    && !!notice.updates && (notice.updates.canInstall || notice.updates.retryLatest)
                tone: "primary"
                font.bold: true
                text: notice.phase === "failed" ? "다시 시도" : "업데이트"
                Accessible.name: notice.updates && notice.updates.retryLatest ? "새 버전 다시 확인" : "새 버전 받기"
                onClicked: notice.updates.install()
            }
            FlatButton {
                objectName: "updateRestartButton"
                visible: notice.phase === "ready"
                enabled: !notice.busyWork
                tone: "primary"
                font.bold: true
                text: "지금 다시 시작"
                onClicked: notice.restartRequested()
            }
        }
    }
}
