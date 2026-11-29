"""Convert individual source frames to the film's common BT.709 SDR signal."""

import functools
import io
import logging
import re

from PIL import Image, ImageCms, ImageOps

from .core import command, executable

COLOR_VERSION = 1
OUTPUT_TAGS = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
FRAME_TAGS = "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
PRIMARIES = {"bt709": 1, "bt470m": 4, "bt470bg": 5, "smpte170m": 6, "smpte240m": 7,
             "film": 8, "bt2020": 9, "smpte431": 11, "smpte432": 12, "jedec-p22": 22}
TRANSFERS = {"bt709": 1, "gamma22": 4, "gamma28": 5, "smpte170m": 6, "smpte240m": 7,
             "linear": 8, "iec61966-2-1": 13, "bt2020-10": 14, "bt2020-12": 15, "smpte2084": 16,
             "arib-std-b67": 18}
MATRICES = {"gbr": 0, "rgb": 0, "bt709": 1, "fcc": 4, "bt470bg": 5, "smpte170m": 6,
            "smpte240m": 7, "bt2020nc": 9, "bt2020c": 10}
HDR_TRANSFERS = {16, 18}


def color_code(track, key, mapping):
    value = track.get(key)
    return value if type(value) is int and value in mapping.values() else mapping.get(value)


def video_color(track):
    p = color_code(track, "color_primaries", PRIMARIES)
    t = color_code(track, "color_transfer", TRANSFERS)
    m = color_code(track, "color_space", MATRICES)
    pixel_format = track.get("pix_fmt") or ""
    rgb = pixel_format.startswith(("rgb", "bgr", "gbr"))
    raw_range = track.get("color_range")
    full = raw_range in ("pc", "jpeg", "full", 2) or rgb or pixel_format.startswith("yuvj")
    status = "hdr" if t in HDR_TRANSFERS else "sdr" if t is not None else "unknown"
    return status, p, t, 0 if rgb else m, "full" if full else "limited"


def video_track(probe_result):
    track = next((stream for stream in probe_result["streams"] if stream["codec_type"] == "video"
                  and not stream.get("disposition", {}).get("attached_pic")), None)
    if track is None:
        raise ValueError("This source has no timed video track.")
    return track


@functools.lru_cache(maxsize=4)
def filter_names(binary):
    filters = command([binary, "-hide_banner", "-filters"], 15).decode("utf-8", "replace")
    return set(re.findall(r"(?m)^\s*[.TSC]{2,3}\s+(\w+)\s+", filters))


def has_filters(*names):
    return set(names) <= filter_names(executable("ffmpeg"))


def video_normalization(track):
    status, primaries, transfer, matrix, signal_range = video_color(track)
    dovi = next((entry for entry in track.get("side_data_list", [])
                 if "dovi" in entry.get("side_data_type", "").lower() or "dv_profile" in entry), {})
    profile = dovi.get("dv_profile")
    codec_tag = str(track.get("codec_tag_string", "")).lower()
    if profile == 5 or (status == "unknown" and codec_tag in ("dvh1", "dvhe")):
        raise ValueError("This Dolby Vision source has no supported HLG/PQ-compatible base layer.")
    target = ":primaries=709:transfer=709:matrix=709:range=limited:dither=error_diffusion,format=yuv420p"
    if status == "hdr":
        if not has_filters("zscale", "tonemap"):
            raise ValueError("HDR conversion requires FFmpeg with the CPU zscale and tonemap filters.")
        note = "HLG base layer" if transfer == 18 else "PQ base layer"
        if primaries is None or matrix is None:
            note += " · missing primaries or matrix interpreted as BT.2020"
        note += " · dynamic HDR metadata is unused"
        # HLG uses its nominal 1,000-nit reference. An unmastered PQ stream can
        # use the entire absolute 10,000-nit range, so keep that headroom.
        peak = 1000.0 if transfer == 18 else 10000.0
        for entry in track.get("side_data_list", []):
            try:
                maximum = entry["max_luminance"]
                numerator, _, denominator = str(maximum).partition("/")
                value = float(numerator) / float(denominator or "1")
                if 100 <= value <= 10000:
                    peak = value
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
        source = (f"zscale=primariesin={primaries if primaries is not None else 9}:transferin={transfer}:"
                  f"matrixin={matrix if matrix is not None else 9}:rangein={signal_range}:transfer=linear:npl=100,"
                  f"format=gbrpf32le,tonemap=mobius:param=0.30:desat=0:peak={peak / 100:g},zscale={target[1:]}")
        return source, note
    note = "Unspecified transfer · SDR interpretation without tone mapping" if status == "unknown" else ""
    p = 1 if primaries is None else primaries
    t = 1 if transfer is None else transfer
    m = 1 if matrix is None else matrix
    if (p, t, m) == (1, 1, 1):
        if signal_range == "full":
            return "scale=in_color_matrix=bt709:out_color_matrix=bt709:in_range=full:out_range=limited,format=yuv420p", note
        return "format=yuv420p", note
    if not has_filters("zscale"):
        raise ValueError("This source's color conversion requires FFmpeg with the CPU zscale filter.")
    return f"zscale=primariesin={p}:transferin={t}:matrixin={m}:rangein={signal_range}{target}", note


def display_photo(path):
    with Image.open(path) as image:
        oriented = ImageOps.exif_transpose(image)
        embedded = oriented.info.get("icc_profile")
        if embedded:
            try:
                oriented = ImageCms.profileToProfile(oriented, ImageCms.ImageCmsProfile(io.BytesIO(embedded)),
                                                     ImageCms.createProfile("sRGB"), outputMode="RGB")
            except (ImageCms.PyCMSError, ValueError, OSError):
                logging.getLogger(__name__).warning("Invalid ICC profile in %s. Using standard RGB.", path.name)
        return oriented.convert("RGB")


def photo_normalization():
    if has_filters("zscale"):
        return ("pad=ceil(iw/2)*2:ceil(ih/2)*2,format=gbrp,"
                "zscale=primariesin=709:transferin=iec61966-2-1:matrixin=gbr:rangein=full:"
                "primaries=709:transfer=709:matrix=709:range=limited,format=yuv420p")
    return "scale=out_color_matrix=bt709:in_range=full:out_range=limited,format=yuv420p"
