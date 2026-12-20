pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One photo the duplicate view shows only as alike ('비슷함': the same picture at
// another size or quality, other bytes), beside the photo its group keeps.
// No copy check can let such a photo go, so a person looks at the two and
// sends this one alone; the move checks again that the photo kept is still
// there and still the same picture (deletion.kept_alike).
// Several such photos are shown here one after another (a round): after each
// answer (send it, keep it) the window stays and shows the next pair.
FlatDialog {
    id: dialog
    property var app: null
    // The gallery's recycling by default; the 폴더 정리 tab gives its own, and a folder has no saves to skip.
    property var manager: app ? app.management : null
    property bool showKeepDeleted: true
    objectName: "alikeConfirmation"
    parent: Overlay.overlay
    title: round ? "이 사진을 휴지통으로 보낼까요? (" + shownPosition + "/" + shownTotal + ")"
        : "이 사진을 휴지통으로 보낼까요?"
    subtitle: round ? "보내거나 남기면 다음 사진으로 넘어갑니다." : ""
    preferredWidth: 1000
    height: parent ? Math.max(320, Math.min(760, parent.height - windowMargin)) : 640
    // The pair on screen (the manager's deleteAlike when it was shown). It stays while the next one of a round is made ready, so the
    // window keeps its shape; its pictures are let go and its words hidden meanwhile.
    property var pair: ({})
    // A round: set when a pair is shown and kept until the window closes, so the last answer
    // does not change the buttons under the pointer.
    property bool round: false
    property int shownPosition: 0
    property int shownTotal: 0
    // Let go of both pictures before the move: Windows keeps a file that is being read.
    property bool released: false
    // The pair on screen is the one waiting for an answer.
    readonly property bool ready: !!manager && manager.deleteConfirmationPending && !released

    function adopt() {
        pair = manager ? manager.deleteAlike : ({})
        const total = manager ? manager.compareTotal : 0
        round = total > 1
        shownPosition = manager ? manager.comparePosition : 0
        shownTotal = total
        released = false
    }
    function send() {
        if (!round) {
            accept()
            return
        }
        if (!ready)
            return
        // In a round the window stays open: only the pictures are let go before the move.
        released = true
        let keep = dialog.showKeepDeleted && keepDeleted.checked
        Qt.callLater(function() { if (dialog.manager) dialog.manager.confirmDelete(keep) })
    }
    function keepThis() {
        if (!ready || !round)
            return
        released = true
        manager.keepAlike()
    }

    onAboutToShow: adopt()
    // The switch starts on: fetched again at the next full save, this photo would be grouped
    // with the one kept all over again. In a round it stays as the person left it.
    // The keys start on the button that sends nothing.
    onOpened: {
        keepDeleted.checked = dialog.showKeepDeleted
        if (round)
            keepButton.forceActiveFocus()
        else
            cancelButton.forceActiveFocus()
    }
    onRejected: {
        released = true
        if (manager) manager.cancelDelete()
    }
    onAccepted: {
        released = true
        let keep = dialog.showKeepDeleted && keepDeleted.checked
        Qt.callLater(function() { if (dialog.manager) dialog.manager.confirmDelete(keep) })
    }

    Connections {
        target: dialog.manager
        // The next photo of a round arrives while the window is open.
        function onDeleteConfirmationRequested() {
            if (!dialog.visible || !dialog.manager.deleteAlike.alike)
                return
            dialog.adopt()
            keepButton.forceActiveFocus()
        }
        // The round is over: its last photo was answered, or something else ended it.
        function onChanged() {
            if (dialog.visible && dialog.round && !dialog.manager.mutating
                    && !dialog.manager.deleteConfirmationPending)
                dialog.close()
        }
    }

    component Side: ColumnLayout {
        id: side
        property var photo: ({})
        property bool keeper: false
        spacing: Theme.gapSmall
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.gapSmall
            Rectangle {
                objectName: side.keeper ? "alikeKeeperBadge" : "alikeTargetBadge"
                implicitWidth: sideBadge.implicitWidth + 14
                implicitHeight: 22
                radius: height / 2
                color: side.keeper ? Theme.keepFill : Theme.lineStrong
                Label {
                    id: sideBadge
                    anchors.centerIn: parent
                    text: side.keeper ? "남김" : "비슷함"
                    font.pixelSize: Theme.fontTiny
                    font.bold: true
                    color: "white"
                }
            }
            Label {
                Layout.fillWidth: true
                text: side.keeper ? "남길 사진" : "휴지통으로 보낼 사진"
                font.bold: true
                color: Theme.text
                elide: Text.ElideRight
            }
            Label {
                visible: !!side.photo.favorite
                opacity: dialog.released ? 0 : 1
                text: "★"
                color: Theme.notice
                font.pixelSize: Theme.fontSection
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 64
            radius: Theme.radiusCard
            color: Theme.well
            // The one that leaves is outlined.
            border.width: side.keeper ? 0 : 1
            border.color: Theme.accentLine
            Image {
                id: sidePicture
                objectName: side.keeper ? "alikeKeeperPicture" : "alikeTargetPicture"
                anchors.fill: parent
                anchors.margins: Theme.gapSmall
                source: dialog.released || !dialog.visible ? "" : (side.photo.url || "")
                // Both drawn at the size of the box, so the two read at one scale.
                sourceSize.width: Math.min(2048, Math.max(256, Math.ceil(width * Math.max(1, Screen.devicePixelRatio) / 256) * 256))
                sourceSize.height: Math.min(2048, Math.max(256, Math.ceil(height * Math.max(1, Screen.devicePixelRatio) / 256) * 256))
                fillMode: Image.PreserveAspectFit
                autoTransform: true
                asynchronous: true
                cache: false
                smooth: true
                mipmap: true
            }
            Label {
                anchors.centerIn: parent
                visible: sidePicture.status !== Image.Ready
                text: sidePicture.status === Image.Error ? "미리보기 없음" : "불러오는 중…"
                color: Theme.textFaint
                font.pixelSize: Theme.fontCaption
            }
        }
        Label {
            objectName: side.keeper ? "alikeKeeperSize" : "alikeTargetSize"
            Layout.fillWidth: true
            opacity: dialog.released ? 0 : 1
            text: [side.photo.pixels || "", side.photo.bytes || ""].filter(part => part.length > 0).join(" · ")
            textFormat: Text.PlainText
            color: Theme.text
            font.pixelSize: Theme.fontSmall
            elide: Text.ElideRight
        }
        Label {
            Layout.fillWidth: true
            visible: text.length > 0
            opacity: dialog.released ? 0 : 1
            text: side.photo.caption || ""
            textFormat: Text.PlainText
            color: Theme.textMuted
            font.pixelSize: Theme.fontCaption
            elide: Text.ElideRight
        }
        Label {
            Layout.fillWidth: true
            opacity: dialog.released ? 0 : 1
            text: side.photo.name || ""
            textFormat: Text.PlainText
            color: Theme.textFaint
            font.pixelSize: Theme.fontTiny
            elide: Text.ElideMiddle
        }
    }

    contentItem: ColumnLayout {
        spacing: Theme.gap
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.gapLarge
            Side {
                // Equal halves: the same preferred width, both filling.
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                keeper: true
                photo: dialog.pair.keeper || ({})
            }
            Side {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                photo: dialog.pair.alike || ({})
            }
        }
        Label {
            objectName: "alikeSummaryText"
            Layout.fillWidth: true
            // Between two photos of a round: what is being done.
            text: !dialog.manager ? "" : dialog.manager.deleteSummary
                || (dialog.round ? dialog.manager.status : "")
            color: Theme.textMuted
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
        }
        FlatSwitch {
            id: keepDeleted
            objectName: "alikeKeepSwitch"
            visible: dialog.showKeepDeleted
            Layout.fillWidth: true
            trailing: true
            text: "다음 저장에서 다시 받지 않기"
            Accessible.name: text
        }
    }
    footer: DialogButtons {
        FlatButton {
            objectName: "confirmAlikeRecycle"
            text: "이 사진 휴지통으로"
            tone: "primary"
            // Between two photos of a round there is nothing to send yet.
            enabled: !dialog.round || dialog.ready
            Accessible.name: "‘비슷함’ 사진 한 장을 휴지통으로"
            // Not the accepting role: in a round the window stays open (send).
            DialogButtonBox.buttonRole: DialogButtonBox.ActionRole
            onClicked: dialog.send()
        }
        FlatButton {
            id: keepButton
            objectName: "keepAlikePhoto"
            visible: dialog.round
            enabled: dialog.ready
            text: dialog.shownPosition < dialog.shownTotal ? "남기고 다음" : "남기기"
            tip: "이 사진은 그대로 두기"
            DialogButtonBox.buttonRole: DialogButtonBox.ActionRole
            onClicked: dialog.keepThis()
        }
        FlatButton {
            id: cancelButton
            objectName: "cancelAlikeRecycle"
            text: dialog.round ? "그만하기" : "취소"
            DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
        }
    }
}
