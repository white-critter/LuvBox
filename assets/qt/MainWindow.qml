pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: window
    required property var galleryModel
    required property var wheelInputFilter
    property var appController: null
    width: 1280
    height: 860
    minimumWidth: 464
    minimumHeight: 480
    // Grown only while a saved-file detail card needs more room than the current window.
    property bool saveFitReady: false
    property bool applyingSaveHeight: false
    property bool saveHeightExpanded: false
    property int saveRestoreHeight: 0
    property int fittedSaveNeed: 0
    property bool saveHeightHeld: false
    property int appliedSaveHeight: 0
    readonly property bool savedDetailVisible: !!(app && app.download && app.download.detailsEnabled
        && app.download.currentSavedItem && app.download.currentSavedItem.filename)
    visible: true
    readonly property bool windowShown: visible && visibility !== Window.Minimized
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint
    property bool systemCaption: false
    property bool systemMaxHover: false
    property bool systemArranged: false
    onSystemArrangedChanged: {
        if (systemArranged) {
            saveHeightExpanded = false
            fittedSaveNeed = 0
        }
    }
    // Native hit testing uses the same rectangles as the controls at every scale.
    function captionPart(x: real, y: real): int {
        if (y >= titleBar.height)
            return 0
        for (const item of [maximizeButton, minimizeButton, closeButton, themeSwitch, search, pageBack]) {
            if (!item.visible)
                continue
            const pos = item.mapFromItem(null, x, y)
            if (item.contains(pos))
                return item === maximizeButton ? 2 : 0
        }
        return 1
    }
    readonly property var app: appController
    readonly property Item popupParent: popupHost
    readonly property bool otherModalOpen: previewDialog.visible || saveReviewDialog.visible
        || storageDialog.visible || repairDialog.visible || folderDialog.visible
        || deleteConfirmation.visible || alikeConfirmation.visible || scheduleDialog.confirmationOpen || resultDialog.confirmationOpen
        || datePickerPopup.visible || relinkDialog.visible || savedSearchDialog.confirmationOpen || unsavedReview.confirmationOpen
        || (!!localFolderLoader.item && localFolderLoader.item.modalOpen)
    readonly property bool modalOpen: otherModalOpen || updateNotice.visible
    // Leave letter keys to the focused list for type-ahead navigation.
    readonly property bool listEngaged: [thumbSizeChoice, mediaFilter, orderChoice, authorFilter, dateFieldChoice].some(
        function(combo) { return combo.activeFocus || combo.popup.visible })
    // An open menu is in the same position: a letter typed over it is not meant for the grid.
    readonly property bool menuOpen: photoMenu.visible
        || (!!localFolderLoader.item && localFolderLoader.item.menuOpen)
    // Waiting for focus to move would leave a keyboard user waiting even after a choice.
    // Only the open list itself should postpone a notice or take the first Escape.
    readonly property bool listOpen: accountChoice.popup.visible || preferencesDialog.listOpen || connectionDialog.listOpen
        || thumbSizeChoice.popup.visible || mediaFilter.popup.visible || orderChoice.popup.visible
        || authorFilter.popup.visible || dateFieldChoice.popup.visible
        || (!!localFolderLoader.item && localFolderLoader.item.listOpen)
    // The 폴더 정리 tab is made the first time it is shown (and then opens the folder opened last).
    property bool folderTabSeen: false
    // Duplicates are reviewed group by group, not in the flat grid.
    readonly property bool duplicateMode: !!app && app.library.filterDuplicateOnly
    onDuplicateModeChanged: {
        if (duplicateMode)
            return
        Qt.callLater(updateFocus)
        // The duplicate view's own controls are hidden now. Keys left on one of them (reached
        // with Tab) would press a button nobody can see, so they go back to the photos.
        Qt.callLater(function() {
            const item = window.activeFocusItem
            if (window.currentScreen === 1 && !window.modalOpen && (!item || !item.visible))
                gallery.forceActiveFocus()
        })
    }
    property bool duplicateNear: false
    readonly property bool letterKeysFree: currentScreen === 1 && !modalOpen && !search.activeFocus
        && !listEngaged && !menuOpen && !!app
    title: app ? "LuvBox · " + app.version : "LuvBox · 갤러리"
    color: Theme.window
    // Stock controls (tooltips, scroll bars, the busy ring) take their colors from here.
    palette.window: color
    palette.windowText: Theme.text
    palette.base: Theme.well
    palette.alternateBase: Theme.field
    palette.text: Theme.text
    palette.button: Theme.raised
    palette.buttonText: Theme.text
    palette.accent: Theme.accent
    palette.brightText: Theme.error
    palette.highlight: Theme.accent
    palette.highlightedText: "white"
    palette.placeholderText: Theme.textMuted
    palette.light: Theme.lineStrong
    palette.midlight: Theme.raisedHover
    palette.mid: Theme.lineStrong
    palette.dark: Theme.window
    palette.shadow: "transparent"
    palette.toolTipBase: Theme.raised
    palette.toolTipText: Theme.text
    palette.link: Theme.link
    palette.linkVisited: Theme.accentText
    palette.disabled.placeholderText: Theme.textDisabled
    palette.disabled.text: Theme.textDisabled
    palette.disabled.buttonText: Theme.textDisabled
    palette.disabled.windowText: Theme.textDisabled
    property string uiFontFamily: "Pretendard"
    font.family: uiFontFamily
    font.pixelSize: Theme.fontBody
    font.weight: Font.Normal
    font.hintingPreference: Font.PreferVerticalHinting
    readonly property int thisYear: new Date().getFullYear()
    property int currentScreen: 0
    // The fifth stack slot hosts secondary pages. Only real parent pages
    // belong in the trail, so switching sidebar destinations cannot form a loop.
    property int returnScreen: 0
    property var pageTrail: []
    readonly property var activePage: currentScreen === 4 && pageTrail.length
        ? pageTrail[pageTrail.length - 1] : null

    function openPage(next) {
        if (activePage === next || (app && app.closing))
            return
        if (currentScreen !== 4)
            returnScreen = currentScreen
        const child = (activePage === preferencesDialog && (next === scheduleDialog || next === runHistoryDialog))
            || (activePage === runHistoryDialog && next === resultDialog)
        pageTrail = child ? pageTrail.concat([next]) : [next]
        currentScreen = 4
        Qt.callLater(focusPage)
    }
    function focusPage() {
        if (activePage && !modalOpen && activePage !== connectionDialog && activePage !== savedSearchDialog)
            pageBack.forceActiveFocus()
    }
    function goBack() {
        if (!activePage || modalOpen)
            return
        if (activePage === savedSearchDialog && savedSearchDialog.managing) {
            savedSearchDialog.list()
            return
        }
        if (pageTrail.length > 1) {
            pageTrail = pageTrail.slice(0, -1)
            Qt.callLater(focusPage)
        } else {
            currentScreen = returnScreen
            if (currentScreen === 1)
                Qt.callLater(function() {
                    if (window.currentScreen === 1 && !window.modalOpen)
                        (window.duplicateMode ? duplicateReview : gallery).forceActiveFocus()
                })
            else if (currentScreen === 0)
                saveScroll.forceActiveFocus()
        }
    }
    Shortcut {
        sequences: ["Escape", "Alt+Left"]
        enabled: !!window.activePage && !window.modalOpen && !window.menuOpen && !window.listOpen
        onActivated: {
            if (window.activePage === connectionDialog && connectionDialog.connectingActive) {
                if (!connectionDialog.accounts.cancelling)
                    connectionDialog.accounts.cancelBrowser()
                return
            }
            window.goBack()
        }
    }
    onCurrentScreenChanged: {
        if (currentScreen !== 4 && pageTrail.length)
            pageTrail = []
        stopWheel()
        datePickerPopup.close()
        photoMenu.close()
        duplicateHelp.close()
        if (localFolderLoader.item)
            localFolderLoader.item.closeMenus()
        if (app) {
            app.galleryVisible(currentScreen === 1)
            app.records.setActive("unsaved", currentScreen === 2)
        }
        if (currentScreen === 1)
            Qt.callLater(updateFocus)
        if (currentScreen === 2)
            Qt.callLater(unsavedReview.takeFocus)
        if (currentScreen === 3) {
            folderTabSeen = true
            Qt.callLater(function() { if (localFolderLoader.item) localFolderLoader.item.takeFocus() })
        }
        Qt.callLater(fitSaveWindow)
    }
    onSavedDetailVisibleChanged: Qt.callLater(fitSaveWindow)
    // The size and place the window last had as a normal window, kept for when it closes
    // maximized or minimized: then it reports the screen's area, or the numbers it had when it
    // was last shown. Windows sends a maximize's new size before the new state, so a size is
    // kept only once the window has stayed a normal window for a moment. A window that opens
    // maximized at a remembered place is given that place by the start-up placement
    // (qt_app._place_window).
    property rect normalPlace: Qt.rect(0, 0, 0, 0)
    // Whether the window was maximized (or full screen) before it was minimized.
    property bool lastMaximized: false
    // True when Windows draws this frameless window's rounded corners and thin border
    // (luvbox/window_frame.py); otherwise the window draws a hairline of its own.
    property bool nativeFrame: false
    // The person's own height: a saved-file card may have grown the window for a while.
    function ownHeight() {
        return saveHeightExpanded && saveRestoreHeight >= minimumHeight ? saveRestoreHeight : height
    }
    // The normal size and place to remember for a window that closes maximized. One moved to
    // another screen while it stayed maximized (Win+Shift+arrow, or dragged there in one go)
    // opens on that screen next time, centred in the part the taskbar leaves. QML does not know
    // that part, so the controller works it out (qt_app._onto_screen).
    function maximizedNormalPlace() {
        const place = normalPlace
        const screen = window.screen
        if (!app || !screen || place.width <= 0 || place.height <= 0)
            return place
        const moved = app.normalPlaceOnScreen(place.x, place.y, place.width, place.height,
                                              screen.virtualX + Math.floor(screen.width / 2),
                                              screen.virtualY + Math.floor(screen.height / 2))
        return Qt.rect(moved[0], moved[1], moved[2], moved[3])
    }
    onXChanged: normalPlaceTimer.restart()
    onYChanged: normalPlaceTimer.restart()
    onWidthChanged: normalPlaceTimer.restart()
    onVisibilityChanged: () => {
        if (window.visibility === Window.Maximized || window.visibility === Window.FullScreen)
            window.lastMaximized = true
        else if (window.visibility === Window.Windowed)
            window.lastMaximized = false
        normalPlaceTimer.restart()
        // A saved-file card that came or went while the window was maximized is fitted now.
        if (window.visibility === Window.Windowed)
            Qt.callLater(fitSaveWindow)
    }
    Timer {
        id: normalPlaceTimer
        objectName: "normalPlaceTimer"
        interval: 250
        onTriggered: {
            if (window.visibility === Window.Windowed)
                window.normalPlace = Qt.rect(window.x, window.y, window.width, window.ownHeight())
        }
    }
    onHeightChanged: {
        normalPlaceTimer.restart()
        if (applyingSaveHeight || !saveFitReady || height === appliedSaveHeight)
            return
        // The person resized the window while a saved-file card showed. Keep that choice until
        // the card goes away (a size set before the card came is where the card grows from).
        if (savedDetailVisible)
            saveHeightHeld = true
    }
    Component.onCompleted: {
        // The thumbnail size chosen last time, before the first tiles are laid out.
        const remembered = app ? app.preferences.gallery_density : undefined
        if (remembered === 0 || remembered === 1 || remembered === 2)
            densityChoice = remembered
        Qt.callLater(function() {
            saveFitReady = true
            fitSaveWindow()
        })
    }

    // The part of this window's screen that the taskbar leaves, as [x, y, width, height]. QML
    // knows the screen's whole area but not that part, so the controller is asked; without an
    // answer, the whole screen counts.
    function screenFreeArea() {
        const screen = window.screen
        if (!screen || screen.width <= 0 || screen.height <= 0)
            return []
        const area = app ? app.screenArea(screen.virtualX + Math.floor(screen.width / 2),
                                          screen.virtualY + Math.floor(screen.height / 2)) : []
        if (area.length === 4 && area[2] > 0 && area[3] > 0)
            return area
        return [screen.virtualX, screen.virtualY, screen.width, screen.height]
    }

    function screenHeightLimit() {
        // The virtual desktop spans every monitor. No taller than the free part of the screen this
        // window is on, less some room.
        let available = Screen.desktopAvailableHeight
        const area = screenFreeArea()
        if (area.length === 4)
            available = Math.min(available, area[3])
        if (available < minimumHeight)
            return height
        return Math.max(minimumHeight, available - 48)
    }

    function saveGrowLimit() {
        // Growing for a card also stops at the bottom of that free part: the window's top stays
        // where it is, so a window lower down gets less.
        const limit = screenHeightLimit()
        const area = screenFreeArea()
        if (area.length !== 4)
            return limit
        return Math.max(minimumHeight, Math.min(limit, area[1] + area[3] - y))
    }

    function saveNeededHeight() {
        // The window height at which the save form fits, plus a few pixels so the scrollbar stays hidden.
        return height + (saveScroll.contentHeight - saveScroll.height) + 8
    }

    function fitSaveWindow() {
        if (!saveFitReady || currentScreen !== 0 || systemArranged || applyingSaveHeight || saveScroll.contentHeight < 40)
            return
        if (!savedDetailVisible) {
            fittedSaveNeed = 0
            saveHeightHeld = false
            if (saveHeightExpanded && saveRestoreHeight >= minimumHeight) {
                // While maximized the grown height stays noted as grown: the window gets its own
                // height back when it is a normal window again (see onVisibilityChanged). Clearing
                // the note here left the restored window tall, and that height was remembered.
                if (visibility !== Window.Windowed)
                    return
                appliedSaveHeight = Math.min(saveRestoreHeight, screenHeightLimit())
                applyingSaveHeight = true
                height = appliedSaveHeight
                applyingSaveHeight = false
                saveHeightExpanded = false
            }
            return
        }
        if (visibility !== Window.Windowed)
            return
        // A height the person set stays until the card goes away, whatever file comes next.
        if (saveHeightHeld)
            return
        const needed = saveNeededHeight()
        if (needed > height + 4 && needed > fittedSaveNeed + 4) {
            const next = Math.min(Math.max(needed, minimumHeight), saveGrowLimit())
            if (next > height + 4) {
                if (!saveHeightExpanded)
                    saveRestoreHeight = height
                saveHeightExpanded = true
                appliedSaveHeight = next
                applyingSaveHeight = true
                height = next
                applyingSaveHeight = false
            }
            fittedSaveNeed = needed
        }
        // The window only grows while the card shows and returns to its own height when the card
        // goes. It used to follow every file, so during a save its lower edge went up and down
        // every few seconds with the length of each post's text.
    }
    property int densityChoice: 1
    readonly property int tileWidth: [168, 240, 320][densityChoice]
    property int liveDelegates: 0
    property int peakDelegates: 0
    property int visibleTiles: 0
    property int readyTiles: 0
    property string selectedThumb: ""
    property bool focusReady: false
    property real focusContentY: 0
    property bool sampleOnScroll: false
    property int topIndex: -1
    property int heldAnchor: -1
    property int densityRequest: -1
    onDensityRequestChanged: if (densityRequest >= 0) setDensity(densityRequest)
    readonly property real thumbnailPixelRatio: Math.max(1, window.Screen.devicePixelRatio)
    onThumbnailPixelRatioChanged: Qt.callLater(updateFocus)

    function refreshSelection(item) {
        selectedThumb = item ? item.thumbUrl : ""
        if (app && item && item.key)
            app.library.selectItem(item.key)
    }

    function accountIndex() {
        if (!app)
            return -1
        let rows = app.accounts.accounts
        for (let index = 0; index < rows.length; index++) {
            if (rows[index].user_id === app.accounts.selectedAccount)
                return index
        }
        return -1
    }

    function rememberPlacement() {
        if (!app)
            return
        const maximized = visibility === Window.Maximized || visibility === Window.FullScreen
            || ((visibility === Window.Minimized || visibility === Window.Hidden) && lastMaximized)
        const place = maximized ? maximizedNormalPlace() : Qt.rect(x, y, width, ownHeight())
        // Tray restore must stay on the screen where the maximized window was hidden.
        if (maximized && place.width > 0 && place.height > 0)
            normalPlace = place
        app.rememberWindow(place.x, place.y, place.width, place.height, maximized)
    }

    function toggleMaximized() {
        if (visibility === Window.Maximized || visibility === Window.FullScreen)
            showNormal()
        else
            showMaximized()
    }

    function openPreferences() { preferencesDialog.open() }

    onClosing: (close) => {
        if (app && !app.shutdownReady) {
            close.accepted = false
            if (!app.closing) {
                rememberPlacement()
                hide()
            }
        }
    }

    function stopWheel() {
        if (wheelMotion)
            wheelMotion.reset()
    }

    property int pendingAnchor: -1

    function columnCount() {
        return Math.max(1, Math.floor(gallery.width / Math.max(1, gallery.cellWidth)))
    }

    function setDensity(choice) {
        stopWheel()
        anchorTimer.stop()
        gallery.cancelFlick()
        let columns = columnCount()
        let found = Math.floor(Math.max(0, gallery.contentY - gallery.originY) / Math.max(1, gallery.cellHeight)) * columns
        pendingAnchor = found
        heldAnchor = found
        densityChoice = choice
    }

    // Image scales sourceSize for the screen. Only the queue needs physical pixels.
    readonly property size thumbSourceSize: Qt.size(Math.max(1, tileWidth - 28),
        Math.max(1, Math.round(tileWidth * 0.75) - 16))
    readonly property int scheduledThumbWidth: Math.min(384, Math.round(thumbSourceSize.width * thumbnailPixelRatio))
    readonly property int scheduledThumbHeight: Math.min(384, Math.round(thumbSourceSize.height * thumbnailPixelRatio))

    function scheduledThumbSize() {
        return [scheduledThumbWidth, scheduledThumbHeight]
    }

    property int anchorGeneration: 0

    function placeAnchor() {
        if (pendingAnchor < 0)
            return
        anchorGeneration += 1
        anchorTimer.keep = pendingAnchor
        anchorTimer.tries = 0
        anchorTimer.generation = anchorGeneration
        gallery.highlightFollowsCurrentItem = false
        anchorTimer.restart()
    }

    Timer {
        id: anchorTimer
        interval: 40
        repeat: true
        property int keep: -1
        property int tries: 0
        property int generation: 0
        onTriggered: {
            tries += 1
            if (generation !== window.anchorGeneration || keep < 0 || gallery.width < 2 || gallery.cellWidth < 2 || gallery.cellHeight < 2) {
                if (tries >= 8) {
                    gallery.highlightFollowsCurrentItem = true
                    stop()
                }
                return
            }
            let columns = window.columnCount()
            let rowStart = keep - (keep % columns)
            let offset = (rowStart / columns) * gallery.cellHeight
            if (gallery.contentHeight < offset + gallery.cellHeight) {
                if (tries >= 8) {
                    gallery.highlightFollowsCurrentItem = true
                    stop()
                }
                return
            }
            let limit = Math.max(0, gallery.contentHeight - gallery.height)
            let target = gallery.originY + Math.min(offset, limit)
            gallery.cancelFlick()
            gallery.contentY = target
            window.topIndex = rowStart
            window.updateFocus()
            let placed = Math.abs(gallery.contentY - target) < 1
            if (placed || tries >= 8) {
                let visibleEnd = rowStart + columns * Math.max(1, Math.ceil(gallery.height / gallery.cellHeight))
                // A highlighted photo that would end up out of sight moves into view. With no
                // photo highlighted there is still none: a new size must not pick the first tile.
                if (gallery.currentIndex >= 0
                        && (gallery.currentIndex < rowStart || gallery.currentIndex >= visibleEnd))
                    gallery.currentIndex = rowStart
                gallery.highlightFollowsCurrentItem = true
                stop()
            }
        }
    }

    function updateFocus() {
        if (currentScreen !== 1 || duplicateMode || gallery.width <= 0 || gallery.height <= 0 || gallery.cellWidth <= 0 || gallery.cellHeight <= 0 || gallery.contentHeight <= 0 || gallery.count === 0)
            return
        let y = Math.max(0, gallery.contentY - gallery.originY)
        let direction = y >= focusContentY ? 1 : -1
        focusContentY = y
        let columns = columnCount()
        let first = Math.min(gallery.count - 1, Math.floor(y / gallery.cellHeight) * columns)
        let bottom = Math.min(gallery.contentHeight, y + gallery.height)
        let last = Math.min(gallery.count - 1, Math.max(first, Math.ceil(bottom / gallery.cellHeight) * columns - 1))
        topIndex = first
        focusReady = true
        let thumb = scheduledThumbSize()
        galleryModel.focusViewport(first | 0, last | 0, (direction * columns * 2) | 0, thumb[0], thumb[1])
    }

    // Apply one changed filter and keep the others as they are applied now.
    // A date range stays in order: the date just chosen wins over the other end.
    function recentDays(days) {
        datePickerPopup.close()
        if (app)
            app.library.recentDays(days)
    }

    function applyFilters(changes) {
        if (!app)
            return
        const library = app.library
        const author = changes.author !== undefined ? changes.author : library.filterAuthor
        const dateField = changes.dateField !== undefined ? changes.dateField : library.dateField
        let from = changes.from !== undefined ? changes.from : library.dateFrom
        let to = changes.to !== undefined ? changes.to : library.dateTo
        if (from.length > 0 && to.length > 0 && from > to) {
            if (changes.from !== undefined)
                to = from
            else
                from = to
        }
        library.setAdvancedFilters(author, dateField, from, to)
    }

    property string transientNotice: ""
    // The gallery has one status line. The library (scans, selection notes) and file
    // management (moves to the Recycle Bin) both report there; the one whose text
    // changed last is shown, so an old result never hides what is happening now.
    property string statusSource: ""
    property string seenLibraryStatus: ""
    property string seenManagementStatus: ""

    Connections {
        target: window.app ? window.app.library : null
        function onFiltersRestored(query, kind, order) {
            searchDelay.stop()
            search.clearText()
            search.text = query
            mediaFilter.currentIndex = ["all", "photo", "video", "animated_gif"].indexOf(kind)
            orderChoice.currentIndex = ["saved", "posted", "posted_oldest", "liked"].indexOf(order)
        }
        function onChanged() {
            const text = window.app.library.status
            if (text === window.seenLibraryStatus)
                return
            window.seenLibraryStatus = text
            if (text.length > 0) {
                window.statusSource = "library"
                window.seenManagementStatus = ""
                if (window.transientNotice.length > 0) {
                    window.transientNotice = ""
                    noticeTimer.stop()
                }
                if (previewDialog.visible && previewDialog.noticeKey === previewDialog.openedKey
                        && previewDialog.openedKey.length > 0
                        && (text.indexOf("못했습니다") >= 0 || text.indexOf("없습니다") >= 0
                            || text.indexOf("않습니다") >= 0 || text.indexOf("중단") >= 0
                            || text.indexOf("끝난 뒤") >= 0))
                    previewDialog.notice = text
            }
        }
    }
    Connections {
        target: window.app ? window.app.management : null
        function onChanged() {
            const text = window.app.management.error || window.app.management.status
            if (text === window.seenManagementStatus)
                return
            window.seenManagementStatus = text
            if (text.length > 0) {
                window.statusSource = "management"
                window.seenLibraryStatus = ""
                if (window.transientNotice.length > 0) {
                    window.transientNotice = ""
                    noticeTimer.stop()
                }
            }
            // A move asked for in the preview and refused while that photo is open: say why there too.
            if (previewDialog.visible && window.app.management.error.length > 0
                    && previewDialog.noticeKey.length > 0 && previewDialog.noticeKey === previewDialog.openedKey)
                previewDialog.notice = window.app.management.error
        }
    }

    // The unsaved media, shown like the gallery (screen 2). Without a view, the first list that has something.
    function openUnsaved(view) {
        if (!app)
            return
        const records = app.records
        let chosen = view
        if (!chosen)
            chosen = records.unsavedCount > 0 ? "unsaved" : records.missingCount > 0 ? "missing"
                : records.excludedCount > 0 ? "excluded" : "unsaved"
        records.setUnsavedView(chosen)
        currentScreen = 2
    }

    function flashNotice(text) {
        transientNotice = text
        noticeTimer.restart()
    }

    // The photo open in the preview to the Recycle Bin. A '비슷함' photo of the duplicate view is
    // shown beside the photo its group keeps first, and goes alone.
    function recycleOpened() {
        if (!app || !app.library.selectedKey)
            return
        if (previewDialog.visible)
            previewDialog.noticeKey = app.library.selectedKey
        if (app.library.selectedAlike)
            app.management.prepareAlikeDelete(app.library.selectedKey)
        else
            app.management.prepareDelete([app.library.selectedKey])
    }

    Timer {
        id: noticeTimer
        interval: 3500
        onTriggered: window.transientNotice = ""
    }

    function requestMore() {
        if (currentScreen === 1 && gallery.contentY - gallery.originY + gallery.height + gallery.cellHeight * 2 >= gallery.contentHeight)
            galleryModel.loadMore()
    }

    function sampleVisible() {
        let visible = 0
        let ready = 0
        for (let child of gallery.contentItem.children) {
            if (child.objectName === "galleryTile" && child.activeTile && child.y + child.height > gallery.contentY && child.y < gallery.contentY + gallery.height) {
                visible++
                if (child.imageReady)
                    ready++
            }
        }
        visibleTiles = visible
        readyTiles = ready
    }

    header: ToolBar {
        id: titleBar
        objectName: "titleBar"
        height: Theme.titleBarHeight
        MouseArea {
            objectName: "titleBarDrag"
            anchors.fill: parent
            property real pressX: 0
            property real pressY: 0
            property bool dragStarted: false
            onPressed: mouse => {
                dragStarted = false
                if (mouse.button === Qt.LeftButton) {
                    pressX = mouse.x
                    pressY = mouse.y
                }
            }
            onPositionChanged: mouse => {
                if (pressed && !dragStarted && (mouse.buttons & Qt.LeftButton)) {
                    if (Math.abs(mouse.x - pressX) >= 4 || Math.abs(mouse.y - pressY) >= 4) {
                        dragStarted = true
                        window.startSystemMove()
                    }
                }
            }
            onReleased: dragStarted = false
            onCanceled: dragStarted = false
            onDoubleClicked: mouse => {
                if (mouse.button === Qt.LeftButton) {
                    dragStarted = false
                    window.toggleMaximized()
                }
            }
        }
        background: Rectangle {
            color: Theme.window
            Rectangle {
                width: window.sideWidth
                height: parent.height
                color: Theme.sidebar
            }
        }
        Row {
            anchors.left: parent.left
            anchors.leftMargin: window.sideCompact ? (window.sideWidth - titleBrandMark.width) / 2 : 24
            anchors.verticalCenter: parent.verticalCenter
            spacing: Theme.gapSmall
            Label {
                id: titleBrandMark
                objectName: "titleBrandMark"
                text: "\uEB52"
                font.family: Theme.iconFamily
                font.pixelSize: Theme.fontTitle
                color: Theme.dark ? Theme.accentText : Theme.accent
                height: Theme.controlHeight
                verticalAlignment: Text.AlignVCenter
            }
            Label {
                text: "LuvBox"
                color: Theme.text
                font.pixelSize: Theme.fontTitle
                font.bold: true
                height: Theme.controlHeight
                verticalAlignment: Text.AlignVCenter
                visible: !window.sideCompact
            }
        }
        Row {
            anchors.left: parent.left
            anchors.leftMargin: window.sideWidth + window.pageInset
            anchors.verticalCenter: parent.verticalCenter
            visible: window.currentScreen !== 1
            spacing: Theme.gapSmall
            FlatButton {
                id: pageBack
                objectName: "workspaceBack"
                visible: !!window.activePage
                enabled: !window.modalOpen
                glyph: "\uE72B"
                tone: "ghost"
                leftPadding: 10
                rightPadding: 10
                Accessible.name: "뒤로"
                tip: "뒤로 (Alt+←)"
                onClicked: window.goBack()
                Keys.forwardTo: window.activePage ? [window.activePage] : []
            }
            Label {
                anchors.verticalCenter: parent.verticalCenter
                text: window.activePage ? window.activePage.title
                    : (["저장", "", "저장 못 한 미디어", "폴더 정리"][window.currentScreen] || "")
                width: Math.min(implicitWidth, themeSwitch.x - parent.x - x - Theme.gapSmall)
                elide: Text.ElideRight
                font.pixelSize: window.narrowScreen ? Theme.fontHeading : Theme.fontTitle
                font.bold: true
                color: Theme.text
            }
        }
        FlatField {
            id: search
            objectName: "searchBox"
            placeholderText: width > 310 ? "원문, 작성자, 파일명 검색" : "원문 검색"
            visible: window.currentScreen === 1
            anchors.left: parent.left
            anchors.leftMargin: window.sideWidth + window.pageInset
            anchors.verticalCenter: parent.verticalCenter
            // A stretch of empty title bar is always available for moving a narrow window.
            width: Math.max(110, Math.min(580, themeSwitch.x - window.sideWidth - window.pageInset - 64))
            leftPadding: 44
            maximumLength: 500
            background: Rectangle {
                color: Theme.field
                radius: Theme.radiusControl
                border.width: search.activeFocus ? 2 : search.hovered ? 1 : 0
                border.color: search.activeFocus ? Theme.focus : Theme.lineStrong
            }
            Label {
                anchors.left: parent.left
                anchors.leftMargin: 14
                anchors.verticalCenter: parent.verticalCenter
                text: "\uE721"
                font.family: Theme.iconFamily
                font.pixelSize: Theme.fontHeading
                color: Theme.textMuted
            }
            Label {
                anchors.right: parent.right
                anchors.rightMargin: 14
                anchors.verticalCenter: parent.verticalCenter
                text: "Ctrl + F"
                visible: !search.displayText.length && !search.activeFocus && search.width > 350
                color: Theme.textMuted
                font.pixelSize: Theme.fontCaption
            }
            Accessible.name: "미디어 검색"
            selectByMouse: true
            rightPadding: clearSearchButton.visible ? 36 : 14
            onTextEdited: {
                window.stopWheel()
                searchDelay.restart()
            }
            onPreeditTextChanged: {
                // A syllable being composed changes what is searched for as well.
                if (activeFocus)
                    searchDelay.restart()
            }
            onAccepted: {
                window.stopWheel()
                searchDelay.stop()
                if (window.app)
                    window.app.library.search(displayText)
                else
                    window.galleryModel.search(displayText)
            }
            Keys.onEscapePressed: event => {
                if (displayText.length > 0) {
                    clearText()
                    window.stopWheel()
                    searchDelay.stop()
                    if (window.app)
                        window.app.library.search("")
                    else
                        window.galleryModel.search("")
                    event.accepted = true
                } else {
                    gallery.forceActiveFocus()
                    event.accepted = true
                }
            }
            ToolButton {
                id: clearSearchButton
                objectName: "searchClearButton"
                anchors.right: parent.right
                anchors.rightMargin: 6
                anchors.verticalCenter: parent.verticalCenter
                width: 24
                height: 24
                visible: search.displayText.length > 0
                focusPolicy: Qt.NoFocus
                Accessible.name: "검색어 지우기"
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                contentItem: Text {
                    text: "×"
                    font.pixelSize: Theme.fontSection
                    font.bold: true
                    color: clearSearchButton.hovered ? Theme.text : Theme.textMuted
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: Theme.radiusCard
                    color: clearSearchButton.hovered ? Theme.raisedHover : "transparent"
                }
                onClicked: {
                    search.clearText()
                    window.stopWheel()
                    searchDelay.stop()
                    if (window.app)
                        window.app.library.search("")
                    else
                        window.galleryModel.search("")
                    search.forceActiveFocus()
                }
            }
        }
        IconAction {
            id: themeSwitch
            objectName: "themeToggle"
            anchors.right: parent.right
            anchors.rightMargin: 158
            anchors.verticalCenter: parent.verticalCenter
            glyph: Theme.dark ? "\uE706" : "\uE708"
            text: Theme.dark ? "밝은 테마로 변경" : "어두운 테마로 변경"
            enabled: !!window.app && !window.app.closing
            onClicked: window.app.setPreference("dark_mode", !Theme.dark)
            onGlyphChanged: if (visible && window.active) spin.restart()
            NumberAnimation {
                id: spin
                target: themeSwitch.contentItem
                property: "rotation"
                from: Theme.dark ? -45 : 45
                to: 0
                duration: 180
                easing.type: Easing.OutCubic
            }
        }
    }

    Binding {
        target: Theme
        property: "useDark"
        value: !!(window.app && window.app.preferences.dark_mode)
    }
    readonly property bool sideCompact: width < 1000
    readonly property bool narrowScreen: width < 512
    readonly property int sideWidth: narrowScreen ? 52 : sideCompact ? 64 : width >= 1240 ? 232 : 196
    readonly property int pageInset: narrowScreen ? Theme.gapSmall : sideCompact ? Theme.gap : width >= 1240 ? Theme.pageMargin + 6 : Theme.gapLarge
    readonly property bool smallScreen: height < 660

    function showLibrary() {
        currentScreen = 1
        if (app && app.library.filterDuplicateOnly)
            app.library.setDuplicateOnly(false)
    }
    component Destination: NavItem {
        compact: window.sideCompact
        narrow: window.sideWidth < 216
        implicitHeight: window.smallScreen ? Theme.controlHeight : Theme.inputHeight + 2
        enabled: !!window.app && !window.app.closing
    }
    Rectangle {
        id: navigation
        objectName: "navigation"
        width: window.sideWidth
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        color: Theme.sidebar
        ColumnLayout {
            anchors.fill: parent
            anchors.leftMargin: window.narrowScreen ? Theme.gapTiny : window.sideCompact ? Theme.gapSmall : Theme.gapLarge
            anchors.rightMargin: anchors.leftMargin
            anchors.topMargin: window.smallScreen ? Theme.gapTiny : Theme.gapSection
            anchors.bottomMargin: window.smallScreen ? Theme.gapTiny : Theme.gapSection
            spacing: window.smallScreen ? 2 : Theme.gapTiny
            Destination {
                objectName: "navSave"
                text: "저장"
                glyph: "\uE896"
                checked: window.currentScreen === 0
                onClicked: window.currentScreen = 0
            }
            Destination {
                objectName: "navGallery"
                text: "갤러리"
                glyph: "\uEB9F"
                checked: window.currentScreen === 1 && !window.duplicateMode
                onClicked: window.showLibrary()
            }
            Destination {
                objectName: "navLocalFolder"
                text: "폴더 정리"
                glyph: "\uE8B7"
                checked: window.currentScreen === 3
                onClicked: window.currentScreen = 3
            }
            Rectangle {
                Layout.topMargin: window.smallScreen ? Theme.gapTiny : Theme.gapSection
                Layout.bottomMargin: window.smallScreen ? Theme.gapTiny : Theme.gapLarge
                Layout.leftMargin: Theme.gapSmall
                Layout.rightMargin: Theme.gapSmall
                Layout.fillWidth: true
                implicitHeight: 1
                color: Theme.line
            }
            Label {
                visible: !window.sideCompact && !window.smallScreen
                Layout.leftMargin: 14
                Layout.bottomMargin: Theme.gapSmall
                text: "모아보기"
                color: Theme.textMuted
                font.bold: true
                font.pixelSize: Theme.fontSmall
            }
            Destination {
                id: duplicateFilterButton
                objectName: "galleryDuplicateFilter"
                text: "중복 사진"
                glyph: "\uE8C8"
                badge: window.app && window.app.library.duplicateCount > 0 ? window.app.library.duplicateCount.toLocaleString() : ""
                checked: window.currentScreen === 1 && window.duplicateMode
                tip: checked ? "중복 사진 보기 끝내기 (D)" : "중복 사진 보기 및 정리 (D)"
                onClicked: {
                    const here = window.currentScreen === 1
                    window.app.library.setDuplicateOnly(!here || !window.duplicateMode)
                    window.currentScreen = 1
                }
            }
            Destination {
                objectName: "galleryUnsavedButton"
                glyph: "\uE7BA"
                readonly property int attention: window.app ? window.app.records.attentionCount : 0
                badge: attention > 0 ? attention.toLocaleString() : ""
                text: "저장 못 한 미디어"
                checked: window.currentScreen === 2
                tip: "저장 실패 · 없어진 파일 · 직접 제외"
                onClicked: window.openUnsaved("")
            }
            Destination {
                objectName: "gallerySavedSearches"
                text: "내 검색"
                glyph: "\uE8A4"
                tip: "현재 조건을 저장하거나 이전 검색을 다시 엽니다."
                checked: window.activePage === savedSearchDialog
                onClicked: {
                    searchDelay.stop()
                    window.app.library.search(search.displayText)
                    savedSearchDialog.open()
                }
            }
            Item { Layout.fillHeight: true }
            Destination {
                objectName: "galleryStatisticsButton"
                glyph: "\uE9D2"
                text: "통계"
                tip: "저장한 미디어와 작성자 요약 (S)"
                checked: window.activePage === statisticsDialog
                onClicked: statisticsDialog.open()
            }
            Destination {
                objectName: "shortcutHelpButton"
                text: "단축키"
                glyph: "\uE765"
                tip: "단축키 보기 (F1)"
                checked: window.activePage === shortcutHelp
                onClicked: shortcutHelp.open()
            }
            Destination {
                objectName: "settingsButton"
                glyph: "\uE713"
                text: "설정"
                checked: window.activePage === preferencesDialog || window.activePage === scheduleDialog
                    || window.activePage === runHistoryDialog || window.pageTrail.includes(preferencesDialog)
                onClicked: preferencesDialog.open()
            }
        }
    }
    PhotoMenu {
        id: photoMenu
        objectName: "galleryPhotoMenu"
        library: window.app ? window.app.library : null
        onPreviewRequested: previewDialog.open()
    }

    // Caption controls remain above modal popups, just as native Windows buttons do.
    Row {
        id: captionButtons
        readonly property bool flush: window.visibility === Window.Maximized || window.visibility === Window.FullScreen
        parent: Overlay.overlay
        z: 1000002
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.topMargin: flush ? 0 : (Theme.titleBarHeight - Theme.controlHeight) / 2
        anchors.rightMargin: flush ? 0 : 6
        WindowButton {
            id: minimizeButton
            objectName: "windowMinimizeButton"
            atEdge: captionButtons.flush
            windowAction: "minimize"
            onClicked: window.showMinimized()
        }
        WindowButton {
            id: maximizeButton
            objectName: "windowMaximizeButton"
            atEdge: captionButtons.flush
            systemHover: window.systemMaxHover
            windowAction: window.visibility === Window.Maximized || window.visibility === Window.FullScreen ? "restore" : "maximize"
            onClicked: window.toggleMaximized()
        }
        WindowButton {
            id: closeButton
            objectName: "windowCloseButton"
            atEdge: captionButtons.flush
            windowAction: "close"
            onClicked: window.close()
        }
    }
    Rectangle {
        objectName: "windowHairline"
        parent: Overlay.overlay
        z: 1000001
        anchors.fill: parent
        visible: !window.nativeFrame && window.visibility === Window.Windowed
        color: "transparent"
        border.width: 1
        border.color: Theme.lineStrong
    }
    WindowResize {
        parent: Overlay.overlay
        visible: !window.systemCaption && window.visibility === Window.Windowed
        z: 1000003
        anchors.fill: parent
        targetWindow: window
    }
    Item {
        id: popupHost
        parent: Overlay.overlay
        y: Theme.titleBarHeight
        width: parent.width
        height: Math.max(0, parent.height - y)
    }

    UpdateNotice {
        id: updateNotice
        parent: popupHost
        app: window.app
        canPresent: window.windowShown && !!window.app && !window.app.closing
            && !window.otherModalOpen && !window.menuOpen && !connectionDialog.connectingActive
            && !window.listOpen && !preferencesDialog.editingLimit && !duplicateHelp.showing
            && (!localFolderLoader.item || !localFolderLoader.item.helpOpen)
        onRestartRequested: if (window.app && window.app.prepareRestart()) window.app.requestClose()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: window.sideWidth + window.pageInset
        anchors.rightMargin: window.pageInset
        anchors.topMargin: window.currentScreen === 1 && !window.smallScreen ? Theme.gapSection : Theme.gapLarge
        anchors.bottomMargin: Theme.gapLarge
        spacing: Theme.gap

        Label {
            visible: !window.app
            text: "생성한 사진으로 화면을 확인합니다. 실제 계정·저장 폴더는 연결하지 않습니다."
            color: Theme.textMuted
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        StackLayout {
            id: pages
            currentIndex: window.currentScreen
            Layout.fillWidth: true
            Layout.fillHeight: true

            FocusScrollView {
                id: saveScroll
                objectName: "saveScroll"
                onContentHeightChanged: Qt.callLater(window.fitSaveWindow)
                clip: true
                contentWidth: availableWidth
                contentHeight: saveForm.implicitHeight + 16
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical.policy: contentHeight > height + 2 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                ColumnLayout {
                    id: saveForm
                    onImplicitHeightChanged: Qt.callLater(window.fitSaveWindow)
                    // Expanding for saved details must not switch to taller controls and grow a second time.
                    readonly property bool compact: (window.visibility === Window.Windowed
                        ? window.ownHeight() : window.height) < 660
                    readonly property int inner: compact ? Theme.gap : Theme.cardPadding
                    // The accounts and the schedule stand beside the save itself when both fit.
                    readonly property bool sideBySide: saveScroll.availableWidth >= 900
                    // Where the form may scroll the bar has its own lane, whether it shows or not.
                    readonly property int room: Math.max(1, saveScroll.availableWidth
                        - (compact || (window.app && window.app.download.detailsEnabled) ? 14 : 0))
                    width: Math.min(room, 1680)
                    height: implicitHeight
                    x: Math.round((room - width) / 2)
                    y: 4
                    spacing: compact ? Theme.gap : Theme.gapLarge
                    GridLayout {
                        readonly property bool narrow: width < 520
                        id: saveHeading
                        columns: 3
                        rowSpacing: Theme.gapTiny
                        Layout.fillWidth: true
                        Layout.topMargin: saveForm.compact ? 0 : Theme.gapSmall
                        columnSpacing: Theme.gapSmall
                        Label {
                            text: "미디어 저장"
                            Layout.column: 0
                            Layout.row: 0
                            Layout.fillWidth: true
                            font.pixelSize: saveForm.compact ? Theme.fontHeading : Theme.fontTitle
                            font.bold: true
                        }
                        Label {
                            objectName: "savePlanSummary"
                            Layout.column: 0
                            Layout.row: 1
                            Layout.columnSpan: saveHeading.narrow ? 3 : 1
                            Layout.fillWidth: true
                            font.pixelSize: Theme.fontSmall
                            wrapMode: Text.WordWrap
                            color: Theme.textMuted
                            text: preferencesDialog.saveSummary
                        }
                        FlatButton {
                            objectName: "saveResultsButton"
                            Layout.column: 1
                            Layout.row: 0
                            Layout.rowSpan: saveHeading.narrow ? 1 : 2
                            compact: saveHeading.narrow
                            text: "저장 결과"
                            tone: "chip"
                            tip: "최근 저장 결과를 보고 남은 항목을 이어서 받습니다."
                            enabled: !!window.app && !window.app.closing
                            onClicked: window.app.records.openResults("")
                        }
                        FlatButton {
                            objectName: "saveOptionsButton"
                            Layout.column: 2
                            Layout.row: 0
                            Layout.rowSpan: saveHeading.narrow ? 1 : 2
                            compact: saveHeading.narrow
                            text: "저장 옵션"
                            tone: "chip"
                            tip: "저장할 종류와 폴더 구성, 확인 범위를 바꿉니다."
                            onClicked: window.openPreferences()
                        }
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: saveForm.sideBySide ? 2 : 1
                        columnSpacing: saveForm.spacing
                        rowSpacing: saveForm.spacing
                        Frame {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            Layout.column: 0
                            Layout.row: 0
                            padding: saveForm.inner
                            visible: !!window.app
                            background: Card {}
                            ColumnLayout {
                                width: parent.width
                                spacing: Theme.gapSmall
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.gapSmall
                                    Label {
                                        text: "X 계정"
                                        font.bold: true
                                        Layout.preferredWidth: 64
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme.gapSmall
                                        Label {
                                            Layout.fillWidth: true
                                            visible: !accountChoice.visible && !accountInput.visible
                                            color: Theme.textMuted
                                            wrapMode: Text.WordWrap
                                            text: "연결된 계정이 없습니다"
                                        }
                                        FlatCombo {
                                            id: accountChoice
                                            Layout.fillWidth: true
                                            model: window.app ? window.app.accounts.accounts : []
                                            textRole: "handle"
                                            valueRole: "user_id"
                                            currentIndex: window.accountIndex()
                                            displayText: currentIndex >= 0 ? "@" + currentText : "연결 계정 선택"
                                            visible: count > 0
                                            enabled: window.app && !window.app.busy
                                            onActivated: {
                                                if (window.app)
                                                    window.app.accounts.selectAccount(currentValue)
                                                currentIndex = Qt.binding(function() { return window.accountIndex() })
                                            }
                                            Accessible.name: "연결된 X 계정"
                                        }
                                        FlatField {
                                            id: accountInput
                                            objectName: "saveAccountInput"
                                            Layout.fillWidth: true
                                            visible: !!window.app && !window.app.accounts.identity.handle
                                                && (window.app.accounts.connected || window.app.account.length > 0)
                                            enabled: window.app && !window.app.busy
                                            text: window.app ? window.app.account : ""
                                            placeholderText: "저장할 X 아이디 (@ 없이)"
                                            maximumLength: 16
                                            validator: RegularExpressionValidator { regularExpression: /@?[A-Za-z0-9_]{1,15}/ }
                                            selectByMouse: true
                                            Accessible.name: "저장할 X 아이디"
                                            Keys.onEscapePressed: event => {
                                                text = Qt.binding(function() { return window.app ? window.app.account : "" })
                                                focus = false
                                                event.accepted = true
                                            }
                                            onEditingFinished: {
                                                if (window.app)
                                                    window.app.setAccount(text)
                                                text = Qt.binding(function() { return window.app ? window.app.account : "" })
                                            }
                                            onAccepted: {
                                                if (window.app)
                                                    window.app.setAccount(text)
                                                text = Qt.binding(function() { return window.app ? window.app.account : "" })
                                            }
                                        }
                                    }
                                    FlatButton {
                                        objectName: "saveConnectButton"
                                        text: window.app && window.app.accounts.authenticationState === "reconnect_required" ? "다시 연결" : "X 연결"
                                        tone: window.app && !window.app.accounts.connected ? "primary" : "quiet"
                                        implicitHeight: Theme.inputHeight
                                        enabled: window.app && !window.app.busy
                                        onClicked: connectionDialog.open()
                                    }
                                }
                                Label {
                                    Layout.fillWidth: true
                                    visible: window.app && window.app.accounts.connected
                                    text: window.app ? window.app.accounts.authenticationLabel : ""
                                    font.pixelSize: Theme.fontSmall
                                    color: window.app && window.app.accounts.authenticationState === "reconnect_required"
                                        ? Theme.error : Theme.textFaint
                                    wrapMode: Text.Wrap
                                    textFormat: Text.PlainText
                                }
                                Rectangle {
                                    Layout.fillWidth: true
                                    Layout.topMargin: saveForm.compact ? 0 : Theme.gapSmall
                                    Layout.bottomMargin: Theme.gapTiny
                                    implicitHeight: 1
                                    color: Theme.line
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.gapSmall
                                    Label {
                                        text: "저장 위치"
                                        font.bold: true
                                        Layout.preferredWidth: 64
                                    }
                                    Label {
                                        id: outputFolderLabel
                                        Layout.fillWidth: true
                                        text: window.app && window.app.outputFolder.length > 0
                                            ? window.app.outputFolderDisplay : "저장할 폴더를 선택해 주세요"
                                        color: window.app && window.app.outputFolder.length > 0
                                            ? Theme.text : Theme.textMuted
                                        textFormat: Text.PlainText
                                        elide: Text.ElideMiddle
                                        HoverHandler { id: outputFolderHover }
                                        ToolTip.text: outputFolderLabel.text
                                        ToolTip.delay: 500
                                        ToolTip.visible: outputFolderHover.hovered && outputFolderLabel.truncated
                                    }
                                    FlatButton {
                                        objectName: "saveChooseFolderButton"
                                        text: "폴더 선택"
                                        tone: window.app && window.app.accounts.connected && !window.app.outputFolder.length
                                            ? "primary" : "quiet"
                                        enabled: window.app && !window.app.busy
                                        onClicked: window.chooseSaveFolder()
                                    }
                                    FlatButton {
                                        text: "열기"
                                        tone: "ghost"
                                        enabled: !!(window.app && window.app.outputFolder.length > 0)
                                        onClicked: if (window.app) window.app.openOutputFolder()
                                    }
                                }
                            }
                        }
                        Frame {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 1
                            Layout.column: saveForm.sideBySide ? 1 : 0
                            Layout.row: saveForm.sideBySide ? 0 : 1
                            Layout.rowSpan: saveForm.sideBySide ? 2 : 1
                            visible: !!window.app
                            padding: saveForm.inner
                            background: Card {}
                            ColumnLayout {
                                width: parent.width
                                spacing: saveForm.compact ? Theme.gapSmall : Theme.gap
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.gap
                                    Label {
                                        id: saveStatus
                                        text: window.app ? window.app.status : ""
                                        textFormat: Text.PlainText
                                        font.pixelSize: Theme.fontHeading
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                        color: window.app && window.app.error.length > 0 && text === window.app.error
                                            ? Theme.error : Theme.text
                                    }
                                    FlatSwitch {
                                        objectName: "savedDetailsToggle"
                                        text: "자세히 보기"
                                        checked: window.app ? window.app.preferences.detailed_progress : false
                                        enabled: window.app && !window.app.closing
                                        onToggled: {
                                            if (window.app)
                                                window.app.setPreference("detailed_progress", checked)
                                            checked = Qt.binding(function() {
                                                return window.app ? window.app.preferences.detailed_progress : false
                                            })
                                        }
                                    }
                                }
                                Label {
                                    text: window.app ? window.app.error : ""
                                    textFormat: Text.PlainText
                                    visible: text.length > 0 && text !== saveStatus.text
                                    color: Theme.error
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                FlatButton {
                                    objectName: "repairButton"
                                    text: "기록 복구"
                                    visible: !!(window.app && window.app.download.repairNeeded)
                                    enabled: window.app && !window.app.busy
                                    Accessible.name: "손상된 저장 기록 복구"
                                    onClicked: repairDialog.open()
                                }
                                Item {
                                    id: saveProgress
                                    Layout.fillWidth: true
                                    implicitHeight: 4
                                    clip: true
                                    visible: window.app && window.app.operationBusy && !window.app.management.deleteConfirmationPending && (sliding || amount > 0)
                                    readonly property bool sliding: !!(window.app && window.app.operationBusy &&
                                        (!window.app.download.running || window.app.download.progress < 0))
                                    readonly property real amount: window.app
                                        ? Math.max(0, Math.min(1, window.app.download.progress)) : 0
                                    property real slide: 0
                                    Accessible.role: Accessible.ProgressBar
                                    Accessible.name: "저장 진행"
                                    Rectangle {
                                        anchors.fill: parent
                                        radius: height / 2
                                        color: Theme.line
                                    }
                                    Rectangle {
                                        height: parent.height
                                        radius: height / 2
                                        color: Theme.accent
                                        width: saveProgress.sliding ? parent.width * 0.34 : parent.width * saveProgress.amount
                                        x: saveProgress.sliding ? parent.width * saveProgress.slide : 0
                                    }
                                    NumberAnimation on slide {
                                        running: window.windowShown && saveProgress.visible && saveProgress.sliding
                                        loops: Animation.Infinite
                                        from: -0.34
                                        to: 1
                                        duration: 1100
                                        easing.type: Easing.InOutQuad
                                    }
                                }
                                Label {
                                    objectName: "saveCounters"
                                    Layout.fillWidth: true
                                    text: window.app ? "저장 " + window.app.download.savedCount.toLocaleString() +
                                        "개 · 이미 저장됨 " + window.app.download.skippedCount.toLocaleString() + "개" +
                                        (window.app.download.unsavedCount > 0
                                            ? " · 저장 못 함 " + window.app.download.unsavedCount.toLocaleString() + "개" : "") : ""
                                    color: Theme.textMuted
                                    wrapMode: Text.WordWrap
                                }
                                Label {
                                    text: window.app ? window.app.download.notice : ""
                                    textFormat: Text.PlainText
                                    visible: text.length > 0
                                    color: Theme.notice
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                Label {
                                    objectName: "saveReadinessHint"
                                    Layout.fillWidth: true
                                    text: {
                                        if (!window.app || window.app.operationBusy)
                                            return ""
                                        if (!window.app.accounts.connected)
                                            return "‘X 연결’을 눌러 좋아요를 저장할 X 계정을 선택하세요."
                                        if (!window.app.outputFolder.length)
                                            return "저장할 폴더를 선택해 주세요."
                                        const handle = window.app.accounts.identity.handle
                                        if (!handle && !accountInput.acceptableInput)
                                            return "저장할 X 아이디를 입력해 주세요."
                                        if (handle && window.app.account.toLowerCase() !== handle.toLowerCase())
                                            return "연결된 X 계정을 선택해 주세요."
                                        return ""
                                    }
                                    visible: text.length > 0
                                    color: Theme.textMuted
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WordWrap
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme.gapSmall
                                    FlatButton {
                                        objectName: "saveStartButton"
                                        text: window.app && window.app.accounts.authenticationState === "reconnect_required"
                                            ? "X 계정 다시 연결" : "저장 시작"
                                        tone: window.app && window.app.accounts.connected && window.app.outputFolder.length
                                            ? "primary" : "quiet"
                                        large: true
                                        Layout.fillWidth: true
                                        enabled: window.app && !window.app.busy && window.app.accounts.connected &&
                                            window.app.outputFolder.length > 0 && (window.app.accounts.identity.handle
                                                ? window.app.canStart : accountInput.acceptableInput)
                                        onClicked: {
                                            window.app.setAccount(accountInput.text)
                                            window.app.startSave()
                                        }
                                    }
                                    FlatButton {
                                        objectName: "viewNewMediaButton"
                                        text: "이번에 저장한 미디어 보기"
                                        glyph: "\uEB9F"
                                        visible: !!window.app && window.app.records.hasNewMedia && !window.app.download.running
                                        enabled: !!window.app && !window.app.operationBusy && !window.app.closing
                                        tone: "soft"
                                        large: true
                                        onClicked: if (window.app.viewNewMedia()) window.currentScreen = 1
                                    }
                                    FlatButton {
                                        text: window.app && window.app.download.stopping ? "중단하는 중" : "중단"
                                        large: true
                                        visible: window.app && window.app.download.running
                                        enabled: window.app && !window.app.download.stopping
                                        onClicked: window.app.download.stop()
                                    }
                                }
                                RowLayout {
                                    objectName: "saveUnsavedSummary"
                                    Layout.fillWidth: true
                                    visible: !!window.app && window.app.records.unsavedCount > 0
                                    spacing: Theme.gap
                                    Label {
                                        Layout.fillWidth: true
                                        text: window.app ? "저장하지 못한 미디어 " + window.app.records.unsavedCount.toLocaleString()
                                            + "개가 있습니다." : ""
                                        color: Theme.notice
                                        wrapMode: Text.WordWrap
                                    }
                                    FlatButton {
                                        objectName: "saveUnsavedButton"
                                        // Names what the button does: it opens that list.
                                        text: "보기"
                                        Accessible.name: "저장하지 못한 미디어 보기"
                                        onClicked: window.openUnsaved("unsaved")
                                    }
                                }
                            }
                        }
                        Frame {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.column: 0
                            Layout.row: saveForm.sideBySide ? 1 : 2
                            visible: !!window.app
                            padding: saveForm.inner
                            background: Card {}
                            RowLayout {
                                width: parent.width
                                objectName: "saveScheduleSummary"
                                spacing: Theme.gap
                                Label {
                                    Layout.fillWidth: true
                                    text: !window.app ? "" : window.app.schedule.summary.indexOf("자동 저장") >= 0
                                        ? window.app.schedule.summary : "자동 저장 · " + window.app.schedule.summary
                                    color: window.app && window.app.schedule.registered && !window.app.schedule.current
                                        ? Theme.notice : Theme.textMuted
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WordWrap
                                }
                                FlatButton {
                                    objectName: "saveScheduleButton"
                                    text: "자동 저장 설정"
                                    visible: !!window.app
                                    onClicked: scheduleDialog.open()
                                }
                            }
                        }
                    }
                    SavedDetails {
                        objectName: "savedDetailsPanel"
                        Layout.fillWidth: true
                        app: window.app
                        visible: window.app && window.app.download.detailsEnabled
                    }
                    FlatButton { text: "갤러리 보기"; visible: !window.app; onClicked: window.currentScreen = 1 }
                }
            }

            ColumnLayout {
                spacing: window.smallScreen && window.duplicateMode ? Theme.gapTiny : Theme.gapSmall
                GalleryTools {
                    id: galleryTools
                    objectName: "galleryTools"
                    rowSpacing: parent.spacing
                    RowLayout {
                        id: galleryHeading
                        objectName: "gallerySearchRow"
                        readonly property bool tight: window.width < 640
                        spacing: tight ? Theme.gapTiny : Theme.gapSmall
                        Layout.fillWidth: true
                        Layout.bottomMargin: window.smallScreen ? 0 : Theme.gapSmall
                        Label {
                            text: window.duplicateMode ? "중복 사진" : "갤러리"
                            color: Theme.text
                            font.bold: true
                            font.pixelSize: galleryHeading.width < 690 ? Theme.fontHeading : Theme.fontPage
                        }
                        Label {
                            objectName: "galleryCount"
                            text: window.galleryModel.total.toLocaleString(Qt.locale(), "f", 0) + "개"
                            Layout.fillWidth: true
                            Layout.maximumWidth: Math.min(Math.ceil(implicitWidth) + 1, window.width < 750 ? 96 : 170)
                            ToolTip.visible: truncated && countHover.hovered
                            ToolTip.text: text
                            HoverHandler { id: countHover }
                            color: Theme.textMuted
                            font.pixelSize: Theme.fontBody
                            Layout.minimumWidth: 0
                            elide: Text.ElideRight
                        }
                        Item {
                            objectName: "galleryBusy"
                            implicitWidth: 20
                            implicitHeight: 20
                            visible: window.galleryModel.busy
                            BusyIndicator {
                                anchors.centerIn: parent
                                running: window.windowShown && window.galleryModel.busy
                                implicitWidth: 20
                                implicitHeight: 20
                            }
                        }
                        Item { Layout.fillWidth: true }
                        FlatCombo {
                            id: orderChoice
                            glyph: window.width >= 840 ? "\uE8CB" : ""
                            objectName: "galleryOrderChoice"
                            visible: !!window.app && !window.duplicateMode
                            label: ""
                            model: ["최근 저장", "최신 게시물", "오래된 게시물", "좋아요순"]
                            enabled: !window.duplicateMode
                            chip: true
                            leftPadding: galleryHeading.tight ? 8 : 14
                            implicitWidth: galleryHeading.tight ? 108 : galleryHeading.width < 700 ? 118 : 146
                            focusPolicy: Qt.TabFocus
                            escapeFocus: gallery
                            Accessible.name: "미디어 정렬"
                            onActivated: window.app.library.setFilters(
                                ["all", "photo", "video", "animated_gif"][mediaFilter.currentIndex],
                                ["saved", "posted", "posted_oldest", "liked"][currentIndex], window.app.library.filterAuthor)
                        }
                        FlatCombo {
                            id: thumbSizeChoice
                            glyph: window.width >= 840 ? "\uE80A" : ""
                            objectName: "thumbSizeChoice"
                            label: ""
                            displayText: "보기"
                            chip: true
                            minimumPopupWidth: 132
                            model: ["작게", "보통", "크게"]
                            currentIndex: window.densityChoice
                            leftPadding: galleryHeading.tight ? 8 : 14
                            implicitWidth: galleryHeading.tight ? 68 : glyph ? 96 : 84
                            focusPolicy: Qt.TabFocus
                            escapeFocus: window.duplicateMode ? duplicateReview : gallery
                            Accessible.name: "목록의 미디어 크기"
                            onActivated: {
                                window.setDensity(currentIndex)
                                if (window.app)
                                    window.app.setPreference("gallery_density", window.densityChoice)
                                currentIndex = Qt.binding(function() { return window.densityChoice })
                            }
                        }
                        IconAction {
                            id: refreshButton
                            objectName: "galleryRefresh"
                            readonly property bool fresh: !!window.app && window.app.galleryChanged
                            readonly property bool lit: fresh
                            visible: !!window.app
                            glyph: "\uE72C"
                            text: fresh ? "새 미디어 보기" : "새로고침"
                            tip: fresh ? "새로 저장한 미디어를 목록에 넣기 (F5)" : "목록 다시 읽기 (F5)"
                            onClicked: window.app.refreshGallery()
                            Rectangle {
                                width: 8
                                height: width
                                anchors.right: parent.right
                                anchors.top: parent.top
                                radius: height / 2
                                color: Theme.focus
                                visible: refreshButton.fresh
                            }
                        }
                        FlatButton {
                            id: selectionToggle
                            glyph: window.width >= 840 ? "\uE762" : ""
                            objectName: "gallerySelectionToggle"
                            focusPolicy: Qt.TabFocus
                            leftPadding: galleryHeading.tight ? 8 : 12
                            rightPadding: leftPadding
                            readonly property bool choosing: !!window.app && window.app.library.selectionMode
                            tone: choosing ? "chip" : "quiet"
                            chosen: choosing
                            text: window.width < 750 ? (choosing ? "선택 끝" : "선택")
                                : choosing ? "선택 끝내기" : "여러 개 선택"
                            Accessible.name: choosing ? "선택 끝내기" : "여러 개 선택"
                            enabled: !!window.app
                            tip: choosing ? "여러 개 선택 끝내기 (Esc)" : "여러 항목을 골라 한 번에 정리하기"
                            onClicked: window.app.library.setSelectionMode(!window.app.library.selectionMode)
                        }
                    }

                    Item {
                        objectName: "galleryFilterRow"
                        Layout.fillWidth: true
                        visible: !!window.app
                        implicitHeight: Math.max(filterBar.height, previewButton.visible ? previewButton.height : 0)
                        WrapRow {
                            id: filterBar
                            objectName: "galleryFilterBar"
                            width: parent.width
                            firstRowInset: previewButton.visible ? previewButton.width + spacing : 0
                            FlatCombo {
                                id: mediaFilter
                                objectName: "galleryMediaFilter"
                                visible: window.sideCompact && !window.duplicateMode
                                label: "종류"
                                model: ["전체", "사진", "영상", "GIF"]
                                enabled: !window.duplicateMode
                                width: 116
                                implicitHeight: Theme.controlHeight
                                focusPolicy: Qt.TabFocus
                                escapeFocus: gallery
                                Accessible.name: "미디어 종류"
                                onActivated: window.app.library.setFilters(
                                    ["all", "photo", "video", "animated_gif"][currentIndex],
                                    ["saved", "posted", "posted_oldest", "liked"][orderChoice.currentIndex], window.app.library.filterAuthor)
                            }
                            Row {
                                id: kindTabs
                                spacing: Theme.gapSmall
                                visible: !window.sideCompact && !window.duplicateMode
                                Repeater {
                                    model: mediaFilter.model
                                    FlatButton {
                                        required property int index
                                        required property string modelData
                                        objectName: "galleryType" + index
                                        understated: true
                                        text: modelData
                                        focusPolicy: Qt.TabFocus
                                        chosen: mediaFilter.currentIndex === index
                                        leftPadding: 12
                                        rightPadding: 12
                                        tone: "chip"
                                        font.bold: chosen
                                        onClicked: {
                                            mediaFilter.currentIndex = index
                                            mediaFilter.activated(index)
                                        }
                                    }
                                }
                            }
                            Rectangle {
                                width: 1
                                height: Theme.fontSection
                                color: Theme.line
                                visible: !window.duplicateMode
                            }
                            FilterChipCombo {
                                id: authorFilter
                                objectName: "galleryAuthorFilter"
                                chosen: applied.length > 0
                                maxChipWidth: Math.max(96, Math.min(220, filterBar.width - filterBar.firstRowInset - 220))
                                minimumPopupWidth: 280
                                // The closed chip names the author; the count belongs to the list.
                                displayText: currentIndex > 0 && model[currentIndex] ? "@" + model[currentIndex].value : "작성자"
                                Accessible.name: "작성자 선택"
                                escapeFocus: window.duplicateMode ? duplicateReview : gallery
                                textRole: "label"
                                valueRole: "value"
                                readonly property string applied: window.app ? window.app.library.filterAuthor : ""
                                readonly property var authorRows: {
                                    if (!window.app)
                                        return []
                                    const rows = window.app.library.authors
                                    return rows ? rows : []
                                }
                                // "미디어 N개" is the author's number of saved photos, videos and GIFs
                                // in the library, whatever filters are active.
                                model: {
                                    const items = [{ label: "작성자 전체", value: "" }]
                                    let found = !authorFilter.applied.length
                                    for (let i = 0; i < authorRows.length; i++) {
                                        const row = authorRows[i]
                                        const handle = row && row.author ? String(row.author) : ""
                                        if (!handle.length)
                                            continue
                                        if (handle.toLowerCase() === authorFilter.applied.toLowerCase())
                                            found = true
                                        const count = row.count !== undefined ? Number(row.count).toLocaleString() : "0"
                                        items.push({ label: "@" + handle + " · 미디어 " + count + "개", value: handle })
                                    }
                                    if (!found)
                                        items.push({ label: "@" + authorFilter.applied, value: authorFilter.applied })
                                    return items
                                }
                                function authorIndex() {
                                    const wanted = authorFilter.applied.toLowerCase()
                                    for (let i = 1; i < model.length; i++) {
                                        if (String(model[i].value).toLowerCase() === wanted)
                                            return i
                                    }
                                    return 0
                                }
                                currentIndex: authorIndex()
                                onActivated: index => {
                                    window.applyFilters({ author: index > 0 && model[index] ? model[index].value : "" })
                                    currentIndex = Qt.binding(function() { return authorFilter.authorIndex() })
                                }
                            }
                            // An applied date stays highlighted even when the fields are folded.
                            FlatButton {
                                id: filterToggle
                                understated: true
                                objectName: "galleryFilterToggle"
                                focusPolicy: Qt.TabFocus
                                tone: "chip"
                                width: implicitWidth
                                checkable: true
                                checkLights: false
                                chosen: !!window.app && (window.app.library.dateFrom.length > 0 || window.app.library.dateTo.length > 0)
                                dropdown: true
                                dropdownOpen: checked
                                text: "날짜"
                                Accessible.name: "날짜 필터"
                                tip: checked ? "날짜 범위 접기" : "게시일이나 저장일로 좁히기"
                                onClicked: if (!checked) datePickerPopup.close()
                            }
                            // Only the filter bar wraps. Keep both endpoints and the reset
                            // together even when they need a second row.
                            Row {
                                id: dateActions
                                readonly property bool tight: filterBar.width < 520
                                spacing: tight ? Theme.gapTiny : Theme.gapSmall
                                Row {
                                    objectName: "galleryDateRange"
                                    visible: filterToggle.checked
                                    spacing: dateActions.tight ? Theme.gapTiny : 6
                                    FlatCombo {
                                        id: dateFieldChoice
                                        objectName: "galleryDateField"
                                        model: ["게시일", "저장일"]
                                        currentIndex: window.app && window.app.library.dateField === "saved" ? 1 : 0
                                        implicitHeight: Theme.controlHeight
                                        implicitWidth: dateActions.tight ? 84 : 96
                                        leftPadding: dateActions.tight ? 8 : 14
                                        focusPolicy: Qt.TabFocus
                                        escapeFocus: window.duplicateMode ? duplicateReview : gallery
                                        Accessible.name: "날짜 필터 기준"
                                        onActivated: index => {
                                            window.applyFilters({ dateField: index === 1 ? "saved" : "posted" })
                                            currentIndex = Qt.binding(function() {
                                                return window.app && window.app.library.dateField === "saved" ? 1 : 0
                                            })
                                        }
                                    }
                                    DateField {
                                        id: dateFromFilter
                                        objectName: "galleryDateFrom"
                                        text: window.app ? window.app.library.dateFrom : ""
                                        placeholder: "시작 날짜"
                                        accessibleLabel: "시작 날짜"
                                        pickerOpen: datePickerPopup.visible && datePickerPopup.targetField === dateFromFilter
                                        width: dateActions.tight ? 118 : 136
                                        height: Theme.controlHeight
                                        onPickRequested: datePickerPopup.openFor(dateFromFilter)
                                        onCleared: {
                                            if (datePickerPopup.targetField === dateFromFilter)
                                                datePickerPopup.close()
                                            window.applyFilters({ from: "" })
                                        }
                                    }
                                    Label {
                                        objectName: "galleryDateSeparator"
                                        width: dateActions.tight ? 12 : 16
                                        height: Theme.controlHeight
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                        text: "~"
                                        color: Theme.textMuted
                                    }
                                    DateField {
                                        id: dateToFilter
                                        objectName: "galleryDateTo"
                                        text: window.app ? window.app.library.dateTo : ""
                                        placeholder: "종료 날짜"
                                        accessibleLabel: "종료 날짜"
                                        pickerOpen: datePickerPopup.visible && datePickerPopup.targetField === dateToFilter
                                        width: dateFromFilter.width
                                        height: Theme.controlHeight
                                        onPickRequested: datePickerPopup.openFor(dateToFilter)
                                        onCleared: {
                                            if (datePickerPopup.targetField === dateToFilter)
                                                datePickerPopup.close()
                                            window.applyFilters({ to: "" })
                                        }
                                    }
                                }
                                // Shown only while there is something to clear.
                                FlatButton {
                                    id: filterReset
                                    objectName: "galleryFilterReset"
                                    focusPolicy: Qt.TabFocus
                                    tone: "ghost"
                                    width: implicitWidth
                                    leftPadding: dateActions.tight ? 4 : 10
                                    rightPadding: leftPadding
                                    text: dateActions.tight ? "초기화" : "× 필터 지우기"
                                    tip: dateActions.tight ? "필터 지우기" : ""
                                    Accessible.name: "필터 초기화"
                                    visible: !!window.app && (search.displayText.length > 0 || mediaFilter.currentIndex > 0
                                        || orderChoice.currentIndex > 0 || window.app.library.filterDuplicateOnly
                                        || !!window.app.library.filterAuthor || !!window.app.library.dateFrom || !!window.app.library.dateTo)
                                    onClicked: {
                                        searchDelay.stop()
                                        datePickerPopup.close()
                                        search.clearText()
                                        mediaFilter.currentIndex = orderChoice.currentIndex = 0
                                        window.app.library.clearResultFilters()
                                    }
                                }
                            }
                        }
                        FlatButton {
                            id: previewButton
                            objectName: "galleryOpenPreview"
                            leftPadding: window.sideCompact ? Theme.gapSmall : Theme.gapLarge
                            focusPolicy: Qt.TabFocus
                            anchors.right: parent.right
                            text: "미리보기"
                            visible: gallery.currentIndex >= 0 && !window.duplicateMode
                            tip: "선택한 미디어 크게 보기 (Enter)"
                            onClicked: previewDialog.open()
                        }
                    }
                    Rectangle {
                        Layout.topMargin: Theme.gapTiny
                        Layout.bottomMargin: Theme.gapTiny
                        Layout.fillWidth: true
                        color: Theme.line
                        implicitHeight: 1
                    }
                    // One status line: how many, which filters, and whatever last had something to say.
                    RowLayout {
                        id: statusLine
                        objectName: "galleryStatusLine"
                        Layout.fillWidth: true
                        Layout.minimumHeight: window.smallScreen ? 20 : 28
                        visible: loadFailed || showManagement || showWork || activeFilters.text.length > 0
                            || !!(window.app && (window.app.library.copiesLocked || window.app.library.showingResult))
                        spacing: Theme.gapSmall
                        readonly property bool loadFailed: window.galleryModel.error.length > 0
                        readonly property string managementText: window.transientNotice
                            || (window.app ? (window.app.management.error || window.app.management.status) : "")
                        readonly property string workText: window.app ? window.app.library.status : ""
                        // A notice flashes over anything; otherwise the source that changed last speaks.
                        readonly property bool showManagement: !loadFailed && managementText.length > 0
                            && (window.transientNotice.length > 0 || workText.length === 0 || window.statusSource === "management")
                        readonly property bool showWork: !loadFailed && workText.length > 0 && !showManagement
                        FlatButton {
                            objectName: "galleryEndResult"
                            visible: !!window.app && window.app.library.showingResult
                            text: "전체 보기"
                            compact: true
                            tone: "chip"
                            onClicked: window.app.library.resetFilters()
                        }
                        Label {
                            id: activeFilters
                            objectName: "galleryActiveFilters"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            text: {
                                const summary = window.app ? window.app.library.filterSummary : ""
                                return summary === "중복 사진" ? "" : summary
                            }
                            visible: text.length > 0
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            color: Theme.textMuted
                            HoverHandler { id: activeFiltersHover }
                            ToolTip.text: text
                            ToolTip.delay: 500
                            ToolTip.visible: activeFiltersHover.hovered && truncated
                        }
                        Item { Layout.fillWidth: true; Layout.minimumWidth: 0; visible: !activeFilters.visible }
                        Label {
                            objectName: "galleryLoadError"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: Math.max(160, window.width - window.sideWidth - window.pageInset * 2 - 120)
                            text: window.galleryModel.error
                            visible: statusLine.loadFailed
                            color: Theme.error
                            wrapMode: Text.Wrap
                            textFormat: Text.PlainText
                        }
                        Label {
                            objectName: "galleryManagementMessage"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: Math.max(160, (window.width - window.sideWidth - window.pageInset * 2) * 0.65)
                            text: statusLine.managementText
                            visible: statusLine.showManagement
                            horizontalAlignment: Text.AlignRight
                            wrapMode: Text.WordWrap
                            maximumLineCount: 3
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            color: window.app && window.app.management.error && !window.transientNotice
                                ? Theme.error : Theme.textMuted
                        }
                        Label {
                            objectName: "galleryWorkStatus"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: Math.max(160, (window.width - window.sideWidth - window.pageInset * 2) * 0.65)
                            text: statusLine.workText
                            visible: statusLine.showWork
                            horizontalAlignment: Text.AlignRight
                            wrapMode: Text.WordWrap
                            maximumLineCount: 3
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            color: Theme.notice
                        }
                        ProgressBar {
                            id: workProgress
                            objectName: "galleryWorkProgress"
                            Layout.preferredWidth: 140
                            Layout.preferredHeight: 4
                            readonly property bool duplicateWork: !!window.app && window.app.library.duplicateProgressTotal > 0
                            visible: !!window.app && window.app.library.copiesLocked
                            indeterminate: window.windowShown && (!duplicateWork ||
                                window.app.library.duplicateProgressCurrent >= window.app.library.duplicateProgressTotal)
                            from: 0
                            to: duplicateWork ? window.app.library.duplicateProgressTotal : 1
                            value: window.app ? window.app.library.duplicateProgressCurrent : 0
                            Accessible.name: "작업 진행"
                        }
                        FlatButton {
                            objectName: "cancelDuplicateScanButton"
                            text: "검사 중단"
                            compact: true
                            // A mouse click leaves the keys with the grid (the button goes away once the work stops).
                            focusPolicy: Qt.TabFocus
                            visible: !!window.app && window.app.library.copiesLocked
                            Accessible.name: "중복 검사 중단"
                            onClicked: if (window.app) window.app.library.cancelDuplicateScan()
                        }
                    }

                    // Duplicates are reviewed group by group; what that view needs sits right above it.
                    Card {
                        objectName: "duplicateStrip"
                        Layout.fillWidth: true
                        visible: window.duplicateMode
                        implicitHeight: duplicateStripLayout.implicitHeight + 2 * (window.smallScreen ? Theme.gapSmall : Theme.gap)
                        GridLayout {
                            id: duplicateStripLayout
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: Theme.gapLarge
                            anchors.rightMargin: Theme.gap
                            // The short guide stays beside the buttons while both fit (the buttons for
                            // "중복 아님" marks appear only while there are marks).
                            columns: width >= duplicateGuideRow.implicitWidth + duplicateStripButtons.implicitWidth
                                     + columnSpacing ? 2 : 1
                            columnSpacing: Theme.gapLarge
                            rowSpacing: Theme.gapSmall
                            // One short line; the full explanation waits behind the "?" beside it.
                            RowLayout {
                                id: duplicateGuideRow
                                Layout.fillWidth: true
                                spacing: Theme.gapSmall
                                Label {
                                    objectName: "duplicateGuide"
                                    Layout.fillWidth: true
                                    Layout.maximumWidth: implicitWidth
                                    text: window.app && window.app.library.duplicateSummary
                                ? window.app.library.duplicateSummary : "같은 사진을 묶어 한 장씩 남깁니다"
                            ToolTip.visible: guideHover.hovered
                            ToolTip.delay: 450
                            ToolTip.text: text + "\n사본을 모두 정리했을 때 줄어드는 용량입니다. 휴지통을 비우면 공간이 늘어납니다."
                            HoverHandler { id: guideHover }
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font.pixelSize: Theme.fontSmall
                                    color: Theme.textMuted
                                }
                                HelpButton {
                                    id: duplicateHelp
                                    objectName: "duplicateHelp"
                                    title: "중복 사진 정리"
                                    cardWidth: 440
                                    content: [
                                        DuplicateHelpRow {
                                            badge: "남김"; badgeColor: Theme.keepFill
                                            text: "묶음에서 보관할 사진입니다."
                                        },
                                        DuplicateHelpRow {
                                            badge: "사본"; badgeColor: Theme.accent
                                            text: "완전히 같은 파일입니다. 한 장씩 남기고 사본만 선택할 수 있어요."
                                        },
                                        DuplicateHelpRow {
                                            badge: "비슷함"; badgeColor: Theme.alikeFill
                                            text: "작은 글씨나 무늬가 다를 수 있습니다. ‘비슷한 사진 비교’로 확인하세요."
                                        },
                                        DuplicateHelpRow {
                                            badge: "중복 아님"; badgeColor: Theme.raised
                                            text: "묶음 전체나 선택한 사진을 중복에서 뺍니다."
                                        },
                                        Label {
                                            Layout.fillWidth: true
                                            Layout.topMargin: Theme.gapTiny
                                            text: "클릭 선택 · 더블 클릭 미리보기"
                                            textFormat: Text.PlainText
                                            wrapMode: Text.Wrap
                                            font.pixelSize: Theme.fontCaption
                                            color: Theme.textFaint
                                        }
                                    ]
                                }
                                Item { Layout.fillWidth: true }
                            }
                            GridLayout {
                                id: duplicateStripButtons
                                // In a narrow window the two "중복 아님" buttons take a line of their own
                                // instead of running past the card's edge.
                                readonly property bool compactBar: window.smallScreen || duplicateStripLayout.width < 720
                                columns: duplicateStripLayout.width >= 920 ? 6
                                    : duplicateStripLayout.width >= 538 && !!window.app && window.app.library.distinctDuplicateCount === 0 ? 4 : 3
                                columnSpacing: Theme.gapSmall
                                rowSpacing: compactBar ? Theme.gapTiny : Theme.gapSmall
                                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                // These buttons hide when the duplicate view closes. A click must not
                                // leave the keys on them: Space then pressed a button nobody could see.
                                FlatButton {
                                    compact: duplicateStripButtons.compactBar
                                    id: duplicateNearToggle
                                    objectName: "galleryDuplicateNear"
                                    tone: "chip"
                                    focusPolicy: Qt.TabFocus
                                    enabled: !!window.app && !window.app.library.busy
                                    checkable: true
                                    checked: window.duplicateNear
                                    text: "비슷한 사진도 검사"
                                    Accessible.name: "크기나 화질이 다른 비슷한 사진도 찾기"
                                    tip: "크기·화질이 다른 같은 사진도 찾기"
                                    onClicked: {
                                        window.duplicateNear = !window.duplicateNear
                                        checked = Qt.binding(function() { return window.duplicateNear })
                                    }
                                }
                                FlatButton {
                                    compact: duplicateStripButtons.compactBar
                                    id: scanDuplicatesButton
                                    objectName: "galleryScanDuplicates"
                                    focusPolicy: Qt.TabFocus
                                    enabled: !!window.app && !window.app.library.busy
                                    text: "중복 검사"
                                    tip: window.duplicateNear
                                        ? "같은 사진과 비슷한 사진 찾기"
                                        : "완전히 같은 파일 찾기"
                                    onClicked: {
                                        if (window.app.library.scanDuplicates(window.duplicateNear))
                                            window.flashNotice("중복 검사 중…")
                                    }
                                }
                                FlatButton {
                                    compact: duplicateStripButtons.compactBar
                                    id: selectDuplicatesButton
                                    objectName: "gallerySelectDuplicates"
                                    focusPolicy: Qt.TabFocus
                                    enabled: !!window.app && !window.app.library.copiesLocked && window.galleryModel.count > 0
                                    tip: window.app && window.app.library.copiesLocked
                                        ? window.app.library.holdReason
                                        : "각 묶음에서 남길 사진 한 장을 빼고 사본만 선택"
                                    text: "사본 일괄 선택"
                                    onClicked: {
                                        // The status says how many copies were picked and how many similar photos were left.
                                        window.app.library.selectDuplicateCopies()
                                        window.flashNotice(window.app.library.status)
                                    }
                                }
                                FlatButton {
                                    compact: duplicateStripButtons.compactBar
                                    // Only with '비슷함' photos on the cards: each is shown beside the photo
                                    // its group keeps, one after another, and sent or kept there.
                                    objectName: "galleryCompareAlike"
                                    focusPolicy: Qt.TabFocus
                                    visible: !!window.app && window.app.library.alikeCount > 0
                                    enabled: !!window.app && !window.app.busy && !window.app.library.filesLocked
                                        && !window.app.library.duplicatesSettling && !window.app.management.mutating
                                    tip: window.app && window.app.library.filesLocked
                                        ? window.app.library.holdReason
                                        : "불러온 ‘비슷함’ 사진을 남길 사진과 한 장씩 비교"
                                    text: "비슷한 사진 비교"
                                    onClicked: window.app.management.compareAlike()
                                }
                                // "중복 아님" marks: take the last one back, or forget them all.
                                FlatButton {
                                    compact: duplicateStripButtons.compactBar
                                    objectName: "galleryUndoDistinct"
                                    focusPolicy: Qt.TabFocus
                                    visible: !!window.app && window.app.library.canUndoDistinct
                                    enabled: !!window.app && !window.app.library.copiesLocked
                                    text: "중복 아님 되돌리기"
                                    tip: "마지막 ‘중복 아님’ 표시 취소"
                                    Accessible.name: "중복 아님 표시 되돌리기"
                                    onClicked: window.app.library.undoDistinct()
                                }
                                FlatButton {
                                    compact: duplicateStripButtons.compactBar
                                    objectName: "galleryClearDistinct"
                                    focusPolicy: Qt.TabFocus
                                    visible: !!window.app && window.app.library.distinctDuplicateCount > 0
                                    enabled: !!window.app && !window.app.library.copiesLocked
                                    text: "중복 아님 " + (window.app ? window.app.library.distinctDuplicateCount.toLocaleString() : "0") + "개 초기화"
                                    tip: "모든 ‘중복 아님’ 표시 취소"
                                    Accessible.name: "중복 아님 표시 모두 초기화"
                                    onClicked: window.app.library.clearDistinct()
                                }
                            }
                        }
                    }
                }
                DuplicateReview {
                    id: duplicateReview
                    objectName: "duplicateReview"
                    Layout.minimumHeight: 92
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: window.duplicateMode
                    app: window.app
                    galleryModel: window.galleryModel
                    tileWidth: window.tileWidth
                    onPreviewRequested: key => {
                        window.app.library.selectItem(key)
                        previewDialog.open()
                    }
                }
                GridView {
                    id: gallery
                    Layout.leftMargin: -Theme.gapSmall
                    Layout.rightMargin: -Theme.gapSmall
                    objectName: "galleryGrid"
                    Layout.minimumHeight: 92
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: !window.duplicateMode
                    clip: true
                    model: window.galleryModel
                    currentIndex: -1
                    readonly property int nominalSize: window.densityChoice === 1 && width >= 380
                        ? Math.min(window.tileWidth, Math.floor(width / 2)) : window.tileWidth
                    cellWidth: Math.max(1, Math.floor(width / Math.max(1, Math.floor(width / nominalSize))))
                    cellHeight: Math.round(Math.min(cellWidth - 16, window.tileWidth * 1.16) * 0.65) + 52
                    onCellHeightChanged: {
                        window.stopWheel()
                        window.placeAnchor()
                        Qt.callLater(window.updateFocus)
                    }
                    onCellWidthChanged: {
                        window.stopWheel()
                        Qt.callLater(window.updateFocus)
                    }
                    onWidthChanged: {
                        window.stopWheel()
                        Qt.callLater(window.updateFocus)
                    }
                    onHeightChanged: {
                        window.stopWheel()
                        Qt.callLater(window.updateFocus)
                    }
                    onOriginYChanged: {
                        window.stopWheel()
                        Qt.callLater(window.updateFocus)
                    }
                    cacheBuffer: cellHeight
                    reuseItems: true
                    boundsBehavior: Flickable.StopAtBounds
                    // Dragging draws a selection rectangle, as in a file manager. The wheel,
                    // the scrollbar and the keys scroll.
                    interactive: false
                    // The duplicate view hides this grid. Its keys must stop with it: arrows moved
                    // a highlight nobody saw, and Enter or Delete then acted on that photo.
                    keyNavigationEnabled: !window.duplicateMode
                    Keys.enabled: !window.duplicateMode
                    keyNavigationWraps: false
                    highlightMoveDuration: 0
                    focus: window.currentScreen === 1
                    activeFocusOnTab: true
                    ScrollBar.vertical: ScrollBar {
                        objectName: "galleryScrollBar"
                        policy: gallery.contentHeight > gallery.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                        onPressedChanged: if (pressed) window.stopWheel()
                    }
                    GalleryWheel {
                        id: wheelMotion
                        objectName: "galleryWheel"
                        view: gallery
                        inputFilter: window.wheelInputFilter
                        // About two notches a row of tiles, and more while the wheel keeps turning.
                        notchPixels: Math.max(120, Math.round(gallery.cellHeight * 0.6))
                        enabled: window.currentScreen === 1 && !window.modalOpen && !datePickerPopup.visible
                            && !window.duplicateMode && (!window.app || !window.app.closing)
                    }
                    WheelHandler {
                        objectName: "galleryTouchPadWheel"
                        enabled: window.currentScreen === 1 && !window.modalOpen && !datePickerPopup.visible
                            && !window.duplicateMode && (!window.app || !window.app.closing)
                        target: null
                        acceptedDevices: PointerDevice.TouchPad | PointerDevice.Mouse
                        onWheel: event => {
                            const angle = event.angleDelta.y
                            const pixel = event.pixelDelta.y
                            const isTouchPad = event.device.type === PointerDevice.TouchPad
                                || pixel !== 0 || event.pixelDelta.x !== 0 || event.phase !== Qt.NoScrollPhase
                            if (!isTouchPad) {
                                event.accepted = false
                                return
                            }
                            const dy = pixel !== 0 ? pixel : angle
                            const dx = pixel !== 0 ? event.pixelDelta.x : event.angleDelta.x
                            if (!dy || Math.abs(dy) < Math.abs(dx) || event.modifiers !== Qt.NoModifier) {
                                event.accepted = false
                                return
                            }
                            const minimum = gallery.originY
                            const maximum = minimum + Math.max(0, gallery.contentHeight - gallery.height)
                            const lines = Application.styleHints.wheelScrollLines
                            if (lines === 0 || maximum - minimum < 1) {
                                event.accepted = false
                                return
                            }
                            const gainLines = lines > 0 && lines < 1000 ? lines / 3 : 1
                            const step = pixel !== 0 ? pixel : (angle / 120 * wheelMotion.notchPixels * gainLines)
                            window.stopWheel()
                            gallery.cancelFlick()
                            gallery.contentY = Math.max(minimum, Math.min(maximum, gallery.contentY - step))
                            event.accepted = true
                        }
                    }
                    GridBandSelection {
                        objectName: "galleryBandDrag"
                        grid: gallery
                        columns: window.columnCount()
                        enabled: !!window.app && !window.modalOpen && !window.app.closing
                        bandObjectName: "galleryBand"
                        wheelReset: function() { window.stopWheel() }
                        onBandStarted: additive => window.app.library.beginBandSelection(additive)
                        onBandUpdated: (row0, row1, col0, col1, cols) => window.app.library.bandSelect(row0, row1, col0, col1, cols)
                        onBandEnded: window.app.library.endBandSelection()
                    }
                    onContentYChanged: {
                        window.requestMore()
                        window.updateFocus()
                        if (window.sampleOnScroll)
                            window.sampleVisible()
                    }
                    onCountChanged: {
                        if (count === 0)
                            window.stopWheel()
                        window.focusReady = false
                        Qt.callLater(function() {
                            window.requestMore()
                            window.updateFocus()
                        })
                    }
                    onCurrentItemChanged: window.refreshSelection(currentItem)
                    // A list read again (another sort, filter or search, or the same one after a
                    // change) starts with no picture highlighted. The old row number would name
                    // another picture in the new list, which Enter, Space, F and Delete would then
                    // act on, and opening it would wipe the status the reload just set. Rows taken
                    // out in place (a move to the Recycle Bin) keep the highlight.
                    Connections {
                        target: window.galleryModel
                        function onModelReset() { gallery.currentIndex = -1 }
                    }
                    Keys.onPressed: (event) => {
                        window.stopWheel()
                        event.accepted = false
                    }
                    Keys.onReturnPressed: {
                        window.stopWheel()
                        if (window.app && window.app.library.selectionMode && currentItem)
                            window.app.library.toggleSelection(currentItem.key)
                        else if (currentIndex >= 0)
                            previewDialog.open()
                    }
                    Keys.onEnterPressed: {
                        window.stopWheel()
                        if (window.app && window.app.library.selectionMode && currentItem)
                            window.app.library.toggleSelection(currentItem.key)
                        else if (currentIndex >= 0)
                            previewDialog.open()
                    }
                    Keys.onSpacePressed: {
                        window.stopWheel()
                        if (window.app && window.app.library.selectionMode && currentItem)
                            window.app.library.toggleSelection(currentItem.key)
                        else if (currentIndex >= 0)
                            previewDialog.open()
                    }
                    Keys.onDeletePressed: {
                        window.stopWheel()
                        if (!window.app)
                            return
                        if (window.app.library.filesLocked) {
                            window.flashNotice(window.app.library.holdReason)
                            return
                        }
                        if (window.app.busy) {
                            window.flashNotice("작업이 끝난 뒤 휴지통으로 이동할 수 있습니다.")
                            return
                        }
                        if (window.app.library.selectionMode && window.app.library.selectedCount > 0)
                            window.app.management.prepareDelete(window.app.library.selectedKeys)
                        else if (!window.app.library.selectionMode && currentItem
                                && (window.app.library.selectedKey !== currentItem.key
                                    || !window.app.library.selectedMissing))
                            window.app.management.prepareDelete([currentItem.key])
                    }
                    Keys.onEscapePressed: event => {
                        window.stopWheel()
                        if (duplicateHelp.showing) {
                            duplicateHelp.close()
                            event.accepted = true
                            return
                        }
                        if (window.app && window.app.library.selectionMode)
                            window.app.library.setSelectionMode(false)
                        currentIndex = -1
                        // The library forgets the photo too. Otherwise the next page that loads
                        // restores the highlight and scroll position on it.
                        if (window.app)
                            window.app.library.forgetOpened()
                    }

                    delegate: Item {
                        id: tile
                        objectName: "galleryTile"
                        required property int index
                        required property string key
                        required property string caption
                        required property string thumbUrl
                        required property bool thumbReady
                        required property bool thumbMissing
                        required property string mediaKind
                        property bool activeTile: true
                        readonly property bool batchSelected: {
                            const revision = window.app ? window.app.library.selectionRevision : -1
                            return revision >= 0 && window.app.library.isSelected(tile.key)
                        }
                        readonly property bool imageReady: photo.status === Image.Ready
                        readonly property bool imageMissing: !tile.imageReady
                            && (tile.thumbMissing || photo.status === Image.Error)
                        width: gallery.cellWidth
                        height: gallery.cellHeight
                        GridView.onPooled: activeTile = false
                        GridView.onReused: activeTile = true
                        Component.onCompleted: {
                            window.liveDelegates++
                            window.peakDelegates = Math.max(window.peakDelegates, window.liveDelegates)
                        }
                        Component.onDestruction: window.liveDelegates--

                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: Theme.gapTiny
                            radius: Theme.radiusControl
                            // Only the picture's own frame is always drawn; the tile around it
                            // shows when it is pointed at, current or chosen.
                            color: tile.batchSelected || gallery.currentIndex === tile.index ? Theme.accentSoft
                                : (tileMouse.containsMouse ? Theme.hover : "transparent")
                            border.width: tile.batchSelected || gallery.currentIndex === tile.index ? 1 : 0
                            border.color: tile.batchSelected ? Theme.accent : Theme.accentLine
                            Rectangle {
                                anchors.fill: photo
                                radius: Theme.radiusSmall
                                color: Theme.well
                                visible: !tile.imageMissing
                            }
                            Image {
                                id: photo
                                objectName: "galleryThumbnail"
                                anchors.top: parent.top
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.margins: Theme.gapTiny
                                height: parent.height - 42
                                clip: true
                                source: tile.activeTile && tile.thumbReady ? tile.thumbUrl : ""
                                sourceSize: window.thumbSourceSize
                                asynchronous: true
                                cache: false
                                fillMode: Image.PreserveAspectFit
                            }
                            TileMissingPlaceholder {
                                objectName: "galleryTileMissingPlaceholder"
                                anchors.fill: photo
                                active: tile.imageMissing
                                missingFile: tile.thumbMissing
                                captionText: tile.caption
                            }
                            MediaBadge {
                                id: tileKind
                                objectName: "galleryMediaKind"
                                kind: tile.mediaKind
                                anchors.right: photo.right
                                anchors.top: photo.bottom
                                anchors.topMargin: Theme.gapTiny
                            }
                            RowLayout {
                                anchors.left: photo.left
                                anchors.leftMargin: tileCheck.visible ? tileCheck.width : 0
                                anchors.right: tileKind.left
                                anchors.rightMargin: tileKind.visible ? Theme.gapSmall : 0
                                anchors.verticalCenter: tileKind.verticalCenter
                                spacing: Theme.gapSmall
                                readonly property int divider: tile.caption.startsWith("@") ? tile.caption.indexOf(" · ") : -1
                                Label {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: parent.divider > 0 ? tile.caption.slice(0, parent.divider) : tile.caption
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font.bold: true
                                    font.pixelSize: Theme.fontBody
                                    color: Theme.text
                                }
                                Label {
                                    Layout.maximumWidth: parent.width * 0.55
                                    visible: parent.divider > 0 && parent.width > 138
                                    readonly property string detail: tile.caption.slice(parent.divider + 3)
                                    text: {
                                        const date = /^(\d{4})-(\d{2})-(\d{2})$/.exec(detail)
                                        if (date && Number(date[1]) === window.thisYear)
                                            return Number(date[2]) + "월 " + Number(date[3]) + "일"
                                        return detail
                                    }
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    font.pixelSize: Theme.fontCaption
                                    color: Theme.textMuted
                                }
                            }
                            MouseArea {
                                id: tileMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onPressed: window.stopWheel()
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: mouse => {
                                    gallery.forceActiveFocus()
                                    if (mouse.button === Qt.RightButton) {
                                            gallery.currentIndex = tile.index
                                        photoMenu.showFor(tile.key, gallery, tileMouse.mapToItem(gallery, mouse.x, mouse.y))
                                        return
                                    }
                                    // The range is measured from the highlight. Setting
                                    // currentIndex first moves that highlight onto the
                                    // clicked tile, and Shift+click then selects only it.
                                    if (window.app) {
                                        if (mouse.modifiers & Qt.ShiftModifier)
                                            window.app.library.selectRangeTo(tile.key)
                                        else if (window.app.library.selectionMode || (mouse.modifiers & Qt.ControlModifier))
                                            window.app.library.toggleSelection(tile.key)
                                        else
                                            window.app.library.setSelectionAnchor(tile.key)
                                    }
                                    gallery.currentIndex = tile.index
                                }
                                onDoubleClicked: mouse => {
                                    if (mouse.button === Qt.LeftButton && (!window.app || !window.app.library.selectionMode))
                                        previewDialog.open()
                                }
                            }
                            TileSelectionCheck {
                                id: tileCheck
                                objectName: "galleryItemSelection"
                                anchors.left: parent.left
                                anchors.verticalCenter: tileKind.verticalCenter
                                z: 2
                                visible: !!window.app && window.app.library.selectionMode
                                enabled: visible && !tile.thumbMissing && !!window.app && window.app.library.canSelect(tile.key)
                                checkedState: tile.batchSelected
                                captionText: tile.caption
                                onSelectionToggled: if (window.app) window.app.library.toggleSelection(tile.key)
                            }
                        }
                        Accessible.role: Accessible.ListItem
                        Accessible.name: caption
                        Accessible.selected: batchSelected || gallery.currentIndex === index
                        Accessible.onPressAction: {
                            gallery.currentIndex = index
                            if (window.app && window.app.library.selectionMode)
                                window.app.library.toggleSelection(key)
                        }
                    }

                    Label {
                        objectName: "galleryEmptyState"
                        anchors.centerIn: parent
                        visible: gallery.count === 0 && !window.galleryModel.busy && !window.galleryModel.error.length
                        text: {
                            if (window.app && window.app.library.showingResult && !search.displayText.length
                                    && mediaFilter.currentIndex === 0 && !window.app.library.filterAuthor
                                    && !window.app.library.filterDuplicateOnly
                                    && !window.app.library.dateFrom && !window.app.library.dateTo)
                                return "이때 저장한 미디어를 찾지 못했어요. ‘전체 보기’에서 찾아보세요."
                            return search.displayText.length || (window.app && (window.app.library.filterSummary.length > 0
                                || mediaFilter.currentIndex > 0)) ? "조건에 맞는 미디어가 없어요"
                                : "아직 저장한 미디어가 없어요 · 저장 화면에서 좋아요를 담아 보세요"
                        }
                        width: Math.max(0, parent.width - 32)
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        color: Theme.textMuted
                    }
                }
                // While files are being chosen, what can be done with them stays at the
                // bottom edge, where it does not push the pictures down.
                MediaSelectionBar {
                    prefix: "gallery"
                    library: window.app ? window.app.library : null
                    waiting: !!window.app && window.app.operationBusy
                    canRecycle: !!window.app && !window.app.busy && !window.app.library.filesLocked
                    lockReason: library && library.filesLocked ? library.holdReason : ""
                    onRecycleRequested: window.app.management.prepareDelete(library.selectedKeys)
                }
            }

            // Screen 2: media that is not in the gallery, looked at like the gallery.
            UnsavedReview {
                id: unsavedReview
                objectName: "unsavedReview"
                app: window.app
                tileWidth: window.tileWidth
                popupParent: window.popupParent
                onBackRequested: window.currentScreen = 1
            }

            // Screen 3: 폴더 정리. Made the first time it is shown, so the start and the gallery's
            // controls stay as they were for anyone who never opens it.
            Loader {
                id: localFolderLoader
                objectName: "localFolderLoader"
                active: window.folderTabSeen
                sourceComponent: Component {
                    LocalFolderView {
                        app: window.app
                        tileWidth: window.tileWidth
                        densityChoice: window.densityChoice
                        currentScreen: window.currentScreen
                        saveReviewOpen: saveReviewDialog.visible
                        popupParent: popupHost
                        windowModalOpen: window.modalOpen
                        windowShown: window.windowShown
                        onDensitySelected: choice => {
                            window.setDensity(choice)
                            if (window.app)
                                window.app.setPreference("gallery_density", window.densityChoice)
                        }
                    }
                }
            }
            Item {
                id: pageHost
                objectName: "workspace"
            }
        }
    }

    Timer {
        id: searchDelay
        interval: 180
        // displayText includes the syllable a Korean input method is still composing; text gets it
        // only once the next key commits it, so the last syllable typed was missing from the search.
        onTriggered: {
            if (window.app)
                window.app.library.search(search.displayText)
            else
                window.galleryModel.search(search.displayText)
        }
    }
    Timer {
        interval: 100
        running: !window.app
        repeat: true
        onTriggered: {
            window.sampleVisible()
            if (!window.focusReady && window.currentScreen === 1)
                window.updateFocus()
        }
    }
    // On the unsaved media page: Esc lets go of what is picked, then returns to the gallery; Ctrl+A picks all loaded.
    Shortcut {
        sequence: "Escape"
        enabled: window.currentScreen === 2 && !window.modalOpen
        onActivated: unsavedReview.stepBack()
    }
    Shortcut {
        sequence: "Ctrl+A"
        enabled: window.currentScreen === 2 && !window.modalOpen
        onActivated: unsavedReview.selectAll()
    }
    Shortcut {
        sequence: "Ctrl+I"
        enabled: window.currentScreen === 2 && !window.modalOpen && !!window.app
        onActivated: window.app.records.invertUnsavedSelection()
    }
    Shortcut {
        sequence: "Ctrl+I"
        enabled: window.currentScreen === 1 && !window.modalOpen && !window.listEngaged && !window.menuOpen
            && !search.activeFocus && !dateFromFilter.activeFocus && !dateToFilter.activeFocus && !!window.app
        onActivated: window.app.library.invertSelection()
    }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: window.currentScreen === 1 && !window.modalOpen
        onActivated: {
            search.forceActiveFocus()
            search.selectAll()
        }
    }
    Shortcut {
        sequence: "Ctrl+A"
        enabled: window.currentScreen === 1 && !window.modalOpen && !window.listEngaged && !window.menuOpen
            && !search.activeFocus && !dateFromFilter.activeFocus && !dateToFilter.activeFocus
            && !!window.app
        onActivated: {
            window.app.library.selectLoaded()
        }
    }
    Shortcut {
        sequence: "D"
        enabled: window.letterKeysFree
        onActivated: {
            window.app.library.setDuplicateOnly(!window.app.library.filterDuplicateOnly)
        }
    }
    Shortcut {
        sequence: "S"
        enabled: window.letterKeysFree && !statisticsDialog.visible
        onActivated: {
            statisticsDialog.open()
        }
    }
    Shortcut {
        sequence: "Escape"
        enabled: !window.modalOpen && duplicateHelp.showing
        onActivated: duplicateHelp.close()
    }
    Shortcut {
        sequence: "Escape"
        enabled: window.currentScreen === 1 && !window.modalOpen && !window.listEngaged && !window.menuOpen
            && !duplicateHelp.showing && !search.activeFocus && !!window.app
            && (window.app.library.selectedCount > 0 || window.app.library.selectionMode)
        onActivated: {
            if (window.app.library.selectedCount > 0)
                window.app.library.clearSelection()
            else
                window.app.library.setSelectionMode(false)
        }
    }
    Shortcut {
        sequence: "Delete"
        // Not while a date is being typed: Delete there removes a character of the date.
        enabled: window.currentScreen === 1 && !window.modalOpen && !window.listEngaged && !window.menuOpen
            && !search.activeFocus && !dateFromFilter.activeFocus && !dateToFilter.activeFocus
            && !!window.app && !window.app.closing
            && window.app.library.selectionMode && window.app.library.selectedCount > 0
        onActivated: {
            window.stopWheel()
            if (window.app.library.filesLocked)
                window.flashNotice(window.app.library.holdReason)
            else if (window.app.busy)
                window.flashNotice("작업이 끝난 뒤 휴지통으로 이동할 수 있습니다.")
            else
                window.app.management.prepareDelete(window.app.library.selectedKeys)
        }
    }
    Shortcut {
        sequence: "F1"
        enabled: window.currentScreen !== 4 && !window.modalOpen && !window.menuOpen && !window.listOpen
            && !!window.app && !window.app.closing
        onActivated: shortcutHelp.open()
    }
    Shortcut {
        sequence: "F5"
        // Like the button whose tip names this key: also during a save, when new photos wait to be shown.
        enabled: window.currentScreen === 1 && !window.modalOpen && !!window.app && !window.app.closing
        onActivated: window.app.refreshGallery()
    }

    Dialog {
        id: previewDialog
        objectName: "previewDialog"
        parent: popupHost
        property bool detailsVisible: false
        property bool detailsChosen: false
        // Keep the user's explicit choice while navigating. Otherwise show the first
        // match in the saved post, even if it is several screens below the start.
        function revealMatch() {
            if (!visible || !window.app || !openedKey || detailsChosen)
                return
            const phrase = window.app.library.searchText.trim()
            // Match the original-text search's ASCII folding without shifting
            // the selection when Unicode lowercasing expands a preceding letter.
            const fold = value => {
                const line = value.replace(/\r\n|[\r\n\t]/g, " ")
                return line.replace(/[A-Z]/g, letter => letter.toLowerCase())
            }
            const offset = phrase.length ? fold(bodyText.text).indexOf(fold(phrase)) : -1
            detailsVisible = offset >= 0
            if (offset < 0) {
                bodyText.deselect()
                return
            }
            bodyText.select(offset, offset + phrase.length)
            Qt.callLater(positionMatch)
        }
        function positionMatch() {
            if (!visible || !detailsVisible || detailsChosen || !bodyScroll.contentItem || !bodyText.selectedText)
                return
            const area = bodyScroll.contentItem
            const y = bodyText.positionToRectangle(bodyText.selectionStart).y
            area.contentY = Math.max(0, Math.min(area.contentHeight - area.height, y - area.height / 3))
        }
        readonly property bool textInputFocused: bodyText.activeFocus
        // Why the last move started here did not happen (a refused comparison, say). The status line
        // that says it lies under this window; the note goes with the photo it was about.
        property string notice: ""
        // The photo the last move from here was asked for; a reason that arrives after the person
        // went on to another photo stays in the status line.
        property string noticeKey: ""
        readonly property string openedKey: window.app ? window.app.library.selectedKey : ""
        function resetScroll() {
            if (previewMetaScroll.contentItem)
                previewMetaScroll.contentItem.contentY = 0
            if (bodyScroll.contentItem)
                bodyScroll.contentItem.contentY = 0
        }
        onOpenedKeyChanged: {
            notice = ""
            noticeKey = ""
            resetScroll()
            if (visible)
                Qt.callLater(revealMatch)
        }
        title: "미리보기"
        anchors.centerIn: parent
        width: Math.max(0, parent.width - 24)
        height: Math.max(0, parent.height - 24)
        padding: 16
        modal: true
        focus: true
        // A modal popup blocks shortcuts owned by the window underneath it.
        // Keep navigation in this popup's scope, including toolbar focus.
        readonly property bool shortcutActive: previewDialog.visible && !previewDialog.textInputFocused
            && !saveReviewDialog.visible
        Shortcut {
            sequence: "Left"
            enabled: previewDialog.shortcutActive && window.app && window.app.library.canPrevious
            onActivated: {
                window.app.library.previousItem()
            }
        }
        Shortcut {
            sequence: "Right"
            enabled: previewDialog.shortcutActive && window.app && window.app.library.canNext
            onActivated: {
                window.app.library.nextItem()
            }
        }
        PreviewShortcuts {
            preview: selectedMedia
            shortcutsEnabled: previewDialog.shortcutActive
        }
        Shortcut {
            sequence: "Delete"
            enabled: previewDialog.shortcutActive && !!window.app && !!window.app.library.selectedKey
            onActivated: {
                if (window.app.library.filesLocked) {
                    previewDialog.notice = window.app.library.holdReason
                    previewDialog.noticeKey = previewDialog.openedKey
                    window.flashNotice(window.app.library.holdReason)
                    return
                }
                if (window.app.busy) {
                    const note = "작업이 끝난 뒤 휴지통으로 이동할 수 있습니다."
                    previewDialog.notice = note
                    previewDialog.noticeKey = previewDialog.openedKey
                    window.flashNotice(note)
                    return
                }
                if (!window.app.library.selectedMissing)
                    window.recycleOpened()
            }
        }
        onAboutToShow: {
            detailsChosen = false
            detailsVisible = false
            notice = ""
            noticeKey = ""
            resetScroll()
            window.stopWheel()
        }
        onOpened: {
            previewCloseButton.forceActiveFocus()
            Qt.callLater(revealMatch)
        }
        onClosed: {
            selectedMedia.release()
        }
        background: Card {
            radius: Theme.radiusDialog
            color: Theme.dialog
            border.color: Theme.lineStrong
        }
        header: RowLayout {
            spacing: 8
            Label {
                Layout.fillWidth: true
                Layout.leftMargin: 16
                Layout.topMargin: 12
                Layout.bottomMargin: 4
                text: previewDialog.title
                font.pixelSize: Theme.fontHeading
                font.bold: true
            }
            FlatButton {
                objectName: "previewMaximizeButton"
                focusPolicy: Qt.TabFocus
                Layout.rightMargin: 12
                Layout.topMargin: 8
                tone: "ghost"
                text: window.visibility === Window.Maximized || window.visibility === Window.FullScreen
                    ? "창 복원" : "창 최대화"
                onClicked: {
                    if (window.visibility === Window.Maximized || window.visibility === Window.FullScreen)
                        window.showNormal()
                    else
                        window.showMaximized()
                }
            }
        }
        footer: ColumnLayout {
            width: parent ? parent.width : 0
            spacing: 8
            Label {
                objectName: "previewNotice"
                Layout.fillWidth: true
                Layout.leftMargin: 16
                Layout.rightMargin: 16
                visible: previewDialog.notice.length > 0
                text: previewDialog.notice
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: Theme.error
                font.pixelSize: Theme.fontSmall
            }
            Flow {
                visible: !!window.app
                Layout.fillWidth: true
                Layout.leftMargin: 16
                Layout.rightMargin: 16
                spacing: 8
                FlatButton { text: "파일 열기"; enabled: window.app && !window.app.library.selectedMissing; onClicked: window.app.library.openSelected() }
                FlatButton { text: "폴더"; enabled: window.app && !window.app.library.selectedMissing; onClicked: window.app.library.revealSelected() }
                FlatButton {
                    objectName: "previewRecycle"
                    tone: "danger"
                    // A '비슷함' photo of the duplicate view is compared with the photo its group keeps first.
                    readonly property bool alike: !!window.app && window.app.library.selectedAlike
                    text: alike ? "남김과 비교 후 휴지통으로" : "휴지통으로"
                    enabled: window.app && !window.app.busy && !window.app.library.filesLocked && !window.app.library.selectedMissing
                    tip: window.app && window.app.library.filesLocked ? window.app.library.holdReason
                        : alike ? "‘비슷함’으로 표시된 사진입니다. 묶음에 남길 사진과 나란히 비교한 뒤 이 사진만 휴지통으로 보냅니다 (Delete)"
                        : ""
                    onClicked: window.recycleOpened()
                }
                FlatButton { text: "원문 보기"; enabled: window.app && window.app.library.selectedSource.length > 0; onClicked: window.app.library.openSource() }
            }
            DialogButtons {
                Layout.fillWidth: true
                leftPadding: 16
                rightPadding: 16
                topPadding: 4
                bottomPadding: 14
                FlatButton {
                    objectName: "previewDetailsButton"
                    visible: window.app && window.app.library.selectedBody.length > 0
                    text: previewDialog.detailsVisible ? "본문 접기" : "본문 보기"
                    checkable: true
                    checked: previewDialog.detailsVisible
                    DialogButtonBox.buttonRole: DialogButtonBox.ActionRole
                    onClicked: {
                        previewDialog.detailsChosen = true
                        previewDialog.detailsVisible = !previewDialog.detailsVisible
                        checked = Qt.binding(function() { return previewDialog.detailsVisible })
                    }
                }
                FlatButton {
                    id: previewCloseButton
                    text: "닫기"
                    DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
                }
                onRejected: previewDialog.close()
            }
        }
        contentItem: ColumnLayout {
            id: previewContentColumn
            spacing: 12
            // In the smallest window the rows under the picture can need more room than there is.
            // What does not fit is cut off here instead of being drawn over the buttons below.
            clip: true
            Flow {
                id: previewTopControls
                Layout.fillWidth: true
                spacing: 8
                FlatButton {
                    objectName: "previewPreviousButton"
                    text: "이전"
                    enabled: window.app && window.app.library.canPrevious
                    tip: "이전 미디어 (←)"
                    onClicked: {
                        window.app.library.previousItem()
                    }
                }
                FlatButton {
                    objectName: "previewNextButton"
                    text: "다음"
                    enabled: window.app && window.app.library.canNext
                    tip: "다음 미디어 (→)"
                    onClicked: {
                        window.app.library.nextItem()
                    }
                }
                PreviewZoomControls { preview: selectedMedia }
            }
            MediaPreview {
                id: selectedMedia
                objectName: "selectedMedia"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 24
                sourceUrl: window.app ? window.app.library.selectedPreviewUrl : window.selectedThumb
                mediaType: window.app ? window.app.library.selectedMediaType : "photo"
                sourcePixelWidth: window.app ? window.app.library.selectedPixelWidth : 0
                sourcePixelHeight: window.app ? window.app.library.selectedPixelHeight : 0
                sourceRawWidth: window.app ? window.app.library.selectedRawWidth : 0
                sourceRawHeight: window.app ? window.app.library.selectedRawHeight : 0
                missingNote: window.app ? window.app.library.selectedMissingNote : ""
                // Only the opened item's own load. A folder-wide scan used to keep the
                // spinner on a missing file for as long as the scan ran.
                externalBusy: window.app ? window.app.library.selectionBusy : false
                playing: previewDialog.visible && window.windowShown && !saveReviewDialog.visible
            }
            FocusScrollView {
                id: previewMetaScroll
                objectName: "previewMetaScroll"
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(previewMetaColumn.implicitHeight,
                                                Math.max(36, previewContentColumn.height - previewTopControls.height - 48))
                Layout.maximumHeight: Math.max(36, previewContentColumn.height - previewTopControls.height - 48)
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical.policy: previewMetaColumn.implicitHeight > height + 2
                    ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff

                ColumnLayout {
                    id: previewMetaColumn
                    width: previewMetaScroll.availableWidth
                    spacing: 8
                    PreviewMetadataButton {
                        objectName: "previewAuthorButton"
                        Layout.maximumWidth: previewMetaColumn.width
                        Layout.alignment: Qt.AlignLeft
                        visible: text.length > 0
                        text: window.app && window.app.library.selectedAuthor ? "@" + window.app.library.selectedAuthor : ""
                        font.bold: true
                        hoverForeground: Theme.accent
                        tip: qsTr("작성자 모아보기")
                        Accessible.name: qsTr("작성자 %1 모아보기").arg(text)
                        onClicked: {
                            window.applyFilters({ author: window.app.library.selectedAuthor })
                            previewDialog.close()
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: text.length > 0
                        text: window.app ? window.app.library.selectedPublicInfo : ""
                        textFormat: Text.PlainText
                        elide: Text.ElideMiddle
                        color: Theme.textMuted
                        font.pixelSize: Theme.fontCaption
                    }
                    ScrollView {
                        id: bodyScroll
                        objectName: "previewBodyScroll"
                        SmoothWheel { flickable: bodyScroll.contentItem as Flickable }
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.min(140, previewDialog.availableHeight * 0.25,
                                                        Math.max(1, bodyText.implicitHeight))
                        visible: previewDialog.detailsVisible && window.app && window.app.library.selectedBody.length > 0
                        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                        ScrollBar.vertical.policy: bodyText.implicitHeight > height + 2 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                        TextArea {
                            id: bodyText
                            objectName: "previewBodyText"
                            persistentSelection: true
                            onTextChanged: if (previewDialog.visible) Qt.callLater(previewDialog.revealMatch)
                            width: bodyScroll.availableWidth
                            text: window.app ? window.app.library.selectedBody : ""
                            textFormat: TextEdit.PlainText
                            readOnly: true
                            wrapMode: TextEdit.Wrap
                            selectByMouse: true
                            color: Theme.text
                            selectionColor: Theme.accent
                            selectedTextColor: "white"
                            font.pixelSize: Theme.fontSmall
                            background: null
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: window.app ? window.app.library.status : ""
                        textFormat: Text.PlainText
                        visible: text.length > 0 && text !== previewDialog.notice
                        wrapMode: Text.WordWrap
                        color: Theme.textMuted
                    }
                    Label {
                        visible: window.app && text.length > 0 && !window.app.library.selectionBusy && !selectedMedia.unavailable
                        text: window.app ? window.app.library.selectedMissingNote : ""
                        textFormat: Text.PlainText
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                        color: Theme.textMuted
                    }
                }
            }
        }
    }

    Connections {
        target: window.app ? window.app.library : null
        function onChanged() {
            // A filter or account change clears the selection. An empty preview
            // would otherwise say the file is gone while the list reloads.
            if (previewDialog.visible && window.app && !window.app.library.selectionBusy
                    && window.app.library.selectedKey.length === 0)
                previewDialog.close()
        }
    }

    Popup {
        id: datePickerPopup
        objectName: "galleryDatePickerPopup"
        parent: popupHost
        width: 324
        margins: 8
        padding: 12
        // Fit six weeks below a second row of filters at the minimum height.
        readonly property bool compactCalendar: window.height < 530
        verticalPadding: compactCalendar ? Theme.gapSmall : Theme.gap
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        property var targetField: null
        property int viewYear: 2026
        property int viewMonth: 0
        property int startingDay: 1
        property int focusedDay: 1
        property string todayIso: ""
        readonly property int firstWeekday: dateInMonth(viewMonth, 1).getDay()
        readonly property int daysInMonth: dateInMonth(viewMonth + 1, 0).getDate()
        readonly property int tabDay: {
            const clamped = Math.max(1, Math.min(focusedDay, daysInMonth))
            return canChoose(formatIso(viewYear, viewMonth + 1, clamped)) ? clamped : Math.max(1, clamped - 1)
        }

        function dateInMonth(month, day) {
            // The Date constructor treats years below 100 as 1900-1999.
            const date = new Date(2000, 0, 1)
            date.setFullYear(viewYear, month, day)
            return date
        }

        function pad2(n) {
            return n < 10 ? "0" + n : String(n)
        }

        function formatIso(y, m, d) {
            return String(y).padStart(4, "0") + "-" + pad2(m) + "-" + pad2(d)
        }

        function stepMonth(delta) {
            const next = dateInMonth(viewMonth + delta, 1)
            const year = next.getFullYear()
            if (year < 1 || year > 9999)
                return false
            viewYear = year
            viewMonth = next.getMonth()
            return true
        }

        function canChoose(iso) {
            // The catalog's end date needs a following day. A later start
            // also moves the end with it when both sides of the range are set.
            return iso !== "9999-12-31" || (targetField === dateFromFilter && !dateToFilter.text)
        }

        // Store the picked date (or "" to clear it) as the start or the end of the range.
        function choose(iso) {
            if (!canChoose(iso))
                return
            const start = targetField === dateFromFilter
            close()
            window.applyFilters(start ? { from: iso } : { to: iso })
        }

        function focusDay(day) {
            if (day < 1) {
                if (!stepMonth(-1))
                    return
                day += daysInMonth
            } else if (day > daysInMonth) {
                day -= daysInMonth
                if (!stepMonth(1))
                    return
            }
            focusedDay = Math.max(1, Math.min(day, daysInMonth))
            const item = datePickerDays.itemAt(firstWeekday + day - 1)
            if (item && item.enabled)
                item.forceActiveFocus()
        }

        onOpened: {
            const date = formatIso(viewYear, viewMonth + 1, startingDay)
            focusDay(canChoose(date) ? startingDay : startingDay - 1)
            Qt.callLater(place)
        }

        function place() {
            if (!targetField || !popupHost)
                return
            const pos = targetField.mapToItem(popupHost, 0, 0)
            const below = pos.y + targetField.height + 6
            const bottomLimit = popupHost.height - Math.max(height, implicitHeight) - margins
            const rightLimit = popupHost.width - width - margins
            let left = Math.max(margins, Math.min(rightLimit, pos.x))
            // A visible update notice can still leave too little room below
            // the field. In that case keep the active date visible beside it.
            if (below > bottomLimit) {
                if (pos.x + targetField.width + 6 <= rightLimit)
                    left = pos.x + targetField.width + 6
                else if (pos.x - width - 6 >= margins)
                    left = pos.x - width - 6
            }
            x = left
            y = Math.max(margins, Math.min(bottomLimit, below))
        }

        onHeightChanged: if (visible) Qt.callLater(place)
        Connections {
            target: popupHost
            enabled: datePickerPopup.visible
            function onWidthChanged() { Qt.callLater(datePickerPopup.place) }
            function onHeightChanged() { Qt.callLater(datePickerPopup.place) }
        }
        Connections {
            target: dateActions
            enabled: datePickerPopup.visible
            function onXChanged() { Qt.callLater(datePickerPopup.place) }
            function onYChanged() { Qt.callLater(datePickerPopup.place) }
        }
        Connections {
            target: galleryTools.contentItem as Flickable
            enabled: datePickerPopup.visible
            function onContentYChanged() { Qt.callLater(datePickerPopup.place) }
        }
        Connections {
            // Update notifications can arrive while the calendar is already open.
            target: pages
            enabled: datePickerPopup.visible
            function onYChanged() { Qt.callLater(datePickerPopup.place) }
        }

        function openFor(field) {
            window.stopWheel()
            targetField = field
            const now = new Date()
            todayIso = formatIso(now.getFullYear(), now.getMonth() + 1, now.getDate())
            const raw = field && field.text ? String(field.text).trim() : ""
            const fallback = field === dateToFilter && dateFromFilter.text
                ? String(dateFromFilter.text).trim()
                : (field === dateFromFilter && dateToFilter.text ? String(dateToFilter.text).trim() : "")
            const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw || fallback)
            if (match) {
                viewYear = Number(match[1])
                viewMonth = Math.max(0, Math.min(11, Number(match[2]) - 1))
                startingDay = Math.max(1, Math.min(daysInMonth, Number(match[3])))
            } else {
                viewYear = now.getFullYear()
                viewMonth = now.getMonth()
                startingDay = now.getDate()
            }
            focusedDay = startingDay
            place()
            open()
        }

        background: Card {
            color: Theme.dialog
            border.color: Theme.lineStrong
        }

        contentItem: ColumnLayout {
            spacing: datePickerPopup.compactCalendar ? Theme.gapTiny : Theme.gapSmall
            RowLayout {
                Layout.fillWidth: true
                spacing: 4
                FlatButton {
                    objectName: "datePickerPrevYear"
                    text: "«"
                    Accessible.name: "이전 해"
                    implicitWidth: 32
                    implicitHeight: 30
                    leftPadding: 0
                    rightPadding: 0
                    enabled: datePickerPopup.viewYear > 1
                    onClicked: datePickerPopup.stepMonth(-12)
                }
                FlatButton {
                    objectName: "datePickerPrevMonth"
                    text: "‹"
                    Accessible.name: "이전 달"
                    implicitWidth: 32
                    implicitHeight: 30
                    leftPadding: 0
                    rightPadding: 0
                    enabled: datePickerPopup.viewYear > 1 || datePickerPopup.viewMonth > 0
                    onClicked: datePickerPopup.stepMonth(-1)
                }
                Label {
                    objectName: "datePickerHeaderLabel"
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: datePickerPopup.viewYear + "년 " + (datePickerPopup.viewMonth + 1) + "월"
                    font.bold: true
                    font.pixelSize: Theme.fontBody
                }
                FlatButton {
                    objectName: "datePickerNextMonth"
                    text: "›"
                    Accessible.name: "다음 달"
                    implicitWidth: 32
                    implicitHeight: 30
                    leftPadding: 0
                    rightPadding: 0
                    enabled: datePickerPopup.viewYear < 9999 || datePickerPopup.viewMonth < 11
                    onClicked: datePickerPopup.stepMonth(1)
                }
                FlatButton {
                    objectName: "datePickerNextYear"
                    text: "»"
                    Accessible.name: "다음 해"
                    implicitWidth: 32
                    implicitHeight: 30
                    leftPadding: 0
                    rightPadding: 0
                    enabled: datePickerPopup.viewYear < 9999
                    onClicked: datePickerPopup.stepMonth(12)
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 7
                rowSpacing: datePickerPopup.compactCalendar ? 1 : 2
                columnSpacing: 2
                Repeater {
                    model: ["일", "월", "화", "수", "목", "금", "토"]
                    delegate: Label {
                        required property string modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 34
                        horizontalAlignment: Text.AlignHCenter
                        text: modelData
                        font.pixelSize: Theme.fontTiny
                        color: Theme.textFaint
                    }
                }
                Repeater {
                    id: datePickerDays
                    model: 42
                    delegate: Rectangle {
                        id: dayCell
                        required property int index
                        readonly property int dayNumber: index - datePickerPopup.firstWeekday + 1
                        readonly property bool validDay: dayNumber >= 1 && dayNumber <= datePickerPopup.daysInMonth
                        readonly property string isoDate: validDay
                            ? datePickerPopup.formatIso(datePickerPopup.viewYear, datePickerPopup.viewMonth + 1, dayNumber)
                            : ""
                        readonly property bool selectedDay: validDay && datePickerPopup.targetField
                            && datePickerPopup.targetField.text === isoDate
                        readonly property bool isToday: validDay && isoDate === datePickerPopup.todayIso
                        objectName: validDay ? "datePickerDay_" + dayNumber : ""
                        Layout.fillWidth: true
                        Layout.preferredWidth: 34
                        Layout.preferredHeight: datePickerPopup.compactCalendar ? 26 : 30
                        radius: Theme.radiusSmall
                        enabled: validDay && datePickerPopup.canChoose(isoDate)
                        // Qt cannot remove a tab stop while it still has focus.
                        // Release the old day as soon as the new one takes focus.
                        activeFocusOnTab: activeFocus || (enabled && dayNumber === datePickerPopup.tabDay)
                        onActiveFocusChanged: if (activeFocus && validDay) datePickerPopup.focusedDay = dayNumber
                        Accessible.ignored: !validDay
                        Accessible.role: Accessible.Button
                        Accessible.name: validDay
                            ? datePickerPopup.viewYear + "년 " + (datePickerPopup.viewMonth + 1) + "월 " + dayNumber + "일"
                            : ""
                        Accessible.onPressAction: chooseDay()
                        border.width: activeFocus ? 2 : (!selectedDay && isToday ? 1 : 0)
                        border.color: activeFocus ? Theme.focus : Theme.textFaint
                        function chooseDay() {
                            if (enabled && datePickerPopup.targetField)
                                datePickerPopup.choose(isoDate)
                        }
                        Keys.onPressed: event => {
                            if (!validDay)
                                return
                            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                                chooseDay()
                                event.accepted = true
                            } else if (event.key === Qt.Key_Left) {
                                datePickerPopup.focusDay(dayNumber - 1)
                                event.accepted = true
                            } else if (event.key === Qt.Key_Right) {
                                datePickerPopup.focusDay(dayNumber + 1)
                                event.accepted = true
                            } else if (event.key === Qt.Key_Up) {
                                datePickerPopup.focusDay(dayNumber - 7)
                                event.accepted = true
                            } else if (event.key === Qt.Key_Down) {
                                datePickerPopup.focusDay(dayNumber + 7)
                                event.accepted = true
                            }
                        }
                        color: !validDay ? "transparent"
                            : (selectedDay ? Theme.accent : (dayMouse.containsMouse ? Theme.raised : "transparent"))
                        Label {
                            anchors.centerIn: parent
                            visible: dayCell.validDay
                            text: dayCell.validDay ? String(dayCell.dayNumber) : ""
                            font.pixelSize: Theme.fontCaption
                            font.bold: dayCell.selectedDay
                            color: !dayCell.enabled ? Theme.textDisabled : (dayCell.selectedDay ? "white" : Theme.text)
                        }
                        MouseArea {
                            id: dayMouse
                            anchors.fill: parent
                            hoverEnabled: dayCell.enabled
                            cursorShape: dayCell.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: dayCell.chooseDay()
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                FlatButton {
                    objectName: "datePickerToday"
                    Layout.fillWidth: true
                    implicitHeight: 32
                    text: "오늘"
                    onClicked: {
                        const now = new Date()
                        datePickerPopup.choose(datePickerPopup.formatIso(
                            now.getFullYear(), now.getMonth() + 1, now.getDate()))
                    }
                }
                FlatButton {
                    objectName: "galleryRecentWeek"
                    Layout.fillWidth: true
                    implicitHeight: 32
                    leftPadding: Theme.gapSmall
                    text: "최근 7일"
                    tip: "오늘까지 7일로 시작과 종료 날짜를 함께 변경"
                    onClicked: window.recentDays(7)
                }
                FlatButton {
                    objectName: "galleryRecentMonth"
                    Layout.fillWidth: true
                    implicitHeight: 32
                    leftPadding: Theme.gapSmall
                    text: "최근 30일"
                    tip: "오늘까지 30일로 시작과 종료 날짜를 함께 변경"
                    onClicked: window.recentDays(30)
                }
                FlatButton {
                    objectName: "datePickerClear"
                    Layout.fillWidth: true
                    implicitHeight: 32
                    text: "초기화"
                    onClicked: datePickerPopup.choose("")
                }
            }
        }
    }

    FolderDialog {
        id: folderDialog
        objectName: "saveFolderDialog"
        title: "미디어를 저장할 폴더"
        // Qt's own folder dialog stays on the drive it opened on, so a folder
        // on D: made C: unreachable. The Windows dialog lists every drive.
        onAccepted: if (window.app) window.app.setOutputFolder(selectedFolder.toString())
    }

    DeleteConfirmation {
        id: deleteConfirmation
        parent: popupHost
        app: window.app
    }
    AlikeConfirmation {
        id: alikeConfirmation
        parent: popupHost
        app: window.app
    }

    // A move to the Recycle Bin that started in the preview returns to it:
    // on the next photo after the move, on the same one after a cancel.
    property bool resumePreview: false

    Connections {
        target: window.app ? window.app.management : null
        function onDeleteConfirmationRequested() {
            window.resumePreview = previewDialog.visible
            selectedMedia.release()
            previewDialog.close()
            Qt.callLater(function() {
                if (!window.app || window.app.closing || !window.app.management.deleteConfirmationPending)
                    return
                // One '비슷함' photo is confirmed beside the photo its group keeps.
                if (window.app.management.deleteAlike.alike)
                    alikeConfirmation.open()
                else
                    deleteConfirmation.open()
            })
        }
        function onChanged() {
            if (!window.resumePreview || window.app.management.mutating
                    || window.app.management.deleteConfirmationPending)
                return
            window.resumePreview = false
            // Only with a photo to show: the library has already opened the one that took the place.
            if (window.app && !window.app.closing && window.currentScreen === 1 && !previewDialog.visible
                    && (window.app.library.selectionBusy || window.app.library.selectedKey.length > 0))
                previewDialog.open()
        }
    }

    function chooseSaveFolder() {
        if (!window.app)
            return
        const current = window.app.outputUrl
        if (current && String(current).length > 0)
            folderDialog.currentFolder = current
        folderDialog.open()
    }

    ConnectionDialog {
        id: connectionDialog
        objectName: "connectionDialog"
        parent: pageHost
        navigator: window
        accounts: window.app ? window.app.accounts : null
        app: window.app
    }

    PreferencesDialog {
        id: preferencesDialog
        parent: pageHost
        navigator: window
        app: window.app
        onScheduleRequested: scheduleDialog.open()
        onRunHistoryRequested: runHistoryDialog.open()
        onUnsavedRequested: window.openUnsaved("")
    }

    ScheduleDialog {
        id: scheduleDialog
        parent: pageHost
        navigator: window
        app: window.app
    }

    RunHistoryDialog {
        id: runHistoryDialog
        parent: pageHost
        navigator: window
        app: window.app
    }

    ShortcutHelp {
        id: shortcutHelp
        parent: pageHost
        navigator: window
    }

    StatisticsDialog {
        id: statisticsDialog
        objectName: "statisticsDialog"
        parent: pageHost
        navigator: window
        app: window.app
        onAuthorSelected: author => {
            window.currentScreen = 1
            window.applyFilters({ author: author })
            window.flashNotice("@" + author + " 작성자 모아보기를 적용했습니다.")
        }
        onDuplicateSelected: {
            window.currentScreen = 1
            if (window.app && !window.app.library.filterDuplicateOnly) {
                window.app.library.setDuplicateOnly(true)
            }
            window.flashNotice("중복 사진 모아보기를 적용했습니다.")
        }
    }

    SaveResultDialog {
        id: resultDialog
        onGalleryRequested: window.currentScreen = 1
        parent: pageHost
        navigator: window
        app: window.app
    }

    RelinkDialog {
        id: relinkDialog
        parent: popupHost
        app: window.app
    }

    SavedSearchDialog {
        id: savedSearchDialog
        parent: pageHost
        navigator: window
        onSearchApplied: window.currentScreen = 1
        app: window.app
    }

    SaveReviewDialog {
        id: saveReviewDialog
        objectName: "saveReviewDialog"
        parent: popupHost
        app: window.app
    }

    FlatDialog {
        id: storageDialog
        objectName: "storageDialog"
        parent: popupHost
        title: "저장 위치 확인"
        preferredWidth: 440
        windowMargin: 48
        footer: DialogButtons {
            FlatButton {
                id: storageContinue
                text: "계속"
                tone: "primary"
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            FlatButton {
                text: "취소"
                DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
            }
        }
        onOpened: storageContinue.forceActiveFocus()
        onAccepted: if (window.app) window.app.confirmStorage(true)
        onRejected: if (window.app) window.app.confirmStorage(false)
        Label {
            width: parent.width
            text: window.app ? window.app.confirmation : ""
            color: Theme.textMuted
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
        }
    }

    FlatDialog {
        id: repairDialog
        objectName: "repairDialog"
        parent: popupHost
        title: "기록 복구"
        preferredWidth: 460
        windowMargin: 48
        footer: DialogButtons {
            FlatButton {
                id: repairAccept
                text: "복구"
                tone: "primary"
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            FlatButton {
                text: "취소"
                DialogButtonBox.buttonRole: DialogButtonBox.RejectRole
            }
        }
        onOpened: repairAccept.forceActiveFocus()
        onAccepted: if (window.app) window.app.repairRecords()
        Label {
            width: parent.width
            text: "손상된 기록을 백업한 뒤 복구합니다. 저장한 파일은 그대로 남습니다."
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
        }
    }

    Connections {
        target: window.app ? window.app.library : null
        function onChanged() {
            const index = window.app.library.selectedIndex
            if (index >= 0 && gallery.currentIndex !== index) {
                gallery.currentIndex = index
                if (previewDialog.visible)
                    gallery.positionViewAtIndex(index, GridView.Contain)
            }
        }
    }

    Connections {
        target: window.app
        function onShutdownStarted() { window.rememberPlacement() }
        function onChanged() {
            if (window.app.closing) {
                selectedMedia.release()
                previewDialog.close()
                if (window.activePage)
                    window.currentScreen = 0
                updateNotice.close()
                storageDialog.close()
                repairDialog.close()
                folderDialog.close()
                deleteConfirmation.close()
                alikeConfirmation.close()
                duplicateHelp.close()
                datePickerPopup.close()
                if (localFolderLoader.item)
                    localFolderLoader.item.closeAll()
            }
        }
        function onLoginRequested() { connectionDialog.open() }
        // A retry runs on the save screen, where its progress shows.
        function onRetryStarted() { window.currentScreen = 0 }
        function onStorageConfirmationRequested() { storageDialog.open() }
        function onReviewReady() { saveReviewDialog.open() }
        function onReviewCleared() { saveReviewDialog.close() }
    }
}
