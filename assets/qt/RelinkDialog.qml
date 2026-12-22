pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs

FlatDialog {
    id: dialog
    objectName: "relinkDialog"
    property var app: null
    readonly property var records: app ? app.records : null
    readonly property var options: records ? records.relinkRows : []
    readonly property var info: records ? records.photoInfo : ({})
    readonly property bool checking: !!records && records.findingPhoto
    property int index: 0
    readonly property var choice: options.length > index ? options[index] : null
    title: "옮긴 사진 확인"
    subtitle: info.more ? "일치하는 사진이 더 있습니다. 처음 20장에 없다면 직접 고르세요."
                        : "현재 저장 폴더 안에서 같은 사진을 확인하세요. 연결해도 파일은 옮기지 않습니다."
    preferredWidth: 650
    Connections {
        target: dialog.records
        function onRelinkReady() {
            dialog.index = 0
            if (!dialog.visible) dialog.open()
        }
    }
    Dialogs.FileDialog {
        id: picker
        objectName: "relinkPicker"
        title: "옮긴 사진 선택"
        nameFilters: ["사진 (*.jpg *.jpeg *.png *.webp)"]
        onAccepted: if (dialog.records) dialog.records.choosePhoto(selectedFile)
    }
    onInfoChanged: if (visible && !info.folder) close()
    onClosed: if (records) records.clearCandidates()
    footer: DialogButtons {
        FlatButton {
            objectName: "chooseMovedPhoto"
            text: "직접 선택"
            enabled: !dialog.checking && !!dialog.records && !!dialog.info.folder
            onClicked: {
                picker.currentFolder = dialog.info.folder
                picker.open()
            }
        }
        FlatButton {
            objectName: "confirmRelink"
            text: "이 사진 연결"
            tone: "primary"
            enabled: !!dialog.choice && !dialog.checking && !!dialog.app && !dialog.app.operationBusy
                     && !dialog.records.unsavedMutating && dialog.records.canLocatePhoto
            onClicked: {
                dialog.records.linkPhoto(dialog.choice.token)
                dialog.close()
            }
        }
        FlatButton { text: "취소"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
    }
    ColumnLayout {
        width: parent.width
        spacing: Theme.gapSmall
        RowLayout {
            Layout.fillWidth: true
            Repeater {
                model: 2
                ColumnLayout {
                    id: column
                    required property int index
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    spacing: Theme.gapTiny
                    Label {
                        text: column.index ? "찾은 사진" : "저장했던 사진"
                        font.bold: true
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(70, Math.min(240, dialog.parent.height - 280))
                        color: Theme.field
                        radius: Theme.radiusControl
                        Image {
                            id: preview
                            anchors.fill: parent
                            anchors.margins: 4
                            fillMode: Image.PreserveAspectFit
                            source: column.index ? (dialog.choice ? dialog.choice.after : "")
                                                 : dialog.info.before || ""
                        }
                        Label {
                            anchors.centerIn: parent
                            visible: preview.status !== Image.Ready
                            text: "미리보기 없음"
                            color: Theme.textMuted
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: column.index ? (dialog.choice ? dialog.choice.name : "") : dialog.info.original || ""
                        ToolTip.visible: hover.hovered && truncated
                        ToolTip.text: text
                        HoverHandler { id: hover }
                        textFormat: Text.PlainText
                        elide: Text.ElideMiddle
                        font.pixelSize: Theme.fontSmall
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                text: dialog.checking ? "사진을 확인하는 중…"
                      : dialog.records && dialog.records.unsavedError ? dialog.records.unsavedError
                      : dialog.choice ? dialog.choice.reason + " · " + dialog.choice.size
                      : "자동으로 찾은 사진이 없습니다. 옮긴 사진을 직접 선택하세요."
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
            FlatButton {
                visible: dialog.options.length > 1
                text: "이전"
                tone: "ghost"
                enabled: dialog.index > 0
                onClicked: dialog.index--
            }
            Label {
                visible: dialog.options.length > 1
                text: (dialog.index + 1) + " / " + dialog.options.length
            }
            FlatButton {
                visible: dialog.options.length > 1
                text: "다음"
                tone: "ghost"
                enabled: dialog.index + 1 < dialog.options.length
                onClicked: dialog.index++
            }
        }
    }
}
