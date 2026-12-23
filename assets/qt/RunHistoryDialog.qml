pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

WorkspacePage {
    id: dialog
    objectName: "runHistoryDialog"
    property var app: null
    readonly property var records: app ? app.records : null
    title: "실행 기록"
    preferredWidth: 1160
    onAboutToShow: if (records) records.setActive("runs", true)
    Keys.onPressed: event => dialog.handleScrollKey(event)
    function scrollBy(delta) {
        if (list.contentHeight <= list.height)
            return false
        runHistoryWheel.reset()
        list.cancelFlick()
        const maxY = Math.max(0, list.contentHeight - list.height)
        list.contentY = Math.max(0, Math.min(maxY, list.contentY + delta))
        return true
    }
    function handleScrollKey(event) {
        if (event.key === Qt.Key_Down)
            event.accepted = dialog.scrollBy(48)
        else if (event.key === Qt.Key_Up)
            event.accepted = dialog.scrollBy(-48)
        else if (event.key === Qt.Key_PageDown)
            event.accepted = dialog.scrollBy(Math.max(120, list.height - 48))
        else if (event.key === Qt.Key_PageUp)
            event.accepted = dialog.scrollBy(-Math.max(120, list.height - 48))
        else if (event.key === Qt.Key_Home)
            event.accepted = dialog.scrollBy(-list.contentHeight)
        else if (event.key === Qt.Key_End)
            event.accepted = dialog.scrollBy(list.contentHeight)
    }
    onClosed: if (records) records.setActive("runs", false)

    readonly property var tones: ({
        ok: { text: Theme.good, fill: Theme.goodSoft }, warn: { text: Theme.notice, fill: Theme.noticeSoft },
        error: { text: Theme.error, fill: Theme.errorSoft }, muted: { text: Theme.textMuted, fill: Theme.raised }
    })

    contentItem: ColumnLayout {
        id: runBody
        readonly property var hostWindow: Window.window
        spacing: 8
        Keys.onPressed: event => dialog.handleScrollKey(event)
        Label {
            objectName: "runHistoryError"
            Layout.fillWidth: true
            visible: text.length > 0
            text: dialog.records ? dialog.records.runError : ""
            color: Theme.error
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        Label {
            Layout.fillWidth: true
            visible: text.length > 0
            text: dialog.records ? dialog.records.runNote : ""
            color: Theme.textMuted
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        ListView {
            id: list
            objectName: "runHistoryList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            SmoothWheel { id: runHistoryWheel; flickable: list }
            Keys.onPressed: event => dialog.handleScrollKey(event)
            spacing: 8
            model: dialog.records ? dialog.records.runRows : []
            ScrollBar.vertical: ScrollBar {
                policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                onPressedChanged: if (pressed) runHistoryWheel.reset()
            }
            delegate: Card {
                id: card
                required property var modelData
                required property int index
                readonly property var tone: dialog.tones[modelData.tone] || dialog.tones.muted
                width: list.width - (list.contentHeight > list.height ? 14 : 0)
                implicitHeight: body.implicitHeight + 24
                ColumnLayout {
                    id: body
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Rectangle {
                            implicitWidth: chip.implicitWidth + 16
                            implicitHeight: 22
                            radius: height / 2
                            color: card.tone.fill
                            Label {
                                id: chip
                                anchors.centerIn: parent
                                text: card.modelData.status
                                color: card.tone.text
                                font.pixelSize: Theme.fontCaption
                                font.bold: true
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: card.modelData.when + (card.modelData.origin ? " · " + card.modelData.origin : "")
                            color: Theme.textMuted
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                        }
                        Label {
                            Layout.maximumWidth: card.width * 0.3
                            text: card.modelData.account
                            color: Theme.textMuted
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                        }
                        FlatButton {
                            visible: !!card.modelData.hasResult
                            compact: true
                            text: "저장 결과"
                            onClicked: dialog.records.openResults(card.modelData.token)
                        }
                        FlatButton {
                            visible: card.modelData.hasLog
                            compact: true
                            text: "상세 기록"
                            Accessible.name: "실행 상세 기록 열기"
                            onClicked: dialog.records.openLog(card.modelData.token)
                            onActiveFocusChanged: if (activeFocus) list.positionViewAtIndex(card.index, ListView.Contain)
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: card.modelData.summary
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: card.modelData.message
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        color: card.modelData.tone === "error" ? Theme.error : Theme.textMuted
                        font.pixelSize: Theme.fontSmall
                    }
                }
            }
            Label {
                objectName: "runHistoryEmpty"
                anchors.centerIn: parent
                visible: list.count === 0 && dialog.records && !dialog.records.runBusy && !dialog.records.runError.length
                text: "실행 기록이 없습니다."
                color: Theme.textMuted
            }
            Column {
                anchors.centerIn: parent
                visible: list.count === 0 && dialog.records && dialog.records.runBusy && !dialog.records.runError.length
                spacing: 8
                BusyIndicator {
                    anchors.horizontalCenter: parent.horizontalCenter
                    running: parent.visible
                        && (!runBody.hostWindow || (runBody.hostWindow.visible && runBody.hostWindow.visibility !== Window.Minimized))
                    width: 32
                    height: 32
                }
                Label {
                    objectName: "runHistoryLoading"
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "기록을 불러오는 중"
                    color: Theme.textMuted
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !!dialog.records && dialog.records.runPages > 1
            FlatButton {
                text: "이전"
                enabled: dialog.records && !dialog.records.runBusy && dialog.records.runPage > 0
                onClicked: dialog.records.loadRuns(dialog.records.runPage - 1)
            }
            Label {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: dialog.records ? (dialog.records.runPage + 1) + " / " + dialog.records.runPages : ""
                color: Theme.textMuted
            }
            FlatButton {
                text: "다음"
                enabled: dialog.records && !dialog.records.runBusy && dialog.records.runPage + 1 < dialog.records.runPages
                onClicked: dialog.records.loadRuns(dialog.records.runPage + 1)
            }
        }
    }
}
