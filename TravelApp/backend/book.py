import io
import re
from pathlib import Path
from uuid import uuid4

from PIL import ImageColor

from .colors import COLOR_VERSION
from .core import atomic_json, config
from .film import fingerprint, reference
from .media import chronology
from .sampling import metrics, open_frame, rotate_picture, select, thumbnail

THEMES = {
    "Alpine": {"background": "#F1F5FA", "color": "#102948"},
    "Sand": {"background": "#FAF1E4", "color": "#3B2E22"},
    "Midnight": {"background": "#152D46", "color": "#F2F7FC"},
}
TEMPLATES = {"cover": 1, "chapter": 1, "single": 1, "pair": 2, "grid": 4, "closing": 0}
SIZES = {"A4": (210, 297), "A5": (148, 210)}
FONT_FAMILIES = {"sans": "Arial", "serif": "Georgia"}


def dimensions(options):
    width, height = SIZES[options["size"]]
    return (height, width) if options["orientation"] == "landscape" else (width, height)


def new_page(template, title="", photos=None, theme="Alpine", caption=""):
    return {"id": uuid4().hex, "template": template, "title": title,
            "caption": caption, "photos": photos or [], **THEMES[theme]}


def photo_reference(item, fitting="crop"):
    provenance = {key: item[key] for key in ("film_clip_id", "source_in_ms", "source_out_ms") if key in item}
    return {**reference(item), "frame_ms": item["analysis"].get("frame_ms", 0), "crop_x": .5,
            "crop_y": .5, "fit": fitting, "placement_id": uuid4().hex, **provenance}


def select_locked_still(store, item, start, end, checkpoint):
    """Pick a frame in an edited source window, using a bounded number of seeks."""
    import hashlib
    import json
    from subprocess import SubprocessError

    stamp = fingerprint(item["path"])
    key = hashlib.sha256(repr(("locked-book-frame-v1", COLOR_VERSION, stamp, start, end)).encode()).hexdigest()
    cache_path = store.cache / "book-frames" / f"{key}.json"
    try:
        frame = json.loads(cache_path.read_text(encoding="utf-8"))["frame_ms"]
        if type(frame) is int and start <= frame < end:
            return frame
    except (OSError, ValueError, TypeError, KeyError):
        pass
    offsets = dict.fromkeys([start + min(end - start - 1, round((end - start) * part))
                             for part in (.2, .5, .75)] + [start])
    candidates = []
    for frame in offsets:
        checkpoint()
        try:
            picture = open_frame(item["path"], "video", frame, display_color=True, end_ms=end)
        except (OSError, ValueError, SubprocessError):
            continue
        stats = metrics(picture)
        luminance = picture.convert("L").resize((1, 1)).getpixel((0, 0))
        candidates.append(((luminance > 18, stats["sharpness"] > .18, stats["quality"]), frame))
    if not candidates:
        raise ValueError("No decodable still lies inside the edited source window.")
    frame = max(candidates)[1]
    if fingerprint(item["path"]) != stamp:
        raise ValueError("The source changed while selecting a still. Try regenerating the layout.")
    thumbnail(store, item, frame)
    atomic_json(cache_path, {"frame_ms": frame})
    return frame


def generate_book(project, items, settings, required=()):
    if not items and not required:
        raise ValueError("Scan at least one usable source before generating a book.")
    title, page_count, density = settings["title"], settings["pages"], settings["density"]
    if type(page_count) is not int or not 3 <= page_count <= 60 or type(density) is not int or not 1 <= density <= 4:
        raise ValueError("Choose 3–60 pages and a photo density from one to four.")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Enter a title for the photobook.")
    theme, grouping = settings["theme"], settings["grouping"]
    fitting = settings.get("default_photo_fitting", "crop")
    if fitting not in ("fit", "crop"):
        raise ValueError("Choose Fit Photo or Fill Frame.")
    capacity = (page_count - 2) * density
    if required:
        items = [item for item in items if item["kind"] == "image"]
    slots = max(0, capacity - len(required))
    optional = select(items, slots, "book", project["settings"].get("preferences"), settings.get("seed", 0)) if slots else []
    selected = sorted([*required, *optional], key=lambda item: (*chronology(item), item["analysis"].get("frame_ms", 0)))
    if not selected:
        raise ValueError("All available media is excluded.")
    days = sorted({item["day"] for item in selected if item["day"]})
    dates = (days[0] + " – " + days[-1]) if len(days) > 1 else (days[0] if days else "")
    cover = max(optional, key=lambda item: (item["kind"] == "image", item["analysis"]["quality"]), default=None)
    pages = [new_page("cover", title, [photo_reference(cover, fitting)] if cover else [], theme, dates)]
    groups = {}
    for item in selected:
        label = item["day"] if grouping == "date" else item["event"] if grouping == "folder" else ""
        groups.setdefault(label or "", []).append(item)
    for label, group in groups.items():
        if label and len(group) > density and len(pages) < page_count - 2:
            chapter_picture = next((item for item in group if "film_clip_id" not in item), None)
            pages.append(new_page("chapter", label, [photo_reference(chapter_picture, fitting)] if chapter_picture else [], theme))
        for offset in range(0, len(group), density):
            photos = [photo_reference(item, fitting) for item in group[offset:offset + density]]
            template = "single" if len(photos) == 1 else "pair" if len(photos) == 2 else "grid"
            caption = f"{group[offset]['gps'][0]:.4f}, {group[offset]['gps'][1]:.4f}" if (
                settings.get("coordinates") and group[offset].get("gps")) else ""
            pages.append(new_page(template, label if settings.get("captions", True) else "", photos, theme, caption))
    pages.append(new_page("closing", title, theme=theme))
    return {"schema_version": 1, "kind": "book", "book_id": uuid4().hex, "project_id": project["id"],
            "folders": project["folders"], "settings": settings, "pages": pages,
            "size_mm": list(dimensions(settings))}


def validate_book(book):
    settings = book.get("settings")
    if not isinstance(settings, dict) or settings.get("size") not in SIZES or settings.get("orientation") not in (
        "portrait", "landscape"
    ) or settings.get("font", "sans") not in FONT_FAMILIES:
        raise ValueError("Choose an A4 or A5 book in portrait or landscape format and a supported typeface.")
    if "lock_video_media" in settings and type(settings["lock_video_media"]) is not bool:
        raise ValueError("Lock Video Media must be on or off.")
    if settings.get("default_photo_fitting", "crop") not in ("fit", "crop"):
        raise ValueError("Choose Fit Photo or Fill Frame.")
    if not isinstance(book.get("book_id"), str) or not isinstance(book.get("pages"), list) or not book["pages"]:
        raise ValueError("A photobook requires an ID and one or more pages.")
    ids = set()
    for page in book["pages"]:
        if not isinstance(page, dict) or not isinstance(page.get("id"), str) or page["id"] in ids:
            raise ValueError("Pages must have unique IDs.")
        ids.add(page["id"])
        if page.get("template") not in TEMPLATES or not isinstance(page.get("photos"), list):
            raise ValueError("Choose a supported page template.")
        if len(page["photos"]) > TEMPLATES[page["template"]]:
            raise ValueError("The chosen template has too many photos.")
        for key in ("title", "caption"):
            if not isinstance(page.get(key), str):
                raise ValueError("Page titles and captions must be text.")
        for key in ("color", "background"):
            if not isinstance(page.get(key), str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", page[key]):
                raise ValueError("Choose valid six-digit page colors.")
        for photo in page["photos"]:
            if not isinstance(photo, dict) or photo.get("kind") not in ("image", "video") or not all(
                isinstance(photo.get(key), str) and photo[key] for key in ("path", "media_id")
            ) or photo.get("fit") not in ("fit", "crop") or any(
                type(photo.get(key)) not in (float, int) or not 0 <= photo[key] <= 1 for key in ("crop_x", "crop_y")
            ) or type(photo.get("frame_ms")) is not int or photo["frame_ms"] < 0:
                raise ValueError("Invalid photo reference or crop.")
            rotation = photo.get("rotation_degrees", 0)
            if type(rotation) is not int or rotation not in (0, 90, 180, 270):
                raise ValueError("Photo rotation must be 0, 90, 180, or 270 degrees.")
            if "film_clip_id" in photo and (photo["kind"] != "video" or not isinstance(photo["film_clip_id"], str)
                    or any(type(photo.get(key)) is not int for key in ("source_in_ms", "source_out_ms"))
                    or not 0 <= photo["source_in_ms"] <= photo["frame_ms"] < photo["source_out_ms"]):
                raise ValueError("A timeline still must be inside its saved source window.")
    book["size_mm"] = list(dimensions(settings))
    return book


def layout(width, height, page):
    margin = min(width, height) * .076
    gap = margin * .35
    top = margin + (min(height * .18, 28) if page["title"] else 0)
    caption_height = min(height * .23, 12 + len(page["caption"]) * .035) if page["caption"] else 0
    bottom = height - margin - caption_height
    count = len(page["photos"])
    template = page["template"]
    columns = 2 if template == "grid" or (template == "pair" and width >= height) else 1
    rows = 2 if template == "grid" or (template == "pair" and width < height) else 1
    cell_width = (width - 2 * margin - (columns - 1) * gap) / columns
    cell_height = (bottom - top - (rows - 1) * gap) / rows
    is_closing = page["template"] == "closing"
    title_y = height * .4 if is_closing else margin
    return {
        "title": (margin, title_y, width - 2 * margin, max(0, (top - margin) if not is_closing else height * .2)),
        "caption": (margin, bottom + gap / 2, width - 2 * margin, height - margin - bottom),
        "photos": [(margin + index % columns * (cell_width + gap), top + index // columns * (cell_height + gap),
                    cell_width, cell_height) for index in range(count)],
    }


def photo_geometry(image, rect, photo):
    x, y, width, height = rect
    ratio = image.width / image.height
    if photo["fit"] == "fit":
        w, h = min(width, height * ratio), min(height, width / ratio)
        return (x + (width - w) / 2, y + (height - h) / 2, w, h), (0, 0, 0, 0)
    clipped_x = max(0.0, 1 - width / height / ratio)
    clipped_y = max(0.0, 1 - height * ratio / width)
    left, top = clipped_x * photo["crop_x"], clipped_y * photo["crop_y"]
    return rect, (left, top, clipped_x - left, clipped_y - top)


def words_in_box(text, max_width, max_lines, width_of):
    lines = []
    remaining = " ".join(text.split())
    for _ in range(max_lines):
        if not remaining:
            return lines
        end = len(remaining)
        while end > 0 and width_of(remaining[:end]) > max_width:
            end -= 1
        if end == 0:
            break
        if end < len(remaining) and " " in remaining[:end]:
            end = remaining.rfind(" ", 0, end)
        lines.append(remaining[:end].strip())
        remaining = remaining[end:].strip()
    if remaining and lines:
        last = lines[-1]
        while last and width_of(last + "…") > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def pdf_fonts(family):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    settings = config()
    files = [settings.get("pdf_font"), settings.get("pdf_bold_font")]
    original = ("Times-Roman", "Times-Bold") if family == "serif" else ("Helvetica", "Helvetica-Bold")
    fonts = []
    for index, file in enumerate(files):
        if file:
            name = f"TravelApp-{index}"
            pdfmetrics.registerFont(TTFont(name, file))
            fonts.append(name)
        else:
            fonts.append(original[index])
    return fonts


def export_book(book, format, target, report=lambda *args: None):
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth

    validate_book(book)
    width, height = book["size_mm"]
    family = book["settings"].get("font", "sans")
    regular, bold = pdf_fonts(family)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    if format not in ("pdf", "pptx"):
        raise ValueError("Choose PDF or PPTX for the book export.")
    if format == "pptx":
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Mm, Pt
        document = Presentation()
        document.slide_width, document.slide_height = Mm(width), Mm(height)
    else:
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas
        document = Canvas(str(temporary), pagesize=(width * mm, height * mm), pageCompression=1)
        document.setTitle(book["settings"].get("title", "Travel Book"))
    try:
        for index, page in enumerate(book["pages"]):
            report(index, len(book["pages"]), f"Writing page {index + 1}")
            geometry = layout(width, height, page)
            color = ImageColor.getrgb(page["color"])
            background = ImageColor.getrgb(page["background"])
            if format == "pptx":
                slide = document.slides.add_slide(document.slide_layouts[6])
                slide.background.fill.solid()
                slide.background.fill.fore_color.rgb = RGBColor(*background)
            else:
                document.setFillColorRGB(*(value / 255 for value in background))
                document.rect(0, 0, width * mm, height * mm, fill=1, stroke=0)
            for key, size, face in (("title", 24 if page["template"] in ("cover", "closing") else 17, bold),
                                     ("caption", 10, regular)):
                x, y, w, h = geometry[key]
                if not h or not page[key]:
                    continue
                lines = words_in_box(page[key], w * mm * .89, max(1, int(h * mm / (size * 1.29))),
                                     lambda line: stringWidth(line, face, size))
                if format == "pptx":
                    box = slide.shapes.add_textbox(Mm(x), Mm(y), Mm(w), Mm(h))
                    frame = box.text_frame
                    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
                    frame.word_wrap = False
                    for line_number, line in enumerate(lines):
                        paragraph = frame.paragraphs[0] if line_number == 0 else frame.add_paragraph()
                        paragraph.text = line
                        paragraph.font.name = FONT_FAMILIES[family]
                        paragraph.font.size = Pt(size)
                        paragraph.font.bold = key == "title"
                        paragraph.font.color.rgb = RGBColor(*color)
                        paragraph.line_spacing = Pt(size * 1.24)
                        paragraph.space_after = Pt(0)
                else:
                    document.setFont(face, size)
                    document.setFillColorRGB(*(value / 255 for value in color))
                    for line_number, line in enumerate(lines):
                        document.drawString(x * mm, (height - y) * mm - size * (.9 + line_number * 1.24), line)
            for photo, rect in zip(page["photos"], geometry["photos"]):
                source = Path(photo["path"])
                if not source.is_file():
                    raise ValueError(f"Relink the missing source {source.name} before exporting.")
                image = open_frame(source, photo["kind"], photo["frame_ms"], resolution=2600, display_color=True)
                image = rotate_picture(image, photo.get("rotation_degrees", 0))
                (x, y, w, h), crop = photo_geometry(image, rect, photo)
                if format == "pptx":
                    data = io.BytesIO()
                    image.save(data, "JPEG", quality=94)
                    picture = slide.shapes.add_picture(data, Mm(x), Mm(y), Mm(w), Mm(h))
                    picture.crop_left, picture.crop_top, picture.crop_right, picture.crop_bottom = crop
                else:
                    left, top, right, bottom = crop
                    if any(crop):
                        image = image.crop((round(left * image.width), round(top * image.height),
                                            round((1 - right) * image.width), round((1 - bottom) * image.height)))
                    data = io.BytesIO()
                    image.save(data, "JPEG", quality=94)
                    document.drawImage(ImageReader(data), x * mm, (height - y - h) * mm, w * mm, h * mm)
            if format == "pdf":
                document.showPage()
        if format == "pptx":
            document.save(temporary)
        else:
            document.save()
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
