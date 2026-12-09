"""Global film overlays, managed image assets, and a shared editor/render rasterizer."""
import hashlib
from functools import lru_cache
import io
import math
import os
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont, ImageOps

from .core import ROOT, config, inside

MAX_OVERLAYS = 64
MAX_IMAGE_BYTES = 32 * 1024 * 1024
ASSET_FOLDER = "travel-overlay-assets"
IMAGE_TYPES = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
ASSET_ID = re.compile(r"[a-f0-9]{64}\.(?:png|jpg|webp)")
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


def ordered_overlays(film):
    return sorted(film.get("overlays", []), key=lambda entry: entry["layer"])


def overlay_frames(item, fps):
    return round(item["start_ms"] * fps / 1000), round(item["end_ms"] * fps / 1000)


def validate_overlay(item, duration):
    def integer(key, lower, upper):
        value = item.get(key)
        if type(value) is not int or not lower <= value <= upper:
            raise ValueError(f"Invalid overlay {key}.")
        return value

    def number(key, lower, upper):
        value = item.get(key)
        if type(value) not in (int, float) or not lower <= value <= upper:
            raise ValueError(f"Invalid overlay {key}.")
        return value

    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not 1 <= len(item["id"]) <= 80:
        raise ValueError("Each overlay requires an ID.")
    start = integer("start_ms", 0, duration - 1)
    integer("end_ms", start + 1, duration)
    integer("layer", 0, MAX_OVERLAYS - 1)
    if type(item.get("visible")) is not bool:
        raise ValueError("Choose whether the overlay is visible.")
    x, y = number("x", 0, 1), number("y", 0, 1)
    if x + number("width", .01, 1) > 1.000001 or y + number("height", .01, 1) > 1.000001:
        raise ValueError("Keep the overlay bounds inside the video frame.")
    if item.get("type") == "image":
        if not isinstance(item.get("asset"), str) or not ASSET_ID.fullmatch(item["asset"]):
            raise ValueError("Choose an imported overlay image.")
        if type(item.get("rotation")) is not int or item["rotation"] not in (0, 90, 180, 270):
            raise ValueError("Choose an image rotation in 90-degree steps.")
        number("opacity", 0, 1)
    elif item.get("type") == "text":
        if not isinstance(item.get("text"), str) or len(item["text"]) > 1000:
            raise ValueError("Overlay text must contain at most 1000 characters.")
        if item.get("font_family") not in ("sans", "serif", "cjk") or item.get("align") not in ("left", "center", "right"):
            raise ValueError("Choose a supported overlay font and alignment.")
        for key in ("bold", "italic", "background_enabled"):
            if type(item.get(key)) is not bool:
                raise ValueError(f"Invalid overlay {key}.")
        for key in ("text_color", "background_color"):
            if not isinstance(item.get(key), str) or not HEX_COLOR.fullmatch(item[key]):
                raise ValueError("Use a six-digit HEX overlay color.")
        integer("font_size", 12, 250)
        integer("padding", 0, 100)
        integer("radius", 0, 150)
        number("text_opacity", 0, 1)
        number("background_opacity", 0, 1)
    else:
        raise ValueError("Choose Text or Image overlay.")


def validate_overlays(items, duration):
    if not isinstance(items, list) or len(items) > MAX_OVERLAYS:
        raise ValueError(f"A film can contain up to {MAX_OVERLAYS} overlays.")
    ids = set()
    for item in items:
        validate_overlay(item, duration)
        if item["id"] in ids:
            raise ValueError("Overlay IDs must be unique.")
        ids.add(item["id"])


def retimed_overlays(film, duration):
    previous = film["duration_ms"]
    result = []
    for overlay in film.get("overlays", []):
        start = min(duration - 1, round(overlay["start_ms"] * duration / previous))
        end = max(start + 1, min(duration, round(overlay["end_ms"] * duration / previous)))
        result.append({**overlay, "start_ms": start, "end_ms": end})
    return result


def asset_path(folder, asset):
    if folder is None or not isinstance(asset, str) or not ASSET_ID.fullmatch(asset):
        raise ValueError("Invalid managed overlay image.")
    file = folder / asset
    if folder.is_symlink() or not inside(file, folder) or file.is_symlink():
        raise ValueError("Invalid managed overlay image path.")
    return file


def read_asset(folder, asset):
    file = asset_path(folder, asset)
    if not file.is_file():
        raise ValueError(f"Missing overlay image {asset}. Select the overlay and choose Replace image.")
    return file


def import_image(folder, data):
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Choose a PNG, JPEG, or WebP image up to 32 MB.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            extension = IMAGE_TYPES.get(image.format)
            if not extension or image.width * image.height > 24_000_000 or getattr(image, "is_animated", False):
                raise ValueError("Choose a still PNG, JPEG, or WebP image with at most 24 megapixels.")
            image.load()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("Could not read the overlay image.") from error
    asset = hashlib.sha256(data).hexdigest() + "." + extension
    target = asset_path(folder, asset)
    if not target.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as file:
            file.write(data)
            temporary = Path(file.name)
        try:
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return asset


def overlay_assets(edit):
    return {entry["asset"] for entry in edit.get("overlays", []) if entry["type"] == "image"}


def transfer_assets(edit, source, destination, *, recovering=False, protect=lambda path: path):
    for asset in overlay_assets(edit):
        if recovering and asset_path(destination, asset).is_file():
            continue
        if recovering and not asset_path(source, asset).is_file():
            continue  # Keep the reference so the editor can offer Replace image.
        path = read_asset(source, asset)
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError("Overlay image exceeds the 32 MB size limit.")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != asset.partition(".")[0]:
            raise ValueError("Overlay image contents do not match the saved reference. Replace the image.")
        protect(asset_path(destination, asset))
        import_image(destination, data)


def overlay_font(item):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    linux = Path("/usr/share/fonts")
    cjk = item["font_family"] == "cjk" or bool(CJK.search(item["text"]))
    bold, italic = item["bold"], item["italic"]
    custom = config().get("overlay_cjk_font") if cjk else None
    if custom:
        path = ROOT / Path(custom).expanduser()
        if not path.is_file():
            raise ValueError("The configured overlay_cjk_font is missing.")
        return path, italic, bold

    if cjk:
        paths = [windows / ("msjhbd.ttc" if bold else "msjh.ttc"),
                 linux / "opentype/noto" / ("NotoSansCJK-Bold.ttc" if bold else "NotoSansCJK-Regular.ttc"),
                 windows / "msjh.ttc", Path("/System/Library/Fonts/PingFang.ttc")]
    else:
        family = "times" if item["font_family"] == "serif" else "arial"
        suffix = "bi" if bold and italic else "bd" if bold else "i" if italic else ""
        name = "DejaVuSerif" if family == "times" else "DejaVuSans"
        style = "BoldItalic" if bold and italic else "Bold" if bold else "Italic" if italic else ""
        if family == "arial":
            style = style.replace("Italic", "Oblique")
        fallback = name + ("-" + style if style else "") + ".ttf"
        paths = [windows / (family + suffix + ".ttf"), linux / "truetype/dejavu" / fallback,
                 windows / (family + ".ttf"), linux / "truetype/dejavu" / (name + ".ttf")]
    for index, path in enumerate(paths):
        if path.is_file():
            return path, italic and (cjk or index >= 2), bold and index >= 2
    if cjk:
        raise ValueError("Install a Traditional Chinese font or set overlay_cjk_font in config.json.")
    raise ValueError("No overlay font is available. Install a system Sans or Serif font.")


def wrap_text(draw, value, face, width):
    # Keep word breaks where possible and permit wrapping CJK or a long word.
    lengths = lambda word: draw.textlength(word, font=face)
    result = []
    for paragraph in value.split("\n"):
        line = ""
        for word in re.findall(r"\s+|[^\s]+", paragraph):
            if line and lengths(line + word) > width:
                result.append(line.rstrip())
                line = ""
            if not line:
                word = word.lstrip()
            if lengths(word) > width:
                for character in word:
                    if line and lengths(line + character) > width:
                        result.append(line)
                        line = ""
                    line += character
            else:
                line += word
        result.append(line.rstrip())
    return "\n".join(result)


@lru_cache(maxsize=8)
def decoded_image(path, modified, size):
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original)
        image.thumbnail((3840, 2160), Image.Resampling.LANCZOS)
        return image.convert("RGBA")


def raster_overlay(item, aspect, folder):
    # Read pixels once at a canonical frame height to keep text wrapping and
    # proportions identical across editor, preview profiles and final export.
    reference_height = min(1080, 3840 / aspect)
    scale = reference_height / 1080
    width, height = max(1, round(item["width"] * reference_height * aspect)), max(1, round(item["height"] * reference_height))
    canvas = Image.new("RGBA", (width, height))
    if item["type"] == "image":
        path = read_asset(folder, item["asset"])
        stat = path.stat()
        image = decoded_image(path, stat.st_mtime_ns, stat.st_size).rotate(-item["rotation"], expand=True)
        image = ImageOps.contain(image, canvas.size, Image.Resampling.LANCZOS)
        if item["opacity"] < 1:
            image.putalpha(image.getchannel("A").point(lambda value: round(value * item["opacity"])))
        canvas.alpha_composite(image, ((width - image.width) // 2, (height - image.height) // 2))
        return canvas

    path, slant, heavy = overlay_font(item)
    size = max(1, round(item["font_size"] * scale))
    face = ImageFont.truetype(str(path), size)
    pad = min(round(item["padding"] * scale), (width - 1) // 2, (height - 1) // 2) if item["background_enabled"] else 0
    inset = round(size * .20) if slant else 0
    draw = ImageDraw.Draw(canvas)
    text = wrap_text(draw, item["text"], face, max(1, width - 2 * pad - inset - 2))
    if not text.strip():
        return canvas
    spacing = max(2, size // 6)
    stroke = max(1, size // 32) if heavy else 0
    x0, y0, x1, y1 = draw.multiline_textbbox((0, 0), text, font=face, spacing=spacing,
                                              align=item["align"], stroke_width=stroke)
    # Pillow can measure fractional text bounds, but image dimensions must be whole pixels.
    text_width = min(width - 2 * pad, math.ceil(x1 - x0 + inset))
    text_height = min(height - 2 * pad, math.ceil(y1 - y0))
    box_width, box_height = text_width + 2 * pad, text_height + 2 * pad
    x = {"left": 0, "center": (width - box_width) // 2, "right": width - box_width}[item["align"]]
    if item["background_enabled"] and box_width and box_height:
        draw.rounded_rectangle((x, 0, x + box_width - 1, box_height - 1), radius=round(item["radius"] * scale),
                               fill=(*ImageColor.getrgb(item["background_color"]), round(255 * item["background_opacity"])))
    if not text_width or not text_height:
        return canvas
    mask = Image.new("L", (text_width, text_height))
    ImageDraw.Draw(mask).multiline_text((-x0, -y0), text, font=face, fill=255,
                                        spacing=spacing, align=item["align"], stroke_width=stroke)
    if slant:
        mask = mask.transform(mask.size, Image.Transform.AFFINE,
                              (1, .18, -inset, 0, 1, 0), Image.Resampling.BICUBIC)
    tint = Image.new("RGBA", mask.size, ImageColor.getrgb(item["text_color"]))
    tint.putalpha(mask.point(lambda value: round(value * item["text_opacity"])))
    canvas.alpha_composite(tint, (x + pad, pad))
    return canvas
