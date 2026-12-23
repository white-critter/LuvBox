# LuvBox startup splash

The launcher draws a solid, rounded card, then places the heart, LuvBox
and the short description over it using one transparent mark at double
resolution. It draws the status and version once at the display scale.
Only the whole card fades in and out.

The message stays the same until the window opens. It says “새 버전으로
업데이트하는 중” on the first start of an update and “보관함을 여는 중”
for other starts. Both tools use the positions and wording in
`tools/launcher/splash.ini`.

Redraw with `.venv/Scripts/python.exe tools/draw_splash.py`. Add
`--preview .test-output/splash/preview.png` to see the composed result.
