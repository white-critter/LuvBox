pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

// Media that is not in the gallery, looked at the way the gallery is: what a save could not
// store, what the person excluded, and saved files that are gone. Tiles are picked as in
// the gallery (click, Shift+click for a range, drag for a rectangle) and the buttons above
// act on the picked ones, or on the whole list when none is. More tiles arrive as the
// view scrolls.
Item {
    id: review
    property var app: null
    property int tileWidth: 168
    readonly property var hostWindow: Window.window
    readonly property bool compact: height < 510 || width < 610
    signal backRequested()

    readonly property var records: app ? app.records : null
    readonly property string view: records ? records.unsavedView : "unsaved"
    readonly property int chosen: records ? records.unsavedSelectedCount : 0
    readonly property int eligible: records ? records.selectedRetryableCount : 0
    property Item popupParent: parent
    readonly property bool confirmationOpen: confirmation.visible
    // The tile a click just picked or let go of, and how it was before (see the tile's double click).
    property string clickedToken: ""
    property bool clickedWasPicked: false
    readonly property string retryWord: view === "unsaved" ? "다시 저장" : "다시 받기"
    readonly property int remaining: records ? records.retryRemaining : 0
    readonly property int pending: records ? (remaining || records.retryableCount) : 0
    readonly property int batch: records ? Math.min(pending, records.retryLimit) : 0
    readonly property bool grouped: chosen === 0 && (remaining > 0 || pending > batch)
    readonly property string settleWord: view === "excluded" ? "제외 해제"
        : view === "missing" ? "갤러리에서 빼기" : "목록에서 지우기"

    function show(name) {
        confirmation.close()
        if (records)
            records.setUnsavedView(name)
    }

    // Esc cancels whole-list confirmation first, then clears picked tiles, then leaves the page.
    function stepBack() {
        if (confirmationOpen) {
            confirmation.close()
        } else if (chosen > 0) {
            records.clearUnsavedSelection()
        } else {
            backRequested()
        }
    }

    function selectAll() {
        if (records && grid.count > 0)
            records.selectUnsavedPage()
    }

    function takeFocus() {
        grid.forceActiveFocus()
    }

    function requestMore() {
        if (records && records.unsavedMore && !records.unsavedBusy
                && grid.contentY - grid.originY + grid.height + grid.cellHeight * 2 >= grid.contentHeight)
            records.loadMoreUnsaved()
    }

    onViewChanged: if (confirmationOpen) confirmation.close()
    onChosenChanged: if (confirmationOpen) confirmation.close()
    Connections {
        target: review.records
        function onUnsavedRowsChanged() {
            if (review.confirmationOpen)
                confirmation.close()
        }
    }
    onVisibleChanged: if (!visible && confirmationOpen) confirmation.close()

    ConfirmChange {
        id: confirmation
        parent: review.popupParent
        title: review.view === "excluded" ? "제외를 모두 해제할까요?"
            : review.view === "missing" ? "없어진 파일을 모두 뺄까요?" : "실패 기록을 지울까요?"
        message: {
            const count = review.chosen || (review.records ? review.records.unsavedTotal : 0)
            const scope = (review.chosen ? "선택한 " : "목록의 ") + count.toLocaleString() + "개"
            if (review.view === "excluded")
                return scope + "를 다음 저장에 다시 포함합니다."
            if (review.view === "missing")
                return scope + "를 갤러리와 다음 저장에서 제외합니다. ‘직접 제외’에서 되돌릴 수 있습니다."
            return scope + "의 실패·용량 제한 기록을 지웁니다. 파일은 그대로 남습니다."
        }
        destructive: review.view !== "excluded"
        ready: !!review.records && !review.records.unsavedMutating && !review.records.unsavedBusy
               && review.records.unsavedTotal > 0
        actionName: "confirmUnsavedChange"
        cancelName: "cancelUnsavedChange"
        actionText: review.settleWord
        onAccepted: {
            if (!ready)
                return
            if (review.chosen > 0)
                review.records.settleSelected()
            else if (review.view === "excluded")
                review.records.releaseAll()
            else if (review.view === "missing")
                review.records.excludeAll()
            else
                review.records.dismissAll()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: review.compact ? Theme.gapSmall : Theme.gap

        Card {
            objectName: "unsavedHeader"
            Layout.fillWidth: true
            implicitHeight: header.implicitHeight + 2 * (review.compact ? Theme.gapSmall : Theme.gap)
            ColumnLayout {
                id: header
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: review.compact ? Theme.gapSmall : Theme.gapLarge
                anchors.rightMargin: Theme.gap
                spacing: review.compact ? Theme.gapTiny : Theme.gapSmall

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.gap
                    FlatButton {
                        objectName: "unsavedBack"
                        tone: "ghost"
                        compact: true
                        text: "← 갤러리"
                        tip: "갤러리로 돌아가기 (Esc)"
                        Accessible.name: "갤러리로 돌아가기"
                        onClicked: review.backRequested()
                    }
                    Label {
                        objectName: "unsavedTitle"
                        visible: review.width >= 610
                        text: "저장 못 한 미디어"
                        font.bold: true
                        font.pixelSize: Theme.fontSection
                        color: Theme.text
                    }
                    Item { Layout.fillWidth: true }
                    FlatButton {
                        objectName: "unsavedRefresh"
                        focusPolicy: Qt.TabFocus
                        compact: true
                        tone: "ghost"
                        text: "새로고침"
                        tip: "파일과 목록을 다시 확인하고 선택을 해제합니다."
                        enabled: !!review.records && !review.records.unsavedBusy && !review.records.unsavedMutating
                        onClicked: {
                            review.records.refreshUnsaved()
                        }
                    }
                    Label {
                        objectName: "unsavedLoadedCount"
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: Math.max(100, review.width - (review.width < 610 ? 210 : 390))
                        elide: Text.ElideRight
                        visible: !!review.records && review.records.unsavedTotal > 0
                        text: review.records
                            ? (review.records.unsavedTotal > grid.count
                               ? review.records.unsavedTotal.toLocaleString() + "개 중 " + grid.count.toLocaleString() + "개 불러옴"
                               : review.records.unsavedTotal.toLocaleString() + "개")
                            : ""
                        color: Theme.textFaint
                        font.pixelSize: Theme.fontSmall
                    }
                }
                // The three lists share the width, so they fit a narrow window too.
                RowLayout {
                    Layout.fillWidth: true
                    spacing: review.compact ? Theme.gapTiny : Theme.gapSmall
                    FlatButton {
                        objectName: "unsavedViewFailed"
                        compact: review.compact
                        Layout.fillWidth: true
                        tone: "nav"
                        checkable: true
                        checked: review.view === "unsaved"
                        text: "저장하지 못함" + (review.records ? " (" + review.records.unsavedCount.toLocaleString() + ")" : "")
                        onClicked: {
                            review.show("unsaved")
                            checked = Qt.binding(function() { return review.view === "unsaved" })
                        }
                    }
                    FlatButton {
                        objectName: "unsavedViewMissing"
                        compact: review.compact
                        Layout.fillWidth: true
                        tone: "nav"
                        checkable: true
                        checked: review.view === "missing"
                        text: "없어진 파일" + (review.records ? " (" + review.records.missingCount.toLocaleString() + ")" : "")
                        onClicked: {
                            review.show("missing")
                            checked = Qt.binding(function() { return review.view === "missing" })
                        }
                    }
                    FlatButton {
                        objectName: "unsavedViewExcluded"
                        compact: review.compact
                        Layout.fillWidth: true
                        tone: "nav"
                        checkable: true
                        checked: review.view === "excluded"
                        text: "직접 제외" + (review.records ? " (" + review.records.excludedCount.toLocaleString() + ")" : "")
                        onClicked: {
                            review.show("excluded")
                            checked = Qt.binding(function() { return review.view === "excluded" })
                        }
                    }
                }
                Label {
                    objectName: "unsavedGuide"
                    Layout.fillWidth: true
                    // In a low window the guide left less than one row of tiles to see.
                    readonly property int blocked: review.view === "unsaved" && review.records
                        ? Math.max(0, review.records.unsavedTotal - review.records.retryableCount) : 0
                    readonly property bool capped: review.view === "unsaved" && !!review.records && review.records.unsavedTotal >= 500
                    visible: review.grouped || review.chosen > review.eligible || review.height >= 560
                             || capped || (review.chosen === 0 && blocked > 0)
                    text: review.chosen > review.eligible
                        ? "고른 항목 중 " + (review.chosen - review.eligible).toLocaleString()
                            + "개는 크기 제한을 올린 뒤 다시 저장할 수 있습니다."
                        : review.grouped
                        ? "이번에 " + review.batch.toLocaleString() + "개를 요청합니다. "
                            + (review.pending > review.batch
                               ? "나머지 " + (review.pending - review.batch).toLocaleString() + "개는 돌아와서 이어서 받으세요."
                               : "이번이 마지막 묶음입니다.")
                        : capped || (review.chosen === 0 && blocked > 0)
                        ? (capped ? "저장 실패와 용량 제한은 최근 500개까지 표시합니다. " : "")
                          + (blocked > 0 ? blocked.toLocaleString() + "개는 크기 제한을 올리면 다시 받을 수 있습니다." : "")
                        : review.view === "excluded"
                        ? "‘제외 해제’하면 다음 저장에 포함됩니다."
                        : review.view === "missing"
                        ? "갤러리에서 뺀 항목은 ‘직접 제외’에서 되돌릴 수 있습니다."
                        : "저장에 실패했거나 용량 제한을 넘은 미디어입니다."
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                    font.pixelSize: Theme.fontSmall
                    color: Theme.textMuted
                }
                Flow {
                    objectName: "unsavedActions"
                    Layout.fillWidth: true
                    spacing: review.compact ? Theme.gapTiny : Theme.gapSmall
                    visible: grid.count > 0
                    FlatButton {
                        objectName: "unsavedRetry"
                        compact: review.compact
                        tone: "primary"
                        text: review.chosen > 0 ? (review.eligible === review.chosen ? "선택한 " : "가능한 ")
                            + review.eligible.toLocaleString() + "개 " + review.retryWord
                            : review.grouped ? (review.remaining > 0 ? "다음 " : "먼저 ") + review.batch.toLocaleString() + "개 " + review.retryWord
                            : review.view === "unsaved" && review.records && review.records.retryableCount < review.records.unsavedTotal
                              ? "가능한 " + review.records.retryableCount.toLocaleString() + "개 다시 저장"
                              : "모두 " + review.retryWord
                        enabled: !!review.app && review.app.canStart
                            && review.app.accounts.authenticationState !== "reconnect_required"
                            && !!review.records && !review.records.unsavedMutating && !review.records.unsavedBusy
                            && (review.chosen > 0 ? review.eligible > 0 : review.records.retryableCount > 0)
                        tip: !enabled && !!review.records && review.records.unsavedMutating
                            ? "선택한 항목을 정리하는 중…"
                            : (!enabled && !!review.app && (!review.app.canStart
                                    || review.app.accounts.authenticationState === "reconnect_required")
                                ? "X 계정을 연결하고 작업이 끝난 뒤 다시 시도할 수 있습니다"
                                : (!enabled && !!review.records && review.chosen === 0 && review.records.retryableCount === 0
                                    ? "크기 제한 초과 등으로 다시 받을 수 있는 항목이 없습니다" : ""))
                        onDoubleClicked: {}
                        onClicked: {
                            if (review.chosen > 0)
                                review.records.retrySelected()
                            else
                                review.records.retryAll()
                        }
                    }
                    FlatButton {
                        objectName: "unsavedRestart"
                        compact: review.compact
                        focusPolicy: Qt.TabFocus
                        visible: review.remaining > 0 && review.chosen === 0
                        enabled: !!review.records && !review.records.unsavedMutating && !review.records.unsavedBusy
                        tone: "ghost"
                        text: "처음부터"
                        tip: "목록의 처음으로 순서만 되돌립니다. 저장은 시작하지 않습니다."
                        onClicked: {
                            review.records.resetRetryRound()
                        }
                    }
                    FlatButton {
                        objectName: "unsavedSettle"
                        compact: review.compact
                        enabled: !!review.records && !review.records.unsavedMutating && !review.records.unsavedBusy
                        text: review.chosen > 0 ? "선택한 " + review.chosen.toLocaleString() + "개 " + review.settleWord
                            : "모두 " + review.settleWord
                        tip: review.view === "missing"
                            ? "갤러리와 다음 저장에서 제외"
                            : review.view === "excluded" ? "다음 저장에 포함"
                            : "실패 기록만 삭제"
                        // Reversible changes to a selection are immediate. Confirm bulk changes and erasing records.
                        onDoubleClicked: {}
                        onClicked: {
                            if (review.chosen > 0 && review.view !== "unsaved")
                                review.records.settleSelected()
                            else
                                confirmation.open()
                        }
                    }
                    FlatButton {
                        objectName: "unsavedSelectPage"
                        compact: review.compact
                        tone: "ghost"
                        text: review.chosen > 0 ? "선택 해제" : "불러온 것 모두 선택"
                        tip: review.chosen > 0 ? "선택 해제 (Esc)" : "모두 선택 (Ctrl+A) · 범위 선택 (Shift+클릭) · 사각형 선택 (끌기)"
                        onClicked: review.chosen > 0 ? review.records.clearUnsavedSelection() : review.selectAll()
                    }
                    FlatButton {
                        objectName: "unsavedInvert"
                        compact: review.compact
                        focusPolicy: Qt.TabFocus
                        tone: "ghost"
                        text: "선택 반전"
                        tip: "불러온 항목 중 고르지 않은 것만 선택 (Ctrl+I)"
                        enabled: !!review.records && !review.records.unsavedMutating
                        onClicked: review.records.invertUnsavedSelection()
                    }
                    FlatButton {
                        objectName: "locatePhoto"
                        compact: review.compact
                        tone: "chip"
                        visible: !!review.records && review.records.canLocatePhoto
                        text: review.records && review.records.findingPhoto ? "찾기 중단" : "옮긴 사진 찾기"
                        enabled: !!review.records && !review.records.unsavedMutating && !review.records.unsavedBusy
                        tip: "저장 폴더 안에서 이름이나 크기가 일치하는 사진을 찾습니다."
                        onClicked: review.records.findingPhoto ? review.records.clearCandidates() : review.records.findPhoto()
                    }
                    FlatButton {
                        objectName: "unsavedOpenSource"
                        compact: review.compact
                        tone: "ghost"
                        text: "원문 보기"
                        visible: review.chosen === 1
                        onClicked: review.records.openSource(review.records.unsavedSelection[0])
                    }
                }
                Label {
                    objectName: "unsavedRetryHint"
                    Layout.fillWidth: true
                    visible: grid.count > 0 && !!review.app && (!review.app.canStart || review.app.accounts.authenticationState === "reconnect_required")
                    text: "X 계정을 연결하고 작업이 끝난 뒤 다시 시도하세요."
                    color: Theme.notice
                    wrapMode: Text.Wrap
                    font.pixelSize: Theme.fontSmall
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: message.text.length > 0 || undoLink.visible
                    Label {
                        id: message
                        objectName: "unsavedMessage"
                        Layout.fillWidth: true
                        text: review.records ? (review.records.unsavedError || review.records.unsavedStatus) : ""
                        color: review.records && review.records.unsavedError ? Theme.error : Theme.textMuted
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        font.pixelSize: Theme.fontSmall
                    }
                    FlatButton {
                        id: undoLink
                        objectName: "undoPhotoLink"
                        visible: review.view === "missing" && !!review.records && review.records.canUndoLink
                        compact: true
                        text: "연결 되돌리기"
                        tip: "보관함을 바꾸거나 앱을 닫기 전에 마지막 연결만 되돌릴 수 있습니다."
                        enabled: !!review.records && !review.records.unsavedBusy && !review.records.unsavedMutating
                                 && !review.app.operationBusy
                        onClicked: review.records.undoLink()
                    }
                }
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            GridView {
                id: grid
                objectName: "unsavedGrid"
                anchors.fill: parent
                clip: true
                acceptedButtons: Qt.NoButton
                focus: true
                activeFocusOnTab: true
                keyNavigationEnabled: true
                keyNavigationWraps: false
                highlightMoveDuration: 0
                currentIndex: -1
                boundsBehavior: Flickable.StopAtBounds
                readonly property int tileSize: review.compact && review.tileWidth <= 240
                    ? Math.min(review.tileWidth, Math.max(168, Math.floor(width / 2) - 12)) : review.tileWidth
                readonly property int columns: Math.max(1, Math.floor(width / (tileSize + 12)))
                cellWidth: Math.max(1, Math.floor(width / columns))
                cellHeight: Math.max(148, Math.min(Math.round(tileSize * 0.75) + 62, height))
                model: review.records ? review.records.unsavedModel : null
                Keys.onPressed: event => {
                    unsavedWheel.reset()
                    if ((event.key === Qt.Key_Right || event.key === Qt.Key_Down) && currentIndex < 0 && count > 0) {
                        currentIndex = 0
                        positionViewAtIndex(0, GridView.Contain)
                        event.accepted = true
                        return
                    }
                    if (event.key === Qt.Key_Space && currentIndex >= 0 && review.records) {
                        const item = currentItem as UnsavedTileCell
                        if (item && item.token)
                            review.records.toggleUnsavedSelected(item.token)
                        event.accepted = true
                        return
                    }
                    if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && currentIndex >= 0 && review.records) {
                        const item = currentItem as UnsavedTileCell
                        if (item && item.token)
                            review.records.openSource(item.token)
                        event.accepted = true
                        return
                    }
                    let step = 0
                    if (event.key === Qt.Key_PageDown) step = Math.max(cellHeight, height - cellHeight)
                    else if (event.key === Qt.Key_PageUp) step = -Math.max(cellHeight, height - cellHeight)
                    else if (event.key === Qt.Key_Home) step = -contentHeight
                    else if (event.key === Qt.Key_End) step = contentHeight
                    if (step !== 0 && contentHeight > height) {
                        cancelFlick()
                        const maxY = originY + Math.max(0, contentHeight - height)
                        contentY = Math.max(originY, Math.min(maxY, contentY + step))
                        event.accepted = true
                    }
                }
                ScrollBar.vertical: ScrollBar {
                    policy: grid.contentHeight > grid.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                    onPressedChanged: if (pressed) unsavedWheel.reset()
                }
                SmoothWheel {
                    id: unsavedWheel
                    flickable: grid
                    notchPixels: Math.max(120, Math.round(grid.cellHeight * 0.6))
                }
                onContentYChanged: review.requestMore()
                onCountChanged: Qt.callLater(review.requestMore)
                onHeightChanged: Qt.callLater(review.requestMore)

                // A list read again after a change (something excluded, released or forgotten)
                // comes back as a new list, which a grid shows from its top; stay where the
                // person was looking. Another list (or the page opened again) is emptied
                // first, so it does start at its top.
                property real keptY: -1
                property int resets: 0
                Connections {
                    target: grid.model
                    function onModelAboutToBeReset() {
                        unsavedWheel.reset()
                        grid.keptY = grid.contentY - grid.originY
                    }
                    function onModelReset() {
                        const wanted = grid.keptY
                        const serial = ++grid.resets
                        grid.keptY = -1
                        if (grid.currentIndex >= grid.count)
                            grid.currentIndex = -1
                        if (wanted > 0)
                            Qt.callLater(function() {
                                if (serial !== grid.resets)
                                    return              // a newer list arrived meanwhile
                                const limit = Math.max(0, grid.contentHeight - grid.height)
                                grid.contentY = grid.originY + Math.min(wanted, limit)
                            })
                    }
                }

                delegate: UnsavedTileCell {}
                component UnsavedTileCell: Item {
                    id: cell
                    required property int index
                    required property string token
                    required property string author
                    required property string reason
                    required property string reasonLabel
                    required property string mediaType
                    required property string info
                    required property string posted
                    required property string detail
                    required property string seen
                    required property string hint
                    required property string preview
                    required property bool picked
                    width: grid.cellWidth
                    height: grid.cellHeight
                    Rectangle {
                        id: tile
                        objectName: "unsavedTile"
                        readonly property bool picked: cell.picked
                        readonly property string token: cell.token
                        anchors.fill: parent
                        anchors.margins: 4
                        radius: Theme.radiusCard
                        activeFocusOnTab: true
                        color: cell.picked || grid.currentIndex === cell.index ? Theme.accentSoft : (tileMouse.containsMouse ? Theme.raised : Theme.well)
                        border.width: tile.activeFocus ? 2 : (cell.picked || grid.currentIndex === cell.index ? 1 : 0)
                        border.color: tile.activeFocus ? Theme.focus : (cell.picked ? Theme.accent : Theme.accentLine)
                        Accessible.role: Accessible.CheckBox
                        Accessible.name: cell.reasonLabel + " " + cell.author
                        Accessible.checkable: true
                        Accessible.checked: cell.picked
                        // Picked without a mouse too: a screen reader toggles or presses the tile.
                        Accessible.onToggleAction: review.records.toggleUnsavedSelected(cell.token)
                        Accessible.onPressAction: review.records.toggleUnsavedSelected(cell.token)
                        onActiveFocusChanged: if (activeFocus) grid.positionViewAtIndex(cell.index, GridView.Contain)
                        Keys.onSpacePressed: event => {
                            if (review.records)
                                review.records.toggleUnsavedSelected(cell.token)
                            event.accepted = true
                        }
                        Keys.onReturnPressed: event => {
                            if (review.records)
                                review.records.openSource(cell.token)
                            event.accepted = true
                        }
                        Keys.onEnterPressed: event => {
                            if (review.records)
                                review.records.openSource(cell.token)
                            event.accepted = true
                        }

                        Item {
                            id: frame
                            anchors.top: parent.top
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.margins: 8
                            height: parent.height - 62
                            Image {
                                id: picture
                                objectName: "unsavedPreview"
                                anchors.fill: parent
                                // Read from this PC's preview cache when the tile is shown.
                                source: cell.preview
                                sourceSize: Qt.size(150, 112)
                                asynchronous: true
                                cache: false
                                fillMode: Image.PreserveAspectFit
                                visible: status === Image.Ready
                            }
                            // No picture kept on this PC: say what kind of media it is.
                            Loader {
                                anchors.centerIn: parent
                                width: 32
                                height: 26
                                active: !picture.visible
                                sourceComponent: ThemeCanvas {
                                    objectName: "unsavedPlaceholder"
                                    property string kind: cell.mediaType
                                    onKindChanged: requestPaint()
                                    onPaint: {
                                        const ctx = getContext("2d")
                                        ctx.reset()
                                        ctx.strokeStyle = Theme.textFaint
                                        ctx.fillStyle = Theme.textFaint
                                        ctx.lineWidth = 1.6
                                        ctx.lineJoin = "round"
                                        ctx.strokeRect(2, 2, 28, 22)
                                        if (kind === "photo") {
                                            ctx.beginPath()
                                            ctx.arc(10, 9.5, 2.2, 0, Math.PI * 2)
                                            ctx.stroke()
                                            ctx.beginPath()
                                            ctx.moveTo(5, 21)
                                            ctx.lineTo(13, 13)
                                            ctx.lineTo(18, 18)
                                            ctx.lineTo(23, 14)
                                            ctx.lineTo(27, 21)
                                            ctx.stroke()
                                        } else if (kind === "video") {
                                            ctx.beginPath()
                                            ctx.moveTo(13, 8)
                                            ctx.lineTo(13, 18)
                                            ctx.lineTo(21, 13)
                                            ctx.closePath()
                                            ctx.fill()
                                        } else {
                                            ctx.font = "bold 10px sans-serif"
                                            ctx.textAlign = "center"
                                            ctx.fillText("GIF", 16, 17)
                                        }
                                    }
                                }
                            }
                        }
                        Rectangle {
                            objectName: "unsavedReason"
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.margins: 12
                            width: reasonText.implicitWidth + 14
                            height: 22
                            radius: height / 2
                            color: cell.reason === "excluded" ? Theme.raised
                                : cell.reason === "failed" ? Theme.errorSoft : Theme.noticeSoft
                            Label {
                                id: reasonText
                                anchors.centerIn: parent
                                text: cell.reasonLabel
                                font.pixelSize: Theme.fontTiny
                                font.bold: true
                                color: cell.reason === "excluded" ? Theme.textMuted
                                    : cell.reason === "failed" ? Theme.error : Theme.notice
                            }
                        }
                        Rectangle {
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 12
                            width: 22
                            height: 22
                            radius: Theme.radiusSmall
                            visible: cell.picked
                            color: Theme.accent
                            Label {
                                anchors.centerIn: parent
                                text: "✓"
                                color: "white"
                                font.bold: true
                                font.pixelSize: Theme.fontSmall
                            }
                        }
                        Column {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.margins: 8
                            spacing: 1
                            Label {
                                width: parent.width
                                text: cell.author
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                font.pixelSize: Theme.fontCaption
                                color: Theme.textMuted
                            }
                            Label {
                                width: parent.width
                                text: cell.info + (cell.posted ? " · 게시 " + cell.posted : "")
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                font.pixelSize: Theme.fontTiny
                                color: Theme.textFaint
                            }
                            Label {
                                width: parent.width
                                visible: cell.hint.length > 0
                                text: cell.hint
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                font.pixelSize: Theme.fontTiny
                                color: Theme.notice
                            }
                        }
                        MouseArea {
                            id: tileMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            ToolTip.visible: containsMouse && !bandSelection.active
                            ToolTip.delay: 600
                            ToolTip.text: [
                                cell.detail,
                                cell.seen ? (review.view === "excluded" ? "제외 일시 "
                                    : review.view === "missing" ? "확인 일시 " : "마지막 확인 ") + cell.seen : "",
                                "클릭 선택 · Shift+클릭 범위 선택 · 더블 클릭 원문 보기"
                            ].filter(Boolean).join("\n")
                            onClicked: mouse => {
                                grid.forceActiveFocus()
                                grid.currentIndex = cell.index
                                if (mouse.modifiers & Qt.ShiftModifier) {
                                    review.clickedToken = ""
                                    review.records.selectUnsavedRangeTo(cell.token)
                                } else {
                                    review.clickedToken = cell.token
                                    review.clickedWasPicked = cell.picked
                                    review.records.toggleUnsavedSelected(cell.token)
                                }
                            }
                            onDoubleClicked: {
                                // The first click of the two picked or let go of the tile; opening
                                // the post leaves it as it was before.
                                if (review.clickedToken === cell.token && cell.picked !== review.clickedWasPicked)
                                    review.records.toggleUnsavedSelected(cell.token)
                                review.clickedToken = ""
                                review.records.openSource(cell.token)
                            }
                        }
                    }
                }

                // Drag a rectangle to pick the tiles it touches, as in the gallery.
                GridBandSelection {
                    id: bandSelection
                    objectName: "unsavedBandDrag"
                    grid: grid
                    columns: grid.columns
                    enabled: !!review.records && grid.count > 0
                    bandObjectName: "unsavedBand"
                    wheelReset: function() { unsavedWheel.reset() }
                    onBandStarted: additive => review.records.beginUnsavedBand(additive)
                    onBandUpdated: (row0, row1, col0, col1, cols) => review.records.unsavedBandSelect(row0, row1, col0, col1, cols)
                    onBandEnded: review.records.endUnsavedBand()
                }
            }
            Label {
                objectName: "unsavedEmpty"
                anchors.centerIn: parent
                width: Math.max(0, parent.width - 32)
                visible: grid.count === 0 && !!review.records && !review.records.unsavedBusy
                    && !review.records.unsavedError.length
                text: review.view === "excluded" ? "직접 제외한 미디어가 없어요"
                    : review.view === "missing" ? "없어진 파일이 없어요"
                    : "저장하지 못한 미디어가 없어요"
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
            Column {
                anchors.centerIn: parent
                visible: grid.count === 0 && !!review.records && review.records.unsavedBusy
                    && !review.records.unsavedError.length
                spacing: 8
                BusyIndicator {
                    anchors.horizontalCenter: parent.horizontalCenter
                    running: parent.visible
                        && (!review.hostWindow || (review.hostWindow.visible && review.hostWindow.visibility !== Window.Minimized))
                    width: 32
                    height: 32
                }
                Label {
                    objectName: "unsavedLoading"
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: "목록을 불러오는 중"
                    color: Theme.textMuted
                }
            }
        }
    }
}
