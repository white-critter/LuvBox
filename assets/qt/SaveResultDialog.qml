pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

WorkspacePage {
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
    readonly property bool confirmationOpen: confirmation.visible
    property var picks: []
    property string selectionScope: ""
    property bool dropping: false
    readonly property bool narrow: availableWidth < 550
    readonly property bool canEdit: !busy && !!app && !app.operationBusy && hasResult && !report.running
    readonly property bool hasPending: !!(report.totals && report.totals[0])
    title: aggregate ? "남은 항목 모아보기" : "저장 결과"
    preferredWidth: 980
    formHeight: hasPending ? 0 : resultContent.implicitHeight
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
        if (confirmation && confirmation.visible)
            confirmation.close()
        selectionScope = scope
        if (visible && !busy && !report.choices && !report.note)
            close()
    }
    onClosed: {
        confirmation.close()
        if (records)
            records.closeResults()
    }
    Connections {
        target: dialog.records
        function onResultsRequested() { dialog.open() }
    }
    function clearPicks() {
        picks = []
        selectionLost = false
    }
    function step(index) {
        if (index >= 0 && index < choices.length)
            records.showResult(choices[index].key, "all", 0)
    }
    ConfirmChange {
        id: confirmation
        parent: dialog.navigator ? dialog.navigator.popupParent : dialog.parent
        title: dialog.dropping ? "선택한 " + dialog.picks.length + "개를 목록에서 뺄까요?" : "저장 결과를 삭제할까요?"
        message: dialog.dropping ? "대기 목록에서만 뺍니다. 다음 저장에서 제외하지 않습니다."
            : (dialog.report.date || "") + "의 결과와 이어받기 목록을 지웁니다. 파일과 실행 기록은 그대로 남습니다."
        ready: dialog.canEdit && (dialog.dropping ? dialog.aggregate && dialog.picks.length > 0 : !dialog.aggregate)
        actionText: dialog.dropping ? "목록에서 빼기" : "결과 삭제"
        actionName: "confirmResultChange"
        cancelName: "cancelResultChange"
        onAccepted: {
            if (!ready)
                return
            if (dialog.dropping)
                dialog.records.dismissResultPicks(dialog.picks)
            else
                dialog.records.eraseResult()
        }
    }
    footer: DialogButtons {
        visible: dialog.hasResult && (dialog.retryCount > 0 || dialog.picks.length > 0 || dialog.selectionLost)
        implicitHeight: visible ? contentHeight + topPadding + bottomPadding : 0
        leftPadding: dialog.leftPadding
        rightPadding: dialog.rightPadding
        topPadding: Theme.gapSmall
        bottomPadding: dialog.bottomPadding
        spacing: dialog.narrow ? Theme.gapTiny : Theme.gapSmall
        FlatButton {
            objectName: "clearResultPicks"
            compact: dialog.narrow
            implicitWidth: visible ? implicitContentWidth + leftPadding + rightPadding : 0
            visible: dialog.picks.length > 0 || dialog.selectionLost
            enabled: !dialog.busy
            text: dialog.selectionLost ? "전체로 전환" : "선택 해제"
            onClicked: dialog.clearPicks()
        }
        FlatButton {
            objectName: "removePending"
            compact: dialog.narrow
            implicitWidth: visible ? implicitContentWidth + leftPadding + rightPadding : 0
            visible: dialog.aggregate && dialog.picks.length > 0
            enabled: dialog.canEdit
            text: "목록에서 빼기"
            tip: "대기 목록에서만 뺍니다. 다음 저장에서 제외하지 않습니다."
            onClicked: {
                dialog.dropping = true
                confirmation.open()
            }
        }
        FlatButton {
            objectName: "resumeSaveResult"
            compact: dialog.narrow
            implicitWidth: visible ? implicitContentWidth + leftPadding + rightPadding : 0
            visible: dialog.hasResult && dialog.retryCount > 0
            enabled: !dialog.busy && !dialog.selectionLost && dialog.retryCount > 0
                     && !!dialog.app && dialog.app.canStart
                     && dialog.app.accounts.authenticationState !== "reconnect_required"
            tone: "primary"
            text: (dialog.picks.length ? "선택한 " : dialog.report.eligible > dialog.retryCount ? "먼저 " : "가능한 ")
                  + dialog.retryCount.toLocaleString() + "개 다시 받기"
            tip: "선택하지 않으면 현재 목록에서 가능한 항목을 한 번에 최대 2,000개까지 요청합니다."
            onClicked: if (!dialog.selectionLost && dialog.retryCount > 0) dialog.records.resumeResult(dialog.picks)
        }
    }
    contentItem: ColumnLayout {
        id: resultContent
        spacing: dialog.narrow || dialog.height < 500 ? Theme.gapTiny : Theme.gap
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.gapTiny
            Label {
                id: titleText
                objectName: "resultDate"
                Layout.fillWidth: true
                text: dialog.aggregate ? "여러 회차에서 남은 항목을 모았습니다."
                    : dialog.current >= 0 ? dialog.choices[dialog.current].title : "최근 20회"
                textFormat: Text.PlainText
                font.bold: true
                font.pixelSize: dialog.narrow ? Theme.fontBody : Theme.fontSection
                elide: Text.ElideRight
                HoverHandler { id: titleHover }
                ToolTip.visible: titleHover.hovered && truncated
                ToolTip.text: text
            }
            IconAction {
                objectName: "previousSaveResult"
                visible: !dialog.aggregate && dialog.choices.length > 1
                text: "이전 결과"
                glyph: "\uE76B"
                enabled: !dialog.busy && dialog.current + 1 < dialog.choices.length
                onClicked: dialog.step(dialog.current + 1)
            }
            IconAction {
                objectName: "nextSaveResult"
                visible: !dialog.aggregate && dialog.choices.length > 1
                text: "다음 결과"
                glyph: "\uE76C"
                enabled: !dialog.busy && dialog.current > 0
                onClicked: dialog.step(dialog.current - 1)
            }
            IconAction {
                objectName: "refreshSaveResult"
                text: "새로고침"
                glyph: "\uE72C"
                enabled: !dialog.busy && !!dialog.records
                onClicked: dialog.records.showResult(dialog.report.id || 0, dialog.report.filter || "all", dialog.report.page || 0)
            }
            IconAction {
                objectName: "deleteSaveResult"
                visible: !dialog.aggregate && dialog.hasResult
                text: "결과 삭제"
                glyph: "\uE74D"
                enabled: dialog.canEdit
                onClicked: {
                    dialog.dropping = false
                    confirmation.open()
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.gapSmall
            Label {
                Layout.fillWidth: true
                text: dialog.report.summary || ""
                font.pixelSize: Theme.fontSmall
                color: Theme.textMuted
                wrapMode: Text.Wrap
            }
            FlatButton {
                objectName: "showRemaining"
                compact: true
                text: dialog.aggregate ? "최근 저장 결과" : "남은 항목 모아보기"
                enabled: !dialog.busy && !!dialog.records
                tip: dialog.aggregate ? "가장 최근의 저장 결과를 봅니다."
                     : "여러 회차에서 남은 항목을 중복 없이 모아 봅니다."
                onClicked: dialog.records.showResult(dialog.aggregate ? 0 : -1, "all", 0)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: dialog.report.mediaCount > 0 && !dialog.report.running && !dialog.aggregate
            spacing: Theme.gap
            FlatButton {
                objectName: "showResultMedia"
                enabled: dialog.canEdit
                text: "이번에 저장한 미디어 보기"
                tip: "이번에 새로 받은 미디어만 갤러리에서 봅니다."
                compact: dialog.narrow
                tone: dialog.retryCount ? "soft" : "primary"
                glyph: "\uEB9F"
                onClicked: if (dialog.app.viewResultMedia()) dialog.galleryRequested()
            }
            Label {
                objectName: "resultMediaBreakdown"
                Layout.fillWidth: true
                text: dialog.report.mediaLabel || ""
                font.pixelSize: Theme.fontSmall
                color: Theme.textMuted
                wrapMode: Text.Wrap
            }
        }
        Rectangle {
            visible: dialog.hasPending
            Layout.fillWidth: true
            Layout.topMargin: Theme.gapTiny
            Layout.bottomMargin: Theme.gapTiny
            implicitHeight: 1
            color: Theme.line
        }
        Flow {
            Layout.fillWidth: true
            visible: dialog.hasPending && !dialog.report.running
            spacing: Theme.gapTiny
            Repeater {
                model: ["남은 항목", "저장 실패", "용량 제한", "미시도", "미완료"]
                FlatButton {
                    required property string modelData
                    required property int index
                    readonly property string reason: ["all", "failed", "size", "waiting", "incomplete"][index]
                    visible: index === 0 || !!(dialog.report.totals && dialog.report.totals[index]) || chosen
                    objectName: "saveResultFilter" + index
                    tone: "chip"
                    compact: true
                    leftPadding: dialog.narrow ? 8 : 12
                    chosen: dialog.report.filter === reason
                    enabled: !dialog.busy
                    text: modelData + " " + (dialog.report.totals ? dialog.report.totals[index].toLocaleString() : "0")
                    onClicked: dialog.records.showResult(dialog.report.id, reason, 0)
                }
            }
        }
        Label {
            objectName: "resultNote"
            Layout.fillWidth: true
            visible: text.length > 0
            text: dialog.busy ? "저장 결과를 확인하는 중…"
                  : dialog.selectionLost && dialog.report.removed ? dialog.report.note
                  : dialog.selectionLost ? "선택한 항목이 더 이상 없습니다. 새로 선택하거나 전체로 전환하세요."
                  : dialog.retryCount && (!dialog.app.canStart || dialog.app.accounts.authenticationState === "reconnect_required")
                    ? "계정을 연결하고 다른 작업을 마치면 다시 받을 수 있습니다."
                    : dialog.report.note || ""
            color: dialog.selectionLost ? Theme.notice : Theme.textMuted
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
        }
        ListView {
            id: list
            objectName: "saveResultRows"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: dialog.hasPending
            Layout.minimumHeight: 32
            clip: true
            model: dialog.report.rows || []
            enabled: !dialog.busy
            ScrollBar.vertical: ScrollBar {}
            delegate: TileSelectionCheck {
                id: card
                required property var modelData
                objectName: "pickResultRow"
                width: list.width - 14
                height: dialog.height < 500 ? 36 : 44
                focusPolicy: Qt.StrongFocus
                topPadding: dialog.height < 500 ? 7 : 11
                bottomPadding: topPadding
                enabled: (dialog.aggregate || modelData.eligible) && (checked || !dialog.records || dialog.picks.length < dialog.records.retryLimit)
                Accessible.name: modelData.label + " " + modelData.caption
                checkedState: dialog.picks.includes(modelData.pick)
                hoverEnabled: true
                background: Rectangle {
                    radius: Theme.radiusControl
                    color: card.checked ? Theme.accentSoft : card.hovered ? Theme.hover : "transparent"
                    border.width: card.visualFocus ? 2 : 0
                    border.color: Theme.focus
                }
                contentItem: RowLayout {
                    spacing: Theme.gapSmall
                    Item { implicitWidth: card.indicator.width }
                    Label {
                        text: card.modelData.label
                        Layout.preferredWidth: 64
                        font.pixelSize: Theme.fontSmall
                        color: card.modelData.eligible ? Theme.text : Theme.notice
                    }
                    Label {
                        id: caption
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: card.modelData.caption
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        font.pixelSize: Theme.fontSmall
                        color: Theme.textMuted
                    }
                }
                ToolTip.visible: hovered && caption.truncated
                ToolTip.text: caption.text
                ToolTip.delay: 450
                onSelectionToggled: {
                    const key = modelData.pick
                    dialog.selectionLost = false
                    dialog.picks = dialog.picks.includes(key)
                        ? dialog.picks.filter(k => k !== key) : dialog.picks.concat([key])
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
