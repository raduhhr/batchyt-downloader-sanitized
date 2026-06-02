#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\CascadiaMono.ttf",
        r"C:\Windows\Fonts\CascadiaMonoPL.ttf",
        r"C:\Windows\Fonts\consolab.ttf" if bold else r"C:\Windows\Fonts\consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def rounded(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    radius: int,
    fill,
    outline=None,
    width: int = 1,
) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def make_icon(size: int) -> Image.Image:
    scale = size / 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    margin = max(1, int(14 * scale))
    radius = max(4, int(34 * scale))
    rounded(
        gd,
        (margin, margin, size - margin, size - margin),
        radius,
        (124, 92, 255, 120),
    )
    if size > 32:
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(max(1, int(7 * scale)))))

    d = ImageDraw.Draw(img)
    rounded(
        d,
        (margin, margin, size - margin, size - margin),
        radius,
        (5, 3, 7, 255),
        (142, 92, 255, 255),
        max(1, int(3 * scale)),
    )

    play = [
        (int(78 * scale), int(70 * scale)),
        (int(78 * scale), int(186 * scale)),
        (int(174 * scale), int(128 * scale)),
    ]
    if size <= 32:
        play = [
            (int(7 * scale), int(7 * scale)),
            (int(7 * scale), int(25 * scale)),
            (int(19 * scale), int(16 * scale)),
        ]
    d.polygon(play, fill=(124, 92, 255, 255))
    d.line(play + [play[0]], fill=(225, 214, 255, 255), width=max(1, int(4 * scale)))

    arrow_x = int(188 * scale)
    arrow_top = int(72 * scale)
    arrow_mid = int(154 * scale)
    arrow_bottom = int(196 * scale)
    arrow_width = max(2, int(18 * scale))
    if size <= 32:
        arrow_x = int(24 * scale)
        arrow_top = int(7 * scale)
        arrow_mid = int(21 * scale)
        arrow_bottom = int(27 * scale)
        arrow_width = max(2, int(4 * scale))

    cyan = (88, 230, 255, 255)
    d.line((arrow_x, arrow_top, arrow_x, arrow_mid), fill=cyan, width=arrow_width)
    d.polygon(
        [
            (arrow_x - max(3, int(28 * scale)), arrow_mid - max(1, int(2 * scale))),
            (arrow_x + max(3, int(28 * scale)), arrow_mid - max(1, int(2 * scale))),
            (arrow_x, arrow_bottom),
        ],
        fill=cyan,
    )
    if size > 32:
        d.rounded_rectangle(
            (int(146 * scale), int(210 * scale), int(226 * scale), int(224 * scale)),
            radius=max(2, int(7 * scale)),
            fill=(124, 92, 255, 255),
        )
    return img


def make_wizard_image(path: Path, size: tuple[int, int], small: bool = False) -> None:
    img = Image.new("RGB", size, (5, 3, 7))
    d = ImageDraw.Draw(img)
    w, h = size
    for y in range(h):
        purple = int(20 + 40 * y / max(1, h - 1))
        d.line((0, y, w, y), fill=(5 + purple // 8, 3, 10 + purple))

    for i in range(9):
        x = int(w * (0.12 + i * 0.1))
        d.line((x, 0, x - int(w * 0.35), h), fill=(21, 14, 36), width=1)

    accent = (140, 114, 255)
    purple = (124, 92, 255)
    blue = (125, 217, 255)
    rounded(d, (10, 10, w - 11, h - 11), 18 if not small else 8, None, purple, 2)
    d.line((18, h - 34, w - 18, h - 34), fill=accent, width=2)

    if small:
        icon = make_icon(min(w, h) - 10).resize((h - 12, h - 12), Image.LANCZOS)
        img.paste(icon.convert("RGB"), (6, 6), icon)
        d.text((h + 4, 18), "BatchYT", font=font(16, True), fill=(255, 247, 251))
        d.text((h + 4, 40), "installer", font=font(10), fill=blue)
    else:
        icon = make_icon(118)
        img.paste(icon.convert("RGB"), ((w - 118) // 2, 34), icon)
        d.text((24, 178), "BatchYT", font=font(26, True), fill=(255, 247, 251))
        d.text((24, 212), "DOWNLOADER", font=font(15, True), fill=blue)
        d.text((24, h - 66), "one file", font=font(13, True), fill=accent)
        d.text((24, h - 46), "dark install", font=font(13, True), fill=(214, 205, 255))

    img.save(path)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    sizes = [make_icon(size) for size in (16, 24, 32, 48, 64, 128, 256)]
    sizes[-1].save(ASSETS / "app_icon.png")
    sizes[-1].save(ASSETS / "app_icon.ico", sizes=[(im.width, im.height) for im in sizes])
    make_wizard_image(ASSETS / "wizard-image.bmp", (164, 314))
    make_wizard_image(ASSETS / "wizard-small-image.bmp", (55, 55), small=True)
    print(f"Generated assets in {ASSETS}")


if __name__ == "__main__":
    main()
