pragma Singleton

import QtQuick

// One palette shared by the window, popups, previews and controls.
QtObject {
    property bool useDark: false
    readonly property bool dark: useDark
    readonly property string iconFamily: "Segoe MDL2 Assets"
    readonly property color window: dark ? "#131923" : "#ffffff"
    readonly property color windowTop: dark ? "#131923" : "#ffffff"
    readonly property color sidebar: dark ? "#192231" : "#f0f3f9"
    readonly property color card: dark ? "#1b2433" : "#ffffff"
    readonly property color cardTop: dark ? "#1b2433" : "#ffffff"
    readonly property color well: dark ? "#111822" : "#f4f6fa"
    readonly property color field: dark ? "#212e41" : "#f0f3f9"
    readonly property color fieldDisabled: dark ? "#1b2332" : "#f6f8fc"
    readonly property color raised: dark ? "#243145" : "#f0f3f9"
    readonly property color raisedHover: dark ? "#303f57" : "#e4eaf4"
    readonly property color raisedPressed: dark ? "#344762" : "#d6deec"
    readonly property color hover: dark ? "#29384e" : "#e5ebf5"
    readonly property color dialog: dark ? "#1b2433" : "#ffffff"
    readonly property color dialogTop: dark ? "#1b2433" : "#ffffff"
    readonly property color line: dark ? "#2e3c52" : "#dbe3ef"
    readonly property color lineStrong: dark ? "#4a5d78" : "#b3bfd4"
    readonly property color text: dark ? "#f1f5ff" : "#18263e"
    readonly property color textMuted: dark ? "#b5c3db" : "#53627a"
    readonly property color textFaint: dark ? "#9dadc5" : "#5e6c85"
    readonly property color textDisabled: dark ? "#7b8da9" : "#8996ab"
    readonly property color accent: dark ? "#3967d6" : "#2757c2"
    readonly property color accentTop: dark ? "#3967d6" : "#2757c2"
    readonly property color accentBase: dark ? "#3967d6" : "#2757c2"
    readonly property color glow: dark ? "#588aff" : "#447aff"
    readonly property color accentPressed: dark ? "#2853b5" : "#183d95"
    readonly property color accentDisabled: dark ? "#253953" : "#e3eafa"
    readonly property color accentSoft: dark ? "#273f6d" : "#dce7ff"
    readonly property color accentSoftHover: dark ? "#305086" : "#d0e0ff"
    readonly property color accentLine: dark ? "#557fcd" : "#89a9ef"
    readonly property color accentText: dark ? "#abc8ff" : "#204fd0"
    readonly property color focus: dark ? "#8db4ff" : "#2757c2"
    readonly property color error: dark ? "#ff99a8" : "#b32136"
    readonly property color notice: dark ? "#f3c26c" : "#8b5100"
    readonly property color good: dark ? "#80dbb4" : "#11613f"
    readonly property color errorSoft: dark ? "#402630" : "#ffebee"
    readonly property color noticeSoft: dark ? "#3b3021" : "#fff3de"
    readonly property color goodSoft: dark ? "#173b34" : "#e0f6ec"
    readonly property color link: dark ? "#9dbfff" : "#204aba"
    readonly property color scrim: "#aa101a2b"
    readonly property color star: "#ffda71"
    readonly property color keepFill: "#176347"
    readonly property color alikeFill: "#485771"
    readonly property color edgeLight: Qt.rgba(1, 1, 1, dark ? 0.04 : 0.0)
    readonly property real mainGlow: 0.025
    readonly property int mainGlowStep: 1

    // Spacing. Controls in a row sit `gapSmall` apart, blocks `gap` or `gapLarge`.
    readonly property int gapTiny: 4
    readonly property int gapSmall: 8
    readonly property int gap: 12
    readonly property int gapLarge: 16
    readonly property int gapSection: 24
    readonly property int pageMargin: 24
    readonly property int cardPadding: 20
    readonly property int dialogPadding: 24

    // Corners.
    readonly property int radiusSmall: 6
    readonly property int radiusControl: 8
    readonly property int radiusCard: 12
    readonly property int radiusDialog: 16

    // Type sizes in pixels.
    readonly property int fontDisplay: 28    // a big number that is the point of a card
    readonly property int fontPage: 25
    readonly property int fontTitle: 22      // a screen's title
    readonly property int fontHeading: 18    // a dialog's title, a status headline
    readonly property int fontSection: 15    // a section inside a card or dialog
    readonly property int fontBody: 14
    readonly property int fontSmall: 13
    readonly property int fontCaption: 12
    readonly property int fontTiny: 11

    // Heights.
    readonly property int controlHeight: 36  // buttons, chips, switches
    readonly property int compactHeight: 28  // a button inside a list row or a status line
    readonly property int inputHeight: 40    // text fields and lists
    readonly property int largeHeight: 44    // the full-width main action
    readonly property int titleBarHeight: 60
}
