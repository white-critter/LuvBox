import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ColumnLayout {
    id: panel
    objectName: "dailySchedulePanel"
    property var app: null
    property var popupParent: null
    readonly property var schedule: app ? app.schedule : null
    readonly property var accounts: app ? app.accounts : null
    readonly property string connectedHandle: accounts && accounts.identity ? accounts.identity.handle || "" : ""
    readonly property bool accountReady: !!(app && accounts && accounts.connected && app.account
        && (!connectedHandle || app.account.toLowerCase() === connectedHandle.toLowerCase()))
    readonly property var hostWindow: Window.window
    property string action: ""
    property string requestedTime: ""
    property bool timeEdited: false
    readonly property Item focusedHint: timeField.activeFocus && timeHelp.visible ? timeHelp : null
    readonly property bool validTime: /^([01]?[0-9]|2[0-3]):[0-5][0-9]$/.test(timeField.text.trim())
    spacing: 10

    function stamp(value) {
        return value ? String(value).slice(0, 16).replace("T", " ") : "없음"
    }

    function syncTime() {
        if (schedule && !schedule.busy && !schedule.error.length && !timeField.activeFocus) {
            timeField.text = schedule.time || "09:00"
            timeEdited = false
        }
    }

    function resetDraft() {
        timeEdited = false
        timeField.text = (schedule && schedule.time) ? schedule.time : "09:00"
    }

    onVisibleChanged: if (visible && schedule && !schedule.busy) schedule.refresh()
    onAppChanged: if (schedule && !schedule.busy) schedule.refresh()
    Connections {
        target: panel.schedule
        function onChanged() {
            if (!panel.timeEdited)
                panel.syncTime()
        }
    }

    // What is saved on the left and when on the right; a narrow window stacks the two.
    GridLayout {
        Layout.fillWidth: true
        columns: panel.width >= 820 ? 2 : 1
        columnSpacing: 2 * Theme.gapSection
        rowSpacing: panel.spacing
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: panel.spacing
            Label {
                Layout.fillWidth: true
                text: "매일 새 좋아요부터 확인하고, 필요한 경우 전체 목록을 확인합니다."
                color: Theme.textMuted
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
            Label {
                objectName: "scheduleSummary"
                Layout.fillWidth: true
                text: panel.schedule ? panel.schedule.summary : "예약 정보를 확인하는 중"
                textFormat: Text.PlainText
                font.bold: true
                font.pixelSize: Theme.fontSection
                wrapMode: Text.WordWrap
            }
            Label {
                Layout.fillWidth: true
                text: "대상 계정: " + (panel.app && panel.app.account ? "@" + panel.app.account : "연결 필요")
                    + "\n저장 폴더: " + (panel.app && panel.app.outputFolder ? panel.app.outputFolderDisplay : "선택 필요")
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
            }
            Label {
                Layout.fillWidth: true
                text: "현재 계정과 저장 폴더를 사용합니다. 예약 시각에는 사진마다 묻지 않고 자동으로 저장합니다."
                color: Theme.textMuted
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: panel.spacing
            Label {
                Layout.fillWidth: true
                visible: !!(panel.schedule && panel.schedule.registered)
                text: "다음 실행: " + panel.stamp(panel.schedule ? panel.schedule.nextRun : "")
                    + " · 최근 시작: " + panel.stamp(panel.schedule ? panel.schedule.lastRun : "")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
            Label {
                Layout.topMargin: Theme.gapTiny
                text: "매일 실행 시각"
                color: Theme.textMuted
                font.pixelSize: Theme.fontSmall
                textFormat: Text.PlainText
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                FlatField {
                    id: timeField
                    objectName: "scheduleTimeField"
                    width: 140
                    text: "09:00"
                    placeholderText: "09:00"
                    maximumLength: 5
                    selectByMouse: true
                    Accessible.name: "자동 저장 실행 시각"
                    enabled: !!(panel.app && panel.app.canStart && panel.schedule && !panel.schedule.busy && !panel.schedule.locked && !panel.schedule.running)
                    onTextEdited: panel.timeEdited = true
                    onAccepted: if (scheduleSaveButton.enabled) scheduleSaveButton.click()
                }
                FlatButton {
                    id: scheduleSaveButton
                    objectName: "scheduleSaveButton"
                    text: panel.schedule && panel.schedule.registered ? "예약 저장" : "예약 만들기"
                    tone: "primary"
                    implicitHeight: Theme.inputHeight
                    enabled: !!(panel.validTime && panel.app && panel.app.canStart && panel.schedule && panel.schedule.known
                        && !panel.schedule.busy && !panel.schedule.locked && !panel.schedule.running)
                    onClicked: {
                        panel.action = panel.schedule.registered ? "update" : "create"
                        panel.requestedTime = timeField.text.trim()
                        confirmation.open()
                    }
                }
                FlatButton {
                    objectName: "scheduleMigrateButton"
                    visible: !!(panel.schedule && panel.schedule.registered && !panel.schedule.current)
                    text: "현재 버전으로 변경"
                    implicitHeight: Theme.inputHeight
                    enabled: panel.schedule && panel.schedule.enabled && !panel.schedule.busy
                        && !panel.schedule.locked && !panel.schedule.running && !!panel.schedule.time
                    onClicked: { panel.action = "migrate"; confirmation.open() }
                }
                FlatButton {
                    objectName: "scheduleRemoveButton"
                    visible: !!(panel.schedule && panel.schedule.registered)
                    text: "예약 해제"
                    tone: "danger"
                    implicitHeight: Theme.inputHeight
                    enabled: panel.schedule && !panel.schedule.busy && !panel.schedule.locked
                    onClicked: { panel.action = "remove"; confirmation.open() }
                }
                FlatButton {
                    objectName: "scheduleRefreshButton"
                    text: "다시 확인"
                    tone: "ghost"
                    implicitHeight: Theme.inputHeight
                    enabled: panel.schedule && !panel.schedule.busy
                    onClicked: panel.schedule.refresh()
                }
            }
            Label {
                Layout.fillWidth: true
                text: "24시간 형식 · 예: 09:00"
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
            Label {
                id: timeHelp
                objectName: "scheduleTimeHelp"
                Layout.fillWidth: true
                visible: panel.timeEdited && !panel.validTime
                text: "09:00처럼 입력하세요."
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: Theme.error
            }
            RowLayout {
                Layout.fillWidth: true
                visible: !!(panel.schedule && panel.schedule.busy)
                BusyIndicator {
                    running: parent.visible
                        && (!panel.hostWindow || (panel.hostWindow.visible && panel.hostWindow.visibility !== Window.Minimized))
                    implicitWidth: 24
                    implicitHeight: 24
                }
                Label {
                    Layout.fillWidth: true
                    text: panel.schedule ? panel.schedule.status : ""
                    textFormat: Text.PlainText
                    wrapMode: Text.WordWrap
                }
            }
            Label {
                objectName: "scheduleMessage"
                Layout.fillWidth: true
                text: panel.schedule ? panel.schedule.error || (!panel.schedule.busy ? panel.schedule.status : "") : ""
                visible: text.length > 0
                color: panel.schedule && panel.schedule.error.length ? Theme.error : Theme.textMuted
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
            Label {
                Layout.fillWidth: true
                visible: !!(panel.schedule && panel.schedule.locked)
                text: "작업이 끝난 뒤 예약을 바꿀 수 있습니다."
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
            Label {
                objectName: "schedulePrerequisiteHint"
                Layout.fillWidth: true
                visible: (!!panel.app && !panel.app.busy && !panel.app.canStart) || (!!panel.schedule && panel.schedule.running)
                text: panel.schedule && panel.schedule.running
                    ? "지금 자동 저장이 실행 중입니다."
                    : panel.accountReady && !panel.app.outputFolder ? "저장할 폴더를 먼저 선택해 주세요."
                        : "X 연결과 저장할 계정을 먼저 설정해 주세요."
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
            Label {
                Layout.fillWidth: true
                visible: !!(panel.schedule && panel.schedule.registered)
                text: "저장 결과는 설정 › 고급 › 실행 기록에서 확인하세요."
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
        }
    }

    readonly property bool confirmationOpen: confirmation.visible
    function closeConfirmation() { confirmation.close() }

    FlatDialog {
        id: confirmation
        objectName: "scheduleConfirmation"
        parent: panel.popupParent || Overlay.overlay
        preferredWidth: 460
        title: panel.action === "remove" ? "자동 저장 예약을 해제할까요?"
            : panel.action === "migrate" ? "현재 버전으로 변경할까요?"
            : panel.action === "create" ? "자동 저장을 예약할까요?" : "예약을 저장할까요?"
        contentItem: Label {
            color: Theme.textMuted
            text: panel.action === "remove"
                ? "다음 예약부터 중지합니다."
                : panel.action === "migrate"
                ? "같은 시각에 현재 버전으로 실행합니다."
                : "매일 " + panel.requestedTime + "에 사진마다 묻지 않고 자동으로 저장합니다."
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
        }
        onOpened: {
            if (panel.action === "remove")
                scheduleCancel.forceActiveFocus()
            else
                scheduleConfirm.forceActiveFocus()
        }
        onAccepted: {
            if (!panel.schedule)
                return
            var accepted = panel.action === "remove" ? panel.schedule.remove()
                : panel.action === "migrate" ? panel.schedule.useCurrentVersion()
                : panel.action === "create" ? panel.schedule.create(panel.requestedTime)
                : panel.schedule.changeTime(panel.requestedTime)
            if (accepted)
                panel.timeEdited = false
        }
        footer: DialogButtons {
            FlatButton {
                id: scheduleConfirm
                text: panel.action === "remove" ? "예약 해제" : "확인"
                tone: "primary"
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            FlatButton { id: scheduleCancel; text: "취소"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
    }
}
