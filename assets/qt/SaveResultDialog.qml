pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FlatDialog {
    id: dialog
    objectName: "saveResultDialog"
    property var app: null
    signal galleryRequested()
    readonly property var records: app ? app.records : null
    readonly property var report: records ? records.saveResult : ({})
    readonly property var choices: report.choices || []
    readonly property bool busy: !!records && records.resultBusy
    readonly property int current: choices.findIndex(item => item.key === report.id)
    readonly property bool hasResult: !!report.id
    readonly property bool aggregate: report.id === -1
    readonly property int retryCount: selectionLost || !records ? 0
        : picks.length ? records.countResultPicks(picks) : Math.min(report.eligible || 0, records.retryLimit)
    property bool selectionLost: false
    property bool dropping: false
    property var picks: []
    property string selectionScope: ""
    property bool removing: false
    title: "저장 결과"
    subtitle: aggregate ? "여러 저장에서 남은 항목을 한 번씩 보여 줍니다. 받으려면 직접 시작하세요."
                        : "이 보관함의 최근 20회입니다. 이미 받은 사진은 다시 요청하지 않습니다."
    preferredWidth: 690
    height: Math.min(parent ? parent.height - 24 : 600, 600)
    onReportChanged: {
        const scope = report.id ? String(report.id) + "/" + report.filter : ""
        if (scope && selectionScope === scope) {
            if (picks.length) {
                picks = records.keepResultPicks(picks)
                selectionLost = !picks.length
            }
        } else {
            clearPicks()
        }
        dropping = false
        selectionScope = scope
        removing = false
        if (visible && !busy && !report.choices && !report.note)
            close()
    }
    onClosed: if (records) records.closeResults()
    Connections {
        target: dialog.records
        function onResultsRequested() { dialog.open() }
    }
    function clearPicks() {
        picks = []
        dropping = false
        selectionLost = false
    }
    function step(index) {
        if (index >= 0 && index < choices.length)
            records.showResult(choices[index].key, "all", 0)
    }
    footer: DialogButtons {
        FlatButton {
            objectName: "clearResultPicks"
            implicitWidth: visible ? implicitContentWidth + leftPadding + rightPadding : 0
            visible: dialog.picks.length > 0 || dialog.selectionLost
            enabled: !dialog.busy
            text: dialog.selectionLost ? "전체로 전환" : "선택 해제"
            onClicked: dialog.clearPicks()
        }
        FlatButton {
            objectName: "removePending"
            implicitWidth: visible ? implicitContentWidth + leftPadding + rightPadding : 0
            visible: dialog.aggregate && dialog.picks.length > 0
            enabled: !dialog.busy && !!dialog.app && !dialog.app.operationBusy
            text: dialog.dropping ? "빼기 확인" : "목록에서 빼기"
            tip: "선택한 항목을 대기 목록에서만 뺍니다. 다음 저장에서 제외하지 않습니다."
            onClicked: {
                if (dialog.dropping)
                    dialog.records.dismissResultPicks(dialog.picks)
                else
                    dialog.dropping = true
            }
        }
        FlatButton {
            objectName: "resumeSaveResult"
            implicitWidth: visible ? implicitContentWidth + leftPadding + rightPadding : 0
            visible: dialog.hasResult && dialog.retryCount > 0
            enabled: !dialog.busy && !dialog.selectionLost && !dialog.dropping && dialog.retryCount > 0
                     && !!dialog.app && dialog.app.canStart
                     && dialog.app.accounts.authenticationState !== "reconnect_required"
            tone: "primary"
            text: (dialog.picks.length ? "선택한 " : dialog.report.eligible > dialog.retryCount ? "먼저 " : "가능한 ")
                  + dialog.retryCount.toLocaleString() + "개 다시 받기"
            tip: "선택하지 않으면 현재 목록에서 가능한 항목을 한 번에 최대 2,000개까지 요청합니다."
            onClicked: if (!dialog.selectionLost && dialog.retryCount > 0) dialog.records.resumeResult(dialog.picks)
        }
        FlatButton { text: "닫기"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
    }
    contentItem: ColumnLayout {
        spacing: Theme.gapTiny
        RowLayout {
            Layout.fillWidth: true
            FlatButton {
                objectName: "showRemaining"
                tone: "chip"
                compact: true
                chosen: dialog.aggregate
                text: dialog.aggregate ? "최근 저장 결과" : "남은 항목 모아보기"
                enabled: !dialog.busy
                onClicked: dialog.records.showResult(dialog.aggregate ? 0 : -1, "all", 0)
            }
            Label {
                Layout.fillWidth: true
                text: dialog.aggregate ? "남은 항목 모아보기"
                      : dialog.current >= 0 ? dialog.choices[dialog.current].title : "다른 결과 보기"
                font.bold: true
                elide: Text.ElideRight
            }
            FlatButton {
                objectName: "refreshSaveResult"
                compact: true
                text: "새로고침"
                enabled: !dialog.busy && !!dialog.records
                onClicked: dialog.records.showResult(dialog.report.id || 0, dialog.report.filter || "all", dialog.report.page || 0)
            }
            FlatButton {
                compact: true
                visible: !dialog.aggregate && dialog.choices.length > 0
                text: "이전 결과"
                enabled: !dialog.busy && dialog.current + 1 < dialog.choices.length
                onClicked: dialog.step(dialog.current + 1)
            }
            FlatButton {
                compact: true
                visible: !dialog.aggregate && dialog.choices.length > 0
                text: "다음 결과"
                enabled: !dialog.busy && dialog.current > 0
                onClicked: dialog.step(dialog.current - 1)
            }
            FlatButton {
                compact: true
                visible: !dialog.aggregate && dialog.hasResult
                text: dialog.removing ? "삭제 확인" : "결과 삭제"
                tip: "이번 결과와 이어받기 목록만 지웁니다. 사진과 실행 기록은 그대로 남습니다."
                enabled: dialog.hasResult && !dialog.report.running && !dialog.busy && !!dialog.app && !dialog.app.operationBusy
                onClicked: {
                    if (dialog.removing)
                        dialog.records.eraseResult()
                    else
                        dialog.removing = true
                }
            }
        }
        Label {
            Layout.fillWidth: true
            visible: dialog.hasResult
            text: dialog.report.summary || ""
            font.pixelSize: Theme.fontSmall
            color: Theme.textMuted
            wrapMode: Text.WordWrap
        }
        Flow {
            Layout.fillWidth: true
            visible: dialog.hasResult && !dialog.report.running
            spacing: Theme.gapTiny
            FlatButton {
                objectName: "showResultPhotos"
                visible: dialog.report.photos > 0
                enabled: !dialog.busy && !!dialog.app && !dialog.app.operationBusy
                text: "이번에 저장한 사진 보기"
                tip: "이때 새로 저장한 사진 " + (dialog.report.photos || 0).toLocaleString() + "장을 갤러리에서 봅니다."
                compact: true
                tone: "chip"
                onClicked: {
                    if (dialog.app.viewResultPhotos()) {
                        dialog.close()
                        dialog.galleryRequested()
                    }
                }
            }
            Repeater {
                model: ["남은 항목", "저장 실패", "용량 제한", "미시도", "미완료"]
                FlatButton {
                    required property string modelData
                    required property int index
                    readonly property string reason: ["all", "failed", "size", "waiting", "incomplete"][index]
                    visible: index < 4 || !!(dialog.report.totals && dialog.report.totals[index]) || chosen
                    objectName: "saveResultFilter" + index
                    tone: "chip"
                    compact: true
                    chosen: dialog.report.filter === reason
                    enabled: !dialog.busy
                    text: modelData + " " + (dialog.report.totals ? dialog.report.totals[index].toLocaleString() : "0")
                    onClicked: dialog.records.showResult(dialog.report.id, reason, 0)
                }
            }
        }
        Label {
            Layout.fillWidth: true
            visible: text.length > 0
            text: dialog.busy ? "저장 결과를 확인하는 중…"
                  : dialog.dropping ? "선택한 " + dialog.picks.length + "개를 목록에서 뺄까요? 다음 저장에서 제외하지 않습니다."
                  : dialog.selectionLost && dialog.report.removed ? dialog.report.note
                  : dialog.selectionLost ? "선택한 항목이 더 이상 없습니다. 새로 선택하거나 전체로 전환하세요."
                  : dialog.retryCount && (!dialog.app.canStart || dialog.app.accounts.authenticationState === "reconnect_required")
                    ? "계정을 연결하고 다른 작업을 마치면 다시 받을 수 있습니다."
                    : dialog.report.note || ""
            color: Theme.textMuted
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
        }
        ListView {
            id: list
            objectName: "saveResultRows"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 32
            clip: true
            model: dialog.report.rows || []
            enabled: !dialog.busy
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                id: card
                required property var modelData
                width: list.width - 14
                height: 42
                CheckBox {
                    objectName: "pickResultRow"
                    enabled: (dialog.aggregate || card.modelData.eligible) && (checked || !dialog.records || dialog.picks.length < dialog.records.retryLimit)
                    Accessible.name: card.modelData.caption
                    checked: dialog.picks.includes(card.modelData.pick)
                    onClicked: {
                        const key = card.modelData.pick
                        dialog.dropping = false
                        dialog.selectionLost = false
                        dialog.picks = dialog.picks.includes(key)
                            ? dialog.picks.filter(k => k !== key) : dialog.picks.concat([key])
                        checked = Qt.binding(function() { return dialog.picks.includes(key) })
                    }
                }
                Label {
                    text: card.modelData.label
                    font.pixelSize: Theme.fontSmall
                    color: card.modelData.eligible ? Theme.text : Theme.notice
                }
                Label {
                    Layout.fillWidth: true
                    text: card.modelData.caption
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    color: Theme.textMuted
                }
            }
        }
        RowLayout {
            visible: dialog.report.pages > 1
            Layout.alignment: Qt.AlignHCenter
            FlatButton {
                compact: true
                objectName: "resultPrevPage"
                text: "이전"
                enabled: dialog.report.page > 0 && !dialog.busy
                onClicked: dialog.records.showResult(dialog.report.id, dialog.report.filter, dialog.report.page - 1)
            }
            Label { text: ((dialog.report.page || 0) + 1) + " / " + (dialog.report.pages || 1) }
            FlatButton {
                compact: true
                objectName: "resultNextPage"
                text: "다음"
                enabled: !dialog.busy && dialog.report.page + 1 < dialog.report.pages
                onClicked: dialog.records.showResult(dialog.report.id, dialog.report.filter, dialog.report.page + 1)
            }
        }
    }
}
