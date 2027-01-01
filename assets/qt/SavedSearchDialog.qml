pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

WorkspacePage {
    id: dialog
    objectName: "savedSearchDialog"
    property var app: null
    property var review: ({})
    signal searchApplied()
    property string confirmation: ""
    readonly property bool confirmationOpen: confirmEdit.visible
    property string notice: ""
    property string current: ""
    readonly property bool deleting: confirmation === "delete"
    readonly property bool managing: !!review.token
    readonly property bool editable: !!app && !app.busy
    readonly property bool scoped: !!app && app.library.showingResult
    title: managing ? "검색 관리" : "내 검색"
    subtitle: managing ? review.name || "" : "자주 쓰는 갤러리 검색 조건을 저장하세요. 최근 기간은 열 때마다 오늘을 기준으로 계산해요."

    function list() {
        review = ({})
        confirmation = ""
        notice = ""
        current = app ? app.searchSummary("") : ""
        searchName.clearText()
        if (scoped)
            savedList.forceActiveFocus()
        else
            searchName.forceActiveFocus()
    }
    function manage(name) {
        const snapshot = app.reviewSearch(name)
        if (!snapshot.token) {
            notice = "목록에서 다시 선택해 주세요."
            return
        }
        review = snapshot
        notice = ""
        confirmation = ""
        rename.text = name
        rename.forceActiveFocus()
        rename.selectAll()
    }
    function change(action, value) {
        const error = app.changeSearch(review.token, action, value)
        if (error) {
            notice = error
            confirmation = ""
        } else {
            list()
        }
    }
    onOpened: list()
    onClosed: {
        confirmEdit.close()
        confirmation = ""
        review = ({})
    }
    ConfirmChange {
        id: confirmEdit
        objectName: "searchConfirmation"
        parent: dialog.navigator ? dialog.navigator.popupParent : dialog.parent
        title: dialog.deleting ? "저장한 검색을 삭제할까요?" : "검색 조건을 바꿀까요?"
        message: (dialog.review.name || "") + "\n" + (dialog.deleting
            ? "검색 조건만 삭제합니다. 저장한 파일은 그대로 남습니다."
            : "이름을 유지하고 현재 갤러리 조건으로 바꿉니다.")
        destructive: dialog.deleting
        ready: dialog.editable && dialog.managing && (dialog.deleting || !!dialog.review.canReplace)
        actionName: "confirmSearchEdit"
        cancelName: "cancelSearchEdit"
        actionText: dialog.deleting ? "삭제" : "변경"
        onAccepted: dialog.change(dialog.confirmation, "")
        onClosed: dialog.confirmation = ""
    }
    contentItem: ColumnLayout {
        spacing: Theme.gapSmall
        Label {
            Layout.fillWidth: true
            visible: !dialog.managing
            text: dialog.current
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            color: Theme.textMuted
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !dialog.managing && !dialog.scoped
            FlatField {
                id: searchName
                objectName: "savedSearchName"
                Layout.fillWidth: true
                placeholderText: "검색 이름"
                Accessible.name: "검색 이름"
                maximumLength: 40
                onAccepted: if (saveSearchButton.enabled) saveSearchButton.click()
            }
            FlatButton {
                id: saveSearchButton
                objectName: "saveCurrentSearch"
                text: "검색 저장"
                tone: "primary"
                enabled: dialog.editable && searchName.text.trim().length > 0
                onClicked: {
                    dialog.notice = dialog.app.editSearch(searchName.text, false)
                    if (!dialog.notice) searchName.clearText()
                }
            }
        }
        Label {
            Layout.fillWidth: true
            visible: !dialog.managing
            text: savedList.count ? "저장한 검색 " + savedList.count + "개" : "저장한 검색이 없습니다."
            font.pixelSize: Theme.fontSmall
            color: Theme.textMuted
        }
        GridView {
            id: savedList
            objectName: "savedSearchList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !dialog.managing
            clip: true
            // One column in a narrow window, as many as fit in a wide one.
            cellWidth: Math.floor(width / Math.max(1, Math.floor(width / 440)))
            cellHeight: 44
            model: dialog.app ? dialog.app.savedSearchNames : []
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                id: savedRow
                required property string modelData
                width: savedList.cellWidth - 12
                height: 44
                FlatButton {
                    objectName: "applySavedSearch"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: savedRow.modelData
                    tip: dialog.app ? dialog.app.searchSummary(savedRow.modelData) : ""
                    onClicked: {
                        if (dialog.app.openSearch(savedRow.modelData))
                            dialog.searchApplied()
                        else
                            dialog.notice = "조건을 적용할 수 없습니다. 계정과 검색 조건을 확인해 주세요."
                    }
                }
                FlatButton {
                    objectName: "manageSavedSearch"
                    text: "관리"
                    tone: "ghost"
                    Accessible.name: savedRow.modelData + " 검색 관리"
                    tip: "저장한 조건 확인, 이름 변경, 조건 변경, 삭제"
                    enabled: dialog.editable
                    onClicked: dialog.manage(savedRow.modelData)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: dialog.managing
            enabled: dialog.confirmation.length === 0
            FlatField {
                id: rename
                objectName: "renameSearchField"
                Layout.fillWidth: true
                Accessible.name: "새 검색 이름"
                maximumLength: 40
                placeholderText: "새 검색 이름"
                onAccepted: if (renameButton.enabled) renameButton.click()
            }
            FlatButton {
                id: renameButton
                objectName: "renameSearchButton"
                text: "이름 변경"
                enabled: dialog.editable && !!rename.text.trim() && rename.text.trim() !== dialog.review.name
                onClicked: dialog.change("rename", rename.text)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: dialog.managing
            spacing: Theme.gapSmall
            Repeater {
                model: ["저장한 조건", "현재 조건"]
                Rectangle {
                    id: box
                    required property string modelData
                    required property int index
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.fillHeight: true
                    color: Theme.field
                    radius: Theme.radiusControl
                    border.color: box.index && dialog.confirmation === "replace" ? Theme.accent : Theme.line
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: Theme.gap
                        Label { text: box.modelData; font.bold: true }
                        ScrollView {
                            id: preview
                            clip: true
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            contentWidth: availableWidth
                            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                            Label {
                                objectName: box.index ? "currentSearchConditions" : "savedSearchConditions"
                                width: preview.availableWidth - 12
                                text: (box.index ? dialog.review.current : dialog.review.saved) || ""
                                wrapMode: Text.Wrap
                                textFormat: Text.PlainText
                                color: Theme.textMuted
                            }
                        }
                    }
                }
            }
        }
        Label {
            Layout.fillWidth: true
            visible: text.length > 0
            text: dialog.notice || (dialog.app && dialog.app.searchError ? dialog.app.searchError : "")
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            color: Theme.notice
        }
        RowLayout {
            Layout.fillWidth: true
            visible: dialog.managing
            FlatButton {
                objectName: "deleteSearch"
                text: "삭제"
                tone: "danger"
                enabled: dialog.editable
                onClicked: { dialog.notice = ""; dialog.confirmation = "delete"; confirmEdit.open() }
            }
            Item { Layout.fillWidth: true }
            FlatButton {
                objectName: "replaceSearch"
                text: "현재 조건으로 변경"
                enabled: dialog.editable && !!dialog.review.canReplace
                tip: enabled ? "저장한 검색을 현재 갤러리 조건으로 바꿉니다." : "저장할 수 있는 새 조건이 없습니다."
                onClicked: { dialog.notice = ""; dialog.confirmation = "replace"; confirmEdit.open() }
            }
        }
    }
}
