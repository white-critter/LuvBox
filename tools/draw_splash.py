"""Draw the startup mark. Launcher.cs adds the solid card, status and version.

Run after changing the design: .venv/Scripts/python.exe tools/draw_splash.py
Add --preview FILE to also save one composed picture with sample text.
"""

from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.draw_icon import heart  # noqa: E402
from luvbox import __version__  # noqa: E402

TARGET = ROOT / "assets" / "splash"
SETTINGS = ROOT / "tools" / "launcher" / "splash.ini"
FONTS = ROOT / "assets" / "fonts" / "Pretendard"
SCALE = 2          # the saved mark, for sharp text up to 200% display scaling
OVERSAMPLE = 2     # shapes are drawn larger again and reduced, like the icon
TEXT = (241, 245, 255, 255)
STATUS = (181, 195, 219, 255)   # the launcher's run-time line, Launcher.cs Render
VERSION = (157, 173, 197, 255)  # the launcher's version in the corner, Launcher.cs Render
MUTED = (185, 198, 219, 255)
CARD = (27, 36, 51, 255)
BORDER = (74, 93, 120, 255)
MARK = (171, 200, 255, 255)


def read_settings(path=SETTINGS):
    """key=value lines; a repeated key keeps every value in order."""
    values = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values.setdefault(key.strip(), []).append(value.strip())
    return values


def numbers(settings, key):
    return tuple(int(part) for part in settings[key][0].split(","))


def _centered(draw, text, font, center_x, center_y, fill):
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    draw.text((center_x - (left + right) / 2, center_y - (top + bottom) / 2), text, font=font, fill=fill)


def mark_layer(settings):
    width, height = numbers(settings, "width")[0], numbers(settings, "height")[0]
    center_x, center_y = numbers(settings, "heart_center")
    heart_width = numbers(settings, "heart_width")[0]
    factor = SCALE * OVERSAMPLE
    size = (width * factor, height * factor)
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.polygon(heart(center_x * factor, center_y * factor, heart_width * factor / 19.5), fill=MARK)
    image = image.resize((width * SCALE, height * SCALE), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(image)
    wordmark = ImageFont.truetype(str(FONTS / "Pretendard-Bold.ttf"), numbers(settings, "wordmark_size")[0] * SCALE)
    tagline = ImageFont.truetype(str(FONTS / "Pretendard-Regular.ttf"), numbers(settings, "tagline_size")[0] * SCALE)
    middle = width * SCALE / 2
    _centered(draw, settings["wordmark"][0], wordmark, middle, numbers(settings, "wordmark_y")[0] * SCALE, TEXT)
    _centered(draw, settings["tagline"][0], tagline, middle, numbers(settings, "tagline_y")[0] * SCALE, MUTED)
    return image


def preview(settings, mark, status_key="status.open"):
    """Preview the mark with the launcher's solid background and wording."""
    left, top, width, height, radius = numbers(settings, "card")
    image = Image.new("RGBA", mark.size)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((left * SCALE, top * SCALE, (left + width) * SCALE, (top + height) * SCALE),
                           radius * SCALE, fill=CARD, outline=BORDER, width=SCALE)
    image.alpha_composite(mark)
    middle = image.width / 2
    regular = FONTS / "Pretendard-Regular.ttf"
    status = ImageFont.truetype(str(regular), numbers(settings, "status_size")[0] * SCALE)
    small = ImageFont.truetype(str(regular), numbers(settings, "version_size")[0] * SCALE)
    _centered(draw, settings[status_key][0], status, middle, numbers(settings, "status_y")[0] * SCALE, STATUS)
    version = __version__
    box = draw.textbbox((0, 0), version, font=small)
    draw.text((numbers(settings, "version_right")[0] * SCALE - box[2],
               numbers(settings, "version_y")[0] * SCALE - (box[1] + box[3]) / 2), version, font=small, fill=VERSION)
    return image


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    settings = read_settings()
    mark = mark_layer(settings)
    TARGET.mkdir(parents=True, exist_ok=True)
    mark.save(TARGET / "mark.png", optimize=True)
    print(TARGET / "mark.png")
    if "--preview" in arguments:
        destination = Path(arguments[arguments.index("--preview") + 1])
        destination.parent.mkdir(parents=True, exist_ok=True)
        backdrop = Image.new("RGBA", mark.size, (58, 76, 96, 255))
        Image.alpha_composite(backdrop, preview(settings, mark)).save(destination)
        light = Image.new("RGBA", mark.size, (236, 236, 236, 255))
        Image.alpha_composite(light, preview(settings, mark, "status.update")).save(
            destination.with_name(destination.stem + "-update" + destination.suffix))
        print(destination)


if __name__ == "__main__":
    main()
