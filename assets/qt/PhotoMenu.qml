import QtQuick

// Actions are bound to the clicked file. A new selection, page or catalog
// cannot redirect an action while the menu is open.
FlatMenu {
    id: menu
    required property var library
    property bool local: false
    property string targetKey: ""
    signal previewRequested()
    signal notice(string message)
    readonly property bool ready: !!library && targetKey.length > 0 && library.selectedKey === targetKey
    function showFor(key, item, point) {
        if (!library || !key)
            return
        targetKey = key
        library.selectItem(key)
        popup(item, point.x, point.y)
    }
    FlatMenuItem {
        text: "미리보기"
        enabled: menu.ready
        onTriggered: if (menu.ready) menu.previewRequested()
    }
    FlatMenuItem {
        text: menu.ready && menu.library.selectedIsFavorite ? "즐겨찾기 해제" : "즐겨찾기에 추가"
        enabled: menu.ready
        onTriggered: if (menu.ready) menu.notice(menu.library.favoriteNotice(menu.targetKey))
    }
    FlatMenuSeparator {}
    FlatMenuItem {
        text: "폴더에서 보기"
        enabled: menu.ready && !menu.library.selectedMissing
        onTriggered: if (menu.ready) menu.library.revealSelected()
    }
    FlatMenuItem {
        text: "원문 보기"
        visible: !menu.local
        enabled: menu.ready && !menu.local && !!menu.library.selectedSource
        onTriggered: if (menu.ready) menu.library.openSource()
    }
}
