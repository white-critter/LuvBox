pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls

// The app's button. `tone` sets how much it stands out:
//   primary  the single main action of a screen or dialog
//   quiet    ordinary actions (the default)
//   ghost    actions that should recede: close, cancel, a link beside text
//   danger   a destructive action that sits among other actions
//   nav      the screen tabs in the title bar
//   chip     a filter that is on (checked, or `chosen`) or off
//   soft     an action worth noticing on a screen whose main action is another one
Button {
    id: control
    property string glyph: ""
    property string tone: "quiet"
    // The full-width main action of a page is taller than buttons in a row.
    property bool large: false
    // A button inside a list row or a status line is smaller than one in a row of its own.
    property bool compact: false
    // A chip whose filter is applied without the button itself being checkable.
    property bool chosen: false
    property bool understated: false
    // False for a chip that only opens something: being open is not a filter being on.
    property bool checkLights: true
    readonly property bool lit: tone === "soft" || (tone === "chip" && ((checked && checkLights) || chosen))
    // A button that opens a menu or a panel carries the same arrow as a list;
    // the arrow points up while what it opened is showing.
    property bool dropdown: false
    property bool dropdownOpen: false
    property int elideMode: Text.ElideRight
    // A wide row in a list (a folder path) reads from the left; buttons keep their text centred.
    property int textAlignment: Text.AlignHCenter
    readonly property alias truncated: label.truncated
    // A line shown after the pointer rests on the button. It leaves when the
    // button is pressed and stays away until the pointer comes back, so it never
    // describes the state from before the click.
    property string tip: ""
    property bool tipSpent: false
    flat: true
    implicitHeight: large ? Theme.largeHeight : (compact ? Theme.compactHeight : Theme.controlHeight)
    leftPadding: compact ? 12 : (tone === "chip" ? 14 : 16)
    rightPadding: dropdown ? leftPadding + 18 : leftPadding
    font.bold: tone === "primary" || (tone === "nav" && checked)
    font.pixelSize: large ? Theme.fontSection : (compact ? Theme.fontSmall : Theme.fontBody)
    // Enter presses the button that has the keys, as Space does. A dialog puts the keys on its
    // main or its cancelling button when it opens, and Enter did nothing there.
    Keys.onReturnPressed: event => {
        if (!event.isAutoRepeat || control.autoRepeat)
            control.click()
    }
    Keys.onEnterPressed: event => {
        if (!event.isAutoRepeat || control.autoRepeat)
            control.click()
    }
    // Only a press under the pointer spends the tip; a key press must not hide the next one.
    onPressed: if (pointer.hovered) tipSpent = true
    ToolTip.visible: tip.length > 0 && pointer.hovered && !tipSpent
    ToolTip.delay: 500
    ToolTip.text: tip
    HoverHandler {
        id: pointer
        cursorShape: control.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onHoveredChanged: if (!hovered) control.tipSpent = false
    }
    background: Rectangle {
        id: face
        radius: Theme.radiusControl
        border.width: control.visualFocus ? 2 : control.understated ? 0 : (control.tone === "chip" || control.tone === "soft" ? 1 : 0)
        border.color: control.visualFocus ? Theme.focus : (control.lit ? Theme.accentLine : Theme.line)
        color: {
            if (control.tone === "primary") {
                if (!control.enabled)
                    return Theme.accentDisabled
                return control.down ? Theme.accentPressed : (control.hovered ? Theme.accentHover : Theme.accent)
            }
            if (control.tone === "chip" || control.tone === "soft") {
                if (!control.enabled)
                    return Theme.fieldDisabled
                if (control.lit)
                    return control.hovered ? Theme.accentSoftHover : Theme.accentSoft
                return control.down || control.hovered ? Theme.hover : control.understated ? "transparent" : Theme.field
            }
            if (control.tone === "nav") {
                if (control.down)
                    return Theme.raised
                return control.hovered && control.enabled && !control.checked ? Theme.hover : "transparent"
            }
            if (control.tone === "ghost" || control.tone === "danger") {
                if (!control.enabled)
                    return "transparent"
                if (control.down)
                    return Theme.raisedPressed
                return control.hovered ? Theme.hover : "transparent"
            }
            if (!control.enabled)
                return Theme.fieldDisabled
            if (control.down)
                return Theme.raisedPressed
            return control.hovered ? Theme.raisedHover : Theme.raised
        }
        // Keep keyboard focus distinct on a solid primary button.
        Rectangle {
            anchors.fill: parent
            anchors.margins: 3
            radius: Math.max(0, parent.radius - 3)
            visible: control.tone === "primary" && control.visualFocus
            color: "transparent"
            border.color: "white"
            border.width: 2
        }
        Rectangle {
            visible: control.tone === "nav" && control.checked
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 2
            width: Math.max(16, parent.width - 28)
            height: 2
            radius: height / 2
            color: Theme.accent
        }
    }
    Loader {
        active: control.dropdown
        x: control.width - width - 14
        y: (control.height - height) / 2
        width: 10
        height: 6
        sourceComponent: Canvas {
            id: arrow
            rotation: control.dropdownOpen ? 180 : 0
            readonly property color stroke: !control.enabled ? Theme.textDisabled
                : (control.lit ? Theme.accentText : Theme.textMuted)
            onStrokeChanged: requestPaint()
            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                ctx.beginPath()
                ctx.moveTo(1, 1)
                ctx.lineTo(width / 2, height - 1)
                ctx.lineTo(width - 1, 1)
                ctx.lineWidth = 1.25
                ctx.lineJoin = "round"
                ctx.strokeStyle = stroke
                ctx.stroke()
            }
        }
    }
    contentItem: Text {
        id: label
        leftPadding: control.glyph.length ? 22 : 0
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: control.glyph
            color: label.color
            font.family: Theme.iconFamily
            font.pixelSize: Theme.fontBody
            visible: text.length > 0
        }
        text: control.text
        textFormat: Text.PlainText
        font: control.font
        color: {
            if (!control.enabled)
                return control.tone === "primary" ? Theme.textMuted : Theme.textDisabled
            if (control.tone === "primary")
                return "white"
            if (control.tone === "danger")
                return Theme.error
            if (control.lit)
                return Theme.accentText
            if ((control.tone === "nav" && !control.checked) || control.tone === "ghost")
                return Theme.textMuted
            return Theme.text
        }
        horizontalAlignment: control.textAlignment
        verticalAlignment: Text.AlignVCenter
        elide: control.elideMode
    }
}
