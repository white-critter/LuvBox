pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

// Duplicates shown one group per card: which photos are the same, which one
// stays ("남김") and which are the copies to clear out ("사본": a photo before
// it in the group has the very same file). A photo found as the same picture
// at another size or quality is only "비슷함": it is not offered as a copy,
// because the Recycle Bin check keeps it unless a file with its bytes stays.
// Its "비교" opens it beside the photo kept, and a person can send it alone.
// The cards come from a model that changes in place, so after a group is put
// away the list stays where it was.
Item {
    id: review
    property var app: null
    property var galleryModel: null
    property int tileWidth: 168
    signal previewRequested(string key)

    // The gallery's by default; the 폴더 정리 tab gives its own controller and recycling.
    property var library: app ? app.library : null
    property var manager: app ? app.management : null
    // What keeps "비교" waiting: an X save in the gallery; the 폴더 정리 tab gives its own Recycle Bin's lock.
    property bool workBusy: !!app && app.busy
    // While the list is read again after a change, the cards on screen are the earlier ones.
    readonly property bool settling: !!library && library.duplicatesSettling
    readonly property int tileHeight: Math.round(tileWidth * 0.75) + 50
    readonly property real thumbPixelRatio: Math.max(1, Screen.devicePixelRatio)
    readonly property int thumbDecodeW: Math.min(384, Math.max(1, Math.round((tileWidth - 16) * thumbPixelRatio)))
    readonly property int thumbDecodeH: Math.min(384, Math.max(1, Math.round((Math.round(tileWidth * 0.75) - 16) * thumbPixelRatio)))
    // The photo the last single click was on, and whether it was picked before that click:
    // a double-click opens the photo large and takes that click's pick back.
    property string clickedKey: ""
    property bool clickedWasChosen: false
    onSettlingChanged: if (settling) clickedKey = ""

    function scrollBy(delta) {
        if (list.contentHeight <= list.height)
            return false
        wheel.reset()
        list.cancelFlick()
        const minimum = list.originY
        const maximum = minimum + Math.max(0, list.contentHeight - list.height)
        list.contentY = Math.max(minimum, Math.min(maximum, list.contentY + delta))
        return true
    }

    Keys.onPressed: event => {
        let step = 0
        if (event.key === Qt.Key_Down)
            step = 64
        else if (event.key === Qt.Key_Up)
            step = -64
        else if (event.key === Qt.Key_PageDown)
            step = Math.max(120, list.height - 64)
        else if (event.key === Qt.Key_PageUp)
            step = -Math.max(120, list.height - 64)
        else if (event.key === Qt.Key_Home)
            step = -list.contentHeight
        else if (event.key === Qt.Key_End)
            step = list.contentHeight
        if (step !== 0)
            event.accepted = scrollBy(step)
    }

    function requestMore() {
        if (galleryModel && list.contentY - list.originY + list.height + 600 >= list.contentHeight)
            galleryModel.loadMore()
    }

    ListView {
        id: list
        objectName: "duplicateGroupList"
        anchors.fill: parent
        clip: true
        spacing: 10
        boundsBehavior: Flickable.StopAtBounds
        model: review.library ? review.library.duplicateGroupModel : null
        ScrollBar.vertical: ScrollBar {
            policy: list.contentHeight > list.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            onPressedChanged: if (pressed) wheel.reset()
        }
        SmoothWheel { id: wheel; flickable: list; notchPixels: 160 }
        onContentYChanged: review.requestMore()
        onCountChanged: Qt.callLater(review.requestMore)
        onHeightChanged: Qt.callLater(review.requestMore)
        onContentHeightChanged: Qt.callLater(review.requestMore)

        function revealFocus(item: Item) {
            if (height <= 0)
                return
            // A group can span several rows. Scroll to the focused control in
            // its existing card so a photo on a later row can be seen.
            wheel.reset()
            cancelFlick()
            const top = item.mapToItem(contentItem, 0, 0).y
            const bottom = top + Math.min(item.height, height)
            let target = contentY
            if (top < target)
                target = top
            else if (bottom > target + height)
                target = bottom - height
            if (target !== contentY)
                contentY = Math.max(originY, Math.min(target, originY + Math.max(0, contentHeight - height)))
        }

        delegate: Card {
            id: card
            required property int group
            required property int number
            required property int size
            required property var items
            objectName: "duplicateGroup"
            readonly property var copies: {
                const keys = []
                for (let i = 0; i < items.length; i++) {
                    if (items[i].copy && !items[i].favorite && !items[i].missing)
                        keys.push(items[i].key)
                }
                return keys
            }
            readonly property bool hasCopies: items.some(item => item.copy)
            readonly property bool protectsFavorite: items.some(item => item.copy && item.favorite)
            // The photos of this card the person picked.
            readonly property var chosenKeys: {
                const revision = review.library ? review.library.selectionRevision : -1
                const keys = []
                if (revision < 0)
                    return keys
                for (let i = 0; i < items.length; i++) {
                    if (review.library.isSelected(items[i].key))
                        keys.push(items[i].key)
                }
                return keys
            }
            readonly property bool copiesSelected: {
                const revision = review.library ? review.library.selectionRevision : -1
                if (revision < 0 || copies.length === 0)
                    return false
                for (let i = 0; i < copies.length; i++) {
                    if (!review.library.isSelected(copies[i]))
                        return false
                }
                return true
            }
            width: list.width - 14
            implicitHeight: body.implicitHeight + 24
            height: implicitHeight

            ColumnLayout {
                id: body
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Label {
                        objectName: "duplicateGroupTitle"
                        Layout.fillWidth: true
                        text: "묶음 " + card.number + (card.hasCopies ? " · 같은 사진 " : " · 비슷한 사진 ")
                            + card.size + "장" + (card.items.length < card.size ? " (" + card.items.length + "장 표시)" : "")
                        font.bold: true
                        font.pixelSize: Theme.fontSection
                        color: Theme.text
                        elide: Text.ElideRight
                    }
                    FlatButton {
                        id: photosDistinct
                        // Some photos of the group are other pictures: only they leave it, the rest stays a group.
                        objectName: "duplicateGroupPhotosDistinct"
                        compact: true
                        tone: "ghost"
                        // A click leaves the keys where they were: left on a card's button, Space
                        // pressed it again, also after the card had scrolled away or the view closed.
                        focusPolicy: Qt.TabFocus
                        visible: card.chosenKeys.length > 0 && card.chosenKeys.length < card.size
                        text: "선택한 " + card.chosenKeys.length + "장만 중복 아님"
                        enabled: !!review.library && !review.library.copiesLocked && !review.settling
                        tip: "선택한 사진만 묶음에서 빼기"
                        Accessible.name: "묶음 " + card.number + " " + text
                        onActiveFocusChanged: if (activeFocus) list.revealFocus(photosDistinct)
                        onClicked: review.library.markPhotosDistinct(card.chosenKeys)
                    }
                    FlatButton {
                        id: groupDistinct
                        // Not the same photo, or both are wanted: the group is remembered and not shown again.
                        objectName: "duplicateGroupDistinct"
                        compact: true
                        tone: "ghost"
                        focusPolicy: Qt.TabFocus
                        text: "중복 아님"
                        enabled: !!review.library && !review.library.copiesLocked && !review.settling && card.items.length > 0
                        tip: "묶음 전체를 중복에서 빼기"
                        Accessible.name: "묶음 " + card.number + " 중복 아님"
                        onActiveFocusChanged: if (activeFocus) list.revealFocus(groupDistinct)
                        onClicked: review.library.markGroupDistinct(card.items[0].key)
                    }
                    FlatButton {
                        id: selectCopies
                        objectName: "duplicateGroupSelect"
                        compact: true
                        focusPolicy: Qt.TabFocus
                        text: card.copiesSelected ? "선택 해제" : "사본 " + card.copies.length + "장 선택"
                        enabled: card.copies.length > 0 && !!review.library && !review.library.copiesLocked && !review.settling
                        tip: card.protectsFavorite ? "즐겨찾기에 있는 사본은 제외합니다"
                            : card.copies.length === 0 ? "선택할 사본이 없습니다. 비슷한 사진은 ‘비교’로 확인하세요" : ""
                        Accessible.name: "묶음 " + card.number + " " + text
                        onActiveFocusChanged: if (activeFocus) list.revealFocus(selectCopies)
                        onClicked: {
                            if (card.copiesSelected)
                                review.library.removeFromSelection(card.copies)
                            else
                                review.library.addToSelection(card.copies)
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        // One tile per place in the group. A list read again (after every "중복 아님",
                        // favourite or move) then changes what a tile shows instead of making every
                        // tile anew, which emptied all pictures for a moment.
                        model: card.items.length
                        delegate: Rectangle {
                            id: tile
                            required property int index
                            readonly property var modelData: card.items[index]
                                || ({ key: "", caption: "", detail: "", thumbUrl: "", keeper: false, copy: false,
                                      favorite: false, missing: true })
                            objectName: "duplicateTile"
                            readonly property bool chosen: {
                                const revision = review.library ? review.library.selectionRevision : -1
                                return revision >= 0 && review.library.isSelected(tile.modelData.key)
                            }
                            width: review.tileWidth
                            height: review.tileHeight
                            radius: Theme.radiusCard
                            activeFocusOnTab: true
                            color: chosen ? Theme.accentSoft
                                : (tileMouse.containsMouse || roleHover.hovered ? Theme.raised : Theme.well)
                            border.width: tile.activeFocus ? 2 : (chosen ? 1 : 0)
                            border.color: tile.activeFocus ? Theme.focus : Theme.accent
                            Accessible.role: Accessible.CheckBox
                            Accessible.name: (tile.modelData.keeper ? "남길 사진 " : tile.modelData.copy ? "사본 " : "비슷한 사진 ")
                                + tile.modelData.caption
                            Accessible.description: (roleBadge.tip ? roleBadge.tip + " " : "")
                                + favoriteAction.Accessible.name + " (F)"
                            Accessible.checkable: true
                            Accessible.checked: chosen
                            // Picked without a mouse too: a screen reader toggles or presses the tile.
                            Accessible.onToggleAction: tileMouse.pick()
                            Accessible.onPressAction: tileMouse.pick()
                            onActiveFocusChanged: if (activeFocus) list.revealFocus(tile)
                            Keys.onPressed: event => {
                                if (event.key === Qt.Key_F && event.modifiers === Qt.NoModifier && favoriteAction.enabled) {
                                    event.accepted = true
                                    if (!event.isAutoRepeat)
                                        review.library.toggleFavorite(tile.modelData.key)
                                }
                            }
                            Keys.onSpacePressed: event => {
                                tileMouse.pick()
                                event.accepted = true
                            }
                            Keys.onReturnPressed: event => {
                                if (review.library && !review.settling)
                                    review.previewRequested(tile.modelData.key)
                                event.accepted = true
                            }
                            Keys.onEnterPressed: event => {
                                if (review.library && !review.settling)
                                    review.previewRequested(tile.modelData.key)
                                event.accepted = true
                            }

                            Image {
                                id: picture
                                anchors.top: parent.top
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.margins: 8
                                height: Math.round(review.tileWidth * 0.75) - 16
                                source: tile.modelData.missing ? "" : tile.modelData.thumbUrl
                                sourceSize.width: review.thumbDecodeW
                                sourceSize.height: review.thumbDecodeH
                                asynchronous: true
                                cache: false
                                // The picture stays until the one read again is ready.
                                retainWhileLoading: true
                                fillMode: Image.PreserveAspectFit
                            }
                            Label {
                                anchors.centerIn: picture
                                visible: tile.modelData.missing || picture.status === Image.Error
                                text: tile.modelData.missing ? "파일 없음" : "미리보기 없음"
                                color: Theme.textFaint
                                font.pixelSize: Theme.fontTiny
                            }
                            // What to do with this one, in words and colour.
                            Rectangle {
                                id: roleBadge
                                objectName: "duplicateRole"
                                // Only a photo that is neither kept nor a copy says more: why it is not offered.
                                readonly property string tip: tile.modelData.copy && tile.modelData.favorite
                                    ? "즐겨찾기에 있는 사본입니다. 일괄 선택에서 제외합니다."
                                    : tile.modelData.keeper || tile.modelData.copy ? ""
                                    : "작은 글씨나 무늬가 다를 수 있습니다. ‘비교’에서 확인하세요."
                                anchors.left: parent.left
                                anchors.top: parent.top
                                anchors.margins: 12
                                width: roleLabel.implicitWidth + 14
                                height: 22
                                radius: height / 2
                                color: tile.modelData.keeper ? Theme.keepFill
                                    : tile.modelData.copy ? (tile.modelData.favorite ? Theme.keepFill : Theme.accent) : Theme.alikeFill
                                ToolTip.visible: roleHover.hovered && tip.length > 0
                                ToolTip.delay: 500
                                ToolTip.text: tip
                                Label {
                                    id: roleLabel
                                    objectName: "duplicateRoleLabel"
                                    anchors.centerIn: parent
                                    text: tile.modelData.keeper ? "남김" : tile.modelData.copy
                                        ? (tile.modelData.favorite ? "즐겨찾기" : "사본") : "비슷함"
                                    font.pixelSize: Theme.fontTiny
                                    font.bold: true
                                    color: "white"
                                }
                            }
                            Rectangle {
                                anchors.right: parent.right
                                anchors.bottom: picture.bottom
                                anchors.margins: 4
                                width: 22
                                height: 22
                                radius: Theme.radiusSmall
                                visible: tile.chosen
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
                                    text: tile.modelData.caption
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font.pixelSize: Theme.fontCaption
                                    color: Theme.textMuted
                                }
                                Label {
                                    width: parent.width
                                    text: tile.modelData.detail
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font.pixelSize: Theme.fontTiny
                                    color: Theme.textFaint
                                }
                            }
                            MouseArea {
                                id: tileMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                ToolTip.visible: containsMouse
                                ToolTip.delay: 600
                                ToolTip.text: "클릭 선택 · 더블 클릭 미리보기"
                                function pick() {
                                    if (review.library && !review.settling)
                                        review.library.toggleSelection(tile.modelData.key)
                                }
                                onClicked: {
                                    review.clickedKey = tile.modelData.key
                                    review.clickedWasChosen = tile.chosen
                                    pick()
                                }
                                onDoubleClicked: {
                                    // The first click of the two picked or let go of the photo; looking
                                    // at it large leaves it as it was before.
                                    const key = tile.modelData.key
                                    if (review.clickedKey === key && review.library
                                            && review.library.isSelected(key) !== review.clickedWasChosen)
                                        pick()
                                    review.clickedKey = ""
                                    if (!review.settling)
                                        review.previewRequested(key)
                                }
                            }
                            AbstractButton {
                                id: favoriteAction
                                objectName: "duplicateFavorite"
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 10
                                width: 28
                                height: width
                                focusPolicy: Qt.NoFocus
                                visible: tile.modelData.favorite || tile.activeFocus || tileMouse.containsMouse || hovered
                                enabled: !!review.library && !review.settling && !review.library.filesLocked
                                hoverEnabled: true
                                Accessible.name: tile.modelData.favorite ? "즐겨찾기 해제" : "즐겨찾기 추가"
                                ToolTip.visible: hovered && !pressed
                                ToolTip.delay: 450
                                ToolTip.text: Accessible.name + " (F)"
                                background: Rectangle { color: Theme.scrim; radius: width / 2 }
                                contentItem: Label {
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    text: "★"
                                    color: tile.modelData.favorite ? Theme.star : "white"
                                    font.pixelSize: Theme.fontBody
                                }
                                onClicked: review.library.toggleFavorite(tile.modelData.key)
                            }
                            // The pointer on the badge of a similar photo. The tile's mouse area takes the hover
                            // from what lies under it, so this sits above it. It takes no clicks: they still pick
                            // the tile.
                            Item {
                                anchors.fill: roleBadge
                                visible: roleBadge.tip.length > 0
                                HoverHandler {
                                    id: roleHover
                                    cursorShape: Qt.PointingHandCursor
                                }
                            }
                            // A similar photo is never a copy; this opens it beside the photo kept, to send it
                            // alone. Above the tile's mouse area, so its click does not pick the tile.
                            Rectangle {
                                id: compare
                                objectName: "duplicateCompare"
                                readonly property bool available: !!review.app && !!review.library && !review.settling
                                    && !review.workBusy && !review.library.filesLocked && !!review.manager && !review.manager.mutating
                                anchors.left: roleBadge.right
                                anchors.leftMargin: Theme.gapTiny
                                anchors.verticalCenter: roleBadge.verticalCenter
                                visible: !tile.modelData.keeper && !tile.modelData.copy && !tile.modelData.missing
                                width: compareLabel.implicitWidth + 16
                                height: 22
                                radius: height / 2
                                activeFocusOnTab: compare.visible
                                color: compareMouse.containsMouse && available ? Theme.accentPressed : Theme.accent
                                border.width: compare.activeFocus ? 2 : 1
                                border.color: compare.activeFocus ? Theme.focus : Theme.accentLine
                                opacity: available ? 1 : 0.5
                                Accessible.role: Accessible.Button
                                Accessible.name: "묶음 " + card.number + " 비슷한 사진 " + tile.modelData.caption
                                    + " 남길 사진과 비교 후 휴지통으로"
                                Accessible.onPressAction: compareMouse.open()
                                onActiveFocusChanged: if (activeFocus) list.revealFocus(compare)
                                Keys.onSpacePressed: event => {
                                    compareMouse.open()
                                    event.accepted = true
                                }
                                Keys.onReturnPressed: event => {
                                    compareMouse.open()
                                    event.accepted = true
                                }
                                Keys.onEnterPressed: event => {
                                    compareMouse.open()
                                    event.accepted = true
                                }
                                Label {
                                    id: compareLabel
                                    anchors.centerIn: parent
                                    text: "비교"
                                    font.pixelSize: Theme.fontTiny
                                    font.bold: true
                                    color: "white"
                                }
                                MouseArea {
                                    id: compareMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: compare.available ? Qt.PointingHandCursor : Qt.ArrowCursor
                                    ToolTip.visible: containsMouse
                                    ToolTip.delay: 500
                                    ToolTip.text: compare.available
                                        ? "남길 사진과 비교"
                                        : "작업이 끝난 뒤 비교할 수 있습니다"
                                    function open() {
                                        if (compare.available && compare.visible)
                                            review.manager.prepareAlikeDelete(tile.modelData.key)
                                    }
                                    onClicked: open()
                                    // A double-click here is two presses of this button, not "look at it large".
                                    onDoubleClicked: {}
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Label {
        objectName: "duplicateEmptyState"
        anchors.centerIn: parent
        width: Math.max(0, parent.width - 32)
        visible: list.count === 0 && !review.settling
            && (!review.galleryModel || (!review.galleryModel.busy && !review.galleryModel.error.length))
        text: {
            if (review.library && review.library.copiesLocked)
                return "중복 사진을 찾는 중…"
            if (review.library && review.library.duplicateCount > 0 && review.library.distinctDuplicateCount > 0)
                return "지금 선택한 조건에 맞는 중복 사진이 없습니다."
                    + "\n‘중복 아님’ 표시 " + review.library.distinctDuplicateCount.toLocaleString()
                    + "개 · ‘초기화’로 다시 보기"
            if (review.library && review.library.duplicateCount > 0)
                return "지금 선택한 조건에 맞는 중복 사진이 없습니다."
            return "중복 사진이 없습니다. ‘중복 검사’를 실행해 보세요."
                + (review.library && review.library.distinctDuplicateCount > 0
                   ? "\n‘중복 아님’ 표시 " + review.library.distinctDuplicateCount.toLocaleString()
                     + "개 · ‘초기화’로 다시 보기" : "")
        }
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        color: Theme.textMuted
    }
}
