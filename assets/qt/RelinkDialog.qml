pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

FlatDialog {
    id: dialog
    objectName: "relinkDialog"
    property var app: null
    readonly property var records: app ? app.records : null
    readonly property var options: records ? records.relinkRows : []
    property int index: 0
    readonly property var choice: options.length > index ? options[index] : null
    title: "옮긴 사진 확인"
    subtitle: "같은 사진인지 확인한 뒤 연결하세요. 파일은 옮기지 않고 즐겨찾기와 태그를 유지합니다."
    preferredWidth: 650
    Connections {
        target: dialog.records
        function onRelinkReady() {
            dialog.index = 0
            dialog.open()
        }
    }
    onChoiceChanged: if (visible && !choice) close()
    onClosed: if (records) records.clearCandidates()
    footer: DialogButtons {
        FlatButton {
            objectName: "confirmRelink"
            text: "이 사진 연결"
            tone: "primary"
            enabled: !!dialog.choice && !!dialog.app && !dialog.app.operationBusy && !dialog.records.unsavedMutating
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
                            source: !dialog.choice ? "" : column.index ? dialog.choice.after : dialog.choice.before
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
                        text: !dialog.choice ? "" : column.index ? dialog.choice.name : dialog.choice.original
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
                text: dialog.choice ? dialog.choice.reason + " · " + dialog.choice.size : ""
                font.pixelSize: Theme.fontSmall
                wrapMode: Text.WordWrap
                color: Theme.textMuted
            }
            FlatButton {
                text: "이전"
                tone: "ghost"
                enabled: dialog.index > 0
                onClicked: dialog.index--
            }
            Label { text: (dialog.index + 1) + " / " + dialog.options.length }
            FlatButton {
                text: "다음"
                tone: "ghost"
                enabled: dialog.index + 1 < dialog.options.length
                onClicked: dialog.index++
            }
        }
    }
}
