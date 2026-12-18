"""Prepare logo PNGs for the app.

usage: python tools/prepare_logos.py app/src/main/res <zanvar_src> [hariom_src]
  e.g. python tools/prepare_logos.py app/src/main/res C:/Aniruddha/Harmony/Zflow/client/public/zanvar-mark.png "C:/Aniruddha/Harmony/LOGOS/Hariom/Logo.jpg.jpeg"

- logo_zanvar.png : the Zanvar "Z" mark, resized.
- logo_hariom.png : white-on-transparent mask of the Hariom wings (tinted in the app),
                    with the "Transformation is Life" tagline cropped off.
                    Without hariom_src, a simple placeholder mask is drawn.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

MAX = 384


def fit(img, size=MAX):
    img = img.copy()
    img.thumbnail((size, size), Image.LANCZOS)
    return img


def zanvar(src, out):
    img = Image.open(src).convert("RGBA")
    fit(img).save(out, optimize=True)


def ink_rows(gray, threshold=128):
    w, h = gray.size
    px = gray.load()
    return [any(px[x, y] < threshold for x in range(0, w, 2)) for y in range(h)]


def hariom(src, out):
    gray = Image.open(src).convert("L")
    rows = ink_rows(gray)
    # Split into blocks of inked rows separated by blank gaps; keep the tallest (the emblem).
    blocks, start = [], None
    for y, inked in enumerate(rows + [False]):
        if inked and start is None:
            start = y
        elif not inked and start is not None:
            blocks.append((start, y))
            start = None
    # Merge blocks separated by small gaps (the antenna bars sit just above the frame).
    merged = []
    for b in blocks:
        if merged and b[0] - merged[-1][1] < gray.size[1] * 0.04:
            merged[-1] = (merged[-1][0], b[1])
        else:
            merged.append(b)
    top, bottom = max(merged, key=lambda b: b[1] - b[0])
    gray = gray.crop((0, top, gray.size[0], bottom))
    # Ink -> alpha, colour -> white, so the app can tint it.
    # JPEG black is ~30, not 0: stretch so strokes are fully opaque, and drop faint compression noise.
    alpha = gray.point(lambda v: 0 if 255 - v < 30 else min(255, int((255 - v) * 1.35)))
    bbox = alpha.point(lambda v: 255 if v > 40 else 0).getbbox()
    alpha = alpha.crop(bbox)
    mask = Image.new("RGBA", alpha.size, (255, 255, 255, 0))
    mask.putalpha(alpha)
    fit(mask).save(out, optimize=True)


def launcher(mask_path, out_dir):
    """Adaptive-icon foregrounds (432px = 108dp @ xxxhdpi): orange wings, and a white mono copy."""
    mask = Image.open(mask_path).convert("RGBA")
    logo = fit(mask, 206)  # whole logo inside the 72dp circle that round masks and the splash screen show
    for name, colour in (("ic_launcher_fg.png", (229, 96, 46)), ("ic_launcher_mono.png", (255, 255, 255))):
        tinted = Image.new("RGBA", logo.size, colour + (0,))
        tinted.putalpha(logo.getchannel("A"))
        canvas = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
        canvas.paste(tinted, ((432 - logo.width) // 2, (432 - logo.height) // 2), tinted)
        canvas.save(os.path.join(out_dir, name), optimize=True)


def placeholder(out):
    size = 256
    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((16, 40, size - 16, size - 16), radius=36, outline=(255, 255, 255, 255), width=14)
    for i, h in enumerate((22, 34, 46, 34, 22)):
        x = size // 2 - 48 + i * 24
        d.rectangle((x, 34 - h // 2, x + 9, 34), fill=(255, 255, 255, 255))
    try:
        font = ImageFont.truetype("arialbd.ttf", 84)
    except OSError:
        font = ImageFont.load_default()
    d.text((size // 2, 150), "HT", fill=(255, 255, 255, 255), font=font, anchor="mm")
    img.save(out, optimize=True)


if __name__ == "__main__":
    res, zsrc = sys.argv[1], sys.argv[2]
    out_dir = os.path.join(res, "drawable-nodpi")
    os.makedirs(out_dir, exist_ok=True)
    zanvar(zsrc, os.path.join(out_dir, "logo_zanvar.png"))
    files = ["logo_zanvar.png", "logo_hariom.png"]
    if len(sys.argv) > 3:
        hariom(sys.argv[3], os.path.join(out_dir, "logo_hariom.png"))
        launcher(os.path.join(out_dir, "logo_hariom.png"), out_dir)
        files += ["ic_launcher_fg.png", "ic_launcher_mono.png"]
    else:
        placeholder(os.path.join(out_dir, "logo_hariom.png"))
    for f in files:
        p = os.path.join(out_dir, f)
        print(f, Image.open(p).size, os.path.getsize(p) // 1024, "KB")
