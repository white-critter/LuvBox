import QtQuick

// A canvas keeps its pixels when a palette value read inside onPaint changes.
// Redraw open controls and cached placeholders on each theme switch.
Canvas {
    readonly property bool darkTheme: Theme.dark
    onDarkThemeChanged: requestPaint()
}
