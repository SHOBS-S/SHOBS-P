"""Calibration, debayer, aperture photometry, period search, AAVSO export."""

from __future__ import annotations

import csv
import copy
import json
import re as _re
import math
import os
import threading
import time as _hdr_time
import sys
import warnings

# 2.2.12: UI fonts per platform. Segoe UI and Consolas exist only on Windows; elsewhere Tk falls back to its
# default (proportional) font, which breaks the lined-up Series and Period boxes. Menlo ships with every Mac.
if sys.platform == "win32":
    UI_FONT, MONO_FONT = "Segoe UI", "Consolas"
elif sys.platform == "darwin":
    UI_FONT, MONO_FONT = "Helvetica Neue", "Menlo"
else:
    UI_FONT, MONO_FONT = "DejaVu Sans", "DejaVu Sans Mono"


def dtg(when=None) -> str:
    """2.2.12 (John): a military Date Time Group, Zulu, for when a file was made: "121153Z OCT 26"."""
    from datetime import datetime, timezone
    now = when or datetime.now(timezone.utc)
    return now.strftime("%d%H%MZ ") + now.strftime("%b %y").upper()


USER_AGENT = "SHOBS-P"   # Fable review P1-11: clearv_app sets "SHOBS-P/<version>" (was a fixed 2.1.1)
BETA_STAMP = ""   # 2.4.0 beta: set by clearv_app in a beta copy ("2.4.0 BETA - not for submission")
BETA_SERIES = False   # beta review M1: True in a beta copy (set by clearv_app): series, masters, times files


def created_line() -> str:
    """The comment line that stamps a written file (CSV, AAVSO reports). In a beta copy it names the beta."""
    return f"# Created {dtg()} by SHOBS-P" + (f" {BETA_STAMP}" if BETA_STAMP else "")


def wheel_units(delta) -> int:
    """2.2.12: scroll units for a <MouseWheel> delta. Windows sends multiples of 120; a Mac trackpad sends small
    deltas (1-10), which int(-delta / 120) turned into 0, so nothing scrolled. Any non-zero delta moves at least
    one unit; on macOS only its sign counts."""
    try:
        delta = float(delta)
    except (TypeError, ValueError):
        return 0
    if not delta:
        return 0
    if sys.platform == "darwin":
        return -1 if delta > 0 else 1
    n = int(-delta / 120)
    return n if n else (-1 if delta > 0 else 1)
from dataclasses import dataclass, field
from datetime import datetime, timezone
from glob import glob

import numpy as np
from astropy.time import Time
import astropy.units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord
from astropy.nddata import CCDData
from astropy.stats import SigmaClip
from astropy.timeseries import LombScargle
import lco_header   # 2.4.0 (#158): Las Cumbres Observatory headers in the usual keywords
import period_grid   # 2.4.0 (#134): the capped Lomb-Scargle grid
from ccdproc import flat_correct, subtract_bias, subtract_dark
from photutils.aperture import ApertureStats, CircularAnnulus, CircularAperture, aperture_photometry
from photutils.centroids import centroid_com
from photutils.morphology import data_properties

try:
    from astropy.io import fits
except ImportError:  # pragma: no cover
    fits = None


# 2.2.15 (items 8, 9): upload pages, all in one place. AAVSO's WebObs 2.0 photometry submit page and the AAVSO
# Exoplanet Database submit page (both checked 15 Oct 2026), and ExoFOP-TESS.
AAVSO_WEBOBS_URL = "https://apps.aavso.org/v2/data/submit/photometry/"
AAVSO_EXOPLANET_URL = "https://apps.aavso.org/exosite/submit"
EXOFOP_TESS_URL = "https://exofop.ipac.caltech.edu/tess/"


def exofop_target_url(toi=None, tic=None) -> str:
    """2.2.15 (item 9): the ExoFOP-TESS page of a TOI (target.php?toi=NNNN) or a TIC (target.php?id=NNN); ''
    when neither is known. TOI-2046 b or "2046.01" -> toi=2046; "TIC 468574941" -> id=468574941."""
    m = _re.search(r"(\d+)", str(toi or ""))
    if m and int(m.group(1)) > 0:
        return f"{EXOFOP_TESS_URL}target.php?toi={int(m.group(1))}"
    m = _re.search(r"(\d+)", str(tic or ""))
    if m and int(m.group(1)) > 0:
        return f"{EXOFOP_TESS_URL}target.php?id={int(m.group(1))}"
    return ""


FITS_EXTS =(".fits", ".fit", ".fts", ".fits.gz", ".fit.gz")
# 2.2.1: PixInsight's XISF is read too (uncompressed, zlib, or zlib with byte shuffling).
IMAGE_EXTS = FITS_EXTS + (".fits.fz", ".xisf")


def list_fits(folder: str) -> list[str]:
    """Image files SHOBS-P can read in a folder (FITS and XISF)."""
    if not folder or not os.path.isdir(folder):
        return []
    out = []
    for name in sorted(os.listdir(folder)):
        low = name.lower()
        if low.endswith(IMAGE_EXTS):
            out.append(os.path.join(folder, name))
    return out


def frame_size(path: str) -> tuple[int, int] | None:
    """(width, height) of a frame from its header alone, as read_fits gives it (LCO's overscan strip left out); None
    when the header does not say."""
    try:
        h = lco_header.trim_header(read_header(path))
        w, t = int(h.get("NAXIS1") or 0), int(h.get("NAXIS2") or 0)
    except Exception:
        return None
    return (w, t) if w > 0 and t > 0 else None


def same_size_frames(sets: dict, light: str) -> tuple[dict, dict]:
    """2.4.0 (24 Dec): ({kind: paths of the light's size}, {kind: [(path, size), …] left out, "lights": size}). A set
    with no frame of the light's size is left whole: check_master_size then says it is from another camera or binning.
    A frame whose header gives no size stays in."""
    want = frame_size(light)
    keep, odd = {k: list(v or []) for k, v in sets.items()}, {}
    if want is None:
        return keep, odd
    for kind, paths in keep.items():
        sizes = [frame_size(p) for p in paths]
        out = [(p, s) for p, s in zip(paths, sizes) if s is not None and s != want]
        if out and any(s == want for s in sizes):
            odd[kind] = out
            keep[kind] = [p for p, s in zip(paths, sizes) if s is None or s == want]
    if odd:
        odd["lights"] = want
    return keep, odd


def odd_size_text(odd: dict, most: int = 4) -> str:
    """same_size_frames' one line: which frames were left out, by name."""
    want = odd["lights"]
    parts = []
    for kind, out in odd.items():
        if kind == "lights":
            continue
        n = len(out)
        names = ", ".join(os.path.basename(p) for p, _s in out[:most]) + (f" and {n - most} more" if n > most else "")
        sizes = " or ".join(f"{w}x{h}" for w, h in dict.fromkeys(s for _p, s in out))
        parts.append(f"{n} {kind} frame{'s' if n != 1 else ''} ({sizes} px: {names})")
    return (f"Calibration frames of another size than the lights ({want[0]}x{want[1]} px) are left out: "
            + "; ".join(parts) + ".")


# ---- 2.2.17 (item 6): each frame's own number, from its file name ------------------------------------------------
def frame_number(path: str):
    """The frame's own number from its file name: the trailing digits before the extension (Light_…_0222.fit -> 222;
    NINA's 2026-09-01_23-17-28_i'_-50.04_120.00s_0000.fits -> 0). Up to 5 digits, so a trailing time such as
    _205345 is not taken for a counter. None when the name ends in no number."""
    import re
    name = os.path.basename(str(path))
    lco = lco_header.frame_number(name)   # 2.4.0 (#158): elp0m400-sq41-20261220-0112-e00 -> 112, not 0
    if lco is not None:
        return lco
    low = name.lower()
    for ext in sorted(IMAGE_EXTS, key=len, reverse=True):
        if low.endswith(ext):
            name = name[: -len(ext)]
            break
    else:
        name = os.path.splitext(name)[0]
    if re.search(r"(?<!\d)\d{4}-\d{2}-\d{2}$", name):
        return None   # ends in a date (…_2026-10-02), not a frame counter
    m = re.search(r"(?<!\d)(\d{1,5})$", name)
    return int(m.group(1)) if m else None


def frame_labels(paths: list[str]) -> dict:
    """{path: label} for a list of frames: the file's own number ("222"); "#k" (position in the list, from 1) when the
    name has no number; two files with the same number (two sequences in one folder, or two folders) get a, b, … in
    list order ("12a", "12b"), so every frame has its own label."""
    nums = [frame_number(p) for p in paths]
    count = {}
    for n in nums:
        if n is not None:
            count[n] = count.get(n, 0) + 1
    seen, out = {}, {}
    for k, (p, n) in enumerate(zip(paths, nums)):
        if n is None:
            out[p] = f"#{k + 1}"
        elif count[n] > 1:
            i = seen.get(n, 0)
            seen[n] = i + 1
            suffix = ""
            while True:   # a, b, … z, aa, ab …
                suffix = chr(ord("a") + i % 26) + suffix
                i = i // 26 - 1
                if i < 0:
                    break
            out[p] = f"{n}{suffix}"
        else:
            out[p] = str(n)
    return out


_FRAME_LABEL_CACHE = {}
_CAL_VERDICTS = {}   # 2.2.17 (round 2): {(path, size): is_calibration_frame reason}; a file's header is read once


def _folder_frame_labels(folder: str):
    """({lights: label}, {every image but SHOBS-P masters: label}) for a folder. The lights set is the list Blink shows
    for lights (masters out, then split_lights), so numbers, letters and #k positions match the page; the second set is
    the Flats list (masters out).

    2.2.17 (round 2): cached on the folder's file list (names and sizes, from one directory scan), not its modification
    time, so a report or CSV written into the folder costs nothing; each file's calibration verdict (a header read) is
    kept per (path, size), so a frame NINA has just saved costs one header and unchanged files none."""
    try:
        with os.scandir(folder) as it:
            entries = sorted((e.name, e.stat().st_size) for e in it
                             if e.name.lower().endswith(IMAGE_EXTS) and not e.name.startswith("."))
    except OSError:
        return None
    images_named = [(n, size) for n, size in entries if not is_shobsp_master_name(n)]
    key = (folder, tuple(images_named))
    hit = _FRAME_LABEL_CACHE.get(key)
    if hit is None:
        images = [os.path.join(folder, n) for n, _size in images_named]
        sizes = dict(zip(images, (size for _n, size in images_named)))

        def verdict(path):
            vkey = (path, sizes.get(path))
            if vkey not in _CAL_VERDICTS:
                if len(_CAL_VERDICTS) > 50000:
                    _CAL_VERDICTS.clear()
                got = is_calibration_frame(path)
                _CAL_VERDICTS[vkey] = got
                return got   # re-review 12: the cache can be cleared by another thread between the two lines
            got = _CAL_VERDICTS.get(vkey)
            return got if got is not None else is_calibration_frame(path)

        try:
            lights = split_lights(images, verdict)[0]
        except Exception:
            lights = images
        hit = (frame_labels(lights), frame_labels(images))
        if len(_FRAME_LABEL_CACHE) > 20:
            _FRAME_LABEL_CACHE.clear()
        _FRAME_LABEL_CACHE[key] = hit
    return hit


def frame_label(path: str, fallback: dict | None = None) -> str:
    """One frame's label (see frame_labels), worked out from its folder's frame list (lights as Blink lists them, else
    every image but masters, e.g. flats) so it is the same on the Blink page, in the log and in the CSV whatever is
    rejected. When the folder is gone (a series made on another PC): `fallback` ({path: label} from frame_labels of
    that night's files, computed once by the caller), else the file's own number."""
    sets = _folder_frame_labels(os.path.dirname(str(path)))
    for labels in (sets or ()):
        if path in labels:
            return labels[path]
    if fallback and path in fallback:
        return fallback[path]
    return frame_labels([path]).get(path, "")


def frame_labels_for(paths: list[str]) -> list[str]:
    """frame_label for many frames, one folder look-up per folder (the Blink rejected list, the run log)."""
    sets, out = {}, []
    for p in paths:
        folder = os.path.dirname(str(p))
        if folder not in sets:
            sets[folder] = _folder_frame_labels(folder) or ()
        out.append(next((labels[p] for labels in sets[folder] if p in labels), None) or frame_label(p))
    return out


def distinct_frame_labels(paths: list[str]) -> list[str]:
    """2.3.3 (#63): frame_labels_for for a list shown to the user (the log's "Rejected frames" line), one entry per
    file and every entry its own. Frames whose names hold no number are labeled by position ("#1"), and a frame labeled
    from another list (the folder's every-image list, or on its own) could repeat a light's "#k" (Joanna's WASP-43 b
    log: "Rejected frames (19): #1, #1, #2, …"). A label that repeats for different files gets the file's name added;
    one file under two spellings of its path is listed once. Display only: callers that pair labels with paths keep
    frame_labels_for."""
    seen, files = set(), []
    for p in paths:
        same = os.path.normcase(os.path.abspath(str(p)))
        if same not in seen:
            seen.add(same)
            files.append(p)
    labels = frame_labels_for(files)
    count = {}
    for lab in labels:
        count[lab] = count.get(lab, 0) + 1
    return [f"{lab} ({os.path.basename(str(p))})" if count[lab] > 1 else lab for lab, p in zip(labels, files)]


def frame_list_text(labels: list[str], limit: int = 40) -> str:
    """'63, 64, 65' (sorted by number; long lists end with ' … (+n more)')."""
    def key(t):
        import re
        m = re.match(r"#?(\d+)(.*)$", t)
        return (t.startswith("#"), int(m.group(1)) if m else 10 ** 9, m.group(2) if m else t)
    labels = sorted(labels, key=key)
    text = ", ".join(labels[:limit])
    return text + (f" … (+{len(labels) - limit} more)" if len(labels) > limit else "")


def frame_ranges_text(labels) -> str:
    """2.2.19 (#9; in photometry_core from 2.4.0, #146): "1–5, 9" for numbered frames (runs joined), else the plain
    list (frame_list_text)."""
    try:
        nums = sorted({int(str(t).lstrip("#")) for t in labels})
    except (TypeError, ValueError):
        return frame_list_text(list(labels))
    parts, start, prev = [], None, None
    for n in nums + [None]:
        if start is None:
            start = prev = n
        elif n is not None and n == prev + 1:
            prev = n
        else:
            parts.append(f"{start}" if start == prev else f"{start}–{prev}")
            start = prev = n
    return ", ".join(parts)


def unreadable_files(folder: str) -> list[str]:
    """Files in a folder that are not images SHOBS-P reads (raw camera files, TIFF, JPEG …), ignoring
    hidden files and the usual side files."""
    if not folder or not os.path.isdir(folder):
        return []
    skip = (".txt", ".log", ".json", ".ini", ".db", ".csv", ".xml", ".md")
    out = []
    for name in sorted(os.listdir(folder)):
        full = os.path.join(folder, name)
        low = name.lower()
        if name.startswith(".") or os.path.isdir(full) or low.endswith(IMAGE_EXTS) or low.endswith(skip):
            continue
        out.append(name)
    return out


_XISF_TYPES = {"UInt8": np.uint8, "UInt16": np.uint16, "UInt32": np.uint32, "Int8": np.int8, "Int16": np.int16,
               "Int32": np.int32, "Float32": np.float32, "Float64": np.float64}


def _xisf_header(raw_head: bytes):
    """Parse an XISF header: (Image element, FITS-style header dict)."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(raw_head.decode("utf-8", "replace").strip("\x00").strip())
    image = None
    for el in root.iter():
        if el.tag.split("}")[-1] == "Image":
            image = el
            break
    if image is None:
        raise ValueError("no image in this XISF file")
    header = {}
    for el in image.iter():
        tag = el.tag.split("}")[-1]
        if tag == "FITSKeyword":
            key = (el.get("name") or "").strip().upper()
            value = (el.get("value") or "").strip()
            if not key:
                continue
            if value.startswith("'") and value.endswith("'") and len(value) >= 2:
                value = value[1:-1].strip()
            else:
                try:
                    value = int(value) if _re.fullmatch(r"[+-]?\d+", value) else float(value)
                except ValueError:
                    if value in ("T", "F"):
                        value = value == "T"
            if key in ("HISTORY", "COMMENT") and key in header:
                header[key] = f"{header[key]} {value}"
            else:
                header[key] = value
        elif tag == "Property" and (el.get("id") or "").startswith("PixInsight:ProcessingHistory"):
            header["HISTORY"] = f"{header.get('HISTORY', '')} {el.text or ''}".strip()
    return image, header


def read_xisf(path: str, header_only: bool = False):
    """A PixInsight XISF monolithic file: (2-D float32 image, header dict). A color image gives the channel set with
    set_rgb_channel (2.2.18; the first channel when none is set); Bayer (CFA) frames come back as the mosaic, like a
    FITS from the camera."""
    import zlib

    with open(path, "rb") as fh:
        sig = fh.read(16)
        if sig[:8] != b"XISF0100":
            raise ValueError(f"{os.path.basename(path)} is not an XISF 1.0 file")
        length = int.from_bytes(sig[8:12], "little")
        image, header = _xisf_header(fh.read(length))
        geometry = [int(v) for v in (image.get("geometry") or "0:0:1").split(":")]
        width, height = geometry[0], geometry[1]
        channels = geometry[2] if len(geometry) > 2 else 1
        header.setdefault("NAXIS1", width)
        header.setdefault("NAXIS2", height)
        if channels > 1:
            header.setdefault("NAXIS3", channels)   # 2.2.11: a color image (2.2.18: see set_rgb_channel)
        fmt0 = image.get("sampleFormat") or "UInt16"
        header.setdefault("BITPIX", -32 if fmt0.startswith("Float") else 8 * np.dtype(_XISF_TYPES.get(fmt0, np.uint16)).itemsize)
        if header_only:
            return None, header
        fmt = image.get("sampleFormat") or "UInt16"
        if fmt not in _XISF_TYPES:
            raise ValueError(f"{os.path.basename(path)}: XISF sample format {fmt} is not supported")
        dtype = np.dtype(_XISF_TYPES[fmt]).newbyteorder(">" if image.get("byteOrder") == "big" else "<")
        location = (image.get("location") or "").split(":")
        if location[0] != "attachment" or len(location) < 3:
            raise ValueError(f"{os.path.basename(path)}: only XISF images stored as attachments are supported")
        fh.seek(int(location[1]))
        blob = fh.read(int(location[2]))
    comp = (image.get("compression") or "").split(":")
    if comp[0]:
        codec = comp[0].lower()
        if codec not in ("zlib", "zlib+sh"):
            raise ValueError(f"{os.path.basename(path)}: XISF compression {comp[0]} is not supported (save it "
                             "uncompressed or with zlib in PixInsight, or as FITS)")
        blob = zlib.decompress(blob)
        if codec.endswith("+sh"):
            item = int(comp[2]) if len(comp) > 2 else dtype.itemsize
            n = len(blob) // item
            blob = np.frombuffer(blob[:n * item], dtype=np.uint8).reshape(item, n).T.tobytes()
    data = np.frombuffer(blob, dtype=dtype, count=width * height * channels)
    if (image.get("pixelStorage") or "Planar").lower() == "normal" and channels > 1:
        data = np.moveaxis(data.reshape(height, width, channels), 2, 0)
    else:
        data = data.reshape(channels, height, width)
    data = data.astype(np.float32)
    # 2.2.18 (item 1): a color image gives the chosen channel (or luminance); before, always the first (red).
    data = rgb_plane(data) if channels == 3 else data[0]
    if fmt.startswith("Float"):
        # PixInsight keeps floating-point pixels in a 0..1 range (the bounds attribute): put them back on the
        # 16-bit ADU scale the rest of the app (saturation, noise, masters in ADU) works in.
        try:
            lo, hi = (float(v) for v in (image.get("bounds") or "0:1").split(":")[:2])
        except ValueError:
            lo, hi = 0.0, 1.0
        if hi > lo:
            data = (data - lo) / (hi - lo) * 65535.0
    return data, header


def need_astropy(what: str) -> RuntimeError:
    """2.4.0 fit-in F3 (x136 / x140 / x169 / x189 / x237): the one message for a missing astropy, with the repair a
    SHOBS-P user has (the start file installs the packages); what = the thing that cannot be done."""
    return RuntimeError(f"A package SHOBS-P needs (astropy) is missing, so {what} cannot be done. Run Create "
                        "shortcuts.bat (Mac/Linux: the start file) again; it repairs the packages.")


def _bad_pattern(pattern) -> ValueError:
    """2.4.0 fit-in F3 (x143 / x148): one message for a Bayer pattern SHOBS-P does not know, with what to do."""
    return ValueError(f"Bayer pattern '{pattern}' is not one SHOBS-P knows. Pick the camera's pattern in the Bayer "
                      "pattern box (Calibrate page).")


# 2.4.0 fit-in F3 (x144, x149, x203, x063): the backstops behind the Photometry page's own checks use the page's words
APERTURE_ORDER_TEXT = "The aperture sizes must be in order: Aperture r < sky in < sky out."
NO_COMP_TEXT = "Mark at least one comparison star (Comps, then click the star)."


def no_catalog_mag_text(name: str) -> str:
    return (f"{name} has no catalog magnitude in this band: type it in the box next to the name, or pick another "
            "star.")


def read_fits(path: str) -> tuple[np.ndarray, dict]:
    if path.lower().endswith(".xisf"):
        return read_xisf(path)
    if fits is None:
        raise need_astropy("reading frames")
    with fits.open(path, memmap=False) as hdul:
        pieces = lco_header.pieces_problem(hdul)   # 2.4.0 (#158)
        if pieces:
            raise ValueError(f"{os.path.basename(path)}: {pieces}")
        hdu = hdul[0]
        if hdu.data is None:
            for extra in hdul[1:]:
                if extra.data is not None:
                    hdu = extra
                    break
        data = np.asarray(hdu.data, dtype=np.float32)
        header = lco_header.translate(dict(hdu.header))   # 2.4.0 (#158)
        if data.ndim == 2:
            data, header = lco_header.trim(data, header)   # the overscan strip is neither sky nor stars
    if data.ndim == 3 and data.shape[0] == 3:
        data = rgb_plane(data)   # 2.2.18 (item 1): the chosen channel of a color image, not always red
    elif data.ndim == 3 and data.shape[0] in (1, 4):
        data = data[0]
    if data.ndim != 2:
        raise ValueError(f"{os.path.basename(path)} is not a 2-D image (shape {data.shape})")
    return data, header


def has_exptime(header: dict) -> bool:
    """Fable review P1-12: the header names an exposure time (else header_exptime's 1 s is a stand-in)."""
    for key in ("EXPTIME", "EXPOSURE", "EXP_TIME"):
        try:
            if header.get(key) is not None and math.isfinite(float(header.get(key))):
                return True
        except (TypeError, ValueError):
            continue
    return False


def header_exptime(header: dict) -> float:
    for key in ("EXPTIME", "EXPOSURE", "EXP_TIME"):
        val = header.get(key)
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                continue
    return 1.0


def header_bayer(header: dict) -> str | None:
    for key in ("BAYERPAT", "COLORTYP"):
        val = header.get(key)
        if isinstance(val, str) and val.strip():
            pat = val.strip().upper()
            if pat in ("RGGB", "BGGR", "GRBG", "GBRG"):
                return pat
    return None


def _parse_iso(text: str) -> datetime:
    s = text.strip().replace("Z", "").replace("z", "")
    if "T" not in s and " " in s:
        s = s.replace(" ", "T", 1)
    if "." in s:
        whole, frac = s.split(".", 1)
        frac = "".join(ch for ch in frac if ch.isdigit())[:6]
        s = whole + "." + frac
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=timezone.utc)
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def datetime_to_jd(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    y = dt.year
    m = dt.month
    day = dt.day + (
        dt.hour + (dt.minute + (dt.second + dt.microsecond / 1e6) / 60.0) / 60.0
    ) / 24.0
    if m <= 2:
        y -= 1
        m += 12
    a = math.floor(y / 100)
    b = 2 - a + math.floor(a / 4)
    jd = math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + day + b - 1524.5
    return jd


def mid_jd(header: dict) -> float:
    """Geocentric UTC Julian Date at mid-exposure. BJD is deliberately not used: AAVSO DATE=JD is geocentric."""
    exp = header_exptime(header)
    half = exp / 2.0 / 86400.0
    for key in ("JD-MID", "MIDJD"):
        val = header.get(key)
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    if header.get("JD") is not None:
        try:
            return float(header["JD"]) + half
        except (TypeError, ValueError):
            pass
    no_time = None
    for key in ("DATE-OBS", "DATE_OBS", "DATEOBS"):
        val = header.get(key)
        if isinstance(val, str) and val.strip():
            text = val.strip().replace("Z", "").replace(" ", "T", 1)
            old = _re.match(r"^(\d{2})/(\d{2})/(\d{2})(?:T(.*))?$", text)
            if old:
                # Fable review P1-12: the pre-2000 FITS form DD/MM/YY (always 19YY), time in TIME-OBS or UT
                text = f"19{old.group(3)}-{old.group(2)}-{old.group(1)}" + (f"T{old.group(4)}" if old.group(4) else "")
            offset_h = 0.0
            m = _re.search(r"T[0-9:.]+([+-])(\d{2}):?(\d{2})$", text)
            if m:
                # Local time with a UTC offset (MicroObservatory writes "2015-01-25T19:39:40.386-0700").
                offset_h = (1 if m.group(1) == "+" else -1) * (int(m.group(2)) + int(m.group(3)) / 60.0)
                text = text[: m.start(1)]
            if "T" not in text:
                # Old-style header: date in DATE-OBS, time in TIME-OBS or UT.
                clock = header.get("TIME-OBS") or header.get("UT") or header.get("UTSTART")
                if not isinstance(clock, str) or not clock.strip():
                    # independent review R1-11: MJD-OBS is still tried before this is said
                    no_time = "DATE-OBS has a date but no time, and there is no TIME-OBS, UT or MJD-OBS"
                    break
                text = f"{text}T{clock.strip()}"
            try:
                return Time(text, format="isot", scale="utc").jd - offset_h / 24.0 + half
            except ValueError:
                # Fable review P1-12: in plain words, not astropy's format text
                raise ValueError(f"{key} '{val.strip()}' is not a date and time SHOBS-P can read (it expects the "
                                 "form 2026-11-05T03:12:45)") from None
    for key in ("MJD-OBS", "MJD_OBS"):
        # Fable review P1-12: a header with only MJD-OBS (exposure start, as FITS defines it)
        try:
            if header.get(key) is not None:
                return float(header[key]) + 2400000.5 + half
        except (TypeError, ValueError):
            pass
    for key in ("MJD-MID",):
        # independent review R1-11: a mid-time only when neither DATE-OBS nor MJD-OBS is there (DATE-OBS keeps
        # winning, as in 2.3.x)
        try:
            if header.get(key) is not None:
                return float(header[key]) + 2400000.5
        except (TypeError, ValueError):
            pass
    if no_time:
        raise ValueError(no_time)
    raise ValueError("No DATE-OBS, MJD-OBS or JD in the FITS header")


# Monochrome sensors (MicroObservatory and other mono cameras): no Bayer mosaic, so binning is plain and the
# "debayer" passes the frame through. Set by the app when the Bayer pattern is MONO.
MONO = "MONO"
_SENSOR = {"mono": False, "rgb_channel": None}

# 2.2.18 (item 1): a color image that other software already debayered (three channels, NAXIS3 = 3): the channel
# measured, with its AAVSO filter code and the comps' band (as an OSC camera's channel), set by the app for a run.
RGB_CHANNELS = {"green": ("TG", "V"), "red": ("TR", "R"), "blue": ("TB", "B"), "luminance": ("CV", "V")}
RGB_CHANNEL_WORDS = {"green": "green (TG)", "red": "red (TR)", "blue": "blue (TB)", "luminance": "luminance (CV)"}


def set_mono(flag: bool) -> None:
    _SENSOR["mono"] = bool(flag)


def set_rgb_channel(channel: str | None) -> None:
    """2.2.18 (item 1): the channel read from a three-channel (already debayered) image; None = the first channel,
    as before 2.2.18."""
    _SENSOR["rgb_channel"] = channel if channel in RGB_CHANNELS else None


def rgb_channel() -> str | None:
    return _SENSOR.get("rgb_channel")


def is_rgb_header(header: dict | None) -> bool:
    """2.2.18 (item 1): a color image already debayered by other software: three channels (NAXIS3 = 3)."""
    header = header or {}
    try:
        if int(header.get("NAXIS", 3) or 3) < 3:
            return False
        return int(header.get("NAXIS3", 1) or 1) == 3
    except (TypeError, ValueError):
        return False


def rgb_plane(planes: np.ndarray, channel: str | None = None) -> np.ndarray:
    """2.2.18 (item 1): one 2-D image from an (3, h, w) red/green/blue stack: the chosen channel, or luminance (the
    same Rec. 601 weights as debayer's luminance). channel None: the set one (set_rgb_channel), else the first."""
    channel = channel or rgb_channel()
    if channel == "luminance":
        return (0.299 * planes[0] + 0.587 * planes[1] + 0.114 * planes[2]).astype(np.float32)
    return np.asarray(planes[{"red": 0, "green": 1, "blue": 2}.get(channel, 0)], dtype=np.float32)


def is_microobservatory(path: str, header: dict) -> bool:
    # 2.2.19 (#27): CREATOR too (EXOTIC recognizes MicroObservatory frames by CREATOR).
    text = " ".join(str(header.get(k, "")) for k in ("TELESCOP", "INSTRUME", "OBSERVAT", "ORIGIN", "SITENAME",
                                                     "CREATOR"))
    if os.path.basename(path or "").upper().startswith("MOBS_") or "MICROOBS" in text.upper().replace(" ", ""):
        return True
    return _microobservatory_signature(header)


# 2.2.19 (GitHub #37): MicroObservatory's newer files ("Qatar-9261020090627.FITS", 2026) carry neither MOBS_ nor a
# MicroObservatory keyword. They are recognized by what the header does hold: the Fred Lawrence Whipple Observatory site
# on Mt. Hopkins (31.68 N, 110.88 W), the telescopes' ~560 mm focal length, and the 650 x 500 frame; any two of the three.
MOBS_SITE = (31.68, -110.88)
MOBS_FOCAL_MM = (540.0, 580.0)
MOBS_FRAME = (650, 500)


def _microobservatory_signature(header: dict) -> bool:
    header = header or {}
    hits = 0
    try:
        site = header_site(header)
    except Exception:
        site = None
    if site and site[0] is not None and site[1] is not None:
        lat, lon = site[0], site[1]
        if abs(lat - MOBS_SITE[0]) < 0.1 and abs(abs(lon) - abs(MOBS_SITE[1])) < 0.1:
            hits += 1
    try:
        focal = float(header.get("FOCALLEN") or header.get("FOCAL") or 0)
    except (TypeError, ValueError):
        focal = 0.0
    if MOBS_FOCAL_MM[0] <= focal <= MOBS_FOCAL_MM[1]:
        hits += 1
    try:
        if (int(header.get("NAXIS1") or 0), int(header.get("NAXIS2") or 0)) == MOBS_FRAME:
            hits += 1
    except (TypeError, ValueError):
        pass
    return hits >= 2


SAVE_EXTENSIONS = (".txt", ".csv", ".png", ".cvseries", ".json", ".fits", ".fit")


def tidy_save_name(path: str) -> str:
    """2.2.19 (#42): a save name with a number typed after its extension, "X.txt.2.txt" / "X.txt.2" /
    "X_lightcurve.csv.2_transit_fit.csv", back to SHOBS-P's "X_2.txt" form (the number before the extension). Other
    names are returned unchanged."""
    folder, name = os.path.split(str(path or ""))
    exts = "|".join(_re.escape(e[1:]) for e in SAVE_EXTENSIONS)
    m = _re.match(rf"^(?P<stem>.+?)\.(?P<ext>{exts})\.(?P<n>\d+)(?P<rest>(?:_[^.]*)?)(?:\.(?P<ext2>{exts}))?$", name,
                 _re.IGNORECASE)
    if not m:
        return path
    ext = "." + (m.group("ext2") or m.group("ext"))
    rest = m.group("rest") or ""
    if rest:
        # "…_lightcurve.csv.2_transit_fit.csv": the number belongs to the CSV it was named after.
        new = f"{m.group('stem')}_{m.group('n')}{rest}{ext}"
    else:
        new = f"{m.group('stem')}_{m.group('n')}{ext}"
    return os.path.join(folder, new) if folder else new


def camera_binning(path: str, header: dict) -> tuple[int, int, str]:
    """2.2.19 (#27): how the camera binned the frames, for a report's #BINNING (never SHOBS-P's own processing Binning):
    (x, y, source). MicroObservatory frames are 2x2 (6.8 µm pixels binned to 13.6 µm; their headers carry no binning
    keyword); else XBINNING / YBINNING (YBINNING = XBINNING when missing), else a BINNING keyword ("2" or "2x2");
    with none of these, 1x1 (source "assumed": capture programs write XBINNING whenever they bin)."""
    header = header or {}
    if is_microobservatory(path or "", header):
        return 2, 2, "MicroObservatory"

    def as_int(v):
        try:
            n = int(round(float(v)))
            return n if n >= 1 else None
        except (TypeError, ValueError):
            return None
    xb = as_int(header.get("XBINNING"))
    if xb is None:
        xb = as_int(header.get("XBIN"))
    if xb is not None:
        yb = as_int(header.get("YBINNING"))
        if yb is None:
            yb = as_int(header.get("YBIN"))
        return xb, yb or xb, "header"
    raw = str(header.get("BINNING") or "").strip().lower().replace("×", "x").replace(" ", "")
    if raw:
        parts = raw.split("x")
        a = as_int(parts[0])
        b = as_int(parts[1]) if len(parts) > 1 else a
        if a is not None:
            return a, b or a, "header"
    return 1, 1, "assumed"


def site_is_real(lat, lon) -> bool:
    """2.4.0 fit-in F3 (review M1): False for a site no telescope stands at: not a number, latitude outside +-90,
    longitude outside +-360, or exactly 0 / 0 (what a capture program writes when no site was set)."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    if abs(lat) > 90 or abs(lon) > 360:
        return False
    return not (lat == 0 and lon == 0)


def header_site(header: dict):
    """(lat, lon east-positive, elevation m) from common FITS site keywords, or None. None too when the header's
    numbers are not a real site (site_is_real; 2.4.0 fit-in F3 review M1: they were used for the airmass and BJD
    without a question). header_site_raw gives the numbers as written."""
    site = header_site_raw(header)
    if site is None or not site_is_real(site[0], site[1]):
        return None
    if site[2] is not None and not math.isfinite(site[2]):
        return site[0], site[1], None
    return site


def header_site_raw(header: dict):
    """(lat, lon, elevation m) as the FITS site keywords give them, unchecked, or None when one is missing."""
    def num(*keys):
        for key in keys:
            v = header.get(key)
            if v is None:
                continue
            try:
                return float(v)
            except (TypeError, ValueError):
                parts = str(v).replace(":", " ").split()
                try:
                    d = [float(x) for x in parts]
                    sign = -1.0 if str(v).strip().startswith("-") else 1.0
                    return sign * (abs(d[0]) + (d[1] if len(d) > 1 else 0) / 60 + (d[2] if len(d) > 2 else 0) / 3600)
                except (ValueError, IndexError):
                    continue
        return None
    lat = num("SITELAT", "LAT-OBS", "OBSLAT", "LATITUDE", "OBSGEO-B")
    lon = num(*SITE_LON_KEYS)
    if lon is not None:
        # Fable review P1b: east-positive unless the card's own comment says west (some programs write
        # west-positive longitudes under these names, which would put the site on the other side of the world)
        key = next((k for k in SITE_LON_KEYS if header.get(k) is not None), "")
        note = str(header.get("_LONCOMMENT_" + key, "") or "").lower()
        if (_re.search(r"\bwest\b|\bw\b|west-positive|positive west", note)
                and not _re.search(r"\beast\b|\be\b|east-positive", note)):
            lon = -lon
    elev = num("SITEELEV", "ALT-OBS", "OBSELEV", "ELEVATIO", "OBSGEO-H")
    if elev is None and is_unistellar(header):
        elev = num("ALTITUDE")   # Unistellar: "altitude in meters of observing site" (elsewhere often pointing altitude)
    if lat is None or lon is None:
        return None
    if elev is None and abs(lat - MOBS_SITE[0]) < 0.1 and abs(abs(lon) - abs(MOBS_SITE[1])) < 0.1:
        # 2.4.0 step 3: MicroObservatory writes its elevation as HEIGHT ("Local elevation above sea level, in
        # meters", 1268 m: Whipple Observatory's base camp, where the telescopes are). Read only at that site, since
        # HEIGHT means other things in other headers.
        elev = num("HEIGHT")
    return lat, lon, elev


def is_unistellar(header: dict) -> bool:
    text = " ".join(str(header.get(k, "")) for k in ("ORIGIN", "TELESCOP"))
    return "UNISTELLAR" in text.upper() or "EVSCOPE" in text.upper().replace(" ", "")


def header_optics(header: dict) -> dict:
    """2.2.9: optics the FITS header gives: {"focal_mm", "pixel_um", "aperture_mm"} (only the ones found) and
    {"source": {name: keyword}}. Unistellar eVscopes (114 mm, 450 mm, 2.9 µm IMX347) fill what their headers lack."""
    out: dict = {"source": {}}

    def num(*keys):
        for key in keys:
            try:
                v = float(header.get(key))
            except (TypeError, ValueError):
                continue
            if math.isfinite(v) and v > 0:
                return v, key
        return None, None

    focal, k = num("FOCALLEN", "FOCAL", "TELFOCAL")
    if focal:
        out["focal_mm"], out["source"]["focal_mm"] = focal, k
    pix, k = num("XPIXSZ", "PIXSIZE1", "PIXSIZE")
    if pix:
        # XPIXSZ is written after camera binning (MaxIm, N.I.N.A., ASIAIR); the Pixel size box is the unbinned pixel.
        try:
            cam_bin = int(float(header.get("XBINNING") or 1))
        except (TypeError, ValueError):
            cam_bin = 1
        if cam_bin > 1:
            pix /= cam_bin
            k = f"{k} / XBINNING {cam_bin}"
        out["pixel_um"], out["source"]["pixel_um"] = pix, k
    ap, k = num("APTDIA", "APERTURE", "TELAPER")
    if ap:
        if ap < 3:      # some programs write the aperture in metres
            ap *= 1000.0
        out["aperture_mm"], out["source"]["aperture_mm"] = ap, k
    else:
        fr, k2 = num("FOCRATIO", "FRATIO")
        if focal and fr:
            out["aperture_mm"], out["source"]["aperture_mm"] = focal / fr, "FOCALLEN/FOCRATIO"
    if is_unistellar(header):
        for key, value in (("focal_mm", 450.0), ("pixel_um", 2.9), ("aperture_mm", 114.0)):
            if key not in out:
                out[key], out["source"][key] = value, "Unistellar eVscope"
    return out


def site_distance_km(a: tuple, b: tuple) -> float:
    """Great-circle distance between two (lat, lon) in km."""
    la1, lo1, la2, lo2 = (math.radians(float(v)) for v in (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


def header_plate_scale(header: dict):
    """Arcseconds per pixel of the stored frame, from plate-scale or WCS keywords, or from focal length and pixel
    size in the header; None when the header has none of them."""
    for key in ("SECPIX", "SECPIX1", "PIXSCALE", "PIXSCAL1", "SCALE", "PLTSCALE"):
        try:
            v = abs(float(header.get(key)))
            if 0.05 < v < 60:
                return v
        except (TypeError, ValueError):
            continue
    try:
        v = abs(float(header.get("CDELT1"))) * 3600.0
        if 0.05 < v < 60:
            return v
    except (TypeError, ValueError):
        pass
    try:
        cd = math.hypot(float(header.get("CD1_1")), float(header.get("CD2_1"))) * 3600.0
        if 0.05 < cd < 60:
            return cd
    except (TypeError, ValueError):
        pass
    try:
        focal = float(header.get("FOCALLEN"))
        pix = float(header.get("XPIXSZ") or header.get("PIXSIZE1"))
        if focal > 0 and pix > 0:
            return pix / focal * 206.265
    except (TypeError, ValueError):
        pass
    return None


def bin_plain(img: np.ndarray, factor: int) -> np.ndarray:
    """Average factor x factor blocks. Only for single-color images: on a Bayer mosaic this
    mixes red, green, and blue pixels into one value."""
    if factor <= 1:
        return img
    h = img.shape[0] // factor * factor
    w = img.shape[1] // factor * factor
    cropped = img[:h, :w]
    return cropped.reshape(h // factor, factor, w // factor, factor).mean(axis=(1, 3)).astype(np.float32)


# ---- 2.2.15 (GitHub #1): display stretch for the Blink and Photometry images (display only, never the data) ----
STRETCH_MODES = ("linear", "log", "asinh")
STRETCH_DEFAULT = {"mode": "linear", "black": 5.0, "white": 99.5}   # the look before 2.2.15
STRETCH_LOG_A = 1000.0      # log: log10(1 + a x) / log10(1 + a), as in DS9
STRETCH_ASINH_B = 0.1       # asinh: asinh(x / b) / asinh(1 / b); smaller b = stronger
STRETCH_SAMPLE_PIXELS = 4_000_000   # percentiles from a regular sample above this many pixels


def stretch_settings(value=None) -> dict:
    """A display stretch as {"mode", "black", "white"} (black and white points as percentiles of the image), with
    anything missing or out of range replaced by the default."""
    out = dict(STRETCH_DEFAULT)
    if isinstance(value, dict):
        if value.get("mode") in STRETCH_MODES:
            out["mode"] = value["mode"]
        for key in ("black", "white"):
            try:
                v = float(value.get(key))
                if math.isfinite(v):
                    out[key] = min(max(v, 0.0), 100.0)
            except (TypeError, ValueError):
                pass
    if out["black"] >= out["white"]:
        out["black"], out["white"] = STRETCH_DEFAULT["black"], STRETCH_DEFAULT["white"]
    return out


def stretch_limits(data: np.ndarray, black: float = 5.0, white: float = 99.5, step: int | None = None):
    """Data values at the black and white percentiles (from every `step`-th pixel; by default a regular sample of
    about STRETCH_SAMPLE_PIXELS). Always lo < hi."""
    data = np.asarray(data)
    if step is None:
        step = max(1, int(math.ceil(math.sqrt(data.size / STRETCH_SAMPLE_PIXELS)))) if data.size else 1
    sample = data[::step, ::step] if data.ndim == 2 and step > 1 else data
    finite = sample[np.isfinite(sample)]
    if finite.size:
        lo, hi = (float(v) for v in np.percentile(finite, [black, white]))
    else:
        lo, hi = 0.0, 1.0
    if not hi > lo:
        hi = lo + 1.0
    return lo, hi


def stretch_display(data: np.ndarray, stretch=None, limits=None, step: int | None = None) -> np.ndarray:
    """Map image data to display values 0..1 (float32): linear, log or asinh between the black and white points
    (percentiles, see stretch_limits). NaN shows black. The data are not changed."""
    s = stretch_settings(stretch)
    lo, hi = limits if limits is not None else stretch_limits(data, s["black"], s["white"], step)
    x = np.array(data, dtype=np.float32)          # one working copy; everything below is done in place
    x -= np.float32(lo)
    x *= np.float32(1.0 / (hi - lo))
    np.nan_to_num(x, copy=False, nan=0.0, posinf=1.0, neginf=0.0)
    np.clip(x, 0.0, 1.0, out=x)
    if s["mode"] == "log":
        x *= np.float32(STRETCH_LOG_A)
        np.log1p(x, out=x)
        x *= np.float32(1.0 / math.log(1.0 + STRETCH_LOG_A))
    elif s["mode"] == "asinh":
        x *= np.float32(1.0 / STRETCH_ASINH_B)
        np.arcsinh(x, out=x)
        x *= np.float32(1.0 / math.asinh(1.0 / STRETCH_ASINH_B))
    return x.astype(np.float32, copy=False)


def stretch_to_uint8(data: np.ndarray, stretch=None, limits=None, step: int | None = None) -> np.ndarray:
    """stretch_display as an 8-bit picture (0..255), for the Blink cache."""
    return (stretch_display(data, stretch, limits, step) * np.float32(255.0)).astype(np.uint8)


def bin_image(img: np.ndarray, factor: int) -> np.ndarray:
    """Bin a raw color (Bayer) frame and keep it a Bayer mosaic.

    Each of the four Bayer positions (for RGGB: red, green, green, blue) is binned only with
    pixels of its own color, then the four are interleaved again in the same pattern. The
    result is a smaller mosaic with the same pattern, so calibration and the debayer work on
    it exactly as on an unbinned frame, and the colors stay separate. (Before 1.7 plain 2x2
    averaging mixed one red, two green, and one blue pixel into every binned pixel.)
    """
    if factor <= 1:
        return img
    if _SENSOR["mono"]:
        return bin_plain(img, factor)
    cell = 2 * factor
    h = img.shape[0] // cell * cell
    w = img.shape[1] // cell * cell
    if h == 0 or w == 0:
        raise ValueError(f"Frame {img.shape} is too small to bin by {factor}")
    img = img[:h, :w]
    out = np.empty((h // factor, w // factor), dtype=np.float32)
    for iy in (0, 1):
        for ix in (0, 1):
            out[iy::2, ix::2] = bin_plain(img[iy::2, ix::2], factor)
    return out


def _ccd(data: np.ndarray, exptime: float | None = None) -> CCDData:
    ccd = CCDData(np.asarray(data, dtype=np.float32), unit=u.adu)
    if exptime is not None:
        ccd.meta["EXPTIME"] = float(exptime)
    return ccd


def median_stack(paths: list[str], binning: int = 1, log=None, preprocess=None) -> np.ndarray | None:
    """Batched median, so a 100-frame ASI2600 stack does not freeze the window or fill the memory.
    2.4.0 (Fable review P1-1): the frames are split into ceil(n/8) batches of near-equal size (9 frames: 5 + 4, not
    8 + 1). With unequal batches a short last batch was averaged in at up to half weight with nothing in it rejected
    (a cosmic ray in the 9th of 9 darks stayed in the master at 50 %)."""
    if not paths:
        return None
    n = len(paths)
    k = max(1, -(-n // MEDIAN_BATCH))
    ends = {round(n * (j + 1) / k) for j in range(k)}   # equal shares: sizes differ by at most one frame
    batch = []
    partials = []
    for i, path in enumerate(paths, 1):
        data, header = read_fits(path)
        data = bin_image(data, binning)
        if preprocess is not None:
            data = preprocess(data, header)
        batch.append(data)
        if i in ends:
            partials.append(np.median(np.stack(batch, axis=0), axis=0).astype(np.float32))
            batch = []
            if log:
                log(f"  median through {i}/{n} {os.path.basename(path)}")
    if len(partials) == 1:
        return partials[0]
    return np.median(np.stack(partials, axis=0), axis=0).astype(np.float32)


MEDIAN_BATCH = 8
# 2.4.0 (Fable review P1-1): stamp of the batch method. A master with no stamp, built from more than 8 frames and a
# count that is not a multiple of 8, was made with the old unequal batches and is rebuilt once.
STACK_METHOD = 2


def _old_batches(header: dict) -> bool:
    try:
        n = int(header.get("NFRAMES", 0))
    except (TypeError, ValueError):
        return True
    return header.get("SHSTACK") is None and n > MEDIAN_BATCH and n % MEDIAN_BATCH != 0


# 2.4.0 (independent review R1-1): reasons a saved master's pixels are refused although its raw frames are the same.
# A master built on such a master (dark on bias, flat on bias/dark/dark flat) holds the OLD one's pixels and must be
# rebuilt with it, or the lights get L - B_new - (D - B_old).
_METHOD_REASONS = ("built with the older batch median", "built for a ", "made before the sensor type",
                   "built by a beta", "built by a release")


def _method_changed(reason) -> bool:
    return isinstance(reason, str) and reason.startswith(_METHOD_REASONS)


def _rebuild_reason_line(kind: str, reason) -> str | None:
    """2.4.0 (independent review R1-6): the Log line saying why a saved master is not used (None: nothing to say)."""
    if not isinstance(reason, str) or reason in ("no frames", "none saved yet", "rebuild asked"):
        return None
    words = {"darkflat": "dark flat"}.get(kind, kind)
    return f"  The saved master {words} is not used: {reason}."


def sensor_stamp() -> str:
    """2.4.0 (Fable review P1-2): how the frames were binned: MONO (plain) or CFA (per Bayer position)."""
    return "MONO" if _SENSOR.get("mono") else "CFA"


def normalize_flat(flat: np.ndarray) -> np.ndarray:
    finite = np.isfinite(flat) & (flat > 0)
    if not np.any(finite):
        raise ValueError("Flat has no positive pixels")
    med = float(np.median(flat[finite]))
    out = flat / med
    out[~finite] = 1.0
    out[out < 0.2] = np.nan
    return out.astype(np.float32)


@dataclass
class Masters:
    bias: np.ndarray | None = None
    dark: np.ndarray | None = None
    flat: np.ndarray | None = None
    dark_exptime: float = 1.0
    # 2.3.0 (item 11): the master dark flat (the flats' exposure, no light), taken off the flats. With no bias it is
    # also the zero-exposure pedestal of the lights and darks: then `bias` holds it and pedestal == "darkflat".
    darkflat: np.ndarray | None = None
    darkflat_exptime: float | None = None
    pedestal: str = ""          # what `bias` holds: "bias", "darkflat", or "" (nothing)
    notes: list[str] = field(default_factory=list)
    used: dict = field(default_factory=dict)      # 2.2.8: where each master came from (for the log and the night)
    headers: dict = field(default_factory=dict)   # 2.2.8: each master's header, for the checks against the lights


def build_masters(
    bias_paths: list[str],
    dark_paths: list[str],
    flat_paths: list[str],
    binning: int = 1,
    log=None,
    flats_calibrated: bool = False,
) -> Masters:
    masters = Masters()
    log = log or (lambda *_: None)
    if bias_paths:
        log(f"Median-combining {len(bias_paths)} bias frames")
        masters.bias = median_stack(bias_paths, binning, log)
        masters.notes.append(f"bias n={len(bias_paths)} batched median")
    if dark_paths:
        log(f"Median-combining {len(dark_paths)} dark frames")
        exps = [header_exptime(read_fits(path)[1]) for path in dark_paths]

        def prep_dark(data, header):
            check_master_size(masters.bias, data, *_pedestal_words(masters, "darks"))
            ccd = _ccd(data, header_exptime(header))
            if masters.bias is not None:
                ccd = subtract_bias(ccd, _ccd(masters.bias))
            return np.asarray(ccd.data, dtype=np.float32)

        masters.dark = median_stack(dark_paths, binning, log, prep_dark)
        masters.dark_exptime = float(np.median(exps)) if exps else 1.0
        masters.notes.append(f"dark n={len(dark_paths)} exp={masters.dark_exptime:.3g}s")
    if flat_paths:
        log(f"Median-combining {len(flat_paths)} flat frames")

        def prep_flat(data, header):
            if flats_calibrated:
                # Already calibrated by other software (PixInsight _c): bias and dark are out already.
                return np.asarray(data, dtype=np.float32)
            check_master_size(masters.bias, data, *_pedestal_words(masters, "flats"))
            check_master_size(_applied_dark(masters), data, "dark", "flats", "Dark")
            ccd = _ccd(data, header_exptime(header))
            if masters.bias is not None:
                ccd = subtract_bias(ccd, _ccd(masters.bias))
            if masters.dark is not None and masters.dark_exptime > 0:
                ccd = subtract_dark(
                    ccd,
                    _ccd(masters.dark, masters.dark_exptime),
                    data_exposure=header_exptime(header) * u.s,
                    dark_exposure=masters.dark_exptime * u.s,
                    scale=True,
                )
            return np.asarray(ccd.data, dtype=np.float32)

        masters.flat = normalize_flat(median_stack(flat_paths, binning, log, prep_flat))
        masters.notes.append(f"flat n={len(flat_paths)}" + (" (already calibrated)" if flats_calibrated else ""))
    return masters


# ---- 2.2.8: SHOBS-P's own calibration masters, saved beside their raw frames and reused ---------------------

MASTER_PREFIX = "SHOBS-P_master_"
# 2.2.13 (John): masters live in a subfolder of the calibration folder, not beside the raw frames. Other programs
# that take "every FITS in the folder" (TransitLab debayered SHOBS-P_master_bias_bin2.fits with the raw bias frames
# on 13 Oct, and EXOTIC crashed on the half-size master) then never see them.
MASTER_DIR = "SHOBS-P masters"
MASTER_KINDS = ("bias", "dark", "flat", "darkflat")   # 2.3.0 (item 11): + dark flat


def master_file_name(kind: str, binning: int, exptime: float | None = None) -> str:
    """SHOBS-P_master_flat_bin2.fits, SHOBS-P_master_dark_bin2_0.75s.fits, SHOBS-P_master_bias_bin2.fits,
    SHOBS-P_master_darkflat_bin2_0.5s.fits (2.3.0)."""
    if kind in ("dark", "darkflat"):
        return f"{MASTER_PREFIX}{kind}_bin{int(binning)}_{float(exptime or 0):g}s.fits"
    return f"{MASTER_PREFIX}{kind}_bin{int(binning)}.fits"


def master_path(paths: list[str], kind: str, binning: int, exptime: float | None = None) -> str:
    """Where the master for these raw frames is saved: <their folder>/SHOBS-P masters/<master_file_name>."""
    return os.path.join(os.path.dirname(paths[0]), MASTER_DIR, master_file_name(kind, binning, exptime))


def is_shobsp_master_name(path: str) -> bool:
    return os.path.basename(path).lower().startswith(MASTER_PREFIX.lower())


def calibration_source(path: str) -> tuple[list[str], str | None]:
    """A Bias/Dark/Flat entry is a folder of raw frames (SHOBS-P masters in it are never stacked as frames) or one
    master file picked directly. Returns (raw frames, master file or None)."""
    p = (path or "").strip()
    if not p:
        return [], None
    if os.path.isfile(p):
        return [], p
    return [f for f in list_fits(p) if not is_shobsp_master_name(f)], None


def frames_fingerprint(paths: list[str]) -> str:
    """Names, sizes, modification times and count of the raw frames: a saved master is reused only while this is
    unchanged."""
    import hashlib

    h = hashlib.sha1()
    rows = []
    for path in paths:
        try:
            st = os.stat(path)
            rows.append(f"{os.path.basename(path)}|{st.st_size}|{int(st.st_mtime)}")
        except OSError:
            rows.append(f"{os.path.basename(path)}|?|?")
    rows.sort()
    h.update(f"{len(rows)}\n".encode())
    for row in rows:
        h.update(row.encode("utf-8", "replace") + b"\n")
    return h.hexdigest()[:20]


_COPY_KEYS = ("GAIN", "OFFSET", "EGAIN", "CCD-TEMP", "SET-TEMP", "BAYERPAT", "INSTRUME", "XPIXSZ", "YPIXSZ")


def _master_cards(kind: str, binning: int, paths: list[str], headers: list[dict], version: str, extra: dict) -> dict:
    first = headers[0] if headers else {}
    cards = {"SHOBSP": (str(version), "built by SHOBS-P (Shiloh Hill Observatory)"),
             # re-review N8: a beta's masters say so; a release refuses them (prepare_masters' load)
             **({"SHOBSBET": (True, "built by a SHOBS-P beta copy: not for submission")} if BETA_SERIES else {}),
             "MASTTYPE": (kind.upper(), "SHOBS-P master type"),
             "IMAGETYP": ("Master Dark Flat" if kind == "darkflat" else f"Master {kind.title()}", ""),
             "SHBIN": (int(binning), "binning applied when stacking"),
             "NFRAMES": (len(paths), "raw frames median-combined"),
             "SHSTACK": (STACK_METHOD, "median in equal batches of <= 8"),
             "SHSENSOR": (sensor_stamp(), "MONO plain or CFA per-Bayer binning"),
             "FPRINT": (frames_fingerprint(paths), "raw frames fingerprint (names, sizes, times)"),
             "SRCDIR": (os.path.basename(os.path.dirname(paths[0]))[:60] if paths else "", "folder of the raw frames")}
    dates = sorted(str(h.get("DATE-OBS")) for h in headers if h.get("DATE-OBS"))
    if dates:
        cards["DATE-BEG"] = (dates[0][:30], "first raw frame")
        cards["DATE-END"] = (dates[-1][:30], "last raw frame")
    for key in _COPY_KEYS:
        if first.get(key) not in (None, ""):
            cards[key] = (first[key], "")
    rot = header_rotator(first) if first else None
    if kind == "flat" and rot is not None:
        cards["ROTATOR"] = (float(rot), "camera angle of the flats")
    for key, value in extra.items():
        cards[key] = value
    return cards


def write_master(path: str, data: np.ndarray, cards: dict) -> None:
    """Write a master as 32-bit float FITS with its SHOBS-P stamp."""
    if fits is None:
        raise need_astropy("saving masters")
    hdr = fits.Header()
    for key, value in cards.items():
        val, comment = value if isinstance(value, tuple) else (value, "")
        if isinstance(val, str):
            val = ascii_safe(val)[:68]
        try:
            hdr[key] = (val, ascii_safe(str(comment))[:46])
        except Exception:
            continue
    tmp = path + ".part"
    try:
        fits.PrimaryHDU(np.asarray(data, dtype=np.float32), header=hdr).writeto(tmp, overwrite=True)
        os.replace(tmp, path)
        forget_header(path)   # 2.4.0: the header cache reads it again
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def master_stamp(header: dict) -> str | None:
    """The master type (BIAS, DARK, FLAT) when the file carries SHOBS-P's stamp, else None."""
    if not header or not str(header.get("SHOBSP") or "").strip():
        return None
    kind = str(header.get("MASTTYPE") or "").strip().upper()
    return kind if kind in ("BIAS", "DARK", "FLAT", "DARKFLAT") else None


def check_master_file(path: str, kind: str) -> str:
    """'' when path is a SHOBS-P master of this kind; otherwise a plain reason it cannot be used."""
    try:
        header = read_header(path)
    except Exception as exc:
        return f"{os.path.basename(path)} cannot be read ({exc})."
    stamp = master_stamp(header)
    if stamp is None:
        return (f"{os.path.basename(path)} is not a master SHOBS-P built. Masters from PixInsight or other software "
                "are not used, because how they were scaled and normalized is not known. Choose the folder of raw "
                f"{kind} frames instead (SHOBS-P builds its master there and reuses it).")
    if stamp != kind.upper():
        return (f"{os.path.basename(path)} is a {MASTER_WORDS.get(stamp.lower(), 'master ' + stamp.lower())}, not a "
                f"{MASTER_WORDS.get(kind, 'master ' + kind)}.")
    return ""


MASTER_WORDS = {"bias": "master bias", "dark": "master dark", "flat": "master flat",
                "darkflat": "master dark flat"}   # 2.3.0 (item 11)


# ---- 2.3.0 (item 11): dark flats ---------------------------------------------------------------------------------
# A dark flat is a dark at the flats' exposure: flat - dark flat takes off the pedestal AND the flats' dark current,
# with no bias. Observers without usable bias frames take them (Matthew, 2 Nov). Before 2.3.0 they had to go in the
# Bias box (Bias <- dark flats); that still works and is noted.
EXPOSURE_MATCH = 0.02     # exposures within 2% count as the same (nothing scaled)


def is_dark_flat_type(text) -> bool:
    """IMAGETYP 'Dark Flat', 'DARKFLAT', 'Flat Dark', 'FLATDARK', 'Dark-Flat', 'dark_flat', 'Flat-Dark' (any case)."""
    squashed = str(text or "").lower().replace(" ", "").replace("_", "").replace("-", "")
    return "darkflat" in squashed or "flatdark" in squashed


def frame_is_dark_flat(path: str, header: dict | None = None) -> bool:
    """A frame that says it is a dark flat: its IMAGETYP / FRAMETYP / FRAME keyword, else its file name."""
    if header is None:
        try:
            header = read_header(path)
        except Exception:
            header = {}
    kind = " ".join(str((header or {}).get(k) or "") for k in ("IMAGETYP", "FRAMETYP", "FRAME")).strip()
    if kind:
        return is_dark_flat_type(kind)
    return is_dark_flat_type(os.path.basename(path or ""))


def split_dark_flats(paths: list[str]) -> tuple[list[str], list[str]]:
    """(flats, dark flats) of a Flat folder: some capture programs save the dark flats beside the flats, and a dark
    flat stacked into the master flat would dim it."""
    flats, dflats = [], []
    for p in paths:
        (dflats if frame_is_dark_flat(p) else flats).append(p)
    return flats, dflats


def exposures_match(a, b, tol: float = EXPOSURE_MATCH) -> bool | None:
    """True / False when both exposures are known (within 2% = the same), None otherwise."""
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return None
    if not (a > 0 and b > 0 and math.isfinite(a + b)):
        return None
    return abs(a / b - 1.0) <= tol


def calibration_plan(have_bias: bool, have_dark: bool, have_flat: bool, have_darkflat: bool,
                     dark_exp=None, light_exp=None, flat_exp=None, darkflat_exp=None,
                     darkflats_in_bias: bool = False, flats_calibrated: bool = False) -> dict:
    """2.3.0 (item 11): how the lights and flats are calibrated from the boxes given, in plain words for the Log.
    {"lights": text, "flats": text ('' without flats), "pedestal": "bias" / "darkflat" / "", "notes": [...],
    "warnings": [...], "short": [...]}. "short" (2.4.0 fit-in F3, area B) holds each warning in one short sentence
    for the Input page's plan line (the Log keeps the full ones).
    - A bias is the pedestal of the lights and darks (as always).
    - No bias, dark flats given: the dark flats are the pedestal: L - DF - (D - DF) t_L / t_D, which is L - D exactly
      when the darks match the lights' exposure (no bias needed, no warning).
    - The dark flats always win for the flats: F - DF.
    - No bias and no dark flats: a dark scaled to another exposure scales the pedestal it holds too (ccdproc
      scale=True): the lights (and the flats) keep a wrong part of the offset. Warned."""
    notes, warns, short = [], [], []
    pedestal = "bias" if have_bias else ("darkflat" if have_darkflat else "")
    lights_scaled = have_dark and exposures_match(dark_exp, light_exp) is False
    if darkflats_in_bias:
        notes.append("The Bias box holds dark flats (their IMAGETYP says so). They are used as the bias, as before "
                     "2.3.0; the Dark flats box is now the place for them, and the Bias box can then stay empty.")
    if have_dark and have_bias:
        lights = ("light − bias − (dark − bias) scaled to the lights' exposure" if lights_scaled
                  else "light − bias − (dark − bias)")
    elif have_dark and have_darkflat:
        if lights_scaled:
            lights = "light − dark flat − (dark − dark flat) × t_light / t_dark (the dark flats stand in for the bias)"
            notes.append(f"No bias: the dark flats are used as the zero-exposure pedestal, so only the darks' own "
                         f"signal is scaled ({dark_exp:g} s darks to {light_exp:g} s lights)"
                         + (f"; the dark flats' own {darkflat_exp:g} s of dark current counts as pedestal (tiny on a "
                            "cooled camera)." if darkflat_exp else "."))
        else:
            lights = "light − dark (the darks match the lights' exposure, so no bias is needed)"
    elif have_dark:
        lights = "light − dark" + (" scaled ×{:.3g}".format(light_exp / dark_exp) if lights_scaled else "")
        if lights_scaled:
            warns.append(f"Darks can't be scaled correctly without bias or dark flats. The darks ({dark_exp:g} s) are "
                         f"scaled ×{light_exp / dark_exp:.3g} to the lights ({light_exp:g} s), and the camera's offset "
                         "(pedestal) inside them is scaled too, so the lights keep a wrong offset. The sky ring takes "
                         "most of it out in photometry, but the flat correction and the photon-noise check do not. Add "
                         f"bias frames or dark flats, or use {light_exp:g} s darks.")
            short.append("Darks can't be scaled correctly without bias or dark flats: add bias frames or dark flats, "
                         f"or use {light_exp:g} s darks.")
    elif have_bias:
        lights = "light − bias"
    elif have_darkflat:
        lights = "light − dark flat (the dark flats stand in for the bias; no darks)"
    else:
        lights = "nothing subtracted (no bias, darks or dark flats)"
    flats = ""
    if have_flat and flats_calibrated:
        flats = "used as they are (already calibrated)"
    elif have_flat and have_darkflat:
        flats = "flat − dark flat"
        if exposures_match(darkflat_exp, flat_exp) is False:
            warns.append(f"The dark flats are {darkflat_exp:g} s and the flats {flat_exp:g} s. Dark flats should match "
                         "the flats' exposure; they are taken off as they are (the offset still comes off; the flats' "
                         f"dark current is a little off). Take dark flats at {flat_exp:g} s.")
            short.append(f"Dark flats {darkflat_exp:g} s, flats {flat_exp:g} s: dark flats should match the flats' "
                         f"exposure. Take dark flats at {flat_exp:g} s.")
        if have_bias:
            notes.append("Bias and dark flats are both given: the dark flats are taken off the flats; the bias is used "
                         "for the lights and darks.")
    elif have_flat and have_bias:
        flats = "flat − bias" + (" − dark scaled to the flats' exposure" if have_dark else "")
    elif have_flat and have_dark:
        fm = exposures_match(dark_exp, flat_exp)
        flats = "flat − dark" + (" scaled to the flats' exposure" if fm is False else "")
        if fm is False:
            warns.append(f"The flats ({flat_exp:g} s) get the master dark ({dark_exp:g} s) scaled ×"
                         f"{flat_exp / dark_exp:.3g}, and with no bias that scales the camera's offset too, so the "
                         "wrong amount of offset comes off and the master flat is wrong. Put dark flats (darks at the flats' "
                         "exposure) in the Dark flats box, or add bias frames.")
            short.append(f"Flats {flat_exp:g} s, darks {dark_exp:g} s and no bias: the master flat comes out wrong. "
                         "Put dark flats in the Dark flats box, or add bias frames.")
    elif have_flat:
        flats = "nothing subtracted from the flats (no bias, darks or dark flats)"
    return {"lights": lights, "flats": flats, "pedestal": pedestal, "notes": notes, "warnings": warns,
            "short": short}


def find_saved_master(paths: list[str], kind: str, binning: int, depends: dict, exptime: float | None = None):
    """The saved SHOBS-P master for these raw frames, when it exists and still matches: same frames (fingerprint
    and count), same binning, and built from the same bias/dark it depends on. Returns (path, header) or
    (None, reason)."""
    if not paths:
        return None, "no frames"
    path = master_path(paths, kind, binning, exptime)
    if not os.path.isfile(path):
        # 2.2.13: a master saved the old way (beside the frames, 2.2.8-2.2.12) is still found, and moved into the
        # subfolder on this first reuse; when the folder is read-only it is used where it is.
        old = os.path.join(os.path.dirname(paths[0]), master_file_name(kind, binning, exptime))
        if not os.path.isfile(old):
            return None, "none saved yet"
        path = old
        try:
            header = read_header(old)
            if master_stamp(header) == kind.upper():
                new = master_path(paths, kind, binning, exptime)
                os.makedirs(os.path.dirname(new), exist_ok=True)
                os.replace(old, new)
                path = new
        except Exception:
            path = old
    try:
        header = read_header(path)
    except Exception as exc:
        return None, f"saved master unreadable ({exc})"
    if master_stamp(header) != kind.upper():
        return None, "saved file is not a SHOBS-P master"
    if bool(header.get("SHOBSBET")) != bool(BETA_SERIES):
        # check 3 N2: a beta's master found where a release looks (or the other way round) is rebuilt, not refused
        return None, "built by a beta copy" if header.get("SHOBSBET") else "built by a release (this is a beta)"
    try:
        if int(header.get("SHBIN", -1)) != int(binning):
            return None, "built with another binning"
        if int(header.get("NFRAMES", -1)) != len(paths):
            return None, "the number of raw frames changed"
    except (TypeError, ValueError):
        return None, "stamp incomplete"
    if _old_batches(header):
        return None, "built with the older batch median (rebuilt once)"
    sensor = str(header.get("SHSENSOR", "") or "")
    if int(binning) >= 2 and sensor != sensor_stamp():
        # Fable review P1-2: at Binning 2+ a MONO and a colour binning give the same shape with different pixels
        return None, (f"built for a {'monochrome' if sensor == 'MONO' else 'color'} sensor" if sensor
                      else "made before the sensor type was stamped (rebuilt once)")
    if str(header.get("FPRINT", "")) != frames_fingerprint(paths):
        return None, "the raw frames changed"
    for key, value in depends.items():
        if str(header.get(key, "")) != str(value):
            return None, f"built with a different {key[:-2].lower() or key} set"
    return path, header


def master_mismatches(master_header: dict, kind: str, light_header: dict, light_shape: tuple, master_shape: tuple,
                      binning: int, mount: str | None = None,
                      derotator: bool = False) -> tuple[list[str], list[str]]:
    """(errors that make the master unusable, warnings) comparing a master with the lights."""
    errors, warns = [], []
    kind = "dark flat" if kind == "darkflat" else kind   # 2.3.0 (item 11): in the words below
    if tuple(master_shape) != tuple(light_shape):
        errors.append(f"master {kind} is {master_shape[1]}x{master_shape[0]} px but the binned lights are "
                      f"{light_shape[1]}x{light_shape[0]} px")
    try:
        mb = int(master_header.get("SHBIN", binning))
        if mb != int(binning):
            errors.append(f"master {kind} was built at binning {mb}, the lights use binning {binning}")
    except (TypeError, ValueError):
        pass
    mp, lp = header_bayer(master_header), header_bayer(light_header)
    if mp and lp and mp != lp:
        warns.append(f"master {kind} Bayer pattern {mp}, lights {lp}")
    sensor = str(master_header.get("SHSENSOR", "") or "")
    try:
        if int(binning) >= 2 and sensor and sensor != sensor_stamp():
            # independent review R1-9: a chosen master binned for the other sensor type has the right shape and
            # the wrong pixels
            errors.append(f"master {kind} was binned for a {'monochrome' if sensor == 'MONO' else 'color'} sensor, "
                          f"the lights are {'monochrome' if sensor_stamp() == 'MONO' else 'color'}")
    except (TypeError, ValueError):
        pass
    for key, label, tol in (("GAIN", "gain", 0.5), ("OFFSET", "offset", 0.5), ("CCD-TEMP", "sensor temperature", 3.0)):
        try:
            a, b = float(master_header.get(key)), float(light_header.get(key))
        except (TypeError, ValueError):
            continue
        if abs(a - b) > tol:
            warns.append(f"master {kind} {label} {a:g}, lights {b:g}")
    if kind == "flat":
        fr, lr = master_header.get("ROTATOR"), header_rotator(light_header)
        try:
            # 2.2.18 (item 8): alt-az: the derotator's position angle, compared without the flip (flat_angle_difference)
            if (fr is not None and lr is not None and not derotator   # derotator: see flat_angle_difference
                    and flat_angle_difference(float(fr), float(lr), mount) > flat_angle_tolerance(mount)):
                # 7d nit (23 Nov): a full sentence, capitalized, giving the real turn, worded as chapter 23's row
                turn = flat_angle_difference(float(fr), float(lr), mount)
                warns.append(f"The master flat was taken at rotator angle {float(fr):g}° and the lights at "
                             f"{float(lr):g}°: the camera turned about {turn:.0f}°"
                             + ("" if mount == MOUNT_ALTAZ else " (readings 180° apart count as the same position)"))
        except (TypeError, ValueError):
            pass
        d0 = str(master_header.get("DATE-END") or master_header.get("DATE-BEG") or "")[:10]
        dl = str(light_header.get("DATE-OBS") or "")[:10]
        try:
            gap = abs((datetime.fromisoformat(dl) - datetime.fromisoformat(d0)).days)
            if gap > 30:
                warns.append(f"master flat is from {d0}, {gap} days before or after the lights (dust moves)")
        except ValueError:
            pass
    return errors, warns


def master_summary(header: dict) -> str:
    """'from 1–2 Oct (51 frames)' for the log."""
    d0, d1 = str(header.get("DATE-BEG") or "")[:10], str(header.get("DATE-END") or "")[:10]
    n = header.get("NFRAMES")
    when = ""
    try:
        a, b = datetime.fromisoformat(d0), datetime.fromisoformat(d1)
        when = (f"{a.day}–{b.day} {b.strftime('%b')}" if (a.year, a.month) == (b.year, b.month) and a.day != b.day
                else a.strftime("%d %b").lstrip("0") if a.date() == b.date()
                else f"{a.strftime('%d %b').lstrip('0')}–{b.strftime('%d %b').lstrip('0')}")
    except ValueError:
        pass
    parts = [f"from {when}" if when else "", f"({n} frames)" if n else ""]
    return " ".join(p for p in parts if p)


def darks_at_exposure(paths: list[str], want: float | None, min_frames: int = 3) -> tuple[list[str], str]:
    """Fable review P1b-3: one Dark folder that holds several exposures (how several capture programs save them).
    (the darks to use, a plain note or ''). When their exposures differ by more than 3 %, the group nearest the
    lights' exposure is used (the largest group when the lights' is unknown); a group under min_frames falls back to
    the next nearest that has enough. Headers come from the header cache."""
    groups: dict = {}
    for p in paths:
        try:
            h = read_header(p)
        except Exception:
            return list(paths), ""
        if not has_exptime(h):
            return list(paths), ""
        e = header_exptime(h)
        # independent review R1-7: a 0 s frame (a bias saved as a "dark") is its own group, never divided by
        key = next((k for k in groups if k > 0 and abs(e / k - 1.0) <= 0.03), e) if e > 0 else 0.0
        groups.setdefault(key, []).append(p)
    if len(groups) <= 1:
        return list(paths), ""
    if want and want > 0:
        order = sorted(groups, key=lambda k: (abs(math.log(max(k, 1e-6) / want)), -len(groups[k])))
    else:
        order = sorted(groups, key=lambda k: -len(groups[k]))
    pick = next((k for k in order if len(groups[k]) >= min_frames), order[0])
    rest = ", ".join(f"{len(groups[k])} at {k:g} s" for k in sorted(groups) if k != pick)
    note = (f"The Dark folder holds darks of {len(groups)} exposures: the {len(groups[pick])} at {pick:g} s"
            + (" (the lights' exposure)" if want and pick > 0 and abs(pick / want - 1.0) <= 0.03 else
               " (nearest the lights' exposure)" if want else " (the most frames)")
            + f" make the master dark; the others ({rest}) are left out.")
    return [p for p in paths if p in set(groups[pick])], note


def prepare_masters(bias_paths: list[str], dark_paths: list[str], flat_paths: list[str], binning: int = 1,
                    log=None, flats_calibrated: bool = False, files: dict | None = None, save: bool = True,
                    rebuild: bool = False, version: str = "", darkflat_paths: list[str] | None = None) -> Masters:
    """2.2.8: build_masters, but each master is saved into the folder its raw frames came from and reused on later
    runs while the raw frames, binning, and the bias/dark it was built with are unchanged. files: {"bias": path,
    "dark": path, "flat": path, "darkflat": path} for SHOBS-P masters picked directly. Masters.used describes each
    master's source; Masters.headers keeps each master's header for the checks against the lights.
    2.3.0 (item 11): darkflat_paths (or files["darkflat"]): the master dark flat is taken off the flats instead of
    bias + scaled dark (F - DF). With no bias it is also the pedestal for the darks and lights (masters.bias = the
    dark flat, masters.pedestal "darkflat"): L - DF - (D - DF) t_L / t_D, which is L - D when the exposures match."""
    log = log or (lambda *_: None)
    files = files or {}
    masters = Masters()
    masters.used = {}
    masters.headers = {}

    def word(kind):
        return "dark flat" if kind == "darkflat" else kind   # 2.3.0 (item 11)

    def load(kind, path, header, how):
        if header.get("SHOBSBET") and not BETA_SERIES:
            # re-review N8: a master a beta copy built is not used by a release (picked by hand from its folder)
            raise ValueError(f"{os.path.basename(path)} was built by a SHOBS-P beta copy, so this release does not "
                             "use it. Choose the raw frames' folder (or a master this release built) instead.")
        data, _h = read_fits(path)
        masters.headers[kind] = header
        summary = master_summary(header)
        masters.used[kind] = f"{how} SHOBS-P master {word(kind)}" + (f" {summary}" if summary else "")
        log(f"Using {how} master {word(kind)} {summary}".rstrip() + f": {os.path.basename(path)}")
        return np.asarray(data, dtype=np.float32)

    def save_it(kind, data, paths, headers, extra, exptime=None):
        if not save or not paths:
            return
        path = master_path(paths, kind, binning, exptime)
        folder = os.path.dirname(path)
        try:
            os.makedirs(folder, exist_ok=True)
            write_master(path, data, _master_cards(kind, binning, paths, headers, version, extra))
            masters.headers[kind] = read_header(path)
            log(f"Saved master {word(kind)} in the {word(kind)} folder's '{MASTER_DIR}' subfolder: "
                f"{os.path.basename(path)} (reused next time while these frames are unchanged)")
        except Exception as exc:
            log(f"Could not save the master {word(kind)} in {folder} ({exc}); continuing without saving it.")

    def stack(paths, prep=None):
        headers = []

        def wrapped(data, header):
            if lco_header.is_master(header):   # 2.4.0 (#158): in electrons, the dark per second
                raise ValueError("The calibration frames hold a master file made by LCO, which does not fit raw "
                                 "frames (it counts in electrons). Use LCO's raw frames (their names end in b00, d00 "
                                 "or f00).")
            headers.append(header)
            return prep(data, header) if prep is not None else data
        return median_stack(paths, binning, log, wrapped), headers

    # Bias
    bias_fp = "none"
    stale = {}   # 2.4.0 (independent review R1-1): masters rebuilt this run because their METHOD changed
    if files.get("bias"):
        h = read_header(files["bias"])
        masters.bias = load("bias", files["bias"], h, "chosen")
        bias_fp = str(h.get("FPRINT", "file"))
        masters.notes.append("bias: chosen master")
    elif bias_paths:
        bias_fp = frames_fingerprint(bias_paths)
        found, hdr = (None, "rebuild asked") if rebuild else find_saved_master(bias_paths, "bias", binning, {})
        if found:
            masters.bias = load("bias", found, hdr, "saved")
        else:
            stale["bias"] = _method_changed(hdr)
            if _rebuild_reason_line("bias", hdr):
                log(_rebuild_reason_line("bias", hdr))
            log(f"Median-combining {len(bias_paths)} bias frames")
            masters.bias, hs = stack(bias_paths)
            masters.used["bias"] = f"bias built from {len(bias_paths)} frames"
            save_it("bias", masters.bias, bias_paths, hs, {})
        masters.notes.append(f"bias n={len(bias_paths)} " + ("saved master" if found else "batched median"))
    if masters.bias is not None:
        masters.pedestal = "bias"

    # 2.3.0 (item 11): Dark flat (raw stack: it holds the pedestal, like the flats it is taken off)
    darkflat_paths = list(darkflat_paths or [])
    dflat_fp = "none"
    if files.get("darkflat"):
        h = read_header(files["darkflat"])
        masters.darkflat = load("darkflat", files["darkflat"], h, "chosen")
        masters.darkflat_exptime = header_exptime(h)
        dflat_fp = str(h.get("FPRINT", "file"))
        masters.notes.append(f"dark flat: chosen master exp={masters.darkflat_exptime:.3g}s")
    elif darkflat_paths:
        exps = [header_exptime(read_header(path)) for path in darkflat_paths]
        exptime = float(np.median(exps)) if exps else 1.0
        dflat_fp = frames_fingerprint(darkflat_paths)
        found, hdr = ((None, "rebuild asked") if rebuild
                      else find_saved_master(darkflat_paths, "darkflat", binning, {}, exptime))
        if found:
            masters.darkflat = load("darkflat", found, hdr, "saved")
        else:
            stale["darkflat"] = _method_changed(hdr)
            if _rebuild_reason_line("darkflat", hdr):
                log(_rebuild_reason_line("darkflat", hdr))
            log(f"Median-combining {len(darkflat_paths)} dark flat frames")
            masters.darkflat, hs = stack(darkflat_paths)
            masters.used["darkflat"] = f"dark flat built from {len(darkflat_paths)} frames"
            save_it("darkflat", masters.darkflat, darkflat_paths, hs, {"EXPTIME": (exptime, "dark flat exposure, s")},
                    exptime)
        masters.darkflat_exptime = exptime
        masters.notes.append(f"dark flat n={len(darkflat_paths)} exp={exptime:.3g}s" + (" saved master" if found else ""))
    if masters.bias is None and masters.darkflat is not None:
        # No bias: the dark flat is the zero-exposure pedestal for the darks and the lights.
        masters.bias = masters.darkflat
        masters.pedestal = "darkflat"
        bias_fp = "DF:" + dflat_fp   # a saved dark built on the dark flats is not reused with a real bias, and back
        stale["bias"] = stale.get("darkflat", False)
        masters.notes.append("dark flat used as the pedestal (no bias)")

    # Dark
    dark_fp = "none"

    def prep_dark(data, header):
        check_master_size(masters.bias, data, *_pedestal_words(masters, "darks"))
        ccd = _ccd(data, header_exptime(header))
        if masters.bias is not None:
            ccd = subtract_bias(ccd, _ccd(masters.bias))
        return np.asarray(ccd.data, dtype=np.float32)

    if files.get("dark"):
        h = read_header(files["dark"])
        masters.dark = load("dark", files["dark"], h, "chosen")
        masters.dark_exptime = header_exptime(h)
        dark_fp = str(h.get("FPRINT", "file"))
        bias_out = str(h.get("BIASSUB", "")).upper() in ("T", "TRUE", "1")
        if masters.bias is None and bias_out:
            log("  This master dark had the bias taken out, and no bias is given now: the pedestal stays in the "
                "lights (the sky ring still removes it in photometry).")
        elif masters.bias is not None and not bias_out:
            # The lights and flats lose the bias first; a dark that still holds it would take the pedestal off twice.
            if masters.bias.shape == masters.dark.shape:
                masters.dark = (masters.dark - masters.bias).astype(np.float32)
                log("  This master dark still held the bias; the bias given now was taken out of it, so the pedestal "
                    "is removed once.")
            else:
                raise ValueError("The chosen master dark still holds the bias, and the bias given is another size; "
                                 "clear one of them.")
        masters.notes.append(f"dark: chosen master exp={masters.dark_exptime:.3g}s")
    elif dark_paths:
        exps = [header_exptime(read_header(path)) for path in dark_paths]
        exptime = float(np.median(exps)) if exps else 1.0
        dark_fp = frames_fingerprint(dark_paths)
        deps = {"BIASFP": bias_fp}
        found, hdr = (None, "rebuild asked") if rebuild else find_saved_master(dark_paths, "dark", binning, deps, exptime)
        if found and stale.get("bias"):
            found, hdr = None, "built on the bias master that was just rebuilt"   # R1-1
        if found:
            masters.dark = load("dark", found, hdr, "saved")
        else:
            stale["dark"] = _method_changed(hdr) or stale.get("bias", False)
            if _rebuild_reason_line("dark", hdr):
                log(_rebuild_reason_line("dark", hdr))
            log(f"Median-combining {len(dark_paths)} dark frames")
            masters.dark, hs = stack(dark_paths, prep_dark)
            masters.used["dark"] = f"dark built from {len(dark_paths)} frames"
            save_it("dark", masters.dark, dark_paths, hs,
                    {"EXPTIME": (exptime, "dark exposure, s"), "BIASSUB": (masters.bias is not None, "bias removed"),
                     "BIASFP": (bias_fp, "bias set used")}, exptime)
        masters.dark_exptime = exptime
        masters.notes.append(f"dark n={len(dark_paths)} exp={masters.dark_exptime:.3g}s" + (" saved master" if found else ""))

    # Flat
    def prep_flat(data, header):
        if flats_calibrated:
            return np.asarray(data, dtype=np.float32)
        if masters.darkflat is not None:
            # 2.3.0 (item 11): dark flats win for the flats: F - DF (pedestal and the flats' dark current, exactly)
            if masters.darkflat.shape != np.shape(data):
                raise ValueError(f"The master dark flat is {masters.darkflat.shape[1]}x{masters.darkflat.shape[0]} px "
                                 f"but the flats are {np.shape(data)[1]}x{np.shape(data)[0]} px: pick dark flats "
                                 "taken with the flats' camera settings.")
            return (np.asarray(data, dtype=np.float32) - masters.darkflat).astype(np.float32)
        check_master_size(masters.bias, data, *_pedestal_words(masters, "flats"))
        check_master_size(_applied_dark(masters), data, "dark", "flats", "Dark")
        ccd = _ccd(data, header_exptime(header))
        if masters.bias is not None:
            ccd = subtract_bias(ccd, _ccd(masters.bias))
        if masters.dark is not None and masters.dark_exptime > 0:
            ccd = subtract_dark(ccd, _ccd(masters.dark, masters.dark_exptime),
                                data_exposure=header_exptime(header) * u.s,
                                dark_exposure=masters.dark_exptime * u.s, scale=True)
        return np.asarray(ccd.data, dtype=np.float32)

    if files.get("flat"):
        h = read_header(files["flat"])
        masters.flat = load("flat", files["flat"], h, "chosen")
        masters.notes.append("flat: chosen master")
    elif flat_paths:
        deps = {"BIASFP": bias_fp, "DARKFP": dark_fp, "FLATCAL": bool(flats_calibrated)}
        if masters.darkflat is not None and not flats_calibrated:
            deps["DFLATFP"] = dflat_fp   # 2.3.0 (item 11): a flat built with dark flats is reused only with them
        found, hdr = (None, "rebuild asked") if rebuild else find_saved_master(flat_paths, "flat", binning, deps)
        if found and "DFLATFP" not in deps and str(hdr.get("DFLATFP", "none")) not in ("", "none"):
            found, hdr = None, "built with dark flats that are no longer given"   # 2.3.0 (item 11)
        if found and not flats_calibrated and any(stale.get(k) for k in ("bias", "dark", "darkflat")):
            found, hdr = None, "built on a bias, dark or dark flat master that was just rebuilt"   # R1-1
        if found:
            masters.flat = load("flat", found, hdr, "saved")
        else:
            if _rebuild_reason_line("flat", hdr):
                log(_rebuild_reason_line("flat", hdr))
            log(f"Median-combining {len(flat_paths)} flat frames")
            raw, hs = stack(flat_paths, prep_flat)
            masters.flat = normalize_flat(raw)
            masters.used["flat"] = f"flat built from {len(flat_paths)} frames"
            save_it("flat", masters.flat, flat_paths, hs,
                    {"NORMFLAT": (True, "normalized to 1 at the median"), "BIASFP": (bias_fp, "bias set used"),
                     "DARKFP": (dark_fp, "dark set used"), "FLATCAL": (bool(flats_calibrated), "flats were pre-calibrated"),
                     "DFLATFP": (deps.get("DFLATFP", "none"), "dark flat set used")})
        masters.notes.append(f"flat n={len(flat_paths)}" + (" (already calibrated)" if flats_calibrated else "")
                             + (" saved master" if found else ""))
    return masters


def check_master_size(master, data, master_what: str, frames_what: str, box: str) -> None:
    """2.4.0 (step 3 regression, 18 Nov): a plain message, not numpy's "operands could not be broadcast together with
    shapes (500,650) (4176,6248)", when a master does not fit the frames it is applied to. Seen when New reduction
    kept the last night's Bias box (ASI2600MC, 6248 x 4176) for a MicroObservatory night (650 x 500)."""
    if master is None or np.shape(master) == np.shape(data):
        return
    mh, mw = np.shape(master)[:2]
    h, w = np.shape(data)[:2]
    fix = (f"Empty the {box} row on the Input page, or pick {master_what} frames taken with this camera at this "
           "binning.")
    if frames_what == "lights":
        # Fable review: in a run, the odd one may be a single light, not the master
        raise ValueError(f"The master {master_what} is {mw}x{mh} px but this light is {w}x{h} px: either the master "
                         f"is from another camera or binning ({fix[0].lower() + fix[1:-1]}), or this light is not "
                         "from the same camera and binning as the others.")
    raise ValueError(f"The master {master_what} is {mw}x{mh} px but the {frames_what} are {w}x{h} px, so it is "
                     f"from another camera or binning. {fix}")


def _pedestal_words(masters, frames_what: str) -> tuple:
    """check_master_size's words for `masters.bias`. Fable review: with dark flats standing in for the bias (pedestal
    'darkflat'), `bias` holds the dark flat, and the Bias box is empty."""
    if getattr(masters, "pedestal", "") == "darkflat":
        return "dark flat", frames_what, "Dark flats"
    return "bias", frames_what, "Bias"


def _applied_dark(masters):
    """Fable review: a dark that is not applied (no exposure) is not size-checked either."""
    return masters.dark if masters.dark is not None and masters.dark_exptime > 0 else None


def calibrate_frame(data: np.ndarray, header: dict, masters: Masters) -> np.ndarray:
    check_master_size(masters.bias, data, *_pedestal_words(masters, "lights"))
    check_master_size(_applied_dark(masters), data, "dark", "lights", "Dark")
    check_master_size(masters.flat, data, "flat", "lights", "Flat")
    ccd = _ccd(data, header_exptime(header))
    if masters.bias is not None:
        ccd = subtract_bias(ccd, _ccd(masters.bias))
    if masters.dark is not None and masters.dark_exptime > 0:
        ccd = subtract_dark(
            ccd,
            _ccd(masters.dark, masters.dark_exptime),
            data_exposure=header_exptime(header) * u.s,
            dark_exposure=masters.dark_exptime * u.s,
            scale=True,
        )
    if masters.flat is not None:
        # The master flat is already normalized to 1 and carries NaN on dead or deeply
        # vignetted pixels. norm_value=1 stops ccdproc taking the mean of the flat, which
        # would be NaN and blank the whole frame. photutils masks the NaN pixels.
        ccd = flat_correct(ccd, _ccd(masters.flat), norm_value=1.0)
    return np.asarray(ccd.data, dtype=np.float32)


def debayer(img: np.ndarray, pattern: str, mode: str = "luminance") -> np.ndarray:
    """Superpixel debayer. mode is 'luminance' (clear / CV) or 'green'."""
    pattern = (pattern or "RGGB").upper()
    if pattern == MONO:
        return np.asarray(img, dtype=np.float32)
    positions = {
        "RGGB": {(0, 0): "R", (0, 1): "G", (1, 0): "G", (1, 1): "B"},
        "BGGR": {(0, 0): "B", (0, 1): "G", (1, 0): "G", (1, 1): "R"},
        "GRBG": {(0, 0): "G", (0, 1): "R", (1, 0): "B", (1, 1): "G"},
        "GBRG": {(0, 0): "G", (0, 1): "B", (1, 0): "R", (1, 1): "G"},
    }
    if pattern not in positions:
        raise _bad_pattern(pattern)
    h = img.shape[0] // 2 * 2
    w = img.shape[1] // 2 * 2
    img = img[:h, :w]
    samples: dict[str, list[np.ndarray]] = {"R": [], "G": [], "B": []}
    for (iy, ix), color in positions[pattern].items():
        samples[color].append(img[iy::2, ix::2])
    red = samples["R"][0]
    blue = samples["B"][0]
    green = samples["G"][0] if len(samples["G"]) == 1 else (samples["G"][0] + samples["G"][1]) * 0.5
    if mode == "green":
        return green.astype(np.float32)
    if mode == "red":
        return red.astype(np.float32)
    if mode == "blue":
        return blue.astype(np.float32)
    # Rec. 601 luminance, used as the clear measurement on an OSC frame.
    return (0.299 * red + 0.587 * green + 0.114 * blue).astype(np.float32)


def filter_for_mode(mode: str) -> str:
    return {"luminance": "CV", "green": "TG", "red": "TR", "blue": "TB"}.get(mode, "CV")


# A monochrome camera's filter wheel, from the FITS FILTER keyword: (AAVSO filter code, catalog band for comps).
_FILTER_NAMES = {
    # Photometric filters, named unambiguously.
    "v": ("V", "V"), "johnsonv": ("V", "V"), "besselv": ("V", "V"), "vbessel": ("V", "V"), "jv": ("V", "V"),
    "vjohnson": ("V", "V"), "visual": ("V", "V"),
    "johnsonb": ("B", "B"), "besselb": ("B", "B"), "bbessel": ("B", "B"), "jb": ("B", "B"), "bjohnson": ("B", "B"),
    "rc": ("R", "R"), "cousinsr": ("R", "R"), "besselr": ("R", "R"), "rbessel": ("R", "R"),
    "besselrc": ("R", "R"), "rcbessel": ("R", "R"), "rcousins": ("R", "R"),
    # Imaging (LRGB) filters: a bare R, G, or B on a filter wheel is almost always an imaging filter, reported like
    # a color camera's channels (TR, TG, TB).
    "r": ("TR", "R"), "red": ("TR", "R"), "g": ("TG", "V"), "green": ("TG", "V"), "b": ("TB", "B"), "blue": ("TB", "B"),
    # Clear / luminance.
    "clear": ("CV", "V"), "cv": ("CV", "V"), "l": ("CV", "V"), "lum": ("CV", "V"), "luminance": ("CV", "V"),
    "none": ("CV", "V"), "c": ("CV", "V"), "open": ("CV", "V"), "empty": ("CV", "V"),
}
# I and U are not mapped: the comp catalogs here carry no I or U magnitudes for most stars.
# 2.2.17 (item 1): Sloan g' r' i' (z', u') are recognized by sloan_band_code below (GitHub #6).

# 2.2.17 (item 1): Sloan bands. The AAVSO filter code (SG, SR, SI, SZ, SU) is also the catalog band key in a star's
# "mags", so a Sloan run asks the catalogs for that band and zero-points on it. Labels for the screen and the log.
SLOAN_BANDS = ("SG", "SR", "SI", "SZ", "SU")
BAND_LABELS = {"SG": "g\u2032", "SR": "r\u2032", "SI": "i\u2032", "SZ": "z\u2032", "SU": "u\u2032"}
_PRIME_CHARS = "\u2032\u2019\u00b4`\u02b9\""


def is_sloan(band) -> bool:
    """2.2.17 (item 1): True for a Sloan band key / AAVSO code (SG, SR, SI, SZ, SU)."""
    return str(band or "").strip().upper() in SLOAN_BANDS


def filter_band(code) -> str:
    """2.2.17 (item 1, review): the catalog band an AAVSO filter code is reduced in: SG/SR/SI/SZ/SU themselves, B for
    B/TB, R for R/TR, V for everything else (V, CV, TG…), as filter_for_mode / _FILTER_NAMES pair them."""
    c = str(code or "").strip().upper()
    if c in SLOAN_BANDS:
        return c
    return {"B": "B", "TB": "B", "R": "R", "TR": "R"}.get(c, "V")


def band_label(band) -> str:
    """2.2.17 (item 1): a band as people write it: "i\u2032" for SI, "g\u2032" for SG; V, B, R unchanged."""
    text = str(band or "")
    return BAND_LABELS.get(text.strip().upper(), text)


def sloan_band_code(value) -> str | None:
    """2.2.17 (item 1): the AAVSO Sloan code (SG, SR, SI, SZ, SU) for a FITS FILTER value, or None.
    Accepted, case-, space-, underscore- and hyphen-insensitive: g' (any prime or apostrophe), gp, g_prime,
    sdss g, Sloan g, sloan_g', g-sdss, SG; the same for r, i, z, u. Review S5: brand words and brackets are allowed
    around ONE band letter when the value says Sloan/SDSS anywhere or primes the letter ("g' (Sloan)", "r (sdss)",
    "Baader Sloan r'", "Astrodon Sloan g'"). A Sloan filter must SAY it is Sloan (a prime, "p"/"prime",
    "sdss"/"sloan", or the AAVSO code SG/SR/SI/SZ/SU): a bare G or R (either case) stays the imaging filter it
    always was (TG / TR, see _FILTER_NAMES), and a bare I, Z or U is not recognized (Johnson-Cousins I is not
    calibrated here), so Johnson/Cousins R and I are never taken for Sloan r and i."""
    text = str(value or "").strip().lower()
    for ch in _PRIME_CHARS:
        text = text.replace(ch, "'")
    compact = _re.sub(r"[\s_\-.()\[\]{},/]+", "", text).replace("filter", "")
    m = _re.fullmatch(r"(sloan|sdss)?([ugriz])('|p|prime)?(sloan|sdss)?", compact)
    if m and (m.group(1) or m.group(3) or m.group(4)):
        return "S" + m.group(2).upper()
    m = _re.fullmatch(r"s([ugriz])", compact)
    if m:
        return "S" + m.group(1).upper()
    # Words: "sloan"/"sdss" split off wherever they stand, brackets and separators are spaces.
    spaced = _re.sub(r"(sloan|sdss)", r" \1 ", text)
    words = [w for w in _re.split(r"[\s_\-.()\[\]{},/]+", spaced) if w and w != "filter"]
    says_sloan = any(w in ("sloan", "sdss") for w in words)
    letters = [_re.fullmatch(r"([ugriz])('|p|prime)?", w) for w in words]
    letters = [lm for lm in letters if lm]
    if len(letters) == 1 and (says_sloan or letters[0].group(2)):
        return "S" + letters[0].group(1).upper()
    return None

# 2.2.11: the filters a monochrome camera can be set to by hand (Calibrate page) when the header does not say:
# label -> (AAVSO filter code, comp band). Only bands the comp catalogs carry (B, V, R; 2.2.17: Sloan g' r' i' z' u').
MONO_FILTER_CHOICES = {
    "V (Johnson V)": ("V", "V"),
    "B (Johnson B)": ("B", "B"),
    "R (Cousins R)": ("R", "R"),
    "Clear / L (CV)": ("CV", "V"),
    "Green imaging (TG)": ("TG", "V"),
    "Red imaging (TR)": ("TR", "R"),
    "Blue imaging (TB)": ("TB", "B"),
    # 2.2.17 (item 1): Sloan filters; comps in the same Sloan band (AAVSO sequence, APASS DR9, Gaia DR3).
    "Sloan g\u2032 (SG)": ("SG", "SG"),
    "Sloan r\u2032 (SR)": ("SR", "SR"),
    "Sloan i\u2032 (SI)": ("SI", "SI"),
    "Sloan z\u2032 (SZ)": ("SZ", "SZ"),
    "Sloan u\u2032 (SU)": ("SU", "SU"),   # comps only from Gaia's synthetic SDSS u (GSPC): few stars
}


def header_filter_value(header: dict) -> str:
    """The raw FILTER / FILTNAME / FILTER1 / FILT value of a frame, or '' when it has none."""
    for key in ("FILTER", "FILTNAME", "FILTER1", "FILT"):
        value = (header or {}).get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def mono_filter_label(found) -> str:
    """The Filter-box label for a (code, band) pair, or ''."""
    for label, pair in MONO_FILTER_CHOICES.items():
        if found and tuple(found) == pair:
            return label
    return ""


def cfa_contrast(img: np.ndarray):
    """2.2.11: how different the four 2x2 sub-planes of a raw frame are, from the central half of the frame:
    (max/min - 1 of the four plane medians, mean level). A color (Bayer) sensor's flat has red, green and blue
    pixels at clearly different levels (often 20-60%); a monochrome sensor's planes agree to well under 1%."""
    a = np.asarray(img)
    if a.ndim != 2 or min(a.shape) < 16:
        return None, None
    h, w = a.shape
    y0, x0 = (h // 4) // 2 * 2, (w // 4) // 2 * 2
    c = a[y0:y0 + (h // 2) // 2 * 2, x0:x0 + (w // 2) // 2 * 2].astype(np.float64)   # crop first: frames are big
    meds = [float(np.nanmedian(c[i::2, j::2])) for i in (0, 1) for j in (0, 1)]
    lo, hi = min(meds), max(meds)
    if not np.isfinite(lo) or lo <= 0:
        return None, None
    return hi / lo - 1.0, float(np.mean(meds))


def detect_sensor_from_flat(path: str):
    """'mono', 'cfa', or None (cannot tell) from one raw flat frame, with the contrast found. A flat bright enough
    (mean > 1000 ADU) with planes within 1% is monochrome; planes 4% or more apart are a color mask. A color image
    (three channels, already debayered) or a calibrated/normalized frame cannot be judged and gives None."""
    try:
        data, header = read_fits(path)
    except Exception:
        return None, None
    header = header or {}
    if header_bayer(header):
        return "cfa", None
    try:
        if int(header.get("NAXIS", 2)) >= 3 and int(header.get("NAXIS3", 1)) > 1:
            return None, None
    except (TypeError, ValueError):
        pass
    if data is None or np.asarray(data).ndim != 2:
        return None, None
    contrast, level = cfa_contrast(data)
    if contrast is None or level is None or level < 1000:
        return None, contrast
    if contrast < 0.01:
        return "mono", contrast
    if contrast >= 0.04:
        return "cfa", contrast
    return None, contrast


SENSOR_SKY_FLOOR_RAW = 1000.0   # 2.2.18 (review M1): a raw light with no known pedestal: as for the flat test
SENSOR_SKY_FLOOR = 20.0         # 2.2.18 (review M1): the sky above a known pedestal (or zero, pre-calibrated)


def detect_sensor_from_light(path: str, pedestal: float | None = None):
    """2.2.18 (item 2): 'mono', 'cfa', or None (cannot tell) from one light's sky background, with the contrast
    found, for runs without raw flats (pre-calibrated lights, empty calibration folders). The four 2x2 pixel planes
    of the central half are compared on the sky only: stars (over 3 sigma of their plane, and their neighbors) are
    masked. A color mask leaves the planes apart by the sky's color (planes 3% or more apart: 'cfa'); a monochrome
    sensor's planes agree (under 0.5%, measured to better than 0.1%: 'mono').
    Review M1: a bias pedestal dilutes the contrast (a faint sky over 500 ADU of bias looked monochrome), so the
    planes are compared above `pedestal` (the bias level the app measured in the Bias or Dark folder), else above the
    header's PEDESTAL or zero for a pre-calibrated light. A raw light with no known pedestal is called 'mono' only
    when its sky is at least SENSOR_SKY_FLOOR_RAW (1000 ADU, the flat test's rule); otherwise None (the app asks).
    A color image (three channels) gives None."""
    try:
        data, header = read_fits(path)
    except Exception:
        return None, None
    header = header or {}
    if is_rgb_header(header):   # review S7: before the Bayer keyword (a debayered image can keep BAYERPAT)
        return None, None
    if header_bayer(header):
        return "cfa", None
    a = np.asarray(data)
    if a.ndim != 2 or min(a.shape) < 64:
        return None, None
    floor = SENSOR_SKY_FLOOR
    if pedestal is None or not math.isfinite(float(pedestal)):
        hp = _header_float(header, "PEDESTAL")
        if hp is not None:
            pedestal = hp
        elif precalibration_signs(path, header):
            pedestal = 0.0
        else:
            pedestal, floor = 0.0, SENSOR_SKY_FLOOR_RAW
    pedestal = float(pedestal)
    h, w = a.shape
    y0, x0 = (h // 4) // 2 * 2, (w // 4) // 2 * 2
    c = a[y0:y0 + (h // 2) // 2 * 2, x0:x0 + (w // 2) // 2 * 2].astype(np.float64)
    planes = [c[i::2, j::2] for i in (0, 1) for j in (0, 1)]
    stats = []
    for p in planes:
        med = float(np.nanmedian(p))
        sig = 1.4826 * float(np.nanmedian(np.abs(p - med)))
        if not (math.isfinite(med) and math.isfinite(sig) and sig > 0):
            return None, None
        stats.append((med, sig))
    stars = np.zeros(planes[0].shape, dtype=bool)
    for p, (med, sig) in zip(planes, stats):
        stars |= ~np.isfinite(p) | (p > med + 3.0 * sig)
    from scipy import ndimage
    stars = ndimage.binary_dilation(stars, iterations=2)
    means, sigs, counts = [], [], []
    for p, (med, sig) in zip(planes, stats):
        v = p[~stars & (np.abs(p - med) < 3.0 * sig)]
        if v.size < 1000:
            return None, None
        means.append(float(np.mean(v)) - pedestal)
        sigs.append(float(np.std(v)))
        counts.append(v.size)
    lo, hi = min(means), max(means)
    if not (math.isfinite(lo) and lo > 0):
        return None, None
    contrast = hi / lo - 1.0
    precision = max(s / math.sqrt(n) for s, n in zip(sigs, counts)) / lo
    if contrast >= 0.03:
        return "cfa", contrast
    if contrast < 0.005 and precision < 0.001 and lo >= floor:
        return "mono", contrast
    return None, contrast


def filter_from_header(header: dict):
    """(AAVSO filter code, comp band) from FITS FILTER / FILTNAME for a monochrome camera, or None if unknown."""
    for key in ("FILTER", "FILTNAME", "FILTER1", "FILT"):
        value = header.get(key)
        if value is None or str(value).strip() == "":
            continue
        sloan = sloan_band_code(value)   # 2.2.17 (item 1): before the table, so "g'" is Sloan, not imaging G
        if sloan:
            return (sloan, sloan)
        text = str(value).strip().lower()
        # 2.4.0 (29 Dec): "Bessell V" with two l's (the astronomer's name, and what NINA users type) as well as
        # "Bessel V"; brackets are separators, so "V (Bessell)" reads like "V Bessell"
        compact = _re.sub(r"[\s_\-/()\[\]]+", "", text).replace("bessell", "bessel").replace("filter", "")
        # "Johnson-Cousins V", "Johnson/Cousins R", "Kron-Cousins R": any of the systems together (R never by Johnson
        # alone: his R is not the catalogs' Cousins R)
        m = _re.fullmatch(r"((?:johnson|kron|cousins|bessel)+)(b|v|rc?)|(b|v|rc?)((?:johnson|kron|cousins|bessel)+)",
                          compact)
        if m:
            system, band = m.group(1) or m.group(4), (m.group(2) or m.group(3))[0].upper()
            if band != "R" or system.replace("johnson", ""):
                return (band, band)
        for cand in (text, compact):
            if cand in _FILTER_NAMES:
                return _FILTER_NAMES[cand]
        return None
    return None


def _crop(img: np.ndarray, x: float, y: float, radius: int) -> tuple[np.ndarray, float, float]:
    x0 = int(round(x))
    y0 = int(round(y))
    r = int(radius)
    y1, y2 = max(0, y0 - r), min(img.shape[0], y0 + r + 1)
    x1, x2 = max(0, x0 - r), min(img.shape[1], x0 + r + 1)
    return img[y1:y2, x1:x2], x0 - x1, y0 - y1


def omean(values) -> float:
    """2.4.0 step 6c (item b): the mean with an exactly rounded sum (math.fsum), so it does not depend on the order of
    the values: the same comps in other boxes (Comp 1-4) give the same bits. np.mean's sum rounds in order, and the
    seeded transit-fit MCMC turns a last-bit difference into a different chain (MOBS WASP-50 b 23-24 Oct, step 6b:
    comps 2 and 4 swapped, Tc 3.8 s and depth 0.02 % different). NaN for no values (as np.mean, without its warning)."""
    vals = [float(v) for v in np.ravel(np.asarray(values, dtype=float))]
    return math.fsum(vals) / len(vals) if vals else float("nan")


def _on_lattice(img: np.ndarray) -> bool:
    """2.4.0 (Fable P1c-2): True when the frame's values sit on a coarse lattice (raw whole numbers, raw minus a
    median-of-whole-numbers master, 12/14-bit data padded to 16 bits), judged on a fixed sample of pixels. A
    flat-fielded frame's values are continuous and give False, so its sky level is the plain median as before."""
    flat = np.asarray(img).ravel()
    if flat.size == 0:
        return False
    step = max(1, flat.size // 4000)
    sample = flat[::step]
    sample = sample[np.isfinite(sample)]
    if sample.size < 50:
        return False
    return np.unique(sample).size < 0.5 * sample.size


def grouped_median(values) -> float:
    """2.4.0 (Fable P1c-2): the median of values that sit on a lattice, interpolated within the median's step
    (each value taken as spread evenly over its step). A plain median of whole numbers can only be a whole or
    half number while the true level moves smoothly, an error of ~0.3 ADU per pixel times the aperture's area
    that the error bars do not hold. With all values distinct this is the plain median."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return float("nan")
    u, counts = np.unique(v, return_counts=True)
    if u.size == v.size or u.size < 2:
        return float(np.median(v)) if u.size == v.size else float(u[0])
    h = float(np.min(np.diff(u)))
    half = v.size / 2.0
    below = np.cumsum(counts) - counts
    k = int(np.searchsorted(below + counts, half, side="right"))
    k = min(max(k, 0), u.size - 1)
    return float(u[k] - h / 2.0 + (half - below[k]) / counts[k] * h)


def _lattice_sky(img: np.ndarray, annuli, fallback) -> np.ndarray:
    """Sky levels (one per annulus) as the grouped median of each annulus's 3-sigma-clipped pixels, the same
    pixels (center method) and clipping ApertureStats uses; fallback where an annulus has none."""
    from astropy.stats import sigma_clip
    fb = np.atleast_1d(np.asarray(fallback, dtype=float))
    masks = annuli.to_mask(method="center")
    if not isinstance(masks, list):
        masks = [masks]
    out = fb.copy()
    for i, m in enumerate(masks):
        vals = m.get_values(img)
        vals = vals[np.isfinite(vals)]
        if vals.size < 3:
            continue
        kept = sigma_clip(vals, sigma=3.0, maxiters=10, masked=False)
        kept = kept[np.isfinite(kept)]
        if kept.size:
            out[i] = grouped_median(kept)
    return out


def fill_dead_in_aperture(img: np.ndarray, x: float, y: float, radius: float, inplace: bool = False):
    """2.4.0 (Fable P1c-4): (image, count): dead (NaN) pixels within an aperture filled from their finite
    neighbors (mean of the touching pixels, repeated inwards for a cluster). A masked pixel left out of the sum
    while the sky is taken off for the whole area read a star faint by 13-93 mmag with no flag. The image is
    copied only when there is something to fill."""
    h, w = img.shape[:2]
    r = radius + 1.5
    x0, x1 = max(0, int(math.floor(x - r))), min(w, int(math.ceil(x + r)) + 1)
    y0, y1 = max(0, int(math.floor(y - r))), min(h, int(math.ceil(y + r)) + 1)
    if x1 <= x0 or y1 <= y0:
        return img, 0
    box = img[y0:y1, x0:x1]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    inside = (xx - x) ** 2 + (yy - y) ** 2 <= (radius + 0.75) ** 2
    dead = inside & ~np.isfinite(box)
    n = int(dead.sum())
    if n == 0:
        return img, 0
    # pad one pixel of real neighbors where the frame has them
    px0, px1, py0, py1 = max(0, x0 - 1), min(w, x1 + 1), max(0, y0 - 1), min(h, y1 + 1)
    work = np.array(img[py0:py1, px0:px1], dtype=np.float64)
    todo = np.zeros(work.shape, dtype=bool)
    todo[y0 - py0:y1 - py0, x0 - px0:x1 - px0] = dead
    for _ in range(int(radius) + 3):
        if not todo.any():
            break
        fin = np.isfinite(work)
        vals = np.where(fin, work, 0.0)
        pad_v = np.pad(vals, 1)
        pad_f = np.pad(fin.astype(float), 1)
        tot = sum(pad_v[1 + dy:1 + dy + work.shape[0], 1 + dx:1 + dx + work.shape[1]]
                  for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
        cnt = sum(pad_f[1 + dy:1 + dy + work.shape[0], 1 + dx:1 + dx + work.shape[1]]
                  for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)
        can = todo & (cnt > 0)
        if not can.any():
            break
        work[can] = tot[can] / cnt[can]
        todo &= ~can
    out = img if inplace else img.copy()
    sub = out[y0:y1, x0:x1]
    fill = work[y0 - py0:y1 - py0, x0 - px0:x1 - px0]
    sub[dead] = fill[dead]
    return out, n


def measure_aperture(
    img: np.ndarray,
    x: float,
    y: float,
    radius: float,
    sky_inner: float,
    sky_outer: float,
) -> dict:
    """photutils circular aperture with a 3-sigma-clipped median sky annulus."""
    if not (0 < radius < sky_inner < sky_outer):
        # 2.4.0 fit-in F3 (x144): the backstop says what the Photometry page says (its red boxes, x070)
        raise ValueError(APERTURE_ORDER_TEXT)
    aperture = CircularAperture((x, y), r=radius)
    annulus = CircularAnnulus((x, y), r_in=sky_inner, r_out=sky_outer)
    img, n_dead = fill_dead_in_aperture(img, x, y, radius)   # 2.4.0 (Fable P1c-4)
    bad = ~np.isfinite(img)
    mask = bad if bad.any() else None
    sky_stats = ApertureStats(img, annulus, mask=mask, sigma_clip=SigmaClip(sigma=3.0, maxiters=10))
    if not np.isfinite(sky_stats.median):
        raise ValueError("Aperture or sky annulus falls outside the frame")
    phot = aperture_photometry(img, aperture, mask=mask)
    area = float(aperture.area)
    sky_med = float(sky_stats.median)
    if _on_lattice(img):   # 2.4.0 (Fable P1c-2): no flat -> whole-number values -> interpolated median
        sky_med = float(_lattice_sky(img, annulus, sky_med)[0])
    flux = float(phot["aperture_sum"][0]) - sky_med * area
    sky_std = float(sky_stats.std) if np.isfinite(sky_stats.std) else 0.0
    variance = max(flux, 0.0) + area * sky_std ** 2
    return {
        "flux": flux,
        "sky": sky_med,
        "sky_std": sky_std,
        "n": int(round(area)),
        "variance": variance,
        "x": float(x),
        "y": float(y),
        "dead_filled": n_dead,   # 2.4.0 (Fable P1c-4): dead pixels inside the aperture filled from neighbors
    }


def inst_mag(flux: float, exptime: float) -> float:
    if flux <= 0 or exptime <= 0:
        return float("nan")
    return -2.5 * math.log10(flux / exptime)


def airmass(ra_hours: float, dec_deg: float, lat_deg: float, lon_deg: float, jd: float) -> float:
    """Astropy AltAz secant z. East longitude positive. Site height DEFAULT_SITE_HEIGHT_M (no refraction is
    applied, so the height does not change the airmass)."""
    loc = EarthLocation(lat=lat_deg * u.deg, lon=lon_deg * u.deg, height=DEFAULT_SITE_HEIGHT_M * u.m)
    target = SkyCoord(ra=ra_hours * u.hourangle, dec=dec_deg * u.deg)
    frame = AltAz(obstime=Time(jd, format="jd", scale="utc"), location=loc)
    secz = target.transform_to(frame).secz
    value = float(secz)
    if not np.isfinite(value) or value <= 0 or value > 8:
        return float("nan")
    return value


@dataclass
class Star:
    name: str
    x: float
    y: float
    catalog_mag: float | None = None


@dataclass
class Obs:
    jd: float
    mag: float
    merr: float
    cmag: float
    kmag: float | None
    airmass: float | None
    path: str
    exptime: float
    flux_var: float
    flux_comp: float
    night: str = ""
    filt: str = "CV"
    fwhm: float = float("nan")
    elong: float = float("nan")
    peak: float = float("nan")
    sky: float = float("nan")
    shift: float = 0.0
    saturated: bool = False
    drifted: bool = False
    check_std: float | None = None
    flag: str = ""
    segment: str = ""   # "flip" for frames after a meridian flip
    # 2.4.0 step 8 (#66): the number of this frame's re-center segment in its night (0 = the first pointing; a
    # re-center, a pointing jump on the same pier side that holds, starts the next one, as a flip starts a segment;
    # frames back at an earlier pointing carry its number again). Saved with the series; 0 in series before 2.4.0.
    jump: int = 0
    raw_peak: float = float("nan")
    # Each comparison star's instrumental magnitude, in the order the comps were given.
    comp_insts: list = field(default_factory=list)
    # Optional color (Photometry page "Also measure R and B"). *_diff are differential
    # instrumental colors (target minus comp ensemble); bv / vr add the comps' catalog colors.
    bv: float = float("nan")
    vr: float = float("nan")
    bv_diff: float = float("nan")
    vr_diff: float = float("nan")
    # How bv / vr were put on the catalog scale: "field" (fit to labeled field stars that
    # night), "saved" (slope from an earlier field fit), or "" (comp colors only, slope 1).
    color_cal: str = ""
    # Base values for re-computing the magnitude with a different set of comps (1.8+):
    # the target's instrumental magnitude and the catalog mean of the comps in use.
    target_inst: float = float("nan")
    comp_cat: float = float("nan")
    # Spare comparison stars measured every frame: {name: instrumental magnitude}.
    spare_insts: dict = field(default_factory=dict)
    # 2.4.0 (Fable P1c-4): dead (NaN) pixels filled inside each aperture this frame {"t": n, "c": [n, ...], "k": n};
    # for the run's notes only (not saved in the series)
    dead_px: dict = field(default_factory=dict)
    # 2.2.3: photon-noise pieces of merr, so the error can be re-derived when the comps change (Use comps):
    # the target's magnitude variance and each original comp's. NaN / empty in series saved before 2.2.3.
    target_var: float = float("nan")
    comp_vars: list = field(default_factory=list)
    # 2.2.3: how many comparison stars were averaged for this point (0 = not recorded; use the series count).
    n_comps: int = 0
    # Watch stars (suspected variables and the like) measured every frame: {name: instrumental magnitude}.
    watch_insts: dict = field(default_factory=dict)
    # Pixel positions used in this frame: {"t": [x, y], "c": [[x, y], ...], "k": [x, y]}.
    pos: dict = field(default_factory=dict)
    # 2.2.14 (item 18, review): extra error (mag) for a kept transmission-loss point: the star-to-star scatter measured
    # in its stretch beyond photon noise. Set by apply_cloud_flags each time; not saved with the series.
    haze_err: float = 0.0
    # 2.2.17 (item 8, review): which photon-noise model made merr / target_var / comp_vars. 0 = before 2.2.17 (image
    # units taken as electrons, plus a fixed 0.005 mag); 1 = 2.2.17 (electrons via EGAIN / binning / superpixel /
    # flat, no fixed term). Series saved before 2.2.17 read as 0, so a comps change keeps their model.
    e_model: int = 0
    # 2.2.19 (#16): each star's brightest raw pixel in this frame {name: ADU} (target, comps, check), for the
    # linear-limit count in Comp health. Saved with the series; empty for series saved before 2.2.19.
    raw_peaks: dict = field(default_factory=dict)
    # 2.2.19 (#30, #24): per-frame centring record, not saved: {"t": {...}, "c": [{...}, ...], "k": {...}} with "dx",
    # "dy" (how far the centring moved the star from its aligned position, px), "refused" (moved further than the jump
    # limit, so the aligned position was measured) and "lc" (distance from the measured position to the star's light
    # centroid inside the aperture, px).
    cen: dict = field(default_factory=dict)
    # 2.3.0 (#50): comps left out of this frame and why ({name: reason}; their comp_insts entry is NaN), and why the
    # check star was not measured here ("" = it was). Saved with the series when not empty.
    comp_drop: dict = field(default_factory=dict)
    check_lost: str = ""
    # 2.4.0 (#140): the comps measured in this frame, in the order of comp_insts and pos["c"] (the CSV's comp1, comp2,
    # ... columns), and the comps that made this point (after Comparison stars in use, the night's set). Saved with
    # the series; empty for points measured before 2.4.0.
    comp_names: list = field(default_factory=list)
    comps_in_use: list = field(default_factory=list)
    # 2.4.0 (#146): the share of the target's sky ring (sky_in..sky_out) on the frame, 0-1 (sky_ring_on_frame); NaN = not
    # recorded (measured before 2.4.0). Set on frames flagged RING_CUT_FLAG (1.0 on the others). Saved with the series.
    ring_on: float = float("nan")


SKY_DOMINATED_FRACTION = 0.20   # 2.4.0 fit-in F1 (#60): target under this share of the light in its aperture


def target_light_fraction(points, radius: float) -> float:
    """2.4.0 fit-in F1 (#60): the night's median share of the light in the target's aperture that is the star's own,
    flux / (flux + sky per pixel x aperture area), from each point's sky-subtracted flux and sky median (same image
    units). NaN when it cannot be told (no usable points, no radius)."""
    try:
        area = math.pi * float(radius) ** 2
    except (TypeError, ValueError):
        return float("nan")
    if not (area > 0):
        return float("nan")
    fracs = []
    for obs in points or []:
        f, sky = getattr(obs, "flux_var", float("nan")), getattr(obs, "sky", float("nan"))
        if obs.flag or not (math.isfinite(f) and math.isfinite(sky)) or f <= 0:
            continue
        fracs.append(f / (f + max(sky, 0.0) * area))
    return float(np.median(fracs)) if fracs else float("nan")


def sky_dominated_note(fraction: float, have_flat: bool, sky_calibrated: bool) -> str:
    """2.4.0 fit-in F1 (#60, WASP-43 b MOBs: the target ~6 % of its aperture's light, no flats, depth 7.2 % vs a
    published 2.5 %): a ⚠ line when the night has no flat and the sky dominates the target's aperture, since a 1 ADU
    sky error then moves the star by several %. "" otherwise (with a flat, or when the sky still holds the bias
    pedestal, i.e. no bias and no dark, the share cannot be judged)."""
    if have_flat or not sky_calibrated or not math.isfinite(fraction) or fraction >= SKY_DOMINATED_FRACTION:
        return ""
    return (f"⚠ No flats, and the sky dominates the target's aperture: the star is only {fraction * 100:.0f} % of "
            f"the light in it (under {SKY_DOMINATED_FRACTION * 100:.0f} %). Uncorrected sky and pixel-to-pixel "
            "differences can then move the result by several %: take flats for this setup, or use a smaller "
            "aperture (Suggest…).")


class CompsLostError(ValueError):
    """2.3.0 (#50): every comp was lost in a frame (off the frame edge, clipped, or no flux), so the frame cannot be
    measured. names: the comps, reasons: {name: reason}."""

    def __init__(self, text: str, reasons: dict):
        super().__init__(text)
        self.reasons = dict(reasons)
        self.names = list(reasons)


# 2.3.0 (#50): a comp (or the check star) is measured in a frame only when its whole aperture is on the frame and at
# least this share of its sky ring is; otherwise it is left out of that frame (a half-clipped aperture read 0.25 mag
# too faint on TrES-3 b, 5 Jul 2025, and its frames went into the transit fit).
SKY_RING_MIN_ON_FRAME = 0.5


def aperture_clip_reason(shape, x: float, y: float, radius: float, sky_inner: float, sky_outer: float) -> str:
    """2.3.0 (#50): '' when a star at (x, y) can be measured on a frame of this shape, else why not: 'off the frame
    edge' (part of the aperture, with 1 px to spare, is off the frame) or 'sky ring mostly off the frame edge' (less
    than SKY_RING_MIN_ON_FRAME of the sky ring is on it)."""
    h, w = int(shape[0]), int(shape[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        return "off the frame edge"
    m = float(radius) + 1.0
    if not (m <= x <= w - 1 - m and m <= y <= h - 1 - m):
        return "off the frame edge"
    so = float(sky_outer)
    if so <= x <= w - 1 - so and so <= y <= h - 1 - so:
        return ""
    share = sky_ring_on_frame(shape, x, y, float(sky_inner), so, sub=1)   # 2.4.0 (Fable R1 N12): one ring count
    if math.isfinite(share) and share < SKY_RING_MIN_ON_FRAME:
        return "sky ring mostly off the frame edge"
    return ""


RING_PAST_EDGE = "sky ring runs past the frame edge"   # 2.4.0 cleanup (#119): reduce_frame's comp_drop reason


def edge_distance(shape, x: float, y: float) -> float:
    """Pixels from (x, y) to the nearest frame edge (rows, cols shape); NaN position -> NaN."""
    h, w = int(shape[0]), int(shape[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        return float("nan")   # review nit: a NaN x or y alike (min() ignored a NaN y)
    return float(min(x, y, (w - 1) - x, (h - 1) - y))


def sky_ring_past_edge(shape, x: float, y: float, sky_out: float) -> bool:
    """2.4.0 cleanup (#119, John 27 Nov): THE edge rule for comps. True when the star's sky ring (out to sky_out px)
    runs past the frame edge at (x, y): any part of the ring off the frame. A comp for which this is true on ANY
    frame of a night is out for that whole night (reduce_frame drops it from the frame with RING_PAST_EDGE, and the
    night's one comp set, night_ensemble, then leaves it out of every frame). The star panel, a comp click (m027),
    the end-of-run note (m028) and the scan's own-errors test (scan_near_edge) all use this one test."""
    d = edge_distance(shape, x, y)
    return not (d >= float(sky_out))   # NaN position counts as past the edge


# 2.4.0 (#146, Joanna Puszkarska's Qatar-2 b night, 15 Dec 2026): the TARGET's sky ring past the frame edge. #119's edge
# rule leaves a comp out of the whole night; the target cannot be left out, so each frame where its ring runs past the
# edge (the same test, sky_ring_past_edge) carries this flag word: left out like other flagged frames (the transit fit
# can put it back, with doubled errors), named, and its ring share recorded (Obs.ring_on).
RING_CUT_FLAG = "ringcut"
RING_CUT_LABEL = "sky ring cut"   # the flag in words (night table, fit notes)


def sky_ring_on_frame(shape, x: float, y: float, sky_in: float, sky_out: float, sub: int = 4) -> float:
    """2.4.0 (#146): the share (0-1) of the sky ring (between sky_in and sky_out px from (x, y)) on the frame, the frame
    being the span of its pixel centers (0 .. w - 1, as edge_distance and sky_ring_past_edge measure it). Sampled sub x
    sub times per pixel (sub = 1: the pixel centers, as aperture_clip_reason counts them). A ring that only grazes the
    edge (within a fraction of a pixel) can read 1.0 though sky_ring_past_edge calls it past (Fable R1 m1: the words
    say 'under 1 % of the ring off the frame' then). NaN for a NaN position or an empty ring."""
    h, w = int(shape[0]), int(shape[1])
    if not (math.isfinite(x) and math.isfinite(y)) or not (0 <= sky_in < sky_out):
        return float("nan")
    sub = max(1, int(sub))
    step = 1.0 / sub
    lo_x, lo_y = math.floor(x - sky_out), math.floor(y - sky_out)
    xs = lo_x + np.arange(int((math.ceil(x + sky_out) - lo_x) * sub) + 1) * step
    ys = lo_y + np.arange(int((math.ceil(y + sky_out) - lo_y) * sub) + 1) * step
    d2 = (xs[None, :] - x) ** 2 + (ys[:, None] - y) ** 2
    ring = (d2 >= float(sky_in) ** 2) & (d2 <= float(sky_out) ** 2)
    n = int(ring.sum())
    if n == 0:
        return float("nan")
    inside = ((xs >= 0) & (xs <= w - 1))[None, :] & ((ys >= 0) & (ys <= h - 1))[:, None]
    return float((ring & inside).sum()) / n


def light_centroid(img: np.ndarray, x: float, y: float, window: float, sky_in: float | None = None,
                   sky_out: float | None = None, exclude=(), iters: int = 25) -> dict:
    """2.2.19 (#30): the sky-subtracted, light-weighted centroid inside `window` px of the center, iterated until it
    stops moving. Sky: sigma-clipped median of the annulus sky_in..sky_out (default 1.5..2.5 x window) around the start.
    exclude: other stars' (x, y); pixels nearer one of them than the current center never count (a neighbor's light
    cannot pull the center). This is where a defocused star's ("donut") light is, whatever its ring looks like.
    Returns {"x", "y", "ok", "sky", "flux"}."""
    w = max(1.0, float(window))
    s_in = float(sky_in) if sky_in else 1.5 * w
    s_out = float(sky_out) if sky_out and sky_out > s_in else max(s_in + 2.0, 2.5 * w)
    out = {"x": float(x), "y": float(y), "ok": False, "sky": float("nan"), "flux": float("nan")}
    half = int(math.ceil(s_out)) + 3
    crop, cx, cy = _crop(img, x, y, half)
    if crop.size < 25:
        return out
    data = np.asarray(crop, dtype=float)
    ox, oy = float(x) - (cx + (x - round(x))), float(y) - (cy + (y - round(y)))   # crop origin in image coords
    yy, xx = np.mgrid[0 : data.shape[0], 0 : data.shape[1]]
    ux, uy = float(x) - ox, float(y) - oy
    d0 = np.hypot(xx - ux, yy - uy)
    ring = data[(d0 >= s_in) & (d0 <= s_out) & np.isfinite(data)]
    if ring.size < 10:
        return out
    sky = float(np.median(ring))
    for _ in range(5):
        mad = 1.4826 * float(np.median(np.abs(ring - sky)))
        if not mad > 0:
            break
        keep = ring[np.abs(ring - sky) <= 3.0 * mad]
        if keep.size < 10 or keep.size == ring.size:
            break
        ring = keep
        sky = float(np.median(ring))
    work = np.where(np.isfinite(data), data - sky, 0.0)
    work = np.clip(work, 0.0, None)
    others = [(float(px) - ox, float(py) - oy) for px, py in exclude]
    # review S7: the boundary to each neighbor is fixed at the start point (a boundary that moved with the center let
    # it creep onto a brighter neighbor)
    mine = np.ones(data.shape, dtype=bool)
    for px, py in others:
        mine &= np.hypot(xx - ux, yy - uy) <= np.hypot(xx - px, yy - py)
    wsum = 0.0
    for _ in range(max(1, int(iters))):
        m = (np.hypot(xx - ux, yy - uy) <= w) & mine
        wsum = float(work[m].sum())
        if wsum <= 0:
            return out
        nx = float((work[m] * xx[m]).sum() / wsum)
        ny = float((work[m] * yy[m]).sum() / wsum)
        if not (math.isfinite(nx) and math.isfinite(ny)):
            return out
        done = math.hypot(nx - ux, ny - uy) < 0.003
        ux, uy = nx, ny
        if done:
            break
    return {"x": ux + ox, "y": uy + oy, "ok": True, "sky": sky, "flux": wsum}


def _ring_star(smooth: np.ndarray, sky: float, noise: float, near_x: float, near_y: float,
               strict: bool = True, data: np.ndarray | None = None) -> dict | None:
    """2.2.19 (#30): is the star around the peak (near_x, near_y) a defocused "donut" (or a broad flat top) rather
    than a sharp star? Measured on its quarter-maximum region (at a quarter of the star's brightest point): big
    (radius >= 2.5 px); not much elongated (axis ratio <= 1.6); the brightest point more than max(1.5 px, a quarter
    of that radius) from the region's light centroid (a sharp star's peak is its center); the light stays up all
    around the circle through the brightest point (>= 0.2 of it: a ring, not two stars side by side, which leave it
    dark across their line). The center may be dark (a hollow donut). The peak found must lie inside that region,
    within its radius of the centroid (otherwise the region is a neighbor's). Real donuts (K2-29 b, HD 219134, Oct
    2026) sit at 1.9-3.5 px offsets with the light at 0.4-0.7 of the peak all around; sharp stars stay below 1.5 px.
    strict=False (a star in a field already known to be defocused, field_defocus): only the region and the
    ownership tests, so a faint or lopsided donut is still centered on its light.
    Returns {"x", "y", "r_half", "region"} (centroid in crop coordinates; r_half = the region's radius) or None."""
    from scipy import ndimage
    from scipy.ndimage import map_coordinates

    try:
        py0, px0 = int(round(near_y)), int(round(near_x))
        lvl = float(smooth[py0, px0] - sky)
        if not lvl > 4.0 * noise / 3.0:
            return None
        lab, _n = ndimage.label(smooth - sky > 0.5 * lvl)
        own = int(lab[py0, px0])
        if not own:
            return None
        reg = lab == own
        iy, ix = np.unravel_index(int(np.argmax(np.where(reg, smooth, -np.inf))), smooth.shape)
        top = float(smooth[iy, ix] - sky)
        lab2, _n2 = ndimage.label(smooth - sky > 0.25 * top)
        own2 = int(lab2[iy, ix])
        if not own2:
            return None
        reg2 = lab2 == own2
        if not reg2[py0, px0]:
            return None   # the peak found is not part of this star (a brighter neighbor's region)
        n = int(np.count_nonzero(reg2))
        ys, xs = np.nonzero(reg2)
        if ys.min() == 0 or xs.min() == 0 or ys.max() == smooth.shape[0] - 1 or xs.max() == smooth.shape[1] - 1:
            return None   # region runs off the crop: a bright star's wing or a nebula, not a measured donut
        w = np.clip(smooth[reg2] - sky, 0, None)
        if not w.sum() > 0:
            return None
        gx, gy = float((w * xs).sum() / w.sum()), float((w * ys).sum() / w.sum())
        # the region's radius: a filled disc's from its area; a hollow ring's (an annulus) from its outer edge
        r_q = max(math.sqrt(n / math.pi), float(np.percentile(np.hypot(xs - gx, ys - gy), 90)))
        if strict and r_q < 2.5:
            return None
        off = math.hypot(float(ix) - gx, float(iy) - gy)
        if math.hypot(px0 - gx, py0 - gy) > max(r_q, 1.5):
            return None
        if not strict:
            return {"x": gx, "y": gy, "r_half": r_q, "region": reg2}
        if data is not None:
            # review S1: a clipped top (two or more raw pixels equal to the star's maximum) is a saturated star,
            # not a donut (recenter_info's flat-top test)
            vals = np.asarray(data, dtype=float)[reg2]
            vmax = float(np.max(vals))
            if int(np.count_nonzero(np.abs(vals - vmax) <= 1e-6 * max(1.0, abs(vmax)))) >= 2:
                return None
        if off <= max(1.5, 0.25 * r_q):
            return None
        ev = np.linalg.eigvalsh(np.cov(np.vstack([xs, ys]).astype(float)))
        if not (ev[0] > 0 and math.sqrt(ev[1] / ev[0]) <= 1.6):
            return None
        ang = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
        circ = map_coordinates(smooth, [gy + off * np.sin(ang), gx + off * np.cos(ang)], order=1, mode="nearest") - sky
        if float(circ.min()) < 0.2 * top:
            return None
        return {"x": gx, "y": gy, "r_half": r_q, "region": reg2}
    except Exception:
        return None


def enclosed_radius(img: np.ndarray, x: float, y: float, size: float, frac: float = 0.95) -> float:
    """2.2.19 (#30): the radius (px) around (x, y) that holds `frac` of the star's light: the growth curve out to
    3 x size (size ~ the star's radius), sky from the ring 3-4.5 x size. NaN when it cannot be measured."""
    try:
        size = max(1.5, float(size))
        r_max, s_in, s_out = 3.0 * size, 3.0 * size, 4.5 * size
        crop, cx, cy = _crop(img, x, y, int(math.ceil(s_out)) + 2)
        data = np.asarray(crop, dtype=float)
        yy, xx = np.mgrid[0:data.shape[0], 0:data.shape[1]]
        d = np.hypot(xx - (cx + x - round(x)), yy - (cy + y - round(y)))
        ok = np.isfinite(data)
        ring = data[(d >= s_in) & (d <= s_out) & ok]
        if ring.size < 20:
            return float("nan")
        sky = float(np.median(ring))
        net = np.where(ok, data - sky, 0.0)
        radii = np.arange(1.0, r_max + 0.25, 0.5)
        cum = np.array([float(net[d <= r].sum()) for r in radii])
        total = float(np.max(cum[-4:])) if cum.size >= 4 else float(cum[-1])
        if not total > 0:
            return float("nan")
        k = int(np.argmax(cum >= frac * total))
        if k == 0:
            return float(radii[0])
        r0, r1, c0, c1 = radii[k - 1], radii[k], cum[k - 1], cum[k]
        return float(r0 + (frac * total - c0) / (c1 - c0) * (r1 - r0)) if c1 > c0 else float(r1)
    except Exception:
        return float("nan")


_FIELD_DEFOCUS: dict = {}


def _defocus_cache_put(img, out: dict) -> None:
    """2.2.19 (#30): remember field_defocus's answer for this image object; entries of images gone are dropped first
    (review: a plain clear() after 16 frames also forgot the reference frame's answer)."""
    import weakref

    try:
        # step 6c (Fable N1): a snapshot of the items, as the comp survey's thread now puts an entry on every frame
        # while the window's thread may put one too ("dictionary changed size during iteration")
        for k in [k for k, v in list(_FIELD_DEFOCUS.items()) if v[0]() is None]:
            _FIELD_DEFOCUS.pop(k, None)
        if len(_FIELD_DEFOCUS) > 64:
            _FIELD_DEFOCUS.clear()
        _FIELD_DEFOCUS[id(img)] = (weakref.ref(img), getattr(img, "shape", None), out)
    except TypeError:
        pass


def _defocus_cached(img):
    """2.2.19 (#30): field_defocus's cached answer for this image object, or None (never measures)."""
    hit = _FIELD_DEFOCUS.get(id(img))
    if hit is not None and hit[0]() is img and hit[1] == getattr(img, "shape", None):
        return hit[2]
    return None


def seed_field_defocus(img: np.ndarray, decision) -> None:
    """2.2.19 (#30): set field_defocus's answer for this image (a run decides once, on its reference frame, and every
    frame follows it). decision: a field_defocus dict, or True/False."""
    out = dict(decision) if isinstance(decision, dict) else {"donut": bool(decision), "n": 0, "rings": 0,
                                                             "radius": float("nan"), "r95": float("nan")}
    _defocus_cache_put(img, out)


DONUT_NEAR = 0.2     # 2.4.0 (#151): this share of donuts among the test stars (but under half) is near the limit
DONUT_APART = 1.0    # px: ... and there, centers this far apart (in-focus center against light centroid) decide
DONUT_APART_SURE = 2.0   # px: this far apart decides whatever the count


def _centers_apart(data: np.ndarray, loose) -> tuple[float, list]:
    """2.4.0 (#151): the median distance (px) between the in-focus center (recenter_info) and the light centroid of
    field_defocus's test stars. On a sharp field they agree to a few tenths of a pixel; on donuts the first sits on the
    bright side of the ring. NaN with fewer than 5 stars that can be measured. Also the measured stars' (x, y, radius)."""
    gaps, stars = [], []
    for sx, sy, sm, sky, noise, ix, iy, cx, cy in loose:
        reg = _ring_star(sm, sky, noise, ix, iy, strict=False)
        if reg is None:
            continue
        win = max(6.0, 2.0 * reg["r_half"])
        lc = light_centroid(data, sx + reg["x"] - cx, sy + reg["y"] - cy, win)
        a = recenter_info(data, sx, sy, win, donut=False, blend_check=False)
        if lc["ok"] and a.get("found"):
            gaps.append(math.hypot(a["x"] - lc["x"], a["y"] - lc["y"]))
            stars.append((lc["x"], lc["y"], float(reg["r_half"])))
    return (float(np.median(gaps)) if len(gaps) >= 5 else float("nan")), stars


def night_defocus(ref: np.ndarray, paths, load, extra: int = 4, ref_path=None, stop=None) -> dict:
    """2.4.0 (#151): field_defocus for a whole run. The reference frame decides when at least half of its test stars are
    donuts, or when it shows no sign of them. In between (some donuts, or only the distance between the centers; see
    field_defocus) up to `extra` frames spread over the run are asked too, and the field is defocused when at least half
    of all the frames asked say so. A sharp reference frame asks nothing more, so in-focus runs are measured exactly as
    before. load(path) -> image (a failure is skipped); ref_path: the reference frame's own file, not asked twice;
    stop() -> True calls it off. The answer is kept for the reference frame, so the comp survey, the aperture test and
    the run all use the same one.
    Returns the field_defocus dict, with "asked" and "said" (frames) when more than one frame was asked."""
    first = field_defocus(ref)
    if not first.get("near") or first.get("asked"):
        return first
    # spread over the run, never the reference frame itself (it has its vote)
    paths = [p for p in (paths or []) if ref_path is None or p != ref_path]
    if not paths:
        return first
    k_ = min(int(extra), len(paths))
    picks = sorted({min(len(paths) - 1, int((j + 0.5) * len(paths) / k_)) for j in range(k_)})
    answers = [first]
    for k in picks:
        if stop is not None and stop():
            return first   # called off: nothing is kept
        try:
            img = load(paths[k])
            if img is not None and np.shape(img) == np.shape(ref):
                answers.append(field_defocus(img))
        except Exception:
            continue
    said = [a for a in answers if a.get("donut")]
    out = dict(first)
    out["asked"], out["said"] = len(answers), len(said)
    out["donut"] = bool(said) and 2 * len(said) >= len(answers)
    if out["donut"] and first.get("donut") and len(said) == 1 and len(answers) > 1:
        out["donut"] = False   # one trailed frame, and no other that agrees, does not make a night of donuts
    if out["donut"]:
        for key in ("radius", "r95"):
            vals = [a[key] for a in answers if math.isfinite(a.get(key, float("nan")))]
            out[key] = float(np.median(vals)) if vals else float("nan")
    seed_field_defocus(ref, out)
    return out


def field_defocus(img: np.ndarray, n: int = 15) -> dict:
    """2.2.19 (#30): is this frame's field defocused (donut stars)? Tests up to n bright stars away from the edge (one
    per 20 px, so the two lobes of a donut count once) with _ring_star (strict); the field is defocused when at least half of them (and at least 3) are donuts.
    A sharp field with a few blends never qualifies, so in-focus centering stays exactly as before. Cached per image
    object (the Photometry page asks for every click). Returns {"donut", "n", "rings", "radius", "r95"} (radius: the
    median quarter-maximum radius of the donuts; r95: the median radius holding 95 % of their light, px).
    2.4.0 (#151): below that count the two centers are compared too, the in-focus one and the light centroid ("apart",
    their median distance over the test stars). The field is defocused as well when they are DONUT_APART px apart and at
    least DONUT_NEAR of the stars are donuts, or DONUT_APART_SURE px apart whatever the count. Measured 22 Dec 2026 on
    one frame of each of 100 nights: sharp nights 0.05-0.8 px, nights the old test called donuts 0.7-3.5 px, the HD 219134
    mono night 2.4-3.6 px on every frame, whatever its count (0 to 14 of 15). "near": not decided by the count, and
    one of the two signs is there, the gap that decided included: a trailed or comatic frame shows it too (night_defocus
    then asks more frames)."""
    from scipy import ndimage

    hit = _defocus_cached(img)
    if hit is not None:
        return hit
    out = {"donut": False, "n": 0, "rings": 0, "radius": float("nan"), "r95": float("nan"), "near": False,
           "apart": float("nan")}
    try:
        data = np.asarray(img, dtype=float)
        stars = detect_sources(data, max_sources=60, nsigma=8.0, min_sep=4.0)
        h, w = data.shape[:2]
        fin_all = data[np.isfinite(data)]
        clip_level = 0.95 * float(np.max(fin_all)) if fin_all.size else float("inf")
        radii, r95, seen = [], [], []
        tested, loose = 0, []
        for i, (sx, sy) in enumerate(stars):
            if tested >= n:
                break
            if not (30 <= sx < w - 30 and 30 <= sy < h - 30):
                continue
            if any(math.hypot(sx - tx_, sy - ty_) < 20.0 for tx_, ty_ in seen):
                continue   # the other lobe of a donut already tested (or a close neighbor of a tested star)
            seen.append((float(sx), float(sy)))
            ring, half = None, 28
            for _grow in range(3):
                # review nit: a big donut's quarter-maximum region can run off a 28 px crop; grow the crop then
                crop, cx, cy = _crop(data, sx, sy, half)
                crop = np.array(crop, dtype=float)
                fin = np.isfinite(crop)
                if fin.sum() < 100:
                    break
                sky = float(np.median(crop[fin]))
                noise = 1.4826 * float(np.median(np.abs(crop[fin] - sky))) or 1.0
                crop[~fin] = sky
                sm = ndimage.uniform_filter(crop, size=3)
                yy, xx = np.mgrid[0:sm.shape[0], 0:sm.shape[1]]
                near = np.hypot(xx - cx, yy - cy) <= 2.0
                iy, ix = np.unravel_index(int(np.argmax(np.where(near, sm, -np.inf))), sm.shape)
                top = float(sm[iy, ix] - sky)
                q_lab, _nq = ndimage.label(sm - sky > 0.25 * top)
                q_reg = q_lab == q_lab[iy, ix]
                q_ys, q_xs = np.nonzero(q_reg)
                touches = q_ys.size and (q_ys.min() == 0 or q_xs.min() == 0 or q_ys.max() == sm.shape[0] - 1
                                         or q_xs.max() == sm.shape[1] - 1)
                if touches and half < 100 and (half * 2 + 1) < min(h, w):
                    half = int(half * 1.8)
                    continue
                break
            else:
                continue
            if fin.sum() < 100 or top < 20.0 * noise / 3.0:
                continue
            # review S1: a clipped (saturated) in-focus star has a flat top that can look like a ring: never test one
            if float(np.max(crop)) >= clip_level:
                continue
            tested += 1
            ring = _ring_star(sm, sky, noise, float(ix), float(iy), strict=True, data=crop)
            if ring is not None:
                radii.append(float(ring["r_half"]))
                gx = float(sx) + ring["x"] - cx
                gy = float(sy) + ring["y"] - cy
                r95.append(enclosed_radius(data, gx, gy, ring["r_half"], 0.95))
            loose.append((float(sx), float(sy), sm, sky, noise, float(ix), float(iy), cx, cy))
        r95 = [v for v in r95 if math.isfinite(v)]
        donut = bool(tested >= 3 and len(radii) >= max(3, 0.5 * tested))
        some = bool(tested >= 5 and len(radii) >= max(2, DONUT_NEAR * tested))
        apart, measured = _centers_apart(data, loose) if not donut and tested >= 5 else (float("nan"), [])
        gap = apart if math.isfinite(apart) else 0.0
        near = bool(not donut and (some or gap >= DONUT_APART))
        by_gap = bool((some and gap >= DONUT_APART) or gap >= DONUT_APART_SURE)
        n_rings = len(radii)
        sizes = [r for _x, _y, r in measured]
        if by_gap and not (n_rings >= 3 and sizes and np.median(sizes) < 0.5 * np.median(radii)):
            # the sizes from every star measured, not from the few with a clear ring (28 Dec 2026: but not when they
            # are far smaller than the rings seen: faint stars' noise peaks gave 1.7 px for 9.6 px rings)
            radii = sizes
            r95 = [v for v in (enclosed_radius(data, x, y, r, 0.95) for x, y, r in measured) if math.isfinite(v)]
        out = {"donut": bool(donut or by_gap), "n": tested,
               "rings": n_rings,
               "radius": float(np.median(radii)) if radii else float("nan"),
               "r95": float(np.median(r95)) if r95 else float("nan"), "near": near, "apart": apart}
    except Exception:
        pass
    _defocus_cache_put(img, out)
    return out


def recenter_info(img: np.ndarray, x: float, y: float, radius: float, fwhm: float | None = None,
                  blend_check: bool = True, search: float | None = None, wing: str = "gauss",
                  min_sigma: float | None = None, donut: bool | None = None) -> dict:
    """2.2.8: center on the star nearest (x, y), not on whatever is brightest nearby.

    1. Look for significant peaks (3x3-smoothed, above sky + 4 sigma of the smoothed noise) within a search radius
       (max(3, 1.2 x aperture radius), or 2.5 x FWHM when the FWHM is known).
    2. Take the peak NEAREST the start point, so a brighter neighbor a few pixels away cannot capture it
       (CoRoT-1, 10 Oct 2026: a star 2.5x brighter 5.8 px away pulled the old center-of-mass 3.5 px off the target).
    3. Center of mass of the sky-subtracted light inside about one FWHM of that peak, iterated three times.
    With no significant peak (a faint star lost in the noise), the start point is kept and found = False.
    2.2.18 (item 5): blend_check=False never keeps the start point for a blended neighbor, and search widens the
    search radius (both for the pre-run marker check, marker_offset). wing="dip" (comp and check clicks, review): a
    start point on a bright star's own wing is centered on that star unless the light between peak and start point dips
    and rises again. The default "gauss" keeps the 2.2.8 test (target clicks and every frame's centering), which keeps a
    faint target in a brighter neighbor's wing even when it shows only as a shoulder (CoRoT-1 b, 2.2.7).
    2.2.19 (#30): in a defocused field (donut stars; donut=None asks field_defocus about this image, True/False
    decides) the star is centered on its light centroid over the whole star (light_centroid), not on its ring; the
    result then carries "donut": True and "donut_radius" (the star's quarter-maximum radius). In-focus fields keep
    the 2.2.8 centering exactly.
    Returns {"x", "y", "shift", "found"}."""
    from scipy import ndimage

    # 2.2.19 (#30): is this a defocused (donut) field?
    if donut is None:
        try:
            fd = field_defocus(img)
        except Exception:
            fd = {"donut": False}
        donut = bool(fd.get("donut"))
    else:
        fd = None
    wide = search
    if fwhm is not None and math.isfinite(fwhm) and fwhm > 0:
        search = max(3.0, 2.5 * float(fwhm))
        window = max(1.5, float(fwhm))
    else:
        search = max(3.0, 1.2 * float(radius))
        window = min(max(1.5, 0.45 * float(radius)), 5.0)
    if wide is not None and math.isfinite(wide):
        search = max(search, float(wide))
    half = int(math.ceil(search + window)) + 3
    if donut:
        # 2.2.19 (#30): room for the whole donut and some sky around it (the cached answer only: a run's frames are
        # seeded with the reference frame's decision, never measured again)
        try:
            d_rad = float((fd or _defocus_cached(img) or {}).get("radius") or 0.0)
        except Exception:
            d_rad = 0.0
        if not math.isfinite(d_rad):
            d_rad = 0.0
        half = max(half, int(math.ceil(2.5 * max(d_rad, 6.0) + max(search, window))) + 3)
    crop, cx, cy = _crop(img, x, y, half)
    keep = {"x": float(x), "y": float(y), "shift": 0.0, "found": False}
    if crop.size < 9:
        return keep
    data = np.array(crop, dtype=float, copy=True)
    finite = np.isfinite(data)
    if finite.sum() < 9:
        return keep
    sky = float(np.median(data[finite]))
    noise = 1.4826 * float(np.median(np.abs(data[finite] - sky)))
    if not math.isfinite(noise) or noise <= 0:
        noise = float(np.std(data[finite])) or 1.0
    data[~finite] = sky
    x_off = x - round(x)
    y_off = y - round(y)
    sx, sy = cx + x_off, cy + y_off  # start point in crop coordinates
    smooth = ndimage.uniform_filter(data, size=3)
    peaks = (smooth == ndimage.maximum_filter(smooth, size=3)) & (smooth > sky + 4.0 * noise / 3.0)
    if min_sigma is not None:
        # 2.2.18 (item 5, review): only peaks this far above the sky (raw-pixel noise) can be the star looked for, so a
        # noise bump on a bright star's wing nearer the start point does not win.
        cand = peaks & (smooth > sky + float(min_sigma) * noise)
    else:
        cand = peaks
    yy, xx = np.mgrid[0 : data.shape[0], 0 : data.shape[1]]
    all_py, all_px = np.nonzero(peaks)
    cand = cand & (np.hypot(xx - sx, yy - sy) <= search)
    py, px = np.nonzero(cand)
    if px.size == 0:
        return keep
    k = int(np.argmin(np.hypot(px - sx, py - sy)))
    ux, uy = float(px[k]), float(py[k])
    work = np.clip(data - sky, 0, None)
    peak_x, peak_y = ux, uy
    # Size the window to the star itself: its half-maximum region (wide for a bright or saturated, flat-topped star),
    # but keep it well short of the next star.
    top = None
    area = 1
    lab, own = None, 0
    try:
        py0, px0 = int(peak_y), int(peak_x)
        level = 0.5 * float(smooth[py0, px0] - sky)
        lab, _n = ndimage.label(smooth - sky > level)
        own = int(lab[py0, px0])
        area = int(np.count_nonzero(lab == own)) if own else 0
        window = max(window, 1.5 * math.sqrt(area / math.pi))
        # A flat (saturated) top is one star with many equal "peaks": move to the middle of that top. Only the
        # top's own connected patch counts, so a brighter neighbor whose half-maximum region touches this star's
        # is never taken for part of it (review, 2.2.8).
        raw_peak = float(data[py0, px0])
        tol = 1e-6 * max(1.0, abs(raw_peak))
        # Pixels EQUAL to the peak (a clipped, saturated top), not merely as bright: a brighter neighbor's core is
        # brighter than this star's peak and must not join it.
        tl, _m = ndimage.label(np.abs(data - raw_peak) <= tol)
        if tl[py0, px0]:
            top = tl == tl[py0, px0]
            if np.count_nonzero(top) > 1:
                peak_x, peak_y = float(xx[top].mean()), float(yy[top].mean())
                ux, uy = peak_x, peak_y
    except Exception:
        top = None
    # A star blended into a brighter neighbor's wing (closer than about 1.5 FWHM) has no peak of its own, so the
    # nearest peak can be the neighbor. When the click holds clearly more light than that peak's own profile
    # would put there, the click is on another star: keep it rather than jump to the neighbor.
    try:
        d_click = math.hypot(peak_x - sx, peak_y - sy)
        if d_click > 1.5:
            p_val = float(smooth[int(round(peak_y)), int(round(peak_x))] - sky)
            r_half = math.sqrt(max(area, 1) / math.pi)
            sig = math.sqrt((r_half / 1.1774) ** 2 + 0.67)
            expect = p_val * math.exp(-d_click ** 2 / (2.0 * sig * sig))
            here = float(smooth[int(round(sy)), int(round(sx))] - sky)
            # 2.2.18 (item 5, review): a real star's wings are wider than a Gaussian (Moffat-like, plus seeing and
            # tracking asymmetry), so a click 1-3 FWHM out on a bright star's own wing passes the test above and the
            # marker stays off the star (HD 219134 6-7 Oct check 9 px off, 15-16 Oct comp 6 px off). For comp and
            # check clicks (wing="dip"): along the line from the peak to the click a wing only falls; a second star
            # makes the light dip and rise again, so the click must hold clearly more light than the lowest point of
            # that profile between peak and click.
            lopsided = True
            if wing == "dip":
                from scipy.ndimage import map_coordinates
                n_pts = max(4, int(round(2 * d_click)))
                ts = np.linspace(0.25, 1.0, n_pts)
                prof = map_coordinates(smooth, [peak_y + ts * (sy - peak_y), peak_x + ts * (sx - peak_x)], order=1,
                                       mode="nearest") - sky
                inner = prof[:-1]
                lopsided = bool(inner.size) and here > float(inner.min()) + 8.0 * noise / 3.0
            if here > 3.0 * expect + 8.0 * noise / 3.0 and here < 0.5 * p_val and lopsided and blend_check:
                return {"x": float(x), "y": float(y), "shift": 0.0, "found": True, "blended": True}
    except Exception:
        pass
    # Other stars: peaks outside this star's half-maximum region, and much brighter peaks inside it (a neighbor
    # whose light reaches this star). Peaks of about the same height inside the region belong to this star (the
    # ring of a defocused "donut", noise on a broad top).
    p_here = float(smooth[int(round(peak_y)), int(round(peak_x))])
    other_pts = []
    for ox, oy in zip(all_px, all_py):
        if (top is not None and top[oy, ox]) or math.hypot(ox - peak_x, oy - peak_y) <= 1.5:
            continue
        same_region = lab is not None and own and lab[oy, ox] == own
        if same_region and float(smooth[oy, ox]) - sky <= 1.5 * (p_here - sky):
            # Same star only when the light stays high all the way between the two peaks (a donut's ring does);
            # two stars have a dip between them (review, 2.2.8).
            lower = min(p_here, float(smooth[oy, ox])) - sky
            try:
                ridge, _r = ndimage.label(smooth - sky >= 0.8 * lower)
                if ridge[int(round(peak_y)), int(round(peak_x))] and \
                        ridge[oy, ox] == ridge[int(round(peak_y)), int(round(peak_x))]:
                    continue
            except Exception:
                continue
        other_pts.append((float(ox), float(oy)))
    # 2.2.19 (#30): a defocused star ("donut", dark center) or a broad flat top has its peaks on the ring, so the
    # nearest-peak centring below lands on the ring (K2-29 b, 23 Oct 2026: 1-4 px off the light centroid, a
    # different part of the ring clipped every frame, ~5x excess noise). Such a star is centered on its light
    # centroid over the whole star instead; ring peaks are not other stars, real neighbors still are.
    ring = _ring_star(smooth, sky, noise, peak_x, peak_y, strict=False) if donut else None
    if ring is not None:
        reg = ring["region"]
        outside = [(ox, oy) for ox, oy in other_pts
                   if not reg[int(oy), int(ox)] and math.hypot(ox - ring["x"], oy - ring["y"]) > ring["r_half"]]
        win = max(float(radius), 2.0 * ring["r_half"])
        to_img = (float(x) - sx, float(y) - sy)
        lc = light_centroid(img, ring["x"] + to_img[0], ring["y"] + to_img[1], win,
                            exclude=[(ox + to_img[0], oy + to_img[1]) for ox, oy in outside])
        if lc["ok"] and math.hypot(lc["x"] - to_img[0] - ring["x"], lc["y"] - to_img[1] - ring["y"]) <= ring["r_half"]:
            x_new, y_new = float(lc["x"]), float(lc["y"])
            peak_lvl = float(smooth[int(round(peak_y)), int(round(peak_x))] - sky)
            try:
                click_lvl = float(smooth[int(round(min(max(sy, 0), smooth.shape[0] - 1))),
                                         int(round(min(max(sx, 0), smooth.shape[1] - 1)))] - sky)
            except Exception:
                click_lvl = float("nan")
            return {"x": x_new, "y": y_new, "shift": float(math.hypot(x_new - x, y_new - y)), "found": True,
                    "peak_sigma": peak_lvl / noise if noise > 0 else float("nan"), "peak_level": peak_lvl,
                    "click_level": click_lvl, "donut": True, "donut_radius": float(ring["r_half"])}
    others = [math.hypot(ox - peak_x, oy - peak_y) for ox, oy in other_pts]
    # Pixels nearer another star's peak than this one's never count for this star's center.
    mine = np.ones(data.shape, dtype=bool)
    for ox, oy in other_pts:
        mine &= np.hypot(xx - peak_x, yy - peak_y) <= np.hypot(xx - ox, yy - oy)
    others = [d for d in others if d > 1.5]
    if others:
        window = max(1.5, min(window, 0.75 * min(others)))
    for _ in range(6):
        m = (np.hypot(xx - ux, yy - uy) <= window) & mine
        wsum = float(work[m].sum())
        if wsum <= 0:
            break
        nx = float((work[m] * xx[m]).sum() / wsum)
        ny = float((work[m] * yy[m]).sum() / wsum)
        if not (math.isfinite(nx) and math.isfinite(ny)):
            break
        done = math.hypot(nx - ux, ny - uy) < 0.01
        ux, uy = nx, ny
        if done:
            break
    # A center that wandered far from its own peak was pulled by a neighbor's wings: use the peak's 3x3 centroid.
    if others and min(others) < 2.0 * window and math.hypot(ux - peak_x, uy - peak_y) > max(1.0, 0.5 * window):
        m = (np.abs(xx - peak_x) <= 1) & (np.abs(yy - peak_y) <= 1)
        wsum = float(work[m].sum())
        if wsum > 0:
            ux = float((work[m] * xx[m]).sum() / wsum)
            uy = float((work[m] * yy[m]).sum() / wsum)
        else:
            ux, uy = peak_x, peak_y
    x_new = float(x) + (ux - sx)
    y_new = float(y) + (uy - sy)
    # 2.2.18 (item 5, review): how significant the star found is (raw-pixel sigma) and the light at the start point,
    # so a caller can refuse a noise bump on a bright star's wing (the comp/check retry, marker_offset).
    try:
        peak_lvl = float(smooth[int(round(peak_y)), int(round(peak_x))] - sky)
        click_lvl = float(smooth[int(round(min(max(sy, 0), smooth.shape[0] - 1))),
                                 int(round(min(max(sx, 0), smooth.shape[1] - 1)))] - sky)
    except Exception:
        peak_lvl, click_lvl = float("nan"), float("nan")
    return {"x": x_new, "y": y_new, "shift": float(math.hypot(x_new - x, y_new - y)), "found": True,
            "peak_sigma": peak_lvl / noise if noise > 0 else float("nan"), "peak_level": peak_lvl,
            "click_level": click_lvl}


def own_light_radius(img: np.ndarray, x: float, y: float) -> float:
    """2.4.0 (22 Dec 2026): how far (px) from (x, y) the star's own light reaches on a defocused field: a donut's second
    lobe is a peak of its own to detect_sources and was called "another star inside the aperture". The radius of the
    star's quarter-maximum region, plus how far its center is from (x, y); 0 on a sharp field."""
    try:
        if not field_defocus(img).get("donut"):
            return 0.0
        info = recenter_info(img, float(x), float(y), 6.0, donut=True, blend_check=False)
        r = float(info.get("donut_radius") or 0.0)
        return r + math.hypot(info["x"] - x, info["y"] - y) + 0.5 if r > 0 else 0.0
    except Exception:
        return 0.0


def real_star(info: dict, min_sigma: float = 10.0) -> bool:
    """2.2.18 (item 5, review): a recenter_info result is a real star, not a noise bump on a bright star's wing: its
    smoothed peak at least min_sigma (raw-pixel noise) above the sky, and brighter than the light at the start point."""
    if not info.get("found") or info.get("blended"):
        return False
    sig, pk, at = info.get("peak_sigma"), info.get("peak_level"), info.get("click_level")
    try:
        return float(sig) >= min_sigma and float(pk) >= float(at)
    except (TypeError, ValueError):
        return False


def recenter(img: np.ndarray, x: float, y: float, radius: float, fwhm: float | None = None,
             donut: bool | None = None) -> tuple[float, float, float]:
    """Center on the nearest star (see recenter_info); returns (x, y, shift). Keeps (x, y) when no star is found.
    2.2.19 (#30): donut as in recenter_info (None: ask field_defocus)."""
    r = recenter_info(img, x, y, radius, fwhm, donut=donut)
    return r["x"], r["y"], r["shift"]


def recenter_jump_limit(radius: float) -> float:
    """2.2.18 (item 5): how far reduce_frame lets a frame's centering move a star from its aligned position (further
    and the centering is taken to have found another star, so the star is measured where it was marked)."""
    return max(3.0, 0.5 * float(radius))


def recenter_points(img: np.ndarray, xy: np.ndarray, radius: float) -> np.ndarray:
    """2.4.0 step 6c: reduce_frame's centering for an array of (x, y) aligned positions: each star centered on its
    light as a run centers it (recenter at the aperture radius), kept where it was when the centering moves it
    further than recenter_jump_limit (it found another star) or the position is not finite. The comp survey
    measured at the aligned positions only, so on WASP-49 b 19 Nov (comps stepping -63 to +66 ppt at the flip,
    cancelling in the set) a few tenths of a pixel moved the target's forecast step by 1.5 ppt."""
    xy = np.asarray(xy, dtype=float)
    out = xy.copy()
    lim = recenter_jump_limit(radius)
    for j in range(len(xy)):
        x, y = xy[j]
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        try:
            cx, cy, shift = recenter(img, x, y, radius)
        except Exception:
            continue
        if math.isfinite(shift) and shift <= lim and math.isfinite(cx) and math.isfinite(cy):
            out[j] = (cx, cy)
    return out


def marker_offset(img: np.ndarray, x: float, y: float, radius: float, fwhm: float | None = None,
                  wing: str = "gauss") -> dict:
    """2.2.18 (item 5, review): the check before a run, from what reduce_frame will actually do with this marker.
    True center: the nearest real star (real_star: >= 10 sigma, brighter than the marker spot) within
    max(2.5 FWHM, 1.5 x aperture radius), centered without the "blended neighbor" exception. Measured: reduce_frame's
    own recenter (no seeing given), refused beyond recenter_jump_limit (then the marker position is used). off is True
    when the measured position is more than about 1.5 px from the true center. blended: the click test says the marker
    sits on a faint star in a brighter one's wing (then the nearest star is only reported, not called a mistake);
    wing as in recenter_info ("dip" for comps and checks, as their clicks are tested).
    Returns {"found", "x", "y", "offset", "measured", "error", "limit", "off", "blended"}."""
    out = {"found": False, "x": float(x), "y": float(y), "offset": 0.0, "measured": (float(x), float(y)),
           "error": 0.0, "limit": 1.5, "off": False, "blended": False}
    try:
        true = recenter_info(img, x, y, radius, fwhm, blend_check=False, search=1.5 * float(radius), min_sigma=10.0)
    except Exception:
        return out
    if not real_star(true):
        return out
    fx, fy, sh = recenter(img, x, y, radius)
    if sh > recenter_jump_limit(radius):
        fx, fy = float(x), float(y)
    err = math.hypot(fx - true["x"], fy - true["y"])
    try:
        blended = bool(recenter_info(img, x, y, radius, fwhm, wing=wing).get("blended"))
    except Exception:
        blended = False
    out.update({"found": True, "x": float(true["x"]), "y": float(true["y"]), "offset": float(true["shift"]),
                "measured": (float(fx), float(fy)), "error": float(err), "off": err > 1.5, "blended": blended})
    return out


def star_fwhm(img: np.ndarray, x: float, y: float) -> dict:
    """2.2.8: FWHM of one star from a circular 2-D Gaussian fit (amplitude, center, sigma, sky) to a box that grows
    with the star. Replaces moments in a fixed 12 px radius, which on a faint or crowded star measured the noise and
    the neighbors (CoRoT-1 MicroObservatory frames: real stars 2.7-3.3 px, old method 10.5 px).
    Returns {"fwhm", "peak", "snr", "ok"}."""
    from scipy.optimize import least_squares

    out = {"fwhm": float("nan"), "peak": float("nan"), "snr": float("nan"), "ok": False}
    half = 6
    guess = None
    for _attempt in range(3):
        crop, cx, cy = _crop(img, x, y, half)
        if crop.shape[0] < 5 or crop.shape[1] < 5:
            return out
        data = np.array(crop, dtype=float)
        finite = np.isfinite(data)
        if finite.sum() < 20:
            return out
        yy, xx = np.mgrid[0 : data.shape[0], 0 : data.shape[1]]
        edge = np.hypot(xx - cx, yy - cy) >= half - 1.5
        sky0 = float(np.median(data[finite & edge])) if np.any(finite & edge) else float(np.median(data[finite]))
        amp0 = float(np.nanmax(data)) - sky0
        if not math.isfinite(amp0) or amp0 <= 0:
            return out
        s0 = guess if guess else 1.5
        p0 = [amp0, float(cx), float(cy), s0, sky0]

        def resid(p):
            a, x0, y0, sg, b = p
            model = a * np.exp(-((xx - x0) ** 2 + (yy - y0) ** 2) / (2.0 * sg * sg)) + b
            return (model - data)[finite]

        try:
            fit = least_squares(resid, p0, bounds=([0, cx - 3, cy - 3, 0.3, -np.inf], [np.inf, cx + 3, cy + 3, half, np.inf]))
        except Exception:
            return out
        a, _x0, _y0, sg, b = fit.x
        fwhm = 2.3548 * float(sg)
        res = resid(fit.x)
        noise = 1.4826 * float(np.median(np.abs(res - np.median(res)))) or 1.0
        out = {"fwhm": fwhm, "peak": float(a + b), "snr": float(a / noise), "ok": bool(fit.success and a > 0)}
        if fwhm * 1.5 <= half or half >= 20:
            break
        guess = float(sg)
        half = min(20, int(math.ceil(fwhm * 1.6)) + 2)
    return out


def field_fwhm(img: np.ndarray, n: int = 12, sat_level: float | None = None) -> dict:
    """2.2.8: the frame's seeing, measured on bright, unsaturated, isolated stars (median of up to n Gaussian fits).
    Returns {"fwhm", "n", "values"}; fwhm is NaN when no suitable star is found."""
    data = np.asarray(img, dtype=float)
    stars = detect_sources(data, max_sources=80, nsigma=8.0, min_sep=4.0)
    if not stars:
        return {"fwhm": float("nan"), "n": 0, "values": []}
    finite = data[np.isfinite(data)]
    top = float(np.max(finite)) if finite.size else float("nan")
    limit = sat_level if (sat_level is not None and math.isfinite(sat_level) and sat_level > 0) else 0.9 * top
    pts = np.array(stars, dtype=float)
    values = []
    for i, (sx, sy) in enumerate(stars):
        if len(values) >= n:
            break
        d = np.hypot(pts[:, 0] - sx, pts[:, 1] - sy)
        d[i] = np.inf
        if d.size and float(np.min(d)) < 10.0:
            continue  # a neighbor close enough to disturb the fit
        h, w = data.shape
        if not (12 <= sx < w - 12 and 12 <= sy < h - 12):
            continue
        r = star_fwhm(data, sx, sy)
        if not r["ok"] or not math.isfinite(r["fwhm"]) or not (0.8 < r["fwhm"] < 30):
            continue
        if math.isfinite(limit) and r["peak"] >= 0.85 * limit:
            continue  # saturated or nearly: a flat top fits too wide
        if r["snr"] < 15:
            continue
        values.append(r["fwhm"])
    if not values:
        return {"fwhm": float("nan"), "n": 0, "values": []}
    return {"fwhm": float(np.median(values)), "n": len(values), "values": values}


SHAPE_WINDOW_MAX = 40.0   # px: the widest window a donut's shape is measured in (never past the sky ring)
SHAPE_FIT_SNR = 5.0       # an in-focus star's Gaussian fit is used at this S/N or more, else no shape is given
SHAPE_SIGMA = 3.0         # moments count only pixels this many sky sigmas above the sky (noise never widens a star)
SHAPE_MIN_PIX = 8


def _moments_in(img: np.ndarray, x: float, y: float, w: float, sky: float) -> tuple[float, float, int]:
    """photutils data_properties FWHM and elongation of the light within w px of (x, y), sky taken off, counting only
    the pixels more than SHAPE_SIGMA sky sigmas above the sky (the sigma from the window's outer ring, else the whole
    crop). Pure sky noise has a large positive second moment once negative pixels are dropped (Fable P240-1: ~41 px
    in a 61 px box), so it is never let in. Returns (fwhm, elongation, pixels counted); NaN with too few pixels."""
    crop, cx, cy = _crop(img, x, y, int(math.ceil(w)) + 2)
    yy, xx = np.mgrid[0 : crop.shape[0], 0 : crop.shape[1]]
    rr = np.hypot(xx - cx, yy - cy)
    work = np.array(crop, dtype=float, copy=True) - float(sky)
    fin = np.isfinite(work)
    ring = fin & (rr > w) & (rr <= w + 2)
    vals = work[ring] if ring.sum() >= 12 else work[fin]
    if vals.size < 12:
        return float("nan"), float("nan"), 0
    sig = 1.4826 * float(np.median(np.abs(vals - np.median(vals))))
    keep = fin & (rr <= w) & (work > SHAPE_SIGMA * max(sig, 1e-9))
    n = int(keep.sum())
    if n < SHAPE_MIN_PIX:
        return float("nan"), float("nan"), n
    work[~keep] = 0.0
    props = data_properties(work)
    fwhm = float(props.fwhm.value) if props.fwhm is not None else float("nan")
    elong = float(props.elongation.value) if props.elongation is not None else float("nan")
    return fwhm, elong, n


SHAPE_ELONG_ERR = 0.05     # Fable P240-23: an elongation is given when its error is this small ...
SHAPE_ELONG_SURE = 1.25    # ... or when it is over this by two errors (a trailed star stays elongated when faint)


def star_elongation(img: np.ndarray, x: float, y: float, sky: float, fwhm: float) -> float:
    """2.4.0 (Fable P240-16/23): the axis ratio of an in-focus star from an elliptical 2-D Gaussian (sky fixed) in a
    window of 2.5 x its FWHM, with its error from the fit. Given when the error is SHAPE_ELONG_ERR or less, or when the
    ratio is over SHAPE_ELONG_SURE by two errors (so a faint round star never reads elongated by noise, and a trailed
    star, whose peak drops as it trails, still does); NaN otherwise."""
    from scipy.optimize import least_squares

    w = max(4.0, 2.5 * float(fwhm))
    crop, cx, cy = _crop(img, x, y, int(math.ceil(w)) + 1)
    d = np.array(crop, dtype=float) - float(sky)
    yy, xx = np.mgrid[0 : d.shape[0], 0 : d.shape[1]]
    use = np.isfinite(d) & (np.hypot(xx - cx, yy - cy) <= w)
    if use.sum() < 20:
        return float("nan")
    dx0, dy0, dv = xx[use], yy[use], d[use]
    s0 = max(float(fwhm) / 2.3548, 0.4)
    k0 = 1.0 / (2.0 * s0 * s0)

    def model(p):
        a, x0, y0, A, B, C = p
        ex, ey = dx0 - x0, dy0 - y0
        return a * np.exp(-(A * ex * ex + B * ey * ey + 2.0 * C * ex * ey))
    p0 = [max(float(np.nanmax(dv)), 1e-6), float(cx), float(cy), k0, k0, 0.0]
    fit = least_squares(lambda p: model(p) - dv, p0, bounds=([0, cx - 3, cy - 3, 1e-4, 1e-4, -5], [np.inf, cx + 3,
                                                                                              cy + 3, 5, 5, 5]))
    a, _x0, _y0, A, B, C = fit.x
    ev = np.linalg.eigvalsh(np.array([[A, C], [C, B]]))
    if not fit.success or ev.min() <= 0 or a <= 0:
        return float("nan")

    def ratio(q):
        e_ = np.linalg.eigvalsh(np.array([[q[0], q[2]], [q[2], q[1]]]))
        return math.sqrt(e_.max() / e_.min()) if e_.min() > 0 else float("nan")
    e = ratio((A, B, C))
    try:
        res = fit.fun
        dof = max(1, res.size - 6)
        cov = np.linalg.inv(fit.jac.T @ fit.jac) * float(res @ res) / dof
        sub = cov[3:6, 3:6]
        g = np.zeros(3)
        for i in range(3):
            h = 1e-6 * max(abs((A, B, C)[i]), 1e-3)
            q = [A, B, C]
            q[i] += h
            g[i] = (ratio(q) - e) / h
        err = math.sqrt(max(float(g @ sub @ g), 0.0))
    except Exception:
        return float("nan")
    if not (math.isfinite(e) and math.isfinite(err)):
        return float("nan")
    return e if (err <= SHAPE_ELONG_ERR or e - 2.0 * err >= SHAPE_ELONG_SURE) else float("nan")


def star_shape(img: np.ndarray, x: float, y: float, sky: float, donut: bool = False,
               max_window: float | None = None) -> tuple[float, float]:
    """2.4.0 (#139): a star's FWHM and elongation measured to the STAR, never to the photometry aperture. Before, both
    were measured inside the aperture, so they grew with the radius the user chose (Joanna's TrES-5 b: 1.89 px at
    r 2.5, 2.78 px at r 5.0 on the same frames).
    In focus (donut False): FWHM from the 2-D Gaussian fit (star_fwhm) when its S/N is SHAPE_FIT_SNR or more, else
    NaN (no shape: a faded or faint star is not given a size it cannot have; Fable P240-1); elongation from moments of
    star_elongation (an elliptical Gaussian, given only when its error says it is measured; Fable P240-16/23).
    Defocused (donut True, the run's one decision for the night, so fit and moments are never mixed frame by frame;
    Fable P240-2): FWHM and elongation from moments of the pixels above the sky noise within max_window px (the sky
    ring's inner radius, at most SHAPE_WINDOW_MAX), so neighbors past the ring and the sky's noise stay out."""
    if not donut:
        try:
            fit = star_fwhm(img, x, y)
        except Exception:
            return float("nan"), float("nan")
        if not (fit.get("ok") and fit["snr"] >= SHAPE_FIT_SNR and 0.8 < fit["fwhm"] < 30):
            return float("nan"), float("nan")
        fwhm = float(fit["fwhm"])
        try:
            elong = star_elongation(img, x, y, sky, fwhm)
        except Exception:
            elong = float("nan")
        return fwhm, elong
    w = SHAPE_WINDOW_MAX if not (max_window and max_window > 0) else min(SHAPE_WINDOW_MAX, float(max_window))
    try:
        fwhm, elong, _n = _moments_in(img, x, y, w, sky)
    except Exception:
        return float("nan"), float("nan")
    return fwhm, elong


def aperture_peak(img: np.ndarray, x: float, y: float, radius: float) -> float:
    """The highest pixel inside the aperture (the saturation check is about the light that is measured)."""
    crop, cx, cy = _crop(img, x, y, int(math.ceil(radius)) + 2)
    yy, xx = np.mgrid[0 : crop.shape[0], 0 : crop.shape[1]]
    rr = np.hypot(xx - cx, yy - cy)
    return float(np.nanmax(crop[rr <= radius])) if np.any(rr <= radius) else float("nan")


def shape_metrics(img: np.ndarray, x: float, y: float, radius: float, sky: float, donut: bool = False,
                  max_window: float | None = None) -> tuple[float, float, float]:
    """FWHM and elongation (2.4.0 #139: from star_shape, independent of the aperture; donut and max_window as there),
    plus the peak counts inside the aperture."""
    peak = aperture_peak(img, x, y, radius)
    try:
        fwhm, elong = star_shape(img, x, y, sky, donut=donut, max_window=max_window)
    except Exception:
        return float("nan"), float("nan"), peak
    return fwhm, elong, peak


def register_frame(
    ref_sources: list[tuple[float, float]],
    sources: list[tuple[float, float]],
    shape: tuple[int, int],
    bin_px: float = 8.0,
    angles=None,
    allow_flip: bool = True,
    max_angle: float = 10.0,
) -> dict | None:
    """Find how the star field moved between the reference frame and this one.

    Step 1: every (reference star, frame star) pair votes for an offset; coarse 8 px bins
    tolerate a small rotation. Also tried with a 180-degree turn (a German-mount meridian flip).
    Step 2: take the stars that agree and fit shift plus rotation by least squares,
    tightening the match radius each pass. Slow field rotation from polar misalignment
    is absorbed here.
    Returns {"dx", "dy", "angle", "flipped", "votes", "of"} or None.

    2.2.18 (item 8): the defaults are the German-mount registration, unchanged. For an alt-az mount (field rotation,
    see register_rotating): angles = rotation guesses in degrees (the votes are cast with the reference turned by each
    guess first, so a field turned by many degrees still lines up), allow_flip=False (a field turned by 180° is a
    rotation, not a meridian flip) and max_angle=180.
    """
    if len(ref_sources) < 3 or len(sources) < 3:
        return None
    ref = np.asarray(ref_sources, dtype=float)
    cur = np.asarray(sources, dtype=float)
    h, w = shape
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    best = None
    # 2.2.18 (item 8): rotation guesses (alt-az). None = the German-mount registration as before (no guess).
    guesses = [0.0] if angles is None else [float(a) for a in angles]
    fewest_n = int(min(len(ref), len(cur)))

    def turned(pts, deg):
        if deg == 0.0:
            return pts
        t = math.radians(deg)
        c_, s_ = math.cos(t), math.sin(t)
        bx_, by_ = pts[:, 0] - cx, pts[:, 1] - cy
        return np.column_stack((c_ * bx_ - s_ * by_ + cx, s_ * bx_ + c_ * by_ + cy))

    if len(guesses) > 8:
        # A sweep (frame lost its track): rank the guesses by their best vote, refine only the 3 best.
        scores = []
        for g in guesses:
            k_ = np.round((cur[None, :, :] - turned(ref, g)[:, None, :]).reshape(-1, 2) / bin_px).astype(np.int64)
            k_ -= k_.min(axis=0)
            scores.append(int(np.bincount(k_[:, 0] * (int(k_[:, 1].max()) + 1) + k_[:, 1]).max()) if k_.size else 0)
        guesses = [guesses[k] for k in np.argsort(scores)[::-1][:3]]
    for flipped, hint in [(f, g) for f in ((False, True) if allow_flip else (False,)) for g in guesses]:
        if (angles is not None and best is not None and len(guesses) > 1
                and best["votes"] >= max(3, int(0.7 * fewest_n))):
            break   # 2.2.18 (item 8): a guess already matched most stars
        base = np.column_stack((w - 1 - ref[:, 0], h - 1 - ref[:, 1])) if flipped else ref
        vote_base = turned(base, hint)
        diff = (cur[None, :, :] - vote_base[:, None, :]).reshape(-1, 2)
        keys = np.round(diff / bin_px).astype(np.int64)
        uniq, counts = np.unique(keys, axis=0, return_counts=True)
        for key in uniq[np.argsort(counts)[::-1][:6]]:
            guess = key.astype(float) * bin_px
            near = diff[np.hypot(diff[:, 0] - guess[0], diff[:, 1] - guess[1]) < bin_px * 1.5]
            if near.size:
                guess = np.median(near, axis=0)
            # Model: cur = R(angle) (base - center) + center + shift
            angle, shift = math.radians(hint), guess
            matched = 0
            for tol in (bin_px * 1.5, 6.0, 4.0, 3.0):
                ca, sa = math.cos(angle), math.sin(angle)
                bx, by = base[:, 0] - cx, base[:, 1] - cy
                px = ca * bx - sa * by + cx + shift[0]
                py = sa * bx + ca * by + cy + shift[1]
                dist = np.hypot(px[:, None] - cur[None, :, 0], py[:, None] - cur[None, :, 1])
                j = dist.argmin(axis=1)
                ok = dist[np.arange(len(base)), j] < tol
                matched = int(ok.sum())
                if matched < 3:
                    break
                # Least-squares rotation + shift (2-D Procrustes) on the matched pairs.
                a = np.column_stack((bx[ok], by[ok]))
                b = cur[j[ok]] - np.array([cx, cy])
                am, bm = a.mean(axis=0), b.mean(axis=0)
                a0, b0 = a - am, b - bm
                num = np.sum(a0[:, 0] * b0[:, 1] - a0[:, 1] * b0[:, 0])
                den = np.sum(a0[:, 0] * b0[:, 0] + a0[:, 1] * b0[:, 1])
                angle = math.atan2(num, den)
                ca, sa = math.cos(angle), math.sin(angle)
                shift = bm - np.array([ca * am[0] - sa * am[1], sa * am[0] + ca * am[1]])
            if best is None or matched > best["votes"]:
                best = {"dx": float(shift[0]), "dy": float(shift[1]), "angle": math.degrees(angle),
                        "flipped": flipped, "votes": matched, "of": int(min(len(ref), len(cur)))}
    fewest = min(len(ref_sources), len(sources))
    # Sparse fields (a handful of stars) need every star; richer fields allow misses.
    needed = 3 if fewest <= 5 else max(4, fewest // 6)
    if best is None or best["votes"] < needed or abs(best["angle"]) > max_angle:
        return None
    return best


def move_star(star: "Star", reg: dict | None, shape: tuple[int, int]) -> "Star":
    """Where a star marked on the reference frame sits in a frame with registration reg."""
    if reg is None:
        return star
    h, w = shape
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    x, y = (w - 1 - star.x, h - 1 - star.y) if reg["flipped"] else (star.x, star.y)
    a = math.radians(reg.get("angle", 0.0))
    ca, sa = math.cos(a), math.sin(a)
    bx, by = x - cx, y - cy
    return Star(
        name=star.name,
        x=ca * bx - sa * by + cx + reg["dx"],
        y=sa * bx + ca * by + cy + reg["dy"],
        catalog_mag=star.catalog_mag,
    )


def refine_points(ref_img: np.ndarray, ref_sources, radius: float, donut: bool | None = None,
                  n: int = 15) -> list[tuple[float, float]]:
    """2.2.19 (#24): up to n bright, isolated reference stars away from the edge, centered the way the run centers
    stars (recenter_info; light centroid on donuts), for refine_registration. Computed once per run."""
    out = []
    try:
        h, w = ref_img.shape[:2]
        pts = np.asarray(ref_sources, dtype=float)
        margin = max(12.0, 3.0 * float(radius))
        sep = max(15.0, 4.0 * float(radius))
        for i, (sx, sy) in enumerate(pts):
            if len(out) >= n:
                break
            if not (margin <= sx < w - margin and margin <= sy < h - margin):
                continue
            d = np.hypot(pts[:, 0] - sx, pts[:, 1] - sy)
            d[i] = np.inf
            if d.size > 1 and float(np.min(d)) < sep:
                continue
            a = recenter_info(ref_img, float(sx), float(sy), radius, donut=donut, blend_check=False)
            if a.get("found") and not a.get("blended"):
                out.append((float(a["x"]), float(a["y"])))
    except Exception:
        pass
    return out


def refine_registration(img: np.ndarray, reg: dict | None, ref_points, radius: float, donut: bool | None = None,
                        min_move: float = 1.0) -> dict | None:
    """2.2.19 (#24): check a frame's registration on the stars' own centers and correct its shift.

    register_frame matches detected peaks. On defocused stars (donuts) a peak sits on the bright side of the ring,
    a fixed few pixels from the star's center in sensor coordinates; at a meridian flip the field turns 180° but that
    offset does not, so the flip transform comes out about twice the ring offset wrong (HD 219134 21-22 Oct 2026:
    comp and check ~8 px off on every frame after the flip, apertures catching half the light; the target re-centered
    itself and hid it). ref_points (refine_points: reference stars centered on the reference frame) are moved into
    this frame and centered there (search wide enough for the error); the median offset is added to the shift when
    it is at least min_move px and the stars agree (median spread < 1.5 px, at least 3 stars).
    Returns a new reg dict with "refined": (dx, dy) and "refine_n", or reg unchanged."""
    if reg is None or not ref_points:
        return reg
    try:
        shape = img.shape[:2]
        h, w = shape
        margin = max(12.0, 3.0 * float(radius))
        search = max(10.0, 2.0 * float(radius))
        res = []
        for x, y in ref_points:
            p = move_star(Star("r", x, y), reg, shape)
            if not (margin <= p.x < w - margin and margin <= p.y < h - margin):
                continue
            b = recenter_info(img, p.x, p.y, radius, donut=donut, blend_check=False, search=search)
            if not b.get("found") or b.get("blended") or b["shift"] > search:
                continue
            res.append((b["x"] - p.x, b["y"] - p.y))
        if len(res) < 3:
            return reg
        arr = np.asarray(res, dtype=float)
        med = np.median(arr, axis=0)
        spread = float(np.median(np.hypot(arr[:, 0] - med[0], arr[:, 1] - med[1])))
        if math.hypot(med[0], med[1]) < min_move or spread > 1.5:
            return reg
        out = dict(reg)
        out["dx"] = float(reg["dx"] + med[0])
        out["dy"] = float(reg["dy"] + med[1])
        out["refined"] = (float(med[0]), float(med[1]))
        out["refine_n"] = len(res)
        return out
    except Exception:
        return reg


def target_in_frame(ra_deg: float, dec_deg: float, shape: tuple[int, int], factor: float, header: dict | None = None,
                    ref_xy=None, reg: dict | None = None, ref_header: dict | None = None,
                    solution: dict | None = None, margin: float = 0.0) -> dict:
    """2.2.19 (#9): where the target is on another frame, without plate-solving it. In order: the frame's own plate
    solution in its header; the alignment with the reference (reg, ref_xy = the target's pixel on the reference, which
    may lie off that frame); the change in header pointing between the reference and this frame, put through the
    reference's solution (same camera angle assumed). factor = app binning x 2 on a color camera (x 1 mono).
    Returns {"x", "y", "on" (True/False, None when nothing can tell), "how"}; on = inside the frame by margin px."""
    h, w = shape[:2]
    out = {"x": float("nan"), "y": float("nan"), "on": None, "how": ""}
    xy = None
    try:
        wcs = header_wcs(header or {})
        if wcs is not None:
            fx, fy = wcs_sky_to_pixel(wcs, ra_deg, dec_deg)
            ix, iy = wcs_to_image(fx, fy, factor)
            xy, out["how"] = (float(ix), float(iy)), "the plate solution in its header"
    except Exception:
        xy = None
    if xy is None and reg is not None and ref_xy is not None:
        s = move_star(Star("t", float(ref_xy[0]), float(ref_xy[1])), reg, shape)
        xy, out["how"] = (s.x, s.y), "the alignment with the reference frame"
    if xy is None and ref_xy is not None and solution is not None:
        try:
            p0, p1 = header_pointing(ref_header or {}), header_pointing(header or {})
            if p0 is not None and p1 is not None:
                a = sky_to_pixel(p0[0], p0[1], solution)
                b = sky_to_pixel(p1[0], p1[1], solution)
                xy = (float(ref_xy[0]) - (b[0] - a[0]), float(ref_xy[1]) - (b[1] - a[1]))
                out["how"] = "the header pointing"
        except Exception:
            xy = None
    if xy is None or not (math.isfinite(xy[0]) and math.isfinite(xy[1])):
        return out
    out.update({"x": xy[0], "y": xy[1],
                "on": bool(margin <= xy[0] < w - margin and margin <= xy[1] < h - margin)})
    return out


def compose_registration(first: dict, second: dict, shape: tuple[int, int]) -> dict:
    """Reference -> A (first), then A -> B (second), as one reference -> B registration."""
    h, w = shape
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    # Push three reference points through both, then refit.
    pts = [(cx - 300, cy - 200), (cx + 300, cy - 150), (cx + 50, cy + 250)]
    out = []
    for x, y in pts:
        s = move_star(move_star(Star("p", x, y), first, shape), second, shape)
        out.append((s.x, s.y))
    flipped = bool(first["flipped"]) != bool(second["flipped"])
    base = np.array([(w - 1 - x, h - 1 - y) if flipped else (x, y) for x, y in pts]) - np.array([cx, cy])
    b = np.array(out) - np.array([cx, cy])
    am, bm = base.mean(axis=0), b.mean(axis=0)
    a0, b0 = base - am, b - bm
    angle = math.atan2(np.sum(a0[:, 0] * b0[:, 1] - a0[:, 1] * b0[:, 0]), np.sum(a0[:, 0] * b0[:, 0] + a0[:, 1] * b0[:, 1]))
    ca, sa = math.cos(angle), math.sin(angle)
    shift = bm - np.array([ca * am[0] - sa * am[1], sa * am[0] + ca * am[1]])
    return {"dx": float(shift[0]), "dy": float(shift[1]), "angle": math.degrees(angle), "flipped": flipped,
            "votes": min(first["votes"], second["votes"]), "of": second.get("of", 0), "chained": True}


# 2.2.18 (item 8; review: finer, at most 8 so register_frame refines every guess): degrees around the predicted angle
ROTATION_NEAR_GUESSES = (0.0, -0.5, 0.5, -1.0, 1.0, -2.0, 2.0, -4.0)
ROTATION_SWEEP_STEP = 1.0                             # 2.2.18 (item 8): a frame that lost its track: every 1°


def register_rotating(ref_sources, sources, shape: tuple[int, int], last_sources=None, last_reg: dict | None = None):
    """2.2.18 (item 8): registration for an alt-az mount. Without a derotator the field turns about the optical
    axis through the night (by tens of degrees, fastest near the zenith); the German-mount registration votes for a
    shift only and refuses turns over 10°. Here: (1) against the reference, guessing angles near the last frame's
    (the field turns smoothly), (2) else the step from the last aligned frame, chained onto its registration,
    (3) else a sweep of the whole circle. Never 'flipped' (no meridian flip on an alt-az mount). With a derotator
    the angle stays near 0 and step (1) finds it at once. Returns a register_frame result or None; it carries "rate"
    (degrees turned since the last frame), so the next frame's guess is extrapolated (review: sparse fields at
    0.5°/frame lost a third of their frames without it)."""
    hint = float(last_reg.get("angle", 0.0)) if last_reg else 0.0
    rate = float(last_reg.get("rate", 0.0) or 0.0) if last_reg else 0.0
    hint += rate
    kw = {"allow_flip": False, "max_angle": 180.0}
    reg = register_frame(ref_sources, sources, shape, angles=[hint + d for d in ROTATION_NEAR_GUESSES], **kw)
    if reg is None and last_sources is not None and last_reg is not None:
        step = register_frame(last_sources, sources, shape, angles=ROTATION_NEAR_GUESSES, **kw)
        if step is not None:
            reg = compose_registration(last_reg, step, shape)
    if reg is None:
        reg = register_frame(ref_sources, sources, shape,
                             angles=list(np.arange(-180.0, 180.0, ROTATION_SWEEP_STEP)), **kw)
    if reg is not None:
        reg = dict(reg)
        reg["rate"] = (((reg["angle"] - float(last_reg.get("angle", 0.0)) + 180.0) % 360.0) - 180.0) if last_reg else 0.0
    return reg


# ---- 2.4.0 (#78): the night's drift, for the suggested comps ----------------------------------------------------
DRIFT_SAMPLES = 8          # frames read to find how the field drifts over the night (first, last and between)
DRIFT_PIXEL_BUDGET = 8 * 6248 * 4176   # small frames: more of them, up to the pixels of 8 ASI2600 frames (all of a
                                       # 78-frame MicroObservatory night, whose robotic pointing jumps between frames)
DRIFT_VIEW_WIDTH = 1200    # frames are averaged down to about this width for the drift check (fast on 6248 px)


def drift_sample_count(shape, n_frames: int) -> int:
    """2.4.0 (#78): how many lights the drift check reads: DRIFT_SAMPLES, or more for small frames (as many as fit in
    DRIFT_PIXEL_BUDGET pixels), never more than there are."""
    px = max(1, int(shape[0]) * int(shape[1]))
    return int(min(n_frames, max(DRIFT_SAMPLES, DRIFT_PIXEL_BUDGET // px)))


def drift_sample_paths(lights: list, ref_path: str = "", n: int = DRIFT_SAMPLES) -> list:
    """2.4.0 (#78): the lights read for the drift check: the night's first and last, and the rest spread evenly
    between (at most n; the reference frame itself is not read again)."""
    others = [p for p in (lights or []) if p != ref_path]
    if len(others) <= n:
        return list(others)
    idx = sorted({int(round(i)) for i in np.linspace(0, len(others) - 1, n)})
    return [others[i] for i in idx]


def drift_view(img: np.ndarray) -> tuple[np.ndarray, int]:
    """2.4.0 (#78): a small, clean copy of a raw frame for finding its shift: averaged down by k (to about
    DRIFT_VIEW_WIDTH px wide; a Bayer mosaic is mixed into one value, which is fine for finding stars), then a 3 x 3
    median so hot pixels (the same on every frame, so they would vote for no shift) drop out. Returns (image, k)."""
    k = max(1, int(round(img.shape[1] / float(DRIFT_VIEW_WIDTH))))
    small = bin_plain(np.asarray(img, dtype=np.float32), k)
    from scipy import ndimage
    return ndimage.median_filter(small, size=3), k


def frame_drift(ref_path: str, paths: list, rotating: bool = False, cancel=None, sample: bool = False,
                progress=None) -> dict:
    """2.4.0 (#78): how the field moved from the reference frame to each of `paths`, cheaply (drift_view; no
    calibration). sample=True: only drift_sample_paths of them (drift_sample_count for this frame size). Returns
    {"raw_shape": (h, w), "regs": [(path, reg or None), ...]}, each reg in raw-frame pixels (register_frame's dx, dy,
    angle, flipped); None where a frame could not be read, had another size or could not be aligned. rotating: an
    alt-az mount without a derotator (register_rotating). progress(done, of): called before each frame is read (Fable
    N2: the busy bar's words). "why": "few stars" when the reference frame has too few stars to line others up
    (Fable N3: said in the Log)."""
    raw, _h = read_fits(ref_path)
    raw_shape = tuple(raw.shape[:2])
    if sample:
        paths = drift_sample_paths(paths, ref_path, drift_sample_count(raw_shape, len(paths)))
    ref, k = drift_view(raw)
    del raw
    ref_src = detect_sources(ref, max_sources=80)
    out = {"raw_shape": raw_shape, "regs": []}
    if len(ref_src) < 3:
        out["regs"] = [(p, None) for p in paths]
        out["why"] = "few stars"
        return out
    last = None
    for i, p in enumerate(paths):
        if cancel is not None and cancel():
            break
        if progress is not None:
            try:
                progress(i, len(paths))
            except Exception:
                pass
        reg = None
        try:
            data, _hd = read_fits(p)
            if tuple(data.shape[:2]) == raw_shape:
                small, _k = drift_view(data)
                src = detect_sources(small, max_sources=80)
                if rotating:
                    reg = register_rotating(ref_src, src, small.shape, *(last or (None, None)))
                else:
                    reg = register_frame(ref_src, src, small.shape)
                if reg is not None:
                    last = (src, reg)
            del data
        except Exception:
            reg = None
        if reg is not None:
            reg = {"dx": reg["dx"] * k, "dy": reg["dy"] * k, "angle": float(reg.get("angle", 0.0)),
                   "flipped": bool(reg.get("flipped")), "votes": reg.get("votes"), "of": reg.get("of")}
        out["regs"].append((p, reg))
    return out


def scale_registration(reg: dict | None, factor: float) -> dict | None:
    """2.4.0 (#78): a registration found on one pixel grid, on a grid `factor` times as fine (e.g. raw frame ->
    binned, debayered preview: factor = preview width / raw width). The angle and flip are the same."""
    if reg is None:
        return None
    out = dict(reg)
    out["dx"], out["dy"] = float(reg["dx"]) * factor, float(reg["dy"]) * factor
    return out


def edge_clearance(xy, shape: tuple[int, int], regs: list) -> tuple[np.ndarray, np.ndarray]:
    """2.4.0 (#78): each point's closest approach to the frame edge over the reference frame (where xy are) and the
    frames with registrations regs (move_points; None entries are skipped). Returns (closest distance in px, which
    frame: -1 for the reference, else the index into regs). A point off the frame has a negative distance."""
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    h, w = shape[:2]

    def dist(p):
        return np.minimum(np.minimum(p[:, 0], p[:, 1]), np.minimum((w - 1) - p[:, 0], (h - 1) - p[:, 1]))

    best = dist(pts)
    where = np.full(len(pts), -1, dtype=int)
    for i, reg in enumerate(regs or []):
        if reg is None:
            continue
        d = dist(move_points(pts, reg, (h, w)))
        closer = d < best
        best = np.where(closer, d, best)
        where = np.where(closer, i, where)
    return best, where


HOT_PIXEL_SHARE = 0.1   # 2.4.0 (Fable P1c-3): a pixel whose brightest touching neighbor carries < this share of its
# excess over the box's median is a lone spike (hot pixel, cosmic ray), not part of a star


def star_peak(box, center=None, keep: float = 0.0) -> float:
    """2.4.0 (Fable P1c-3): the brightest raw pixel in a box around a star that belongs to a star. A lone spike
    (hot pixel or cosmic ray: its brightest touching neighbor holds under HOT_PIXEL_SHARE of its excess; on a
    Bayer frame a star lights the other colors' pixels beside its peak too) counts at its neighbors' level instead, so one hot
    pixel beside a star no longer flags every frame "sat" or puts a good comp out for the night. A clipped star
    has several pixels at the limit and keeps its peak."""
    a = np.asarray(box, dtype=np.float64)
    if a.size == 0 or not np.isfinite(a).any():
        return float("nan")
    d = despike(a)
    if center is not None and keep > 0:
        # independent review R1-4: a pixel within `keep` px of the star's own center is the star, never a hot pixel:
        # an undersampled star (FWHM < 1 px) or a red star on a color camera behind a red or narrowband filter lights
        # its touching pixels under HOT_PIXEL_SHARE and would otherwise lose its peak (no "sat", no linear limit).
        cy, cx = center
        yy, xx = np.ogrid[:a.shape[0], :a.shape[1]]
        near = (yy - cy) ** 2 + (xx - cx) ** 2 <= keep * keep
        d = np.where(near, np.where(np.isfinite(a), a, -np.inf), d)
    return float(np.max(d))


def despike(a: np.ndarray, background: float | None = None) -> np.ndarray:
    """2.4.0 (Fable P1c-3): a copy of a raw frame or box with each lone spike (see star_peak) lowered to its
    brightest neighbor; NaN becomes -inf. background: the level spikes are judged against (default the median)."""
    a = np.asarray(a)
    filled = np.where(np.isfinite(a), a, -np.inf).astype(np.float32 if a.dtype == np.float32 else np.float64)
    if a.ndim != 2 or a.shape[0] < 3 or a.shape[1] < 3:
        return filled
    from scipy.ndimage import maximum_filter
    foot = np.ones((3, 3), dtype=bool)
    foot[1, 1] = False
    q = maximum_filter(filled, footprint=foot, mode="constant", cval=-np.inf)
    if background is None:
        flat = a.ravel()
        samp = flat[:: max(1, flat.size // 200000)]
        background = float(np.nanmedian(samp)) if np.isfinite(samp).any() else 0.0
    b = background
    lone = (filled > b) & ((q - b) < HOT_PIXEL_SHARE * (filled - b))
    return np.where(lone, np.maximum(q, b), filled)


def raw_peak_near(raw: np.ndarray, star: "Star", radius: float, total_bin: int) -> float:
    """Brightest raw (unbinned, uncalibrated) pixel around a star given in final-image coordinates.

    total_bin is app binning x 2 (the superpixel debayer). Binning and debayer average pixels,
    which can hide a clipped core; the raw frame cannot.
    """
    rx = (star.x + 0.5) * total_bin - 0.5
    ry = (star.y + 0.5) * total_bin - 0.5
    r = max(radius * total_bin, total_bin * 2)
    x0, x1 = max(0, int(rx - r)), min(raw.shape[1], int(rx + r) + 1)
    y0, y1 = max(0, int(ry - r)), min(raw.shape[0], int(ry + r) + 1)
    if x1 <= x0 or y1 <= y0:
        return float("nan")
    return star_peak(raw[y0:y1, x0:x1], (ry - y0, rx - x0), total_bin)   # P1c-3 / R1-4


def raw_peak_in_file(path: str, star: "Star", radius: float, total_bin: int) -> float:
    """2.2.19 (#16, review S6): raw_peak_near on a raw file, reading only the window around the star when the file is
    a plain FITS image (memory-mapped section); any other file is read whole."""
    rx = (star.x + 0.5) * total_bin - 0.5
    ry = (star.y + 0.5) * total_bin - 0.5
    r = max(radius * total_bin, total_bin * 2)
    if fits is not None and not str(path).lower().endswith(".xisf"):
        try:
            with fits.open(path, memmap=True) as hdul:
                hdu = next((h for h in hdul if getattr(h, "data", None) is not None and h.header.get("NAXIS", 0) == 2),
                           None)
                if hdu is not None:
                    hh, ww = int(hdu.header["NAXIS2"]), int(hdu.header["NAXIS1"])
                    x0, x1 = max(0, int(rx - r)), min(ww, int(rx + r) + 1)
                    y0, y1 = max(0, int(ry - r)), min(hh, int(ry + r) + 1)
                    if x1 <= x0 or y1 <= y0:
                        return float("nan")
                    win = np.asarray(hdu.section[y0:y1, x0:x1], dtype=np.float32)
                    return star_peak(win, (ry - y0, rx - x0), total_bin)   # P1c-3 / R1-4
        except Exception:
            pass
    raw, _h = read_fits(path)
    return raw_peak_near(raw, star, radius, total_bin)


def raw_window_readable(path: str) -> bool:
    """2.2.19 (r2: S5b): can raw_peak_in_file read a small window of this file (a FITS image with a 2-D HDU, read
    through a memory-mapped section) rather than the whole frame? XISF and other files: False."""
    if fits is None or str(path).lower().endswith(".xisf"):
        return False
    try:
        with fits.open(path, memmap=True) as hdul:
            hdu = next((h for h in hdul if h.header.get("NAXIS", 0) == 2 and int(h.header.get("NAXIS1", 0) or 0) > 0),
                       None)
            if hdu is None:
                return False
            _ = np.asarray(hdu.section[0:1, 0:1])
            return True
    except Exception:
        return False


RAW_BLOCK = 2   # 2.2.19 (r2: S5b): raw_block_max's block size (raw pixels)


def raw_block_max(raw: np.ndarray, block: int = RAW_BLOCK) -> np.ndarray:
    """2.2.19 (r2: S5b): the brightest pixel of each block x block tile of a raw frame (a quarter of its memory for
    block 2), so a frame that can only be read whole is read once and kept small for pick-time peak checks."""
    raw = np.asarray(raw, dtype=np.float32)
    h, w = raw.shape[:2]
    hb, wb = -(-h // block), -(-w // block)
    pad = np.full((hb * block, wb * block), np.nan, dtype=np.float32)
    pad[:h, :w] = raw
    plain = None
    if h >= 3 and w >= 3:   # 2.4.0 (Fable P1c-3): a lone hot pixel is not a star's peak
        with np.errstate(invalid="ignore"), __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("ignore", RuntimeWarning)
            plain = np.nanmax(pad.reshape(hb, block, wb, block), axis=(1, 3))
        d = despike(raw)
        pad[:h, :w] = np.where(np.isfinite(d), d, np.nan)
    with np.errstate(invalid="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore", RuntimeWarning)
        out = np.nanmax(pad.reshape(hb, block, wb, block), axis=(1, 3)).view(_Blocks)
    out.plain = plain   # independent review R1-4: the tiles before despiking, for the star's own center
    return out


class _Blocks(np.ndarray):
    """raw_block_max's tiles (despiked), with .plain: the same tiles before despiking (or None)."""
    plain = None

    def __array_finalize__(self, obj):
        self.plain = getattr(obj, "plain", None)


def raw_peak_from_blocks(blocks: np.ndarray, star: "Star", radius: float, total_bin: int,
                         block: int = RAW_BLOCK) -> float:
    """2.2.19 (r2: S5b): raw_peak_near from raw_block_max's tiles (the window grows to whole tiles, at most block-1
    raw pixels more on each side)."""
    rx = (star.x + 0.5) * total_bin - 0.5
    ry = (star.y + 0.5) * total_bin - 0.5
    r = max(radius * total_bin, total_bin * 2)
    x0, x1 = max(0, int(rx - r)), int(rx + r) + 1
    y0, y1 = max(0, int(ry - r)), int(ry + r) + 1
    bx0, bx1 = x0 // block, min(blocks.shape[1], -(-x1 // block))
    by0, by1 = y0 // block, min(blocks.shape[0], -(-y1 // block))
    if bx1 <= bx0 or by1 <= by0:
        return float("nan")
    win = np.asarray(blocks[by0:by1, bx0:bx1])
    best = float(np.nanmax(win)) if np.isfinite(win).any() else float("nan")
    plain = getattr(blocks, "plain", None)
    if plain is not None:
        # independent review R1-4: the tiles within one final-image pixel of the star's center keep their peak
        cx0, cx1 = max(0, int((rx - total_bin) // block)), min(plain.shape[1], int((rx + total_bin) // block) + 1)
        cy0, cy1 = max(0, int((ry - total_bin) // block)), min(plain.shape[0], int((ry + total_bin) // block) + 1)
        core_ = np.asarray(plain[cy0:cy1, cx0:cx1])
        if core_.size and np.isfinite(core_).any():
            best = float(np.nanmax(core_)) if not math.isfinite(best) else max(best, float(np.nanmax(core_)))
    return best


def star_under(img: np.ndarray, x: float, y: float, radius: float, sigma: float = 5.0) -> bool:
    """2.2.3: is there a star under (x, y)? The brightest pixel within the aperture must stand `sigma` noise units
    above the median of the surrounding box."""
    h, w = img.shape[:2]
    r = max(int(round(radius * 2)), 4)
    x0, x1 = max(0, int(x) - r), min(w, int(x) + r + 1)
    y0, y1 = max(0, int(y) - r), min(h, int(y) + r + 1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return False
    box = np.asarray(img[y0:y1, x0:x1], dtype=float)
    finite = box[np.isfinite(box)]
    if finite.size < 9:
        return False
    background = float(np.median(finite))
    noise = 1.4826 * float(np.median(np.abs(finite - background))) or 1e-9
    yy, xx = np.mgrid[y0:y1, x0:x1]
    inner = box[(np.hypot(xx - x, yy - y) <= max(radius, 2.0)) & np.isfinite(box)]
    return bool(inner.size and float(inner.max()) - background > sigma * noise)


def flat_topped_core(raw: np.ndarray, star: "Star", radius: float, total_bin: int,
                     min_pixels: int = 4, tolerance: float = 0.02, cfa: bool | None = None) -> bool:
    """2.2.3: does the star's core look clipped (saturated) in a frame whose values are no longer camera counts?

    Pre-calibrated frames (dark-subtracted and flat-divided elsewhere) have no fixed saturation level, so the raw
    limit cannot be used. A clipped core shows as a plateau. The test compares the plateau (pixels within
    `tolerance` of the peak) with the star's half-maximum area, which makes it independent of the star's width:
    an unclipped Gaussian has a plateau of about 3% of its half-max area (2*-ln(1-tol) / (2 ln 2)), a core
    clipped well below its true peak (about 25% or more) has over 20%. On a color (CFA) mosaic each color's pixels are tested
    on their own, since the colors sit at different levels after flat division, and two of them must agree. The
    peak must also stand well
    above the sky noise, so a faint star in noise is never called saturated."""
    rx = (star.x + 0.5) * total_bin - 0.5
    ry = (star.y + 0.5) * total_bin - 0.5
    r = max(radius * total_bin, total_bin * 2)
    x0, x1 = max(0, int(rx - r)), min(raw.shape[1], int(rx + r) + 1)
    y0, y1 = max(0, int(ry - r)), min(raw.shape[0], int(ry + r) + 1)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return False
    box = np.asarray(raw[y0:y1, x0:x1], dtype=float)
    if cfa is None:
        cfa = total_bin >= 2 and total_bin % 2 == 0
    planes = [box[i::2, j::2] for i in (0, 1) for j in (0, 1)] if cfa else [box]
    floor_pixels = min_pixels
    flagged = 0
    for plane in planes:
        finite = plane[np.isfinite(plane)]
        if finite.size < 9:
            continue
        peak = float(finite.max())
        # Sky from the box's outer ring, so a star that fills much of the box does not raise it.
        ring = np.concatenate([plane[0, :], plane[-1, :], plane[1:-1, 0], plane[1:-1, -1]])
        ring = ring[np.isfinite(ring)]
        if ring.size < 6:
            ring = finite
        background = float(np.median(ring))
        noise = 1.4826 * float(np.median(np.abs(ring - background))) or 1.0
        height = peak - background
        if height < 50 * noise:
            continue
        plateau = int(np.count_nonzero(finite >= background + height * (1.0 - tolerance)))
        half = int(np.count_nonzero(finite >= background + 0.5 * height))
        if plateau >= floor_pixels and half > 0 and plateau >= 0.20 * half:
            flagged += 1
    # A clipped core clips every color that reaches the limit (at least the two green planes); one plane alone can
    # be a star sitting exactly between its pixels.
    return flagged >= (2 if cfa else 1)


def raw_peaks_many(raw: np.ndarray, pos, radius: float, total_bin: int) -> np.ndarray:
    """2.2.19 (#25): raw_peak_near for many stars (final-image positions, one row per star); NaN off the frame."""
    pos = np.asarray(pos, dtype=float).reshape(-1, 2)
    out = np.full(len(pos), np.nan)
    if raw is None or np.ndim(raw) < 2:
        return out
    h, w = raw.shape[0], raw.shape[1]
    r = max(radius * total_bin, total_bin * 2)
    for k, (x, y) in enumerate(pos):
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        rx = (x + 0.5) * total_bin - 0.5
        ry = (y + 0.5) * total_bin - 0.5
        x0, x1 = max(0, int(rx - r)), min(w, int(rx + r) + 1)
        y0, y1 = max(0, int(ry - r)), min(h, int(ry + r) + 1)
        if x1 > x0 and y1 > y0:
            with np.errstate(all="ignore"):
                out[k] = star_peak(raw[y0:y1, x0:x1], (ry - y0, rx - x0), total_bin)   # P1c-3 / R1-4
    return out


def scan_saturated(hits, measured, min_frames: int = 2) -> tuple[set, set]:
    """2.2.19 (#25): (saturated, clipped now and then) star indices from per-star counts of frames whose raw core
    reached the saturation level (hits) out of the frames measured. Saturated: clipped on `min_frames` (2) frames or
    more; clipped on one frame only (a cosmic ray or hot pixel can do that) is a caution, not saturation."""
    hits = np.asarray(hits, dtype=float)
    measured = np.asarray(measured, dtype=float)
    sat, some = set(), set()
    for i, (n_hit, n) in enumerate(zip(hits, measured)):
        if n_hit <= 0 or n <= 0:
            continue
        if n_hit >= min_frames:
            sat.add(i)
        else:
            some.add(i)
    return sat, some


LEAK_CROWDED = 0.01    # 2.2.19 (#26): a neighbor's light in the aperture, as a fraction of the star's: left out
LEAK_BLENDED = 0.002   # ... and a "blended neighbor" caution


def aperture_leak_profile(fwhm: float, radius: float, reach: float, beta: float = 3.0):
    """2.2.19 (#26): F(d), the fraction of a star's light (Moffat profile, beta 3, this FWHM) that falls inside an
    aperture of `radius` when the star sits d px from the aperture's center, relative to F(0) (the star's own share).
    Tabulated once (0 .. reach + radius) and interpolated; 0 beyond the table."""
    fwhm = float(fwhm) if fwhm and math.isfinite(fwhm) and fwhm > 0 else max(radius / 1.5, 1.0)
    alpha = fwhm / (2.0 * math.sqrt(2.0 ** (1.0 / beta) - 1.0))
    step = max(radius / 60.0, 0.05)
    g = np.arange(-radius + step / 2, radius, step)
    gx, gy = np.meshgrid(g, g)
    inside = gx ** 2 + gy ** 2 <= radius ** 2
    gx, gy = gx[inside], gy[inside]
    norm = (beta - 1.0) / (math.pi * alpha * alpha) * step * step
    ds = np.arange(0.0, reach + radius + 0.25, 0.25)
    frac = np.array([norm * float(np.sum((1.0 + ((gx - d) ** 2 + gy ** 2) / (alpha * alpha)) ** (-beta)))
                     for d in ds])
    own = frac[0] if frac[0] > 0 else 1.0
    table = frac / own

    def leak_fraction(d):
        return np.interp(np.asarray(d, dtype=float), ds, table, right=0.0)

    return leak_fraction


def scan_neighbor_leak(points, point_mags, others, other_mags, profile, reach: float, same: float) -> np.ndarray:
    """2.2.19 (#26): for each point, the light of its neighbors that falls inside its aperture, as a fraction of the
    star's own: sum over `others` within `reach` px of 10^(-0.4 (m_j - m_i)) x profile(d). Others closer than `same`
    px (about one FWHM) are the star itself (a donut or an elongated star detected as two or more peaks); points or
    neighbors without a magnitude add nothing."""
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    oth = np.asarray(others, dtype=float).reshape(-1, 2)
    out = np.zeros(len(pts))
    if not len(pts) or not len(oth) or not (reach > 0):
        return out
    pm = np.asarray(point_mags, dtype=float)
    om = np.asarray(other_mags, dtype=float)
    finite_o = np.isfinite(oth).all(axis=1)
    if not finite_o.any():
        return out
    idx_map = np.where(finite_o)[0]
    from scipy.spatial import cKDTree
    tree = cKDTree(oth[finite_o])
    for i in range(len(pts)):
        if not (np.isfinite(pts[i]).all() and math.isfinite(pm[i])):
            continue
        near = idx_map[tree.query_ball_point(pts[i], r=float(reach))]
        if not len(near):
            continue
        d = np.hypot(oth[near, 0] - pts[i, 0], oth[near, 1] - pts[i, 1])
        m = om[near]
        use = (d >= same) & np.isfinite(m)
        if use.any():
            out[i] = float(np.sum(10.0 ** (-0.4 * (m[use] - pm[i])) * profile(d[use])))
    return out


def _header_float(header: dict, *keys: str) -> float | None:
    for key in keys:
        raw = header.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            continue
    return None


def _mag_variance(flux: float, variance: float) -> float:
    if flux <= 0:
        return 1.0
    return (1.085736 / flux) ** 2 * variance


# ---- 2.2.17 (item 8): photon noise in electrons ------------------------------------------------------------------
# Before 2.2.17 a star's photon variance was its net flux in image units, as if one image unit were one electron.
# SHOBS-P's image unit is not: the software binning and the superpixel debayer AVERAGE camera pixels (TG: 8 green
# pixels per final pixel at Bin 2), the flat divides by its value (green ~1.5 on an OSC flat normalized at the
# mosaic median), and the camera gives EGAIN e-/ADU (ASI2600 at gain 100: 0.243). The photon variance is now
# flux / k, with k = electrons per image unit = EGAIN / sum(w_j^2 / (b^2 f_j)) over the camera pixels j averaged
# into a final pixel (weights w_j of the debayer, b = software binning, f_j = master flat). The sky term stays the
# measured sky scatter, plus the error of the sky level itself (the CCD equation of Merline & Howell 1995).
# The old fixed 0.005 mag added to every point is gone: the real 60 s nights scatter LESS than 0.005 per point.
E_PER_ADU_RANGE = (0.01, 100.0)   # plausible camera gains in e-/ADU; anything else is not a gain
MEAS_CHECK = 1.5                 # 2.4.0 (#104): EGAIN vs the gain measured from the sky, either way, before a caution
# 2.4.0 fit-in F4 (m473, #79 item 8g; RESULTS-CHANGING for the error bars): when the gain MEASURED from the night's sky
# is over this many times off what EGAIN gives, either way, with its whole 16-84 % spread beyond the mark, the sky's
# gain is used for the error bars and EGAIN is not (between MEAS_CHECK and this, the caution of #104 stays and EGAIN is
# used). Too high a sky reading on a faint sky is not trusted downwards (SKY_CHECK_E), as in the caution.
MEAS_OVERRIDE = 2.0
SKY_CHECK_E = 100.0               # sky electrons per image pixel above which read noise cannot hide a gain mismatch
OLD_ERR_FLOOR = 0.005             # the fixed term of the pre-2.2.17 model (kept only for points measured with it)


def error_model_text(observations, name=None) -> str:
    """2.2.17 (item 8, review): a caution when a series mixes nights reduced before 2.2.17 (image units as electrons
    plus 0.005 mag: larger error bars on long exposures) with nights reduced after; '' when all nights share one."""
    by_night = {}
    for o in observations:
        by_night.setdefault(o.night, set()).add(int(getattr(o, "e_model", 0) or 0))
    old = [n for n, m in by_night.items() if m == {0}]
    if not old or len(old) == len(by_night):
        return ""
    label = name or (lambda n: str(n))
    shown = ", ".join(label(n) for n in old[:4]) + (" …" if len(old) > 4 else "")
    return (f"{len(old)} night{'s' if len(old) > 1 else ''} ({shown}) reduced by an older version of SHOBS-P keep the old, larger "
            "error bars (image units taken as electrons, plus 0.005 mag); run photometry on them again for error bars "
            "that match the other nights.")


def header_e_per_adu(header: dict | None) -> float | None:
    """2.2.17 (item 8): the camera gain in electrons per ADU from EGAIN (NINA, ASIAIR, SharpCap, MaxIm, ...), or None.
    GAIN is not read as e-/ADU: ZWO, QHY, NINA and ASIAIR write the gain SETTING there (100), Andor an index (1)."""
    v = _header_float(header or {}, "EGAIN")
    if v is None or not (E_PER_ADU_RANGE[0] <= v <= E_PER_ADU_RANGE[1]):
        return None
    return float(v)


ADU_STEPS = (2, 4, 8, 16, 32, 64)   # 2.4.0 (#142): 15- to 10-bit cameras whose values are scaled up to 16 bits


def adu_step(data, sample: int = 200_000) -> int:
    """2.4.0 (#142, as SHOBS-FLUX 1.3.0 frames.adu_step): the step between a raw frame's pixel values: 1 for a true
    16-bit camera, 4 for a 14-bit one, 16 for a 12-bit one whose values the driver scaled up to 16 bits. Read on a
    sample of the pixels; 1 when they are not whole numbers (already calibrated) or the step is not a power of two."""
    flat = np.asarray(data).ravel()
    if flat.size == 0:
        return 1
    vals = flat[::max(1, flat.size // sample)]
    vals = vals[np.isfinite(vals)]
    if vals.size == 0 or not np.all(np.abs(vals - np.round(vals)) < 1e-6):
        return 1
    u = np.unique(np.round(vals).astype(np.int64))
    if u.size < 8:
        return 1
    g = int(np.gcd.reduce(np.diff(u)))
    return g if g in ADU_STEPS else 1


def native_bits(step: int) -> int | None:
    """2.4.0 (#142): the camera's own bit depth for a file that steps by `step` (16 -> 12-bit, 4 -> 14-bit)."""
    return {1: 16, 2: 15, 4: 14, 8: 13, 16: 12, 32: 11, 64: 10}.get(int(step or 1))


def cfa_channels_identical(mosaic: np.ndarray, n_stars: int = 30, box: int = 4) -> dict:
    """2.4.0 fit-in F4 (m191): were a color camera's binned frames made by mixing the red, green and blue pixels?
    Then the four Bayer positions of the mosaic all hold the same mix: every star has the same "color" between
    them and the sky is equally bright in each. Measured on the brightest stars (sky-subtracted light in a small
    box, per Bayer position): "spread" = the robust scatter, over the stars, of the magnitude difference between
    the two diagonal positions (0,0) and (1,1) (red and blue on any Bayer pattern), and "sky" = the two positions'
    sky ratio. identical: True when spread < 0.03 mag and the sky ratio is within 2 % of 1 (real color data
    show 0.1 mag or more between stars); False when the channels differ; None when it cannot be told (fewer than
    8 usable stars). Returns {"identical", "spread", "sky", "n"}."""
    out = {"identical": None, "spread": float("nan"), "sky": float("nan"), "n": 0}
    m = np.asarray(mosaic, dtype=np.float32)
    if m.ndim != 2 or min(m.shape) < 64:
        return out
    h, w = (m.shape[0] // 2) * 2, (m.shape[1] // 2) * 2
    a, b = m[0:h:2, 0:w:2], m[1:h:2, 1:w:2]
    lum = a + b
    try:
        found = detect_sources(lum, max_sources=n_stars * 3, nsigma=12.0, min_sep=3.0 * box)
    except Exception:
        return out
    sky_a, sky_b = float(np.nanmedian(a)), float(np.nanmedian(b))
    top = float(np.nanpercentile(lum, 99.999))
    diffs = []
    for x, y in found:
        xi, yi = int(round(x)), int(round(y))
        if not (box <= xi < a.shape[1] - box and box <= yi < a.shape[0] - box):
            continue
        pa = a[yi - box:yi + box + 1, xi - box:xi + box + 1]
        pb = b[yi - box:yi + box + 1, xi - box:xi + box + 1]
        if float(np.nanmax(pa + pb)) >= 0.95 * top and len(found) > 2 * n_stars:
            continue   # the very brightest may be clipped
        fa, fb = float(np.nansum(pa - sky_a)), float(np.nansum(pb - sky_b))
        if fa > 0 and fb > 0:
            diffs.append(-2.5 * math.log10(fa / fb))
        if len(diffs) >= n_stars:
            break
    out["n"] = len(diffs)
    if sky_b:
        out["sky"] = sky_a / sky_b
    if len(diffs) < 8:
        return out
    out["spread"] = float(robust_sigma(np.array(diffs)))
    out["identical"] = bool(out["spread"] < 0.03 and math.isfinite(out["sky"]) and abs(out["sky"] - 1.0) < 0.02)
    return out


def debayer_weights(pattern: str, mode: str) -> dict:
    """2.2.17 (item 8): the weight of each 2x2 Bayer position (iy, ix) in one superpixel of debayer(pattern, mode);
    {(0, 0): 1.0} for a monochrome camera."""
    pattern = (pattern or "RGGB").upper()
    if pattern == MONO:
        return {(0, 0): 1.0}
    positions = {
        "RGGB": {(0, 0): "R", (0, 1): "G", (1, 0): "G", (1, 1): "B"},
        "BGGR": {(0, 0): "B", (0, 1): "G", (1, 0): "G", (1, 1): "R"},
        "GRBG": {(0, 0): "G", (0, 1): "R", (1, 0): "B", (1, 1): "G"},
        "GBRG": {(0, 0): "G", (0, 1): "B", (1, 0): "R", (1, 1): "G"},
    }.get(pattern)
    if positions is None:
        raise _bad_pattern(pattern)
    per_color = {"luminance": {"R": 0.299, "G": 0.587 / 2, "B": 0.114}, "green": {"R": 0.0, "G": 0.5, "B": 0.0},
                 "red": {"R": 1.0, "G": 0.0, "B": 0.0}, "blue": {"R": 0.0, "G": 0.0, "B": 1.0}}
    w = per_color.get(mode, per_color["luminance"])
    return {pos: w[color] for pos, color in positions.items() if w[color] > 0}


def electrons_per_unit(e_per_adu: float, binning: int, pattern: str, mode: str, flat: np.ndarray | None = None):
    """2.2.17 (item 8): electrons per unit of the measured (binned, calibrated, debayered) image: a number, or with a
    master flat a map the shape of the debayered image (the flat changes it across the field and per color).

    A final pixel is sum_j w_j * raw_j / f_j over camera pixels j (b x b binning averages, then the superpixel
    weights w_j), so its photon variance in image units is value * sum_j (w_j^2 / (b^2 f_j)) / EGAIN when the colors
    carry similar signal. k = EGAIN / that sum. Mono, Bin 1, no flat: k = EGAIN. TG at Bin 2: 8 * EGAIN * f_green.
    e_per_adu is the gain of the STORED values. 2.3.0 (#53): with camera binning (XBINNING > 1) EGAIN is the native
    pixel's gain; a camera that averages its binned pixels (ZWO RAW16) stores cam_bin^2 x EGAIN electrons per ADU.
    photon_noise_setup works that out (from the sky's noise) and scales the result; the sky cross-check there also
    catches 12/14-bit data scaled to 16 bits."""
    b = max(int(binning or 1), 1)
    weights = debayer_weights(pattern, mode)
    if flat is None:
        q = sum(w * w for w in weights.values()) / (b * b)
        return float(e_per_adu) / q
    flat = np.asarray(flat, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = np.where(np.isfinite(flat) & (flat > 0), 1.0 / flat, np.nan)
    if (pattern or "").upper() == MONO:
        q = inv / (b * b)
    else:
        h, w = inv.shape[0] // 2 * 2, inv.shape[1] // 2 * 2
        q = np.zeros((h // 2, w // 2))
        for (iy, ix), wt in weights.items():
            q = q + (wt * wt) * inv[iy:h:2, ix:w:2]
        q = q / (b * b)
    fill = np.nanmedian(q) if np.isfinite(q).any() else sum(x * x for x in weights.values()) / (b * b)
    q = np.where(np.isfinite(q) & (q > 0), q, fill)
    return (float(e_per_adu) / q).astype(np.float32)


def electrons_at(electrons, x: float, y: float, radius: float) -> float:
    """2.2.17 (item 8): electrons per image unit at a star (the mean of the map over the aperture's box)."""
    if electrons is None:
        return float("nan")
    if np.ndim(electrons) == 0:
        return float(electrons)
    h, w = electrons.shape
    r = max(int(math.ceil(radius)), 1)
    x0, x1 = max(0, int(round(x)) - r), min(w, int(round(x)) + r + 1)
    y0, y1 = max(0, int(round(y)) - r), min(h, int(round(y)) + r + 1)
    if x1 <= x0 or y1 <= y0:
        return float(np.nanmedian(electrons))
    return float(np.nanmean(electrons[y0:y1, x0:x1]))


def star_variance(measured: dict, electrons, radius: float, sky_inner: float, sky_outer: float) -> float:
    """2.2.17 (item 8): a star's flux variance in image units squared: photon noise flux / k (k electrons per unit
    at the star) plus the sky, n_pix * sky_sd^2 * (1 + n_pix / n_sky) (Merline & Howell 1995: the second part is the
    error of the sky level taken from n_sky annulus pixels). The sky level is a median, whose variance is pi/2 times
    a mean's, so n_sky counts 2/pi of the annulus pixels. electrons None: the pre-2.2.17 variance as measured."""
    if electrons is None:
        return float(measured["variance"])
    k = electrons_at(electrons, measured.get("x", 0.0), measured.get("y", 0.0), radius)
    if not (math.isfinite(k) and k > 0):
        return float(measured["variance"])
    n_pix = float(measured.get("n") or math.pi * radius ** 2)
    n_sky = max(2.0 * (sky_outer ** 2 - sky_inner ** 2), 1.0)   # pi (r_out^2 - r_in^2) x 2/pi (median)
    sd = float(measured.get("sky_std") or 0.0)
    return max(float(measured["flux"]), 0.0) / k + n_pix * sd * sd * (1.0 + n_pix / n_sky)


def sky_electrons_estimate(img: np.ndarray, stars, radius: float, sky_inner: float, sky_outer: float,
                           with_level: bool = False):
    """2.2.17 (item 8): electrons per image unit from the sky itself, sky level / sky variance (a Poisson sky has
    variance = level in electrons), the median over the given stars' annuli. Read noise, dark noise and faint stars
    only add variance, so this is a LOWER limit on k (photon error bars from it are on the large side). Only valid
    on a frame with the bias taken out (sky level = sky signal). NaN when it cannot be measured."""
    vals, levels = [], []
    for s in stars:
        try:
            m = measure_aperture(img, s.x, s.y, radius, sky_inner, sky_outer)
        except Exception:
            continue
        sd, sky = float(m.get("sky_std") or 0.0), float(m.get("sky") or 0.0)
        if sd > 0 and sky > 0 and math.isfinite(sd * sky):
            vals.append(sky / (sd * sd))
            levels.append(sky)
    k = float(np.median(vals)) if vals else float("nan")
    if with_level:   # 2.2.17 (review): also the sky level, for the EGAIN cross-check
        return k, (float(np.median(levels)) if levels else float("nan"))
    return k


def _sky_meas_brief(meas: dict | None) -> dict | None:
    """2.4.0 (#104): what the night's records keep of a sky-gain measurement (plain numbers, JSON-safe)."""
    if not meas or not meas.get("ok"):
        return None

    def f(v, nd=4):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return float(f"{x:.{nd}g}") if math.isfinite(x) else None
    p = meas.get("ptc") or {}
    return {"k": f(meas.get("k")), "k_lo": f(meas.get("k_lo")), "k_hi": f(meas.get("k_hi")),
            "k_err": f(meas.get("k_err"), 2), "dropped": int(meas.get("dropped_structure") or 0), "basis": meas.get("basis") or "",
            "stack_n": int(meas.get("stack_n") or 0),
            "pairs": int(meas.get("n_pairs") or 0), "floor": f(meas.get("floor_var")),
            "floor_source": meas.get("floor_source") or "", "rn_e": f(meas.get("rn_e")),
            "ptc_g": f(p.get("g")) if p.get("ok") else None, "ptc_g_err": f(p.get("g_err"), 2) if p.get("ok") else None}


def measured_electrons(k: float, binning: int, pattern: str, mode: str, flat=None):
    """Fable review P1b-1: the gain the night's sky measured (k electrons per image unit in the central window
    sky_gain reads) as a map that follows the flat, as EGAIN and the remembered gain do: the stored values' gain is
    k / the median of electrons_per_unit(1) over that same window, then the map is built from it. No flat: k."""
    if flat is None:
        return float(k)
    try:
        import sky_gain as _sg
        unit = electrons_per_unit(1.0, binning, pattern, mode, flat)
        if not np.ndim(unit):
            return float(k)
        y0, y1, x0, x1 = _sg.window(unit.shape, _sg.WINDOW_PX, 1)
        u = float(np.nanmedian(unit[y0:y1, x0:x1]))
        if not (math.isfinite(u) and u > 0):
            return float(k)
        return electrons_per_unit(float(k) / u, binning, pattern, mode, flat)
    except Exception:
        return float(k)


def photon_noise_setup(header: dict | None, binning: int, pattern: str, mode: str, flat=None,
                       bias_removed: bool = True, precalibrated: bool = False, sky_k: float = float("nan"),
                       sky_level: float = float("nan"), sky_meas: dict | None = None,
                       remembered: dict | None = None, flux_gain: dict | None = None,
                       adu_step: int = 1) -> dict:
    """2.2.17 (item 8): how the photon noise is converted to electrons for a run. Returns {"electrons": number or map,
    "e_per_adu": EGAIN or None, "source": "EGAIN" / "sky" / "assumed", "note": the log line(s), "warning": '' or a
    caution, "k_median", "sky_k"}.
    1. EGAIN in the header (not for pre-calibrated frames, whose values may have been rescaled by other software).
    2. Else the sky's own level / variance (sky_k, measured on the run's reference frame), a lower limit on k when
       the bias is out of the frame and no pedestal was added.
    3. Else 1 e-/ADU, with the averaging and flat still counted.
    Review: with EGAIN the sky estimate is a cross-check. sky_k is a lower limit, so sky_k > 2 k says EGAIN is too
    small for the stored values or the frames carry a pedestal; sky_k < k / 2 on a bright sky (over SKY_CHECK_E
    electrons per pixel, where read noise cannot explain it) says EGAIN is too large for the stored values (12/14-bit
    data scaled to 16 bits with EGAIN per native ADU, or a software-summed binned frame).
    2.4.0 (#104): sky_meas = sky_gain.measure_night's result (the gain MEASURED from the night's sky: background model,
    source mask, neighboring-frame differences, read noise from the darks; idea by Mike Fitzgerald). When it is ok it
    takes the place of sky_k everywhere: as the gain without EGAIN, in the camera-binning choice, and in the EGAIN
    cross-check, which then compares with a measurement and is tighter (1.5x either way, beyond the measurement's own
    16-84 % spread, instead of 2x up / 0.5x down). Without it, sky_k (the single-frame lower limit) is used as before
    and the words say it is a lower limit. The result's "sky_method" is "measured" or "lower limit".
    2.4.0 fit-in F4 (#79 item 8g): remembered = sky_gain.recall(header), the gain the sky measured on earlier nights
    with this camera ({"e_per_adu", "nights", "last"}). Without EGAIN and without a measurement tonight it is used
    in place of the one-frame lower limit and of the assumed 1 e-/ADU ("sky_method" "remembered"). m473: with EGAIN,
    a measurement over MEAS_OVERRIDE (2x) off it takes EGAIN's place ("egain_ignored" = the header's value).
    2.4.0 Fable review D12 / W-14 (John 6 Dec: after tonight's sky): flux_gain = {"e_per_adu", "camera_id", "source"},
    the gain a SHOBS-FLUX camera profile measured on the bench for this camera, gain setting, offset and binning.
    Without EGAIN and without a measurement tonight it is used before the remembered sky gain, the one-frame lower
    limit and the assumed 1 e-/ADU ("source" "FLUX"). Not for pre-calibrated frames (their values may be rescaled).
    Order: EGAIN, tonight's sky, SHOBS-FLUX, remembered sky gain, one-frame lower limit, 1 e-/ADU.
    2.4.0 (#142): adu_step = the raw frames' step between values (adu_step()). EGAIN is per the camera's OWN ADU
    (drivers write the sensor's gain), so a 12- or 14-bit camera whose values were scaled up by 16 or 4 has EGAIN / step
    electrons per stored ADU: EGAIN is divided by the step ("e_per_adu" is then per stored ADU, "e_per_adu_header"
    the header's own value, "adu_step" the step). Before 2.4.0 EGAIN was used as is: photon-noise error bars 4x
    (12-bit) or 2x (14-bit) too small. The SHOBS-FLUX bench gain and the sky's gain are per stored ADU already."""
    b = max(int(binning or 1), 1)
    try:
        step = int(adu_step) if adu_step and int(adu_step) in ADU_STEPS else 1
    except (TypeError, ValueError):
        step = 1
    meas = sky_meas if (sky_meas and sky_meas.get("ok") and bias_removed
                        and math.isfinite(float(sky_meas.get("k", float("nan")))) and sky_meas["k"] > 0) else None
    sky_ll = sky_k
    if meas is not None:
        sky_k = float(meas["k"])
    method = "measured" if meas is not None else "lower limit"
    try:
        import sky_gain as _sg
    except Exception:   # never stops a run
        _sg = None
    meas_words = (_sg.summary(meas) if (_sg and meas) else "")
    # 2.4.0 (Fable review nit): a measured gain whose whole range is under the one-frame lower limit should not happen
    ll_note = ""
    if meas is not None and math.isfinite(sky_ll) and sky_ll > 0:
        try:
            k_hi = float(meas.get("k_hi", sky_k))
        except (TypeError, ValueError):
            k_hi = sky_k
        # Fable review P1b-2: the one-frame figure is taken in the marked stars' sky rings (a few hundred pixels
        # each, so ~7 % sampling error) at the stars' places on the flat; the measurement over the central window.
        # They are compared with that allowance: 15 % for the sampling and the flat's own spread across the field.
        tol = 1.15
        if flat is not None:
            try:
                unit = electrons_per_unit(1.0, b, pattern, mode, flat)
                if np.ndim(unit):
                    import sky_gain as _sg2
                    y0, y1, x0, x1 = _sg2.window(unit.shape, _sg2.WINDOW_PX, 1)
                    mid = float(np.nanmedian(unit[y0:y1, x0:x1]))
                    hi95 = float(np.nanpercentile(unit, 95))
                    if mid > 0 and math.isfinite(hi95):
                        tol *= max(1.0, hi95 / mid)
            except Exception:
                pass
        if math.isfinite(k_hi) and k_hi * tol < sky_ll:
            ll_note = (f" Note: this is under the one-frame lower limit ({sky_ll:.3g}), which should not happen; the "
                       "frames may change from one to the next by more than the sky's noise (thin clouds, a moving "
                       "gradient, poor tracking).")
            ll_note += (" This check is then less certain." if (header_e_per_adu(header) is not None
                                                                and not precalibrated)
                        else " The error bars are then on the safe (large) side.")
    ptc_words = (_sg.ptc_words(meas) if (_sg and meas) else "")
    extra = {"sky_method": method if math.isfinite(sky_k) and sky_k > 0 else "",
             "sky_meas": _sky_meas_brief(meas), "sky_k_lower_limit": sky_ll}
    pedestal = _header_float(header or {}, "PEDESTAL")
    ped_note = (f" The header gives a pedestal ({pedestal:g}): if it is still in the values, the sky estimate is too "
                "high and these error bars may be too small." if pedestal else
                (" If the other software added a pedestal, the sky estimate is too high and the error bars may be too "
                 "small." if precalibrated else ""))
    # 2.4.0 (#158): an LCO reduced frame says its own units (GAIN 1: it counts in electrons)
    gain = None if precalibrated and not lco_header.is_lco(header) else header_e_per_adu(header)
    egain_header = gain
    if gain is not None and step > 1:   # 2.4.0 (#142): per the camera's own ADU -> per stored ADU
        gain = gain / step
    eg = ("EGAIN" if gain is None else f"EGAIN {gain:.3g} e-/ADU" if step == 1 else
          f"EGAIN ({egain_header:.3g} per the camera's own ADU, so {gain:.3g} e-/ADU per stored ADU)")
    if gain is not None:
        k = electrons_per_unit(gain, b, pattern, mode, flat)
        at = float(np.nanmedian(k)) if np.ndim(k) else float(k)
        # 2.3.0 (#53): camera binning. EGAIN is the camera's gain for its native pixels (NINA writes the driver's
        # value, the same at every binning). A camera that SUMS its binned pixels (CCD charge binning) keeps that
        # many electrons per stored ADU; one that AVERAGES them (ZWO's RAW16 binning) stores ADU worth cam_bin^2 times
        # as many electrons. Before 2.3.0 EGAIN was always used as is, so averaged bin-3 frames (Matthew's ASI2600MM)
        # counted 9x too few electrons and the photon error bars came out ~2x the real scatter. The sky's own noise
        # (a lower limit on the electrons per unit) tells the two apart: above the geometric middle of the two
        # candidates (cam_bin x the summed value) the camera averaged, and EGAIN x cam_bin^2 is used.
        cam_bin = camera_binning("", header or {})[0] if header else 1
        cam_note = ""
        binned = ""
        if cam_bin > 1:
            avg_at = at * cam_bin * cam_bin
            if bias_removed and math.isfinite(sky_k) and sky_k > cam_bin * at:
                k = k * float(cam_bin * cam_bin)
                at = avg_at
                binned = "averaged"
                cam_note = (f" The camera binned {cam_bin}x{cam_bin} and averaged the binned pixels (the sky's noise "
                            f"says so), so each stored ADU holds {cam_bin * cam_bin} x EGAIN electrons: about "
                            f"{at:.3g} electrons per image unit.")
            elif bias_removed and math.isfinite(sky_k) and sky_k > 0:
                binned = "summed"
                cam_note = (f" The camera binned {cam_bin}x{cam_bin} and summed the binned pixels (the sky's noise "
                            "says so): EGAIN is used as it is.")
            else:
                binned = "unknown"
                cam_note = (f" The camera binned {cam_bin}x{cam_bin}; with no sky estimate SHOBS-P cannot tell whether "
                            f"it summed (EGAIN as it is, used) or averaged ({cam_bin * cam_bin} x EGAIN) the binned "
                            "pixels. If the Transit fit's reduced chi-square is well under 1, the camera averaged.")
        step_words = ("" if step == 1 else
                      f" The frames step by {step} ADU ({native_bits(step)}-bit camera scaled to 16 bits), so the "
                      f"header EGAIN {egain_header:.3g} (per the camera's own ADU) is divided by {step}.")
        note = (f"Photon noise: camera gain {gain:.3g} e-/ADU (EGAIN) = about "
                f"{(at / (cam_bin * cam_bin) if binned == 'averaged' else at):.3g} electrons per image unit "
                f"after Bin {b}" + ("" if (pattern or "").upper() == MONO else ", the superpixel")
                + (" and the flat" if flat is not None else "") + "." + step_words + cam_note)
        stored_gain = gain * cam_bin * cam_bin if binned == "averaged" else gain
        warning = ""
        if meas is not None:
            # 2.4.0 fit-in F4 (m473): over 2x off, measured: the sky's gain is used, EGAIN is not
            lo_, hi_ = float(meas.get("k_lo", sky_k)), float(meas.get("k_hi", sky_k))
            sky_e_ = sky_level * at if math.isfinite(sky_level) else float("nan")
            too_small = sky_k > MEAS_OVERRIDE * at and lo_ > MEAS_OVERRIDE * at
            too_large = (sky_k < at / MEAS_OVERRIDE and hi_ < at / MEAS_OVERRIDE and math.isfinite(sky_e_)
                         and sky_e_ > SKY_CHECK_E)
            if too_small or too_large:
                why_ = ("EGAIN may be too small for the stored values, or the frames carry a pedestal"
                        if too_small else
                        "EGAIN may be per native ADU of 12/14-bit data stored as 16-bit, or for unsummed binning")
                return {"electrons": measured_electrons(sky_k, b, pattern, mode, flat), "e_per_adu": None,
                        "source": "sky", "k_median": float(sky_k),
                        "sky_k": sky_k, "warning": "", **extra, "egain_ignored": float(egain_header), "adu_step": step,
                        "camera_bin": cam_bin, "camera_bin_mode": binned,
                        "note": f"Photon noise: the header gives {eg} (about {at:.3g} electrons "
                                f"per image unit), but the night's sky measures {sky_k:.3g} ({sky_k / at:.2f} x "
                                f"that; {meas_words}). That is over {MEAS_OVERRIDE:g}x off, so the sky's gain is "
                                f"used for the error bars and EGAIN is not ({why_})." + ll_note}
            # 2.4.0 (#104): a measurement, so the check is tighter (see the docstring)
            note += (f" The night's sky measures {sky_k:.3g} electrons per image unit ({sky_k / at:.2f} x that; "
                     f"from {meas['n_pairs']} frame pairs).") + ll_note
            lo, hi = float(meas.get("k_lo", sky_k)), float(meas.get("k_hi", sky_k))
            sky_e = sky_level * at if math.isfinite(sky_level) else float("nan")
            if sky_k > MEAS_CHECK * at and lo > MEAS_CHECK * at:
                warning = (f"The night's sky measures {sky_k:.3g} electrons per image unit, {sky_k / at:.1f} x what "
                           f"{eg} gives ({at:.3g}): EGAIN may be too small for the stored values, "
                           "or the frames carry a pedestal. Error bars may be too large.")
            elif (sky_k < at / MEAS_CHECK and hi < at / MEAS_CHECK and math.isfinite(sky_e)
                  and sky_e > SKY_CHECK_E):
                warning = (f"The night's sky measures {sky_k:.3g} electrons per image unit, {sky_k / at:.2f} x what "
                           f"{eg} gives ({at:.3g}): EGAIN may be per native ADU of 12/14-bit "
                           "data stored as 16-bit, or for unsummed binning. Error bars may be too small; check the "
                           "Transit fit's reduced chi-square.")
        elif bias_removed and math.isfinite(sky_k) and sky_k > 0:
            note += f" The sky's own noise gives {sky_k:.3g} (a lower limit)."
            sky_e = sky_level * at if math.isfinite(sky_level) else float("nan")
            if sky_k > 2.0 * at:
                warning = (f"The sky's noise says at least {sky_k:.3g} electrons per image unit, over twice what "
                           f"{eg} gives ({at:.3g}): EGAIN may be too small for the stored values, "
                           "or the frames carry a pedestal. Error bars may be too large.")
            elif sky_k < 0.5 * at and math.isfinite(sky_e) and sky_e > SKY_CHECK_E:
                warning = (f"The sky's noise says about {sky_k:.3g} electrons per image unit, under half what "
                           f"{eg} gives ({at:.3g}), on a sky too bright for read noise to explain: "
                           "EGAIN may be per native ADU of 12/14-bit data stored as 16-bit, or for unsummed binning. "
                           "Error bars may be too small; check the Transit fit's reduced chi-square.")
        return {"electrons": k, "e_per_adu": gain, "source": "EGAIN", "note": note, "k_median": at,
                "adu_step": step, "e_per_adu_header": egain_header,   # 2.4.0 (#142)
                "sky_k": sky_k, "warning": warning,
                # 2.3.0 (#53): the camera's binning, how it combined the binned pixels, and the e-/ADU of the stored
                # values that was used (EGAIN x cam_bin^2 when averaged)
                "camera_bin": cam_bin, "camera_bin_mode": binned, "e_per_stored_adu": stored_gain, **extra}
    why = ("the frames are pre-calibrated (their values may not be camera ADU)" if precalibrated
           else "the headers give no EGAIN (camera gain in e-/ADU)")
    if meas is not None:
        # 2.4.0 (#104): measured from the night's sky (Mike Fitzgerald's background model and source mask)
        return {"electrons": measured_electrons(sky_k, b, pattern, mode, flat), "e_per_adu": None, "source": "sky",
                "k_median": float(sky_k), "sky_k": sky_k, "warning": "", **extra,
                "note": f"Photon noise: {why}, so the gain is measured from the night's sky: {meas_words}. Method: "
                        f"{_sg.METHOD_WORDS if _sg else 'background model and source mask'}."
                        + (f" {ptc_words}" if ptc_words else "") + ll_note + ped_note}
    # Fable review D12: the SHOBS-FLUX camera profile's bench gain, before the remembered sky gain
    fx = flux_gain if (flux_gain and not precalibrated) else None
    try:
        fx_g = float(fx["e_per_adu"]) if fx else float("nan")
    except (KeyError, TypeError, ValueError):
        fx_g = float("nan")
    if fx is not None and math.isfinite(fx_g) and fx_g > 0:
        k = electrons_per_unit(fx_g, b, pattern, mode, flat)
        at = float(np.nanmedian(k)) if np.ndim(k) else float(k)
        why_not = str((sky_meas or {}).get("why") or "")
        return {"electrons": k, "e_per_adu": fx_g, "source": "FLUX", "k_median": at, "sky_k": sky_k, "warning": "",
                **extra, "flux_profile": str(fx.get("camera_id") or ""),
                "note": f"Photon noise: {why}"
                        + (f", and tonight's sky could not measure the gain ({why_not})" if why_not else
                           ", and tonight's sky could not measure the gain")
                        + f", so the SHOBS-FLUX camera profile's gain is used: {fx_g:.3g} e-/ADU (about {at:.3g} "
                          f"electrons per image unit; profile {fx.get('camera_id') or 'for this camera'}"
                        + (f", {fx['source']}" if fx.get("source") else "") + ")." + ped_note}
    # 2.4.0 fit-in F4 (#79 item 8g): the gain the sky measured on earlier nights with this camera, before the
    # one-frame lower limit and the assumed 1 e-/ADU (not for pre-calibrated frames: their values may be rescaled)
    rem = remembered if (remembered and not precalibrated) else None
    try:
        rem_g = float(rem["e_per_adu"]) if rem else float("nan")
    except (KeyError, TypeError, ValueError):
        rem_g = float("nan")
    if rem is not None and math.isfinite(rem_g) and rem_g > 0:
        k = electrons_per_unit(rem_g, b, pattern, mode, flat)
        at = float(np.nanmedian(k)) if np.ndim(k) else float(k)
        why_not = str((sky_meas or {}).get("why") or "")
        nn = int(rem.get("nights") or 1)
        return {"electrons": k, "e_per_adu": None, "source": "sky", "k_median": at, "sky_k": sky_k, "warning": "",
                **dict(extra, sky_method="remembered"),
                "remembered": {"e_per_adu": rem_g, "nights": nn, "last": str(rem.get("last") or "")},
                "note": f"Photon noise: {why}"
                        + (f", and tonight's sky could not measure the gain ({why_not})" if why_not else
                           ", and tonight's sky could not measure the gain")
                        + f", so the gain the sky measured with this camera before is used: {rem_g:.3g} e-/ADU "
                          f"(about {at:.3g} electrons per image unit; "
                        + (f"the median of {nn} nights, the last {rem.get('last')}" if nn > 1 and rem.get("last")
                           else f"measured on {rem.get('last')}" if rem.get("last") else "from an earlier night")
                        + "). It comes from the nights reduced before this one, so a rerun after other nights of this "
                          "camera are reduced can give slightly different error bars." + ped_note}
    if bias_removed and math.isfinite(sky_k) and sky_k > 0:
        why_not = str((sky_meas or {}).get("why") or "")
        safe = ("a lower limit: error bars on the safe side" if not (precalibrated or pedestal)
                else "a lower limit unless a pedestal is in the values")
        return {"electrons": float(sky_k), "e_per_adu": None, "source": "sky", "k_median": float(sky_k),
                "sky_k": sky_k, "warning": "", **extra,
                "note": f"Photon noise: {why}, so the gain comes from the sky's own noise on one frame ({sky_k:.3g} "
                        f"electrons per image unit, {safe})."
                        + (f" It could not be measured from the night's sky: {why_not}." if why_not else "")
                        + ped_note}
    k = electrons_per_unit(1.0, b, pattern, mode, flat)
    at = float(np.nanmedian(k)) if np.ndim(k) else float(k)
    return {"electrons": k, "e_per_adu": None, "source": "assumed", "k_median": at, "sky_k": sky_k, "warning": "",
            **extra, "note": f"Photon noise: {why}, so 1 e-/ADU is assumed. Error bars scale as 1/sqrt(true gain); "
                    "the Transit fit's reduced chi-square shows whether they fit the scatter."}


def photon_noise_short(setup: dict, binning: int = 1, pattern: str = "") -> str:
    """2.4.0 (#155): photon_noise_setup's outcome in one short line, for the status strip (the note goes to the Log)."""
    s = setup or {}
    src, k, g = s.get("source"), s.get("k_median"), s.get("e_per_adu")

    def num(v):
        return isinstance(v, (int, float)) and math.isfinite(v) and v > 0
    per_adu = int(binning or 1) == 1 and (pattern or "").upper() == MONO
    unit = "e-/ADU" if per_adu else "electrons per image unit"
    if src == "EGAIN" and num(g):
        return f"Camera gain from the header: {g:.3g} e-/ADU."
    if src == "FLUX" and num(g):
        return f"Camera gain from the SHOBS-FLUX camera profile: {g:.3g} e-/ADU."
    if src == "sky" and num(k):
        rem = (s.get("remembered") or {}).get("e_per_adu")
        if num(rem):
            return f"Camera gain as measured from the sky on earlier nights: {rem:.3g} e-/ADU."
        if s.get("sky_method") == "measured":
            return f"Camera gain measured from the sky: {k:.3g} {unit}."
        return f"Camera gain from the sky's noise, a lower limit: {k:.3g} {unit}."
    if src == "assumed":
        return "Camera gain not known: 1 e-/ADU assumed."
    return ""


def reduce_frame(
    img: np.ndarray,
    header: dict,
    target: Star,
    comps: list[Star],
    check: Star | None,
    radius: float,
    sky_inner: float,
    sky_outer: float,
    lat: float | None = None,
    lon: float | None = None,
    ra_hours: float | None = None,
    dec_deg: float | None = None,
    sat_limit: float = 60000,
    aligned: bool = True,
    electrons=None,
    donut=None,
) -> Obs:
    """One calibrated, debayered frame -> one differential magnitude.

    With more than one comparison star this is a simple ensemble: the mean instrumental
    magnitude of the comps against the mean of their catalog magnitudes.
    2.2.17 (item 8): electrons = electrons per image unit (a number or a map, see photon_noise_setup) for the photon
    noise; None keeps the measured "variance" (flux in image units as electrons, the pre-2.2.17 model).
    2.2.19 (#30): donut = the run's defocus decision (field_defocus on the reference frame: the dict, or True/False),
    so every frame centers the same way; None asks field_defocus about this frame. obs.cen records each star's centering (see Obs.cen).
    """
    exp = header_exptime(header)
    jd = mid_jd(header)
    if not comps:
        raise ValueError(NO_COMP_TEXT)   # 2.4.0 fit-in F3 (x149, x203): the page's words
    for comp in comps:
        if comp.catalog_mag is None or not math.isfinite(comp.catalog_mag):
            raise ValueError(no_catalog_mag_text(comp.name))

    if donut is not None:
        # 2.2.19 (#30): the run's decision holds for this frame (recenter asks field_defocus, which reads the cache)
        seed_field_defocus(img, donut)
    cen = {"c": []}

    def _cen(sx, sy, ux, uy, mx, my, refused):
        # 2.2.19 (#30): how far the centring moved the star, and how far the measured spot is from its light
        try:
            lc = light_centroid(img, mx, my, radius, sky_inner, sky_outer)
            off = math.hypot(lc["x"] - mx, lc["y"] - my) if lc["ok"] else float("nan")
        except Exception:
            off = float("nan")
        return {"dx": float(ux - sx), "dy": float(uy - sy), "refused": bool(refused), "lc": float(off)}

    tx, ty, shift = recenter(img, target.x, target.y, radius)
    drifted = shift > radius
    # 2.2.8: frames are aligned to well under a pixel, so a big jump means the centring found another star: measure
    # at the aligned position instead.
    jump_limit = recenter_jump_limit(radius) if aligned else float("inf")   # unaligned frames follow drift by centring
    use_x, use_y = (target.x, target.y) if shift > jump_limit else (tx, ty)
    cen["t"] = _cen(target.x, target.y, tx, ty, use_x, use_y, shift > jump_limit)
    var = measure_aperture(img, use_x, use_y, radius, sky_inner, sky_outer)
    # 2.4.0 (#139, Fable P240-2): the night's defocus decision picks how the shape is measured (fit or moments)
    if isinstance(donut, dict):
        is_donut = bool(donut.get("donut"))
    elif donut is not None:
        is_donut = bool(donut)
    else:
        try:
            is_donut = bool(field_defocus(img).get("donut"))
        except Exception:
            is_donut = False
    fwhm, elong, peak = shape_metrics(img, use_x, use_y, radius, var["sky"], donut=is_donut, max_window=sky_inner)

    comp_inst = []
    comp_pos = []
    comp_fluxes = []
    comp_mag_var = []
    comp_peak = float("-inf")
    comp_drop = {}   # 2.3.0 (#50): {name: reason} for the comps left out of this frame
    dead_comps = []  # 2.4.0 (Fable P1c-4): dead pixels filled in each comp's aperture
    chk_dead = 0
    nan = float("nan")
    for comp in comps:
        cx, cy, c_shift = recenter(img, comp.x, comp.y, radius)
        ux, uy = cx, cy
        if c_shift > jump_limit:
            cx, cy = comp.x, comp.y
        cen["c"].append(_cen(comp.x, comp.y, ux, uy, cx, cy, c_shift > jump_limit))
        comp_pos.append([round(float(cx), 2), round(float(cy), 2)])
        # 2.3.0 (#50): a comp off the edge (or clipped, or with no flux) is left out of this frame only; the frame is
        # measured with the other comps (before, the whole frame was thrown away: TrES-3 b lost 64 of 206 frames).
        why = aperture_clip_reason(img.shape, cx, cy, radius, sky_inner, sky_outer)
        if not why and sky_ring_past_edge(img.shape, cx, cy, sky_outer):
            # 2.4.0 cleanup (#119, the one edge rule): a comp with part of its sky ring off the frame is a partial
            # sky; it is not measured here, so the night's one comp set leaves it out of the whole night
            why = RING_PAST_EDGE
        measured = None
        if not why:
            try:
                measured = measure_aperture(img, cx, cy, radius, sky_inner, sky_outer)
            except ValueError:
                why = "aperture or sky ring falls outside the frame"
        dead_comps.append(int(measured.get("dead_filled", 0)) if measured else 0)
        if not why and not (math.isfinite(measured["flux"]) and measured["flux"] > 0):
            why = "no flux above sky in this frame"
        if why:
            comp_drop[comp.name] = why
            comp_inst.append(nan)
            comp_mag_var.append(nan)
            cen["c"][-1] = None   # not measured: no centring record (the jitter note skips it)
            continue
        comp_inst.append(inst_mag(measured["flux"], exp))
        comp_fluxes.append(measured["flux"])
        # 2.2.17 (item 8): photon noise in electrons
        comp_mag_var.append(_mag_variance(measured["flux"], star_variance(measured, electrons, radius, sky_inner,
                                                                          sky_outer)))
        cpeak = aperture_peak(img, cx, cy, radius)   # 2.4.0 (#139): a comp needs only its peak
        if math.isfinite(cpeak):
            comp_peak = max(comp_peak, cpeak)
    kept = [k for k, comp in enumerate(comps) if comp.name not in comp_drop]
    if not kept:
        raise CompsLostError("every comp was lost in this frame (" + "; ".join(f"{n}: {r}" for n, r in comp_drop.items())
                             + ")", comp_drop)
    # The comps present in this frame. 2.3.0 (#50): when one is missing, the run re-derives the frame from the
    # comps present on the night's scale (recompute_with_comps / night_ensemble), so the light curve has no step.
    # step 6c (item b): order-free sums (omean), so the same comps in other boxes give the same bits and the
    # seeded MCMC the same answer (MOBS WASP-50 b 23-24 Oct: comps 2 and 4 swapped moved Tc 3.8 s)
    c_inst = omean([comp_inst[k] for k in kept])
    c_cat = omean([comps[k].catalog_mag for k in kept])
    # Error of a mean of n independent comp magnitudes.
    c_var = math.fsum(float(comp_mag_var[k]) for k in kept) / len(kept) ** 2

    chk = None
    k_pos = None
    check_lost = ""
    if check is not None:
        kx, ky, k_shift = recenter(img, check.x, check.y, radius)
        ux, uy = kx, ky
        if k_shift > jump_limit:
            kx, ky = check.x, check.y
        cen["k"] = _cen(check.x, check.y, ux, uy, kx, ky, k_shift > jump_limit)
        k_pos = [round(float(kx), 2), round(float(ky), 2)]
        # 2.3.0 (#50): the check star off the edge: no check value for this frame; the frame is kept.
        check_lost = aperture_clip_reason(img.shape, kx, ky, radius, sky_inner, sky_outer)
        if not check_lost and sky_ring_past_edge(img.shape, kx, ky, sky_outer):
            # 2.4.0 (Fable P1c, seen in passing): the check star follows the one edge rule too (the Stars panel
            # already judged it by that rule); a cut sky ring reads it wrong. That frame has no check value.
            check_lost = RING_PAST_EDGE
        if not check_lost:
            try:
                chk = measure_aperture(img, kx, ky, radius, sky_inner, sky_outer)
                chk_dead = int(chk.get("dead_filled", 0))
            except ValueError:
                check_lost = "aperture or sky ring falls outside the frame"

    v_inst = inst_mag(var["flux"], exp)
    mag = c_cat + (v_inst - c_inst)
    # 2.2.17 (item 8): photon noise in electrons; no fixed 0.005 mag floor (the real scatter is below it on 60 s nights).
    # electrons None (no gain worked out) keeps the whole pre-2.2.17 model, floor included, marked e_model 0.
    t_var = _mag_variance(var["flux"], star_variance(var, electrons, radius, sky_inner, sky_outer))
    merr = math.sqrt(t_var + c_var + (OLD_ERR_FLOOR ** 2 if electrons is None else 0.0))

    kmag = inst_mag(chk["flux"], exp) if chk is not None else None
    if kmag is not None and not math.isfinite(kmag):
        kmag = None
        check_lost = check_lost or "no flux above sky in this frame"
    check_std = None
    if kmag is not None and check is not None and check.catalog_mag is not None and math.isfinite(check.catalog_mag):
        check_std = c_cat + (kmag - c_inst)

    if ra_hours is None:
        ra_hours = _header_float(header, "RA_HRS")
        if ra_hours is None:
            ra_deg = _header_float(header, "OBJCTRA_DEG", "RA")
            ra_hours = ra_deg / 15.0 if ra_deg is not None else None
    if dec_deg is None:
        dec_deg = _header_float(header, "DEC", "OBJDEC")
    am = None
    if lat is not None and lon is not None and ra_hours is not None and dec_deg is not None:
        try:
            am = airmass(float(ra_hours), float(dec_deg), lat, lon, jd)
        except (TypeError, ValueError):
            am = None
        if am is not None and not math.isfinite(am):
            am = None

    saturated = bool(math.isfinite(peak) and peak >= sat_limit) or comp_peak >= sat_limit
    flags = []
    if math.isfinite(peak) and peak >= sat_limit:
        flags.append("sat")
    if comp_peak >= sat_limit:
        flags.append("compsat")
    if drifted:
        flags.append("drift")
    if var["flux"] <= 0:
        flags.append("noflux")
    ring_on = 1.0
    if sky_ring_past_edge(img.shape, use_x, use_y, sky_outer):   # 2.4.0 (#146): the target's ring is cut
        flags.append(RING_CUT_FLAG)
        ring_on = sky_ring_on_frame(img.shape, use_x, use_y, sky_inner, sky_outer)
    dead_px = {}   # 2.4.0 (Fable P1c-4)
    if var.get("dead_filled"):
        dead_px["t"] = int(var["dead_filled"])
    if any(dead_comps):
        dead_px["c"] = dead_comps
    if check is not None and chk_dead:
        dead_px["k"] = int(chk_dead)
    return Obs(
        jd=jd,
        mag=mag,
        merr=merr,
        cmag=c_inst,
        kmag=kmag,
        airmass=am,
        path=str(header.get("_PATH", "")),
        exptime=exp,
        flux_var=var["flux"],
        flux_comp=math.fsum(float(f) for f in comp_fluxes),   # step 6c: order-free
        fwhm=fwhm,
        elong=elong,
        peak=peak,
        sky=var["sky"],
        shift=shift,
        saturated=saturated,
        drifted=drifted,
        check_std=check_std,
        flag=" ".join(flags),
        comp_insts=[float(v) for v in comp_inst],
        target_var=float(t_var),
        comp_vars=[float(v) for v in comp_mag_var],
        n_comps=len(kept),
        e_model=0 if electrons is None else 1,   # 2.2.17 (item 8)
        target_inst=float(v_inst),
        comp_cat=c_cat,
        pos={"t": [round(float(use_x), 2), round(float(use_y), 2)], "c": comp_pos, "k": k_pos},
        ring_on=ring_on,   # 2.4.0 (#146)
        cen=cen,
        comp_drop=comp_drop,
        check_lost=check_lost,
        dead_px=dead_px,
        comp_names=[str(c.name) for c in comps],   # 2.4.0 (#140)
        comps_in_use=[str(comps[k].name) for k in kept],
    )


def planet_name_fallbacks(name: str) -> list[str]:
    """2.2.6: for a name that ends in a planet letter after a number ("TrES-3 b", "KOI-217b", "HD 219134 b"): the
    no-space planet spelling SIMBAD uses, then the host star. Anything else: []."""
    import re

    clean = " ".join(name.strip().split())
    m = re.match(r"^(.*\d)\s?([b-iB-I])$", clean)
    if not m:
        return []
    host = m.group(1).strip()
    return list(dict.fromkeys([host + m.group(2).lower(), host]))


class TargetLookupFailed(ValueError):
    """2.4.0 (Fable P1c-6): a Star ID lookup that found nothing, with what each service said: answers maps
    "SIMBAD" / "VSX" to "unknown" (it answered: no such object), "no answer" (timeout, no connection, 5xx) or
    another short reason. str() is one plain sentence built from it."""

    def __init__(self, name: str, answers: dict):
        self.name = name
        self.answers = dict(answers)
        super().__init__(target_lookup_text(name, self.answers))

    @property
    def said(self) -> str:
        """What the services said, without the advice ("SIMBAD does not know X; VSX did not answer")."""
        return target_lookup_text(self.name, self.answers).rsplit(": ", 1)[0]

    @property
    def no_answer(self) -> bool:
        """True when every service failed to answer (so asking again may help)."""
        return bool(self.answers) and all(v == "no answer" for v in self.answers.values())


def _service_kind(exc) -> str:
    import socket
    import urllib.error
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError, urllib.error.URLError)):
        if isinstance(exc, urllib.error.HTTPError) and exc.code < 500:
            return "unknown"
        return "no answer"
    text = str(exc)
    low = text.lower()
    if "timed out" in low or "did not answer" in low:
        return "no answer"
    if "no object called" in low:
        return "unknown"
    return text.split("\n")[0].strip().rstrip(".") or "unknown"


def target_lookup_text(name: str, answers: dict) -> str:
    """One sentence for a failed Star ID lookup (Fable P1c-6): which service does not know the name and which did
    not answer, then what to do: check the spelling when one answered, ask again when none did."""
    unknown = [s_ for s_, k in answers.items() if k == "unknown"]
    silent = [s_ for s_, k in answers.items() if k == "no answer"]
    other = [(s_, k) for s_, k in answers.items() if k not in ("unknown", "no answer")]
    parts = []
    if unknown:
        parts.append(f"{' and '.join(unknown)} {'does' if len(unknown) == 1 else 'do'} not know {name}")
    for s_, k in other:
        parts.append(f"{s_}: {k}")
    if silent:
        parts.append(f"{' and '.join(silent)} did not answer")
    text = "; ".join(parts) if parts else f"{name} was not found"
    if unknown or other:
        return text + ": check the spelling, or type RA/Dec" + (" (or Look up again)." if silent else ".")
    return text + ": type RA/Dec, or Look up again."


def lookup_target(name: str) -> dict:
    """SIMBAD first, so any designation works. VSX is the fallback, and also supplies a catalog period when it has one."""
    answers = {}
    found = None
    try:
        found = _lookup_simbad(name)
    except Exception as exc:
        answers["SIMBAD"] = _service_kind(exc)
    try:
        vsx = _lookup_vsx(name)
    except Exception as exc:
        answers["VSX"] = _service_kind(exc)
        vsx = None
    if found is None and vsx is None:
        # 2.2.6: a planet name in the Star ID box. SIMBAD writes planets without the space ("WASP-12b",
        # "Kepler-71b") and does not know some spellings ("TrES-3 b"); try its spelling, then the host star.
        for alt in planet_name_fallbacks(name):
            try:
                found = _lookup_simbad(alt)
                found["name"] = alt
                found["note"] = f"looked up as {alt}"
                break
            except Exception:
                continue
    if found is None and vsx is None:
        raise TargetLookupFailed(name, answers)   # 2.4.0 (Fable P1c-6): one sentence, who said what
    if found is None:
        found = vsx
        found["source"] = "VSX"
    elif vsx is not None:
        for key in ("period_days", "var_type", "auid", "epoch_jd"):   # 2.2.14 (item 13): epoch
            if vsx.get(key):
                found[key] = vsx[key]
        if vsx.get("cache_note"):
            found["vsx_cache_note"] = vsx["cache_note"]
    found["in_vsx"] = vsx is not None   # 2.2.20 (item 4): VSX knows the star (with or without an AUID)
    # 2.2.21 (#21): which parts came from the lookup cache (the live service did not answer), for the log and page.
    notes = [n for n in (found.pop("cache_note", ""), found.pop("vsx_cache_note", "")) if n]
    if notes:
        found["cache_notes"] = list(dict.fromkeys(notes))
    return found


def _http_get(url: str, timeout: float = 45) -> bytes:
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _http_post(url: str, data: bytes, timeout: float = 45) -> bytes:
    """2.4.0 Fable G-2/G-10: a form POST (a long source_id list does not fit in a URL)."""
    import urllib.request

    request = urllib.request.Request(url, data=data, headers={
        "User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


# 2.2.20: SIMBAD and VizieR hosts, CDS first, then the mirrors (IDIA = Cape Town); (host, seconds to wait).
# 2.4.0 (22 Dec 2026): SIMBAD's Harvard mirror too (the name astroquery lists), while CDS is down for weeks.
# Asked last: on that day it did not answer at all, and Cape Town did in 1 s.
SIMBAD_HOSTS = (("https://simbad.cds.unistra.fr", 15), ("https://simbad.idia.ac.za", 30),
                ("https://simbad.harvard.edu", 20))
VIZIER_HOSTS = ("https://vizier.cds.unistra.fr", "https://vizier.cfa.harvard.edu", "https://vizier.idia.ac.za")


_SIMBAD_DOWN: dict = {}   # host -> time.monotonic() until which it is tried last (it did not answer)


def _simbad_hosts():
    """SIMBAD_HOSTS, with a host that just failed moved to the end for 10 minutes (so one dead CDS does not cost
    15 s on every lookup and every alternative name)."""
    import time
    now = time.monotonic()
    return sorted(SIMBAD_HOSTS, key=lambda hw: _SIMBAD_DOWN.get(hw[0], 0) > now)


def _simbad_failed(host: str) -> None:
    import time
    _SIMBAD_DOWN[host] = time.monotonic() + 600


# 2.2.21 (#48, nit c): the same "a host that just failed is asked last for 10 minutes" for VizieR, so while CDS is
# down the working mirror is asked first. (When every host is down each still costs its timeout.) 2.2.21 review: IDIA
# does carry B/vsx/vsx through asu-tsv (1 Nov 2026 it was the one VizieR answering), so no catalog is left out.
_VIZIER_DOWN: dict = {}
VIZIER_NOT_ON: dict = {}


_VIZIER_DAMAGED: dict = {}   # 2.3.3 (Fable S4): (host, catalog) -> time.monotonic() until which it is asked last


def _vizier_hosts(source: str = ""):
    """VIZIER_HOSTS for this catalog: hosts that do not carry it left out, a host that just failed moved last.
    2.3.3 (Fable S4): a host that just sent a damaged copy of THIS catalog is asked last for it (10 minutes); its other
    catalogs keep their place (the CfA's Tycho-2 was fine while its APASS was not)."""
    import time
    now = time.monotonic()
    hosts = [h for h in VIZIER_HOSTS if source not in VIZIER_NOT_ON.get(h, ())]
    return sorted(hosts, key=lambda h: (_VIZIER_DOWN.get(h, 0) > now or _VIZIER_DAMAGED.get((h, source), 0) > now))


def _vizier_failed(host: str) -> None:
    import time
    _VIZIER_DOWN[host] = time.monotonic() + 600


def service_error_text(exc) -> str:
    """2.2.21 (#21): why a service did not answer, short: '503', 'timed out', 'no connection', 'blocked (403)'."""
    import socket
    import urllib.error
    if isinstance(exc, VSPError):
        if exc.kind == "http":
            return str(exc.status)
        if exc.kind == "blocked":
            return f"blocked ({exc.status or 403})"
        return "timed out" if exc.kind == "timeout" else "no connection"
    if isinstance(exc, urllib.error.HTTPError):
        return str(exc.code)
    reason = getattr(exc, "reason", None)
    if isinstance(exc, (socket.timeout, TimeoutError)) or isinstance(reason, (socket.timeout, TimeoutError)) \
            or "timed out" in str(exc).lower():
        return "timed out"
    text = str(exc).lower()
    m = _re.search(r"\b(5\d\d)\b", text)
    if m and ("http" in text or "error" in text):
        return m.group(1)
    if isinstance(exc, (urllib.error.URLError, ConnectionError, OSError)):
        return "no connection"
    return (str(exc).splitlines()[0][:60] if str(exc) else exc.__class__.__name__)


def _from_cache(service: str, key: str, exc):
    """2.2.21 (#21): (cached value, plain note) when the live request failed, else (None, '')."""
    import lookup_cache
    value, when = lookup_cache.get(service, key)
    if value is None:
        return None, ""
    return value, lookup_cache.from_cache_note(service, when, service_error_text(exc) if exc is not None else "")


def _lookup_simbad(name: str) -> dict:
    import re
    import urllib.parse

    # 2.2.20: CDS first, then the IDIA (Cape Town) mirror (same answer format; CDS was down for days in Oct-Nov 2026,
    # as in SHOBS-FLUX and SHOBS-SCHED). A working CDS answers in a second or two, so it gets 15 s before the mirror.
    import lookup_cache
    tail = "/simbad/sim-id?Ident=" + urllib.parse.quote(name.strip()) + "&output.format=ASCII"
    errors = []
    cache_note = ""
    key = lookup_cache.norm_key(name)
    last = None
    for host, wait in _simbad_hosts():
        try:
            text = _http_get(host + tail, timeout=wait).decode("utf-8", errors="replace")
            lookup_cache.put("simbad", key, text)   # 2.2.21 (#21): the raw answer, parsed again on a cache hit
            break
        except Exception as exc:
            _simbad_failed(host)
            errors.append(f"{host}: {exc}")
            last = exc
    else:
        text, cache_note = _from_cache("simbad", key, last)   # 2.2.21 (#21)
        if text is None:
            raise ConnectionError("SIMBAD did not answer.\n" + "\n".join(errors))
    if "identifier not found" in text.lower() or "no known catalog" in text.lower():
        raise ValueError(f"SIMBAD has no object called {name}")
    coord = re.search(r"Coordinates\(ICRS,ep=J2000.*?\):\s+([0-9.\s+-]+)", text)
    if not coord:
        raise ValueError(f"SIMBAD has no coordinates for {name}")
    parts = coord.group(1).split()
    sign_index = next((i for i, part in enumerate(parts) if part[0] in "+-"), None)
    if sign_index is None or sign_index == 0:
        raise ValueError(f"Could not read SIMBAD coordinates for {name}")
    ra_deg = _sexagesimal(" ".join(parts[:sign_index])) * 15.0
    dec_deg = _sexagesimal(" ".join(parts[sign_index:sign_index + 3]))
    pm = re.search(r"Proper motions:\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)", text)
    if pm:
        # 2.4.0 (Fable P1c, seen in passing): a Star ID lookup is always at the current epoch, as its status line
        # says, even while a solve has PM_EPOCH_YEAR set to an old night for its catalog fetch
        ra_deg, dec_deg = _apply_pm(ra_deg, dec_deg, float(pm.group(1)), float(pm.group(2)), Time.now().decimalyear)
    out = {"ra_hours": ra_deg / 15.0, "dec_deg": dec_deg, "name": name.strip(), "source": "SIMBAD"}
    if cache_note:
        out["cache_note"] = cache_note
    return out


def _lookup_vsx(name: str) -> dict:
    """AAVSO VSX object API. RA2000 and Declination2000 come back as decimal degrees."""
    import urllib.parse

    import lookup_cache
    query = urllib.parse.urlencode({"view": "api.object", "ident": name.strip(), "format": "json"})
    key = lookup_cache.norm_key(name)
    cache_note = ""
    try:
        payload = json.loads(_http_get("https://vsx.aavso.org/index.php?" + query).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("VSX answered in an unexpected form")
        lookup_cache.put("vsx", key, payload)   # 2.2.21 (#21): "not in VSX" is kept too (in_vsx stays right)
    except Exception as exc:
        # 2.2.21 (#21): VSX did not answer (or a Cloudflare page came back instead of JSON): the last good answer.
        payload, cache_note = _from_cache("vsx", key, exc)
        if payload is None:
            raise ConnectionError(f"VSX did not answer ({service_error_text(exc)})") from exc
    obj = payload.get("VSXObject") if isinstance(payload, dict) else None
    if not obj or not obj.get("RA2000") or not obj.get("Declination2000"):
        raise ValueError(f"VSX has no object called {name}")
    ra_deg = _angle(obj["RA2000"], hours=True)
    dec_deg = _angle(obj["Declination2000"], hours=False)
    try:
        ra_deg, dec_deg = _apply_pm(ra_deg, dec_deg, float(obj["ProperMotionRA"]), float(obj["ProperMotionDec"]),
                                    Time.now().decimalyear)   # P1c passing: current epoch, as SIMBAD above
    except (KeyError, TypeError, ValueError):
        pass
    period = None
    try:
        period = float(obj.get("Period")) if obj.get("Period") else None
    except ValueError:
        period = None
    return {
        "ra_hours": ra_deg / 15.0,
        "dec_deg": dec_deg,
        "name": obj.get("Name") or name.strip(),
        "source": "VSX",
        "period_days": period,
        "var_type": obj.get("VariabilityType", ""),
        "auid": obj.get("AUID", ""),
        "epoch_jd": _vsx_epoch(obj.get("Epoch")),   # 2.2.14 (item 13): epoch of max/min for O-C (HJD in VSX)
        **({"cache_note": cache_note} if cache_note else {}),   # 2.2.21 (#21)
    }


def _vsx_epoch(text):
    """2.2.14 (item 13): VSX's Epoch field (a full JD/HJD, sometimes with a trailing note) as a float, else None.
    Review: a 5-digit epoch is JD - 2400000 ('53766.839'), a 7-digit one the full JD."""
    try:
        v = float(str(text).split()[0])
    except (TypeError, ValueError, IndexError):
        return None
    if 10000.0 <= v < 100000.0:
        v += 2400000.0
    return v if 2400000.0 < v < 2600000.0 else None


# 2.2.13: the epoch catalog positions are moved to (decimal year). None = now; the app sets it from the lights'
# DATE-OBS before solving, so old data (WASP-12 b 2015) get the stars where they were that night.
PM_EPOCH_YEAR = None


def header_epoch_year(header: dict):
    """Decimal year of a frame's DATE-OBS (None when missing or unreadable)."""
    text = str((header or {}).get("DATE-OBS") or "").strip()
    if not text:
        return None
    try:
        return float(Time(text.replace(" ", "T")[:23], format="isot", scale="utc").decimalyear)
    except Exception:
        return None


def pm_epoch() -> float:
    return float(PM_EPOCH_YEAR) if PM_EPOCH_YEAR else Time.now().decimalyear


def _apply_pm(ra_deg: float, dec_deg: float, pm_ra_cosdec: float, pm_dec: float,
              to_year: float | None = None) -> tuple[float, float]:
    """Move J2000 coordinates to now. Proper motions in mas/yr, RA component already times cos(dec).
    to_year: the epoch to move to (default pm_epoch(): the solve's night while a solve runs)."""
    years = (pm_epoch() if to_year is None else float(to_year)) - 2000.0
    ra_deg += pm_ra_cosdec * years / (3_600_000.0 * max(math.cos(math.radians(dec_deg)), 0.01))
    dec_deg += pm_dec * years / 3_600_000.0
    return ra_deg % 360.0, dec_deg


# 2.2.19 (#11): the VSP API lives on apps.aavso.org; the old app.aavso.org (a 301 to apps.) is only a fallback for
# when apps. cannot be reached at all. www.aavso.org/apps/vsp/ answers scripts with a Cloudflare challenge (403), so
# it is no longer asked. A request keeps its 60 s timeout (VSP can take 10-40 s right after an outage).
VSP_HOSTS = ("https://apps.aavso.org/vsp/api/chart/", "https://app.aavso.org/vsp/api/chart/")
VSP_TIMEOUT_S = 60.0
VSP_RETRY_DELAYS = (2.0, 5.0, 15.0)   # background retries after a 5xx or a timeout (the solve never waits for them)
_VSP_LATE: dict = {}                  # {query: (time.monotonic(), payload)}: a chart that answered on a retry


class VSPError(ConnectionError):
    """2.2.19 (#11): why the AAVSO chart request failed. kind: "http" (status set), "blocked" (403 or a Cloudflare
    challenge page), "timeout", "network" (cannot connect). retryable: worth asking again in a few seconds."""

    def __init__(self, kind: str, host: str = "", status: int | None = None, detail: str = ""):
        self.kind, self.host, self.status, self.detail = kind, host, status, detail
        self.retryable = kind == "timeout" or kind == "network" or (kind == "http" and (status or 0) >= 500)
        super().__init__(self.short())

    def short(self) -> str:
        """'503 from apps.aavso.org', 'blocked: 403 (Cloudflare check page) from apps.aavso.org', 'no answer within
        60 s from apps.aavso.org', 'apps.aavso.org cannot be reached (…)'."""
        host = self.host or "apps.aavso.org"
        if self.kind == "blocked":
            return f"blocked: {self.status or 403} (Cloudflare check page) from {host}"
        if self.kind == "http":
            return f"{self.status} from {host}"
        if self.kind == "timeout":
            return f"no answer within {VSP_TIMEOUT_S:.0f} s from {host}"
        return f"{host} cannot be reached" + (f" ({self.detail})" if self.detail else "")


def _vsp_error(exc: Exception, base: str) -> VSPError:
    """2.2.19 (#11): an exception from one VSP request as a VSPError (HTTP status, Cloudflare challenge, timeout)."""
    import socket
    import urllib.error
    import urllib.parse
    host = urllib.parse.urlparse(base).netloc or base
    if isinstance(exc, VSPError):
        return exc
    if isinstance(exc, urllib.error.HTTPError):
        body = ""
        try:
            body = exc.read(4096).decode("utf-8", errors="replace")
        except Exception:
            body = ""
        server = str((exc.headers or {}).get("Server", "") if exc.headers is not None else "")
        challenge = ("just a moment" in body.lower() or "cf-chl" in body.lower() or "challenge" in body.lower()
                     or (exc.code == 403 and "cloudflare" in server.lower()))
        if exc.code == 403 or challenge and exc.code in (403, 429, 503):
            return VSPError("blocked", host, exc.code)
        return VSPError("http", host, exc.code)
    reason = getattr(exc, "reason", None)
    if isinstance(exc, (socket.timeout, TimeoutError)) or isinstance(reason, (socket.timeout, TimeoutError)) \
            or "timed out" in str(exc).lower():
        return VSPError("timeout", host)
    return VSPError("network", host, detail=str(reason or exc).splitlines()[0][:120] if str(reason or exc) else "")


def _vsp_query(ra_hours: float, dec_deg: float, fov_arcmin: float, maglimit: float = 16.0, **extra) -> str:
    import urllib.parse
    params = {
        "format": "json",
        "ra": f"{ra_hours * 15.0:.5f}",
        "dec": f"{dec_deg:.5f}",
        "fov": f"{min(max(fov_arcmin, 5.0), 900.0):.0f}",
        "maglimit": maglimit,
    }
    params.update(extra)
    return urllib.parse.urlencode(params)


def fetch_aavso_chart(ra_hours: float, dec_deg: float, fov_arcmin: float, maglimit: float = 16.0,
                      use_cache: bool = True, **extra) -> dict:
    """AAVSO Variable Star Plotter photometry table. RA is hours, Dec is degrees.
    2.2.19 (#11): one round (apps.aavso.org; app.aavso.org only when apps. cannot be reached or says 404); a failure
    raises VSPError with the HTTP status. A chart that answered a background retry (vsp_retry_in_background) for the
    same request in the last hour is used at once. extra: more VSP parameters (e.g. orientation for #28's chart).
    2.2.21 (#21): every answer is kept in the lookup cache; when VSP does not answer, the last good answer for the same
    request comes back with "_cache_note" set (use_cache=False: never; the background retries and the chart picture)."""
    import time as _time
    import lookup_cache
    query = _vsp_query(ra_hours, dec_deg, fov_arcmin, maglimit, **extra)
    late = _VSP_LATE.get(query)
    if late is not None and _time.monotonic() - late[0] < 3600.0:
        return late[1]
    first = None
    for base in VSP_HOSTS:
        try:
            payload = json.loads(_http_get(base + "?" + query, timeout=VSP_TIMEOUT_S).decode("utf-8"))
            if isinstance(payload, dict):
                lookup_cache.put("vsp", query, payload)   # 2.2.21 (#21)
            return payload
        except Exception as exc:
            err = _vsp_error(exc, base)
            first = first or err
            # The old host only helps when the new one cannot be reached at all (or has moved); a 5xx, a timeout or
            # a block from apps. would come back the same way through app.'s redirect (and double the wait).
            if not (err.kind == "network" or (err.kind == "http" and err.status in (404, 410))):
                break
    if use_cache:
        cached, note = _from_cache("vsp", query, first)   # 2.2.21 (#21)
        if isinstance(cached, dict):
            cached = dict(cached)
            cached["_cache_note"] = note
            return cached
    raise first


def vsp_retry_in_background(ra_hours: float, dec_deg: float, fov_arcmin: float, on_done, maglimit: float = 16.0,
                            delays=VSP_RETRY_DELAYS, sleep=None):
    """2.2.19 (#11): ask VSP again after each delay (2, 5, 15 s) in a daemon thread, while the 5xx/timeout lasts.
    on_done(payload, error, tries) is called once from that thread: payload on success (also kept for the next
    fetch_aavso_chart of the same request), else the last VSPError; a non-retryable answer (blocked, 4xx) stops at
    once. Returns the thread."""
    import threading
    import time as _time
    sleep = sleep or _time.sleep
    query = _vsp_query(ra_hours, dec_deg, fov_arcmin, maglimit)

    def run():
        err = None
        tries = 0
        for delay in delays:
            sleep(delay)
            tries += 1
            try:
                _VSP_LATE.pop(query, None)
                payload = fetch_aavso_chart(ra_hours, dec_deg, fov_arcmin, maglimit, use_cache=False)   # 2.2.21
            except Exception as exc:
                err = exc if isinstance(exc, VSPError) else VSPError("network", detail=str(exc)[:120])
                if not err.retryable:
                    break
                continue
            _VSP_LATE[query] = (_time.monotonic(), payload)
            try:
                on_done(payload, None, tries)
            except Exception:
                pass
            return
        try:
            on_done(None, err, tries)
        except Exception:
            pass

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def vsp_chart_image(ra_hours: float, dec_deg: float, fov_arcmin: float, maglimit: float = 16.0) -> tuple[bytes, dict]:
    """2.2.19 (#28): the VSP chart picture for a field, oriented like a CCD image (N up, E left), with the chart's
    JSON (chartid, image_uri). Raises VSPError (or ValueError when the answer has no picture)."""
    payload = fetch_aavso_chart(ra_hours, dec_deg, fov_arcmin, maglimit, use_cache=False, orientation="ccd")
    uri = str(payload.get("image_uri") or "")
    if not uri:
        raise ValueError("the AAVSO chart answer holds no picture")
    if uri.startswith("/"):
        uri = "https://apps.aavso.org" + uri
    try:
        data = _http_get(uri, timeout=VSP_TIMEOUT_S)
    except Exception as exc:
        raise _vsp_error(exc, uri)
    if not data[:8].startswith(b"\x89PNG") and not data[:3] == b"\xff\xd8\xff" and b"<svg" not in data[:400]:
        raise ValueError("the AAVSO chart picture is not an image")
    return data, payload


def _sexagesimal(text: str) -> float:
    """'12 34 56.7', '-05:06:07', '12 34.5' or '12' -> decimal value in the same unit as the first field."""
    text = str(text).strip()
    parts = [float(part) for part in text.replace(":", " ").split()]
    if not parts:
        raise ValueError("empty coordinate")
    sign = -1 if text.startswith("-") else 1
    value = abs(parts[0])
    if len(parts) > 1:
        value += parts[1] / 60.0
    if len(parts) > 2:
        value += parts[2] / 3600.0
    return sign * value


def _angle(text: str, hours: bool) -> float:
    """Decimal degrees from either a decimal-degree string or sexagesimal (hours for RA)."""
    text = str(text).strip()
    if ":" in text or " " in text:
        value = _sexagesimal(text)
        return value * 15.0 if hours else value
    return float(text)


def _hms_to_deg(text: str) -> float:
    # Kept for older callers: sexagesimal to decimal in the unit of the first field.
    return _sexagesimal(text)


def _vsp_band(name: str) -> str | None:
    raw = str(name or "").strip()
    # 2.2.17 (item 1): Sloan bands in a VSP sequence (SG/SR/SI, "g'", "Sloan g"…). The lowercase single-letter rule
    # is only a harmless fallback: VSP writes Johnson-Cousins bands in capitals (V, B, Rc, Ic, U), so a lowercase
    # u/g/r/i/z can only be Sloan.
    if raw in ("u", "g", "r", "i", "z"):
        return "S" + raw.upper()
    sloan = sloan_band_code(raw)
    if sloan:
        return sloan
    name = raw.upper()
    return {"V": "V", "B": "B", "R": "R", "RC": "R", "I": "I", "IC": "I"}.get(name)


def chart_stars(payload: dict, band: str = "V") -> list[dict]:
    """Comparison stars from an AAVSO VSP payload. 'mag' is in the requested band;
    'mags' keeps every band the chart lists (V, B, R from Rc, I from Ic; 2.2.17: Sloan as SG, SR, SI, SZ, SU)."""
    band = band.upper()
    stars = []
    for item in payload.get("photometry") or []:
        mags: dict[str, float] = {}
        for entry in item.get("bands") or []:
            key = _vsp_band(entry.get("band"))
            if key is None or entry.get("mag") is None:
                continue
            try:
                mags[key] = float(entry.get("mag"))
            except (TypeError, ValueError):
                continue
        if band not in mags and not is_sloan(band):
            continue
        # 2.2.17 (item 1, review S4): on a Sloan run a sequence star without that band is kept, with no magnitude
        # (mag None), so its AUID, label and chart still name it; its Sloan magnitude comes from APASS or Gaia.
        ra = _angle(item["ra"], hours=True)
        dec = _angle(item["dec"], hours=False)
        stars.append({
            "auid": item.get("auid", ""),
            "label": str(item.get("label", "")),
            "ra": ra,
            "dec": dec,
            "mag": mags.get(band),
            "mags": mags,
            "band": band,
        })
    return stars


def detect_sources(img: np.ndarray, max_sources: int = 80, nsigma: float = 5.0, min_sep: float = 8.0) -> list[tuple[float, float]]:
    """Star-like peaks: local maxima of a lightly smoothed image, above nsigma of the background.

    Smoothing first stops noise in a bright star's halo from turning into dozens of fake "stars".
    """
    from scipy import ndimage

    data = np.array(img, dtype=np.float32, copy=True)
    finite = np.isfinite(data)
    if not finite.any():
        return []
    med = float(np.median(data[finite]))
    data[~finite] = med
    sigma = 1.4826 * float(np.median(np.abs(data[finite] - med)))
    if sigma <= 0:
        sigma = float(np.std(data[finite])) or 1.0
    smooth = ndimage.uniform_filter(data, size=3)
    peaks = (smooth == ndimage.maximum_filter(smooth, size=9)) & (smooth > med + nsigma * sigma / 3.0)
    # Ignore a thin border, where partial stars and edge artifacts live.
    peaks[:5, :] = peaks[-5:, :] = False
    peaks[:, :5] = peaks[:, -5:] = False
    ys, xs = np.nonzero(peaks)
    if xs.size == 0:
        return []
    order = np.argsort(smooth[ys, xs])[::-1]
    picked: list[tuple[float, float]] = []
    peaks_kept: list[float] = []
    for index in order:
        x, y = float(xs[index]), float(ys[index])
        value = float(smooth[ys[index], xs[index]]) - med
        ok = True
        for (px, py), pv in zip(picked, peaks_kept):
            d2 = (x - px) ** 2 + (y - py) ** 2
            if d2 <= min_sep ** 2:
                ok = False
                break
            # Points on a bright star's diffraction spikes or halo: much fainter and close by.
            # The exclusion radius grows with how much brighter the neighbor is.
            ratio = pv / max(value, 1e-6)
            if ratio > 10 and d2 < min(80.0, 5.0 * math.sqrt(ratio)) ** 2:
                ok = False
                break
        if ok:
            picked.append((x, y))
            peaks_kept.append(value)
            if len(picked) >= max_sources:
                break
    return picked


def detect_defocused(img: np.ndarray, radius: float, max_sources: int = 80) -> list[tuple[float, float]]:
    """2.4.0 (28 Dec 2026): detect_sources for a defocused field, one position per star, on the middle of its light.
    detect_sources finds the bright knots of a donut's ring: a bright star came out as two or three "stars" 8 to 15 px
    apart, none at its center, so the 80 places filled up with pieces and the field did not lock (LCO sq33, HD 219134:
    7 to 9 catalog stars matched of the 8 needed). Here the image is first averaged over a star's own width
    (radius: field_defocus's quarter-maximum radius, px), which turns each ring into one peak: 15 or 16 matched, with
    smaller offsets, on 12 frames of the four LCO cameras. [] when the radius is not known."""
    from scipy import ndimage

    try:
        radius = float(radius)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(radius) or radius < 2.0:
        return []
    data = np.array(img, dtype=np.float32, copy=True)
    fin = np.isfinite(data)
    if not fin.any():
        return []
    data[~fin] = float(np.median(data[fin]))
    size = 2 * min(int(round(radius)), 40) + 1
    # (nsigma 15: detect_sources divides it by the 3 of its own 3x3 averaging, which adds nothing to an image that is
    # already averaged wider; 5 let the noise fill the list)
    return detect_sources(ndimage.uniform_filter(data, size=size), max_sources=max_sources, nsigma=15.0,
                          min_sep=max(8.0, 1.5 * radius))


def quick_stack(frames: list) -> np.ndarray | None:
    """2.2.9: mean of a few calibrated, debayered frames, each shifted (whole pixels) so its brightest star lands on
    the first frame's. Very short exposures (Unistellar 0.04 s) show ~10 stars per frame, too few to match a catalog;
    30 stacked frames show several times more. Field rotation over a few minutes is ignored."""
    from scipy import ndimage

    ref = None
    acc = None
    n = 0
    for img in frames:
        if img is None:
            continue
        data = np.nan_to_num(np.asarray(img, dtype=np.float32), nan=float(np.nanmedian(img)))
        sm = ndimage.uniform_filter(data, size=3)
        y, x = np.unravel_index(int(np.argmax(sm)), sm.shape)
        if ref is None:
            ref = (x, y)
            acc = data.astype(np.float64)
        else:
            if data.shape != acc.shape:
                continue
            acc += np.roll(np.roll(data, ref[1] - y, axis=0), ref[0] - x, axis=1)
        n += 1
    return (acc / n).astype(np.float32) if n else None


def std_coords(ra, dec, ra0: float, dec0: float):
    """2.4.0 (Fable P1c-1): sky -> standard (tangent-plane) coordinates about (ra0, dec0), in arcsec: xi to the
    east, eta to the north. A telescope images the tangent plane; the flat east = dRA x cos(Dec0), north = dDec
    used before misplaced stars by east x north x tan(Dec) (up to 4.5 px at the corners of a 28' field at
    Dec +57°), which no shift, rotation or scale can absorb. Scalars or arrays."""
    a = np.radians(np.asarray(ra, dtype=float))
    d = np.radians(np.asarray(dec, dtype=float))
    a0, d0 = math.radians(float(ra0)), math.radians(float(dec0))
    da = a - a0
    cosc = math.sin(d0) * np.sin(d) + math.cos(d0) * np.cos(d) * np.cos(da)
    cosc = np.maximum(cosc, 1e-3)   # a star 90° away never belongs to a field; keep it finite and far off
    xi = np.degrees(np.cos(d) * np.sin(da) / cosc) * 3600.0
    eta = np.degrees((math.cos(d0) * np.sin(d) - math.sin(d0) * np.cos(d) * np.cos(da)) / cosc) * 3600.0
    return xi, eta


def std_to_sky(xi, eta, ra0: float, dec0: float):
    """Inverse of std_coords: standard coordinates (arcsec) about (ra0, dec0) -> (RA deg in 0..360, Dec deg)."""
    x = np.radians(np.asarray(xi, dtype=float) / 3600.0)
    y = np.radians(np.asarray(eta, dtype=float) / 3600.0)
    a0, d0 = math.radians(float(ra0)), math.radians(float(dec0))
    den = math.cos(d0) - y * math.sin(d0)
    ra = a0 + np.arctan2(x, den)
    dec = np.arctan2(math.sin(d0) + y * math.cos(d0), np.hypot(x, den))
    return np.degrees(ra) % 360.0, np.degrees(dec)


def match_chart(
    sources: list[tuple[float, float]],
    stars: list[dict],
    target_xy: tuple[float, float],
    ra_deg: float,
    dec_deg: float,
    scale_arcsec: float,
    tolerance_px: float = 6.0,
    scale_slop: float = 0.06,
) -> dict | None:
    """Rotate (and, if needed, mirror) the AAVSO sequence about the clicked target until it lands on detected stars.

    Also tries plate scales within +/- scale_slop, because focal length is rarely known to
    better than a few percent and that error grows toward the frame edge. Returns the
    placement with the most matched stars, ties broken by the tighter fit.
    """
    if not sources or not stars or scale_arcsec <= 0:
        return None
    east, north = std_coords([s["ra"] for s in stars], [s["dec"] for s in stars], ra_deg, dec_deg)   # P1c-1
    src = np.asarray(sources, dtype=float)
    tx, ty = target_xy

    def search(factors, angles, mirrors, tol):
        best = None
        for factor in factors:
            e0 = east / (scale_arcsec * factor)
            n0 = north / (scale_arcsec * factor)
            for mirrored in mirrors:
                e = -e0 if mirrored else e0
                for angle in angles:
                    theta = math.radians(angle)
                    ct, st = math.cos(theta), math.sin(theta)
                    # Image y runs down. North up, east left at angle 0.
                    x = tx - e * ct - n0 * st
                    y = ty + e * st - n0 * ct
                    dist = np.hypot(x[:, None] - src[None, :, 0], y[:, None] - src[None, :, 1])
                    nearest = dist.min(axis=1)
                    hit = nearest < tol
                    score = (int(hit.sum()), -float(nearest[hit].sum()))
                    if best is None or score > best["score"]:
                        best = {
                            "score": score, "hits": score[0], "angle": float(angle) % 360.0, "mirrored": mirrored,
                            "scale_factor": float(factor), "_xy": (x, y, hit, dist.argmin(axis=1)),
                        }
        return best

    # Coarse pass: 2 degree steps, 1 percent scale steps, generous tolerance because a
    # star 700 px out moves 24 px per 2 degrees. Fine pass: refine around the winner.
    coarse = search(
        np.arange(1.0 - scale_slop, 1.0 + scale_slop + 1e-9, 0.01),
        np.arange(0.0, 360.0, 2.0),
        (False, True),
        max(tolerance_px * 3, 18.0),
    )
    best = search(
        np.arange(coarse["scale_factor"] - 0.012, coarse["scale_factor"] + 0.012 + 1e-9, 0.002),
        np.arange(coarse["angle"] - 2.5, coarse["angle"] + 2.5 + 1e-9, 0.1),
        (coarse["mirrored"],),
        tolerance_px,
    )
    x, y, hit, idx = best.pop("_xy")
    placed = []
    for i, star in enumerate(stars):
        if hit[i]:
            placed.append((float(src[idx[i], 0]), float(src[idx[i], 1]), star))
        else:
            placed.append((float(x[i]), float(y[i]), star))
    best["placed"] = placed
    return best


# ---- Comparison-star catalogs ---------------------------------------------------------

# 2.4.0 step 9b (#69, Gaia DR4 out 2 Dec 2026; John 1 Dec: DR4 for all NEW processing, DR3 kept for series made with
# it). The Gaia slot of the catalog list names its release, and each Gaia star its own: "Gaia DR4 …" from DR4,
# "Gaia DR3 …" from DR3 (a series pinned to DR3, the automatic fallback when DR4 does not answer, and the deep part
# from VizieR, which has no DR4 copy yet). The same star in two releases is matched by POSITION, never by source_id
# (DR4's identifiers are its own; gaiadr4.dr3_neighbourhood is ESA's own position match).
GAIA_RELEASES = ("DR4", "DR3")
GAIA_RELEASE = "DR4"                       # the release new processing asks first (set_gaia_release)
GAIA_CATALOGS = ("Gaia DR4", "Gaia DR3")   # every Gaia catalog name, newest first
GAIA_REF_EPOCH = {"DR3": 2016.0, "DR4": 2017.5}   # each row's own ref_epoch is used when the answer has one
GAIA_SAME_STAR_ARCSEC = 1.0                # a DR4 and a DR3 entry this close (at the same epoch) are one star


def gaia_catalog(release: str | None = None) -> str:
    """'Gaia DR4' (or the release given)."""
    return f"Gaia {release or GAIA_RELEASE}"


def is_gaia(catalog) -> bool:
    """2.4.0 step 9b: any Gaia release's catalog name."""
    return str(catalog or "") in GAIA_CATALOGS


def gaia_release_of(catalog) -> str:
    """'DR4' / 'DR3' for a Gaia catalog name ('' for any other catalog)."""
    c = str(catalog or "")
    return c.split()[-1] if is_gaia(c) else ""


CATALOGS = ("AAVSO sequence", "Gaia DR4", "APASS DR9", "Tycho-2")


def set_gaia_release(release: str) -> str:
    """2.4.0 step 9b: the Gaia release the catalog list asks (DR4 for new work; DR3 for a series made with DR3).
    Returns the release set. Module-wide: the window sets it when a series is loaded or closed."""
    global GAIA_RELEASE, CATALOGS
    rel = release if release in GAIA_RELEASES else "DR4"
    GAIA_RELEASE = rel
    CATALOGS = tuple(gaia_catalog(rel) if is_gaia(c) else c for c in CATALOGS)
    return rel


def _band_for(band: str) -> str:
    b = str(band or "V").upper()
    if b in SLOAN_BANDS:
        return b   # 2.2.17 (item 1)
    return {"V": "V", "R": "R", "B": "B"}.get(b, "V")


def _pm_to_now(ra_deg: float, dec_deg: float, pm_ra, pm_dec, epoch: float) -> tuple[float, float]:
    try:
        pm_ra = float(pm_ra)
        pm_dec = float(pm_dec)
    except (TypeError, ValueError):
        return ra_deg, dec_deg
    if not (math.isfinite(pm_ra) and math.isfinite(pm_dec)):
        return ra_deg, dec_deg
    years = pm_epoch() - epoch
    ra_deg += pm_ra * years / (3_600_000.0 * max(math.cos(math.radians(dec_deg)), 0.01))
    dec_deg += pm_dec * years / 3_600_000.0
    return ra_deg % 360.0, dec_deg


def _position_name(prefix: str, ra_deg: float, dec_deg: float) -> str:
    """APASS has no star IDs, so name it by position: APASS J231324.1+571024."""
    ra_h = (ra_deg % 360.0) / 15.0
    h = int(ra_h)
    m = int((ra_h - h) * 60)
    s = ((ra_h - h) * 60 - m) * 60
    sign = "+" if dec_deg >= 0 else "-"
    d_abs = abs(dec_deg)
    dd = int(d_abs)
    dm = int((d_abs - dd) * 60)
    ds = int(round(((d_abs - dd) * 60 - dm) * 60))
    if ds == 60:
        ds, dm = 0, dm + 1
    return f"{prefix} J{h:02d}{m:02d}{s:04.1f}{sign}{dd:02d}{dm:02d}{ds:02d}"


def parse_vizier_tsv(text: str) -> list[dict]:
    """VizieR ASU-TSV: '#' comments, a row of column names, a units row, a dashes row, then data."""
    rows: list[dict] = []
    names = None
    in_data = False
    for line in text.splitlines():
        if not line.strip():
            if in_data:
                in_data = False
                names = None
            continue
        if line.startswith("#"):
            continue
        cells = [cell.strip() for cell in line.split("\t")]
        if names is None:
            names = cells
            continue
        if not in_data:
            if all(set(cell) <= {"-", " "} for cell in cells):
                in_data = True
            continue
        rows.append(dict(zip(names, cells)))
    return rows


class CatalogRows(list):
    """2.2.16 (review): a list of rows or stars that remembers why it may be incomplete ('' when complete), from
    VizieR's '#' comment lines (an error, a time limit, a truncated answer). Such an answer is used but not cached."""
    incomplete = ""
    var_missing = ""   # 2.4.0 step 9c: why Gaia DR4's variability details are missing ('' when they came back)
    var_extra_missing = ""   # 2.4.0 Fable G-2/G-10: why the binary / instrumental-signal answer is missing
    b_missing = ""   # 2.4.0 Fable G-3 (b) + #144: why the DR3 side answer (blue stars' B, bright stars' Johnson) is missing
    mirror = ""   # 2.4.0 Fable G-7: the mirror that answered instead of the ESA archive (never cached)


# "error" not after a dot or a letter: VizieR's column descriptions carry UCDs such as "stat.error" (APASS e_Vmag).
_VIZIER_ERR = r"(?<![.\w])error|time.?limit|timeout|timed out|aborted"
_VIZIER_BAD = _re.compile(_VIZIER_ERR + r"|truncat|overflow|incomplete", _re.IGNORECASE)
# 2.2.16 (round-2 review): table/column description lines are never status markers.
_VIZIER_DESCRIPTIVE = ("#Column", "#Title", "#Table", "#Name", "#Coosys", "#Explanations", "#RESOURCE")


def vizier_markers(text: str) -> list[str]:
    """2.2.16 (review): VizieR's '#' comment lines that say an answer is not complete (description lines skipped)."""
    out = []
    for line in str(text or "").splitlines():
        if line.startswith("#") and not line.startswith(_VIZIER_DESCRIPTIVE) and _VIZIER_BAD.search(line):
            out.append(line.strip()[:160])
    return out


def rows_incomplete(rows, max_rows: int | None) -> str:
    """2.2.16 (review): why a VizieR answer is not complete: an error marker always; a truncation/overflow marker only
    when fewer rows came back than were asked for (VizieR reports OVERFLOW whenever -out.max is reached)."""
    marks = list(getattr(rows, "markers", []) or [])
    if not marks:
        return ""
    errors = [m for m in marks if _re.search(_VIZIER_ERR, m, _re.IGNORECASE)]
    if errors:
        return errors[0]
    if max_rows is None or len(rows) < int(max_rows):
        return marks[0]
    return ""


def _with_incomplete(stars: list, rows, max_rows: int | None) -> list:
    out = CatalogRows(stars)
    out.incomplete = rows_incomplete(rows, max_rows)
    return out


def vizier_params(source: str, ra_deg: float, dec_deg: float, radius_deg: float, columns: list[str], sort: str,
                  max_rows: int, box_deg: tuple[float, float] | None = None, constraints: dict | None = None) -> dict:
    """2.2.14 (item 5): the VizieR ASU parameters: a circle (-c.rd), or a box (-c.bd, width along RA x height along
    Dec, degrees) when the frame's footprint is known; column constraints such as {"Gmag": "<19"}."""
    params = {
        "-source": source,
        "-c": f"{ra_deg:.6f} {dec_deg:+.6f}",
        "-out": ",".join(columns),
        "-out.max": str(int(max_rows)),
        "-sort": sort,
    }
    if box_deg:
        params["-c.bd"] = f"{box_deg[0]:.4f}x{box_deg[1]:.4f}"
    else:
        params["-c.rd"] = f"{radius_deg:.4f}"
    for column, rule in (constraints or {}).items():
        params[column] = rule
    return params


# ---- 2.3.3 (#64 item 1): a damaged copy of APASS is never used or kept ----------------------------------------------
# 10 Nov 2026, with CDS down: the CfA VizieR mirror's II/336 sent V 0.1–2.1 (and B 999999) for stars IDIA gives as V
# 12–13, as if its columns were shifted. SHOBS-P took it as real and cached it (GSC 03308-00462's check came back as
# "V 0.622"; Joanna's Qatar-1 b comps). The rule is SHOBS-SCHED 1.4.1's (targets.apass_vs_plausible), plus the
# 999999 / 99.999 placeholders. A good answer is never touched, so every good catalog answer gives what 2.3.0 gave.
APASS_DAMAGED_V = 6.0     # most stars (and at least 3) brighter than this: a broken catalog copy, not the sky
APASS_MAX_BRIGHT = 10     # … or more than this many stars brighter than V 6, whatever the field
APASS_FLOOR_V = 4.0       # … or two stars brighter than this (APASS has none: its V range starts at 5.5)
CATALOG_SENTINEL_MAG = 90.0   # 99.999 and 999999 are "no value" placeholders, never magnitudes
CATALOG_NOTES: list = []  # one line per damaged answer, logged once by the next fetch_field_catalogs (as cache errors)


def is_sentinel_mag(value) -> bool:
    """2.3.3 (#64): 99.999 / 999999 and the like: a catalog's 'no value' placeholder, not a magnitude."""
    return value is not None and math.isfinite(value) and abs(value) >= CATALOG_SENTINEL_MAG


def apass_damage(vs, bs=None) -> str:
    """2.3.3 (#64 item 1): why an APASS answer (its V, and B, magnitudes) is a damaged copy of the catalog, or '' when
    it looks like real sky. Damaged: two stars brighter than V APASS_FLOOR_V; more than APASS_MAX_BRIGHT brighter than
    V 6; most stars (at least 3) brighter than V 6; or most rows (at least 3) with a 99.999 / 999999 placeholder for V or
    B. It sees only damage that makes stars too bright or fills placeholders; one or two odd rows pass."""
    vs = [None if v is None or not math.isfinite(v) else float(v) for v in vs]
    bs = [None if b is None or not math.isfinite(b) else float(b) for b in (bs if bs is not None else [None] * len(vs))]
    n = len(vs)
    if not n:
        return ""
    sentinel = sum(1 for v, b in zip(vs, bs) if is_sentinel_mag(v) or is_sentinel_mag(b))
    real = [v for v in vs if v is not None and not is_sentinel_mag(v)]
    floor = sum(1 for v in real if v < APASS_FLOOR_V)
    bright = sum(1 for v in real if v < APASS_DAMAGED_V)
    brightest = f"brightest V {min(real):.2f}" if real else "no usable V"
    # Fable S3: a one- or two-star answer with a star brighter than V 4 is damaged too (real APASS has none: the
    # Pleiades, Orion, M44 and HD 219134 fields hold nothing brighter than V 7.1)
    if floor >= 2 or (floor >= 1 and n <= 2):
        return f"{floor} of {n} stars brighter than V {APASS_FLOOR_V:g} ({brightest})"
    if bright > APASS_MAX_BRIGHT or (bright >= 3 and bright * 2 > n):
        return f"{bright} of {n} stars brighter than V {APASS_DAMAGED_V:g} ({brightest})"
    if sentinel >= 3 and sentinel * 2 > n:
        return f"{sentinel} of {n} stars with a 99.999 / 999999 placeholder magnitude"
    return ""


def _apass_row_damage(rows) -> str:
    return apass_damage([_num(r.get("Vmag")) for r in rows], [_num(r.get("Bmag")) for r in rows])


def apass_stars_damage(stars) -> str:
    """apass_damage of a list of APASS stars (a saved field answer, or fetch_apass9's own)."""
    return apass_damage([(st.get("mags") or {}).get("V", st.get("bright")) for st in stars],
                        [(st.get("mags") or {}).get("B") for st in stars])


def _vizier_query(source: str, ra_deg: float, dec_deg: float, radius_deg: float, columns: list[str], sort: str,
                  max_rows: int, box_deg=None, constraints: dict | None = None, timeout: float = 60,
                  damage=None) -> list[dict]:
    """One VizieR ASU query, CDS then the mirrors. 2.3.3 (#64 item 1): damage(rows) -> why an answer is a damaged copy
    ('' when fine); a damaged answer is logged (CATALOG_NOTES), never used or cached, and the next mirror is asked. An
    empty answer after a damaged one is used tonight but not kept (marked incomplete): the empty copy may be the bad
    one. When every mirror that answered was damaged, the query fails (the catalog's stars are missing tonight)."""
    import urllib.parse

    query = urllib.parse.urlencode(vizier_params(source, ra_deg, dec_deg, radius_deg, columns, sort, max_rows,
                                                 box_deg, constraints))
    errors, damaged = [], []
    for host in _vizier_hosts(source):   # 2.2.20: the IDIA mirror added last; 2.2.21 (#48): a failed host last
        try:
            try:
                text = _http_get(f"{host}/viz-bin/asu-tsv?{query}", timeout=timeout).decode("utf-8", errors="replace")
            except Exception as exc:
                code = getattr(exc, "code", None)
                if not (isinstance(code, int) and 400 <= code < 500):
                    _vizier_failed(host)   # 2.2.21 (nit c): asked last for 10 minutes
                raise
            rows = CatalogRows(parse_vizier_tsv(text))
            rows.markers = vizier_markers(text)   # 2.2.16 (review): kept so an incomplete answer is never cached
        except Exception as exc:
            errors.append(f"{host}: {exc}")
            continue
        why = damage(rows) if damage is not None and rows else ""
        if why:
            import time
            name = host.split("//", 1)[-1]
            damaged.append(name)
            _VIZIER_DAMAGED[(host, source)] = time.monotonic() + 600   # Fable S4
            CATALOG_NOTES.append(f"{source} from {name} looked wrong ({why}); not used, asking the next mirror")
            errors.append(f"{host}: a damaged copy ({why})")
            continue
        # 2.3.3 (#64): good stars from the next mirror are complete; an empty answer is never cached (_cacheable)
        return rows
    if damaged:
        raise ConnectionError(f"{source}: every VizieR copy that answered looked wrong (damaged); not used.\n"
                              + "\n".join(errors))
    raise ConnectionError("VizieR request failed.\n" + "\n".join(errors))


def _num(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def fetch_tycho2(ra_deg: float, dec_deg: float, radius_deg: float, band: str = "V") -> list[dict]:
    """Tycho-2 (VizieR I/259/tyc2). Good for bright fields, roughly V < 11.
    Johnson from Tycho: V = VT - 0.090 (BT - VT), B - V = 0.850 (BT - VT)."""
    rows = _vizier_query(
        "I/259/tyc2", ra_deg, dec_deg, radius_deg,
        ["TYC1", "TYC2", "TYC3", "RAmdeg", "DEmdeg", "pmRA", "pmDE", "BTmag", "VTmag"], "VTmag", 3000,
    )
    band = _band_for(band)
    stars = []
    for row in rows:
        ra = _num(row.get("RAmdeg"))
        dec = _num(row.get("DEmdeg"))
        vt = _num(row.get("VTmag"))
        bt = _num(row.get("BTmag"))
        if ra is None or dec is None or vt is None:
            continue
        pos0 = (ra, dec, 2000.0)   # 2.2.16 (item 2): the catalog's own position and epoch, for the field cache
        ra, dec = _pm_to_now(ra, dec, row.get("pmRA"), row.get("pmDE"), 2000.0)
        mags = {}
        if bt is not None:
            v = vt - 0.090 * (bt - vt)
            mags = {"V": v, "B": v + 0.850 * (bt - vt)}
        mag = mags.get(band)
        name = f"TYC {row.get('TYC1', '')}-{row.get('TYC2', '')}-{row.get('TYC3', '')}"
        stars.append({"auid": name, "label": f"{mag:.1f}" if mag is not None else "", "ra": ra, "dec": dec,
                      "mag": mag, "mags": mags, "band": band, "catalog": "Tycho-2", "bright": vt,
                      "service": "VizieR I/259", "pm": (_num(row.get("pmRA")), _num(row.get("pmDE"))), "pos0": pos0})
    return _with_incomplete(stars, rows, 3000)   # 2.2.16 (review)


def fetch_apass9(ra_deg: float, dec_deg: float, radius_deg: float, band: str = "V", max_rows: int = 3000,
                 box_deg=None) -> list[dict]:
    """APASS DR9 (VizieR II/336/apass9). Johnson B and V, about V 10 to 17. No R band. 2.2.17: Sloan g' r' i' too
    when the band asked is Sloan.
    2.2.14 (item 5): max_rows and the frame's box (box_deg) follow the field (a Milky Way field passes 3000)."""
    band = _band_for(band)
    # 2.2.17 (item 1): a Sloan run also asks for APASS's Sloan g' r' i' (columns g'mag, r'mag, i'mag; no z' or u').
    sloan_cols = [f"{b}'mag" for b in "gri"] + [f"e_{b}'mag" for b in "gri"] if is_sloan(band) else []
    rows = _vizier_query(
        "II/336/apass9", ra_deg, dec_deg, radius_deg,
        ["RAJ2000", "DEJ2000", "Vmag", "e_Vmag", "Bmag"] + sloan_cols, "Vmag", max_rows, box_deg=box_deg,
        damage=_apass_row_damage,   # 2.3.3 (#64 item 1)
    )
    stars = []
    for row in rows:
        try:
            ra = _angle(row.get("RAJ2000", ""), hours=" " in row.get("RAJ2000", "").strip() or ":" in row.get("RAJ2000", ""))
            dec = _angle(row.get("DEJ2000", ""), hours=False)
        except (ValueError, IndexError):
            continue
        v = _num(row.get("Vmag"))
        if v is None or is_sentinel_mag(v):   # 2.3.3 (#64): a 99.999 / 999999 placeholder is no V
            continue
        mags = {"V": v}
        if _num(row.get("Bmag")) is not None and not is_sentinel_mag(_num(row.get("Bmag"))):
            mags["B"] = _num(row.get("Bmag"))
        if sloan_cols:
            for b in "gri":
                m = _num(row.get(f"{b}'mag"))
                if m is not None and not is_sentinel_mag(m):
                    mags["S" + b.upper()] = m   # 2.2.17 (item 1)
        mag = mags.get(band)
        stars.append({"auid": _position_name("APASS", ra, dec), "label": f"{mag:.1f}" if mag is not None else "",
                      "ra": ra, "dec": dec, "mag": mag, "mags": mags, "band": band, "catalog": "APASS DR9", "bright": v,
                      "service": "VizieR II/336"})
    return _with_incomplete(stars, rows, max_rows)   # 2.2.16 (review)


# 2.2.14 (item 5): how deep Gaia is asked. 2.2.13 asked the ESA archive for TOP 3000 G < 17 in a circle, which in a
# Milky Way field (HD 219134, Cas) stopped long before the frame's faint limit: only 512 Gaia stars on the 56' Bin 1
# frame, and most stars one could click had no magnitude. Asking the ESA archive itself for more does not work: its
# synchronous service aborts a deep query of a one-degree Milky Way field after about 12 s (HTTP 408; tried 14 Oct
# 2026, with and without the GSPC join, with POLYGON and CIRCLE, ordered or not). So Gaia comes in two parts, asked
# at the same time:
#   - the ESA archive as in 2.2.13 (the 3000 brightest, G < 17, with the GSPC Johnson B, V, R: the colors and the
#     best V), on the circle through the frame's corners when its plate solution is known;
#   - VizieR's copy of Gaia DR3 (I/355), deep: G < 19 in the frame's RA/Dec box (or the circle), the brightest N
#     stars, N about twice the star-like peaks on the image scaled to the query area (between 3000 and 20000;
#     20000 rows came back in a few seconds); V from G and BP-RP.
# A star in both keeps the archive's GSPC magnitudes. Live test on HD 219134's field (14 Oct 2026, a 66' x 40'
# footprint): 2.2.13's query 3000 stars to G 15.4 in 8 s; this one 11,429 stars to G 19.0 (2,938 with GSPC) in 12.5 s.
GAIA_DEEP_G = 19.0
GAIA_ROWS_MIN = 3000
GAIA_ROWS_MAX = 20000
GAIA_ESA_ROWS = 3000
GAIA_ESA_G = 17.0
GAIA_ESA_TIMEOUT_S = 25.0      # 2.2.13; the VizieR fallback then fits in what is left of CATALOG_TIMEOUT_S
GAIA_VIZIER_TIMEOUT_S = 18.0
GAIA_VIZIER_LATE_TIMEOUT_S = 60.0   # 2.2.16 (item 2): the deep half when it may finish after the solve
# 2.4.0 #143 (15 Dec, live: the archive answered a 28' field's DR4 query in 32-106 s, past the 25 s above, so every solve
# fell back to VizieR's DR3 with V from G and no GSPC): when the solve can take a late answer (on_late), the archive half
# is asked with this longer timeout, like the deep half; the solve still goes on at its own deadline with what it has,
# and the archive's stars are put to use when they come (the solve runs again by itself, from the saved copy).
# A timeout above GAIA_ESA_TIMEOUT_S is the sign of such a late ask: the DR4 side questions (DR3 B, the variability
# details and their extra answer) then get the late times below, so a late answer comes back whole and is kept.
GAIA_ESA_LATE_TIMEOUT_S = 150.0
GAIA_ESA_LATE_SIDE_S = 45.0
# #143: archive halves still being asked in the background, one per field: {key: {"t0", "done" (Event), "result",
# "release", "esa_status"}}; a solve of the same field meanwhile waits on that ask's result (never asks again)
_ESA_IN_FLIGHT: dict = {}
_ESA_FLIGHT_LOCK = threading.Lock()


def _esa_is_late(timeout) -> bool:
    """#143: True for an archive ask with the late timeout (see GAIA_ESA_LATE_TIMEOUT_S)."""
    try:
        return float(timeout) > GAIA_ESA_TIMEOUT_S
    except (TypeError, ValueError):
        return False


def _esa_late_wait() -> float:
    """#143: the longest a late archive ask can take (main query, its side questions, the mirror): how long its
    finish waits, and the age past which an in-flight mark is stale."""
    return GAIA_ESA_LATE_TIMEOUT_S + 3.0 * GAIA_ESA_LATE_SIDE_S + GAIA_MIRROR_TIMEOUT_S + 5.0


def _esa_flight_key(half_key) -> str | None:
    """#143: one archive half request (its cache key) as a string, for the in-flight list."""
    if not half_key:
        return None
    return json.dumps(half_key, sort_keys=True, default=str)


def count_star_peaks(img: np.ndarray, nsigma: float = 5.0) -> int:
    """2.2.14 (item 5): how many star-like peaks the image shows (local maxima of the lightly smoothed image above
    nsigma; as detect_sources, without its slow neighbor test). A rough count of the stars one could click."""
    from scipy import ndimage

    data = np.array(img, dtype=np.float32, copy=True)
    finite = np.isfinite(data)
    if not finite.any():
        return 0
    med = float(np.median(data[finite]))
    data[~finite] = med
    sigma = 1.4826 * float(np.median(np.abs(data[finite] - med)))
    if sigma <= 0:
        sigma = float(np.std(data[finite])) or 1.0
    smooth = ndimage.uniform_filter(data, size=3)
    peaks = (smooth == ndimage.maximum_filter(smooth, size=9)) & (smooth > med + nsigma * sigma / 3.0)
    peaks[:5, :] = peaks[-5:, :] = False
    peaks[:, :5] = peaks[:, -5:] = False
    return int(peaks.sum())


def gaia_row_cap(n_peaks: int | None, frame_area_deg2: float | None, query_area_deg2: float | None,
                 margin: float = 2.0) -> int:
    """2.2.14 (item 5): rows to ask Gaia for, brightest first: `margin` x the stars seen on the frame, scaled up by
    how much bigger the query area is than the frame, between GAIA_ROWS_MIN and GAIA_ROWS_MAX. Unknown counts give
    GAIA_ROWS_MAX (deep enough; the G cut still applies)."""
    try:
        n = float(n_peaks)
        ratio = float(query_area_deg2) / float(frame_area_deg2)
    except (TypeError, ValueError, ZeroDivisionError):
        return GAIA_ROWS_MAX
    if not (math.isfinite(n) and math.isfinite(ratio)) or n <= 0 or ratio <= 0:
        return GAIA_ROWS_MAX
    return int(min(GAIA_ROWS_MAX, max(GAIA_ROWS_MIN, math.ceil(margin * n * max(ratio, 1.0)))))


def polygon_area_deg2(corners) -> float:
    """Area of a small sky polygon [(ra, dec), …] in square degrees (flat-sky, around its mean Dec)."""
    pts = [(float(r), float(d)) for r, d in corners]
    if len(pts) < 3:
        return 0.0
    ra0 = pts[0][0]
    cosd = math.cos(math.radians(sum(d for _r, d in pts) / len(pts)))
    xy = [((((r - ra0 + 180.0) % 360.0) - 180.0) * cosd, d) for r, d in pts]
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]))) / 2.0


def frame_footprint(wcs: dict, saved_shape: tuple[int, int], margin: float = 0.04) -> list[tuple[float, float]] | None:
    """2.2.14 (item 5): the frame's four corners on the sky (RA, Dec, degrees) from its plate solution, pushed out
    by `margin` of the frame size (catalog positions, proper motions, a star half off the edge). None without one."""
    if not wcs:
        return None
    try:
        h, w = float(saved_shape[0]), float(saved_shape[1])
        cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
        k = 1.0 + 2.0 * margin
        xs = [cx + (x - cx) * k for x in (-0.5, w - 0.5, w - 0.5, -0.5)]
        ys = [cy + (y - cy) * k for y in (-0.5, -0.5, h - 0.5, h - 0.5)]
        ra, dec = wcs_pixel_to_sky(wcs, xs, ys)
        corners = [(float(r), float(d)) for r, d in zip(ra, dec)]
    except Exception:
        return None
    if not all(math.isfinite(r) and math.isfinite(d) for r, d in corners):
        return None
    return corners


def footprint_box(corners, ra0: float, dec0: float) -> tuple[float, float]:
    """(width along RA, height along Dec) in degrees of the RA/Dec box around (ra0, dec0) that holds the corners."""
    cosd = max(math.cos(math.radians(dec0)), 0.01)
    half_w = max(abs((((float(r) - ra0 + 180.0) % 360.0) - 180.0) * cosd) for r, _d in corners)
    half_h = max(abs(float(d) - dec0) for _r, d in corners)
    return 2.0 * half_w, 2.0 * half_h


def gaia_adql(ra_deg: float, dec_deg: float, radius_deg: float, glimit: float = 17.0, max_rows: int = 3000,
              sloan: bool = False, release: str = "DR3") -> str:
    """The ESA archive query (2.2.13's, built here for testing): a circle, G < glimit, the brightest `max_rows` stars
    with their GSPC Johnson B, V, R; 2.2.14 also asks BP-RP, for V from G where there is no GSPC.
    2.2.17 (item 1): sloan=True also asks GSPC's standardised SDSS u g r i z.
    2.4.0 step 9b: release 'DR4' or 'DR3' (the schema gaiadr4 / gaiadr3: the same column names, checked 2 Dec), and
    each row's ref_epoch (DR4 2017.5, DR3 2016.0) and variability flag (for the comp constancy gate, step 9c)."""
    schema = "gaiadr4" if release == "DR4" else "gaiadr3"
    # 2.4.0 Fable G-14 (pitfall 7): DR4's unreliable_g_photometry (about 9 million sources) as a comp exclusion
    var_cols = (", g.phot_variable_flag, g.phot_variable_score, g.unreliable_g_photometry" if release == "DR4"
                else ", g.phot_variable_flag")
    return (
        f"SELECT TOP {int(max_rows)} g.source_id, g.ra, g.dec, g.pmra, g.pmdec, g.ref_epoch, g.phot_g_mean_mag, "
        f"g.bp_rp{var_cols}, s.v_jkc_mag, s.b_jkc_mag, s.r_jkc_mag, s.i_jkc_mag, "
        # 2.4.0 Fable G-3: each magnitude's "G and BP-RP in the validated range" flag (both releases have them)
        "s.v_jkc_flag, s.b_jkc_flag, s.r_jkc_flag, s.i_jkc_flag "
        + (", s.u_sdss_mag, s.g_sdss_mag, s.r_sdss_mag, s.i_sdss_mag, s.z_sdss_mag, "
           "s.u_sdss_flag, s.g_sdss_flag, s.r_sdss_flag, s.i_sdss_flag, s.z_sdss_flag " if sloan else "") +
        f"FROM {schema}.gaia_source AS g "
        f"LEFT OUTER JOIN {schema}.synthetic_photometry_gspc AS s ON s.source_id = g.source_id "
        f"WHERE 1 = CONTAINS(POINT('ICRS', g.ra, g.dec), CIRCLE('ICRS', {ra_deg:.6f}, {dec_deg:.6f}, {radius_deg:.4f})) "
        f"AND g.phot_g_mean_mag < {glimit:.2f} "
        "ORDER BY g.phot_g_mean_mag"
    )


# 2.4.0 Fable G-8: Gaia DR4 Content and Properties paper: the archive's magnitudes are on passband v3.4; the
# recommended v3.5 is G + 0.0036, BP + 0.0060, RP + 0 (so BP-RP + 0.0060). NOT applied: v_from_gaia_g is still the DR3
# relation (Riello et al. 2021) and says so ("V from G, DR3 relation"); about 4-5 mmag, under its 0.03 mag scatter.
# Apply them only together with a published DR4 relation (then a DR3 and a DR4 series of one star stay comparable).
GAIA_DR4_V35_OFFSETS = {"G": 0.0036, "BP": 0.0060, "RP": 0.0}


def v_from_gaia_g(g: float | None, bp_rp: float | None) -> float | None:
    """Johnson V from Gaia G and BP-RP (Riello et al. 2021): G - V = -0.02704 + 0.01424 C - 0.2156 C^2 + 0.01426 C^3,
    good to about 0.03 mag, for -0.5 < BP-RP < 5. None outside."""
    if g is None or bp_rp is None or not (-0.5 < bp_rp < 5.0):
        return None
    c = bp_rp
    return g + 0.02704 - 0.01424 * c + 0.2156 * c ** 2 - 0.01426 * c ** 3


# 2.2.17 (item 1): Sloan magnitudes from Gaia DR3 G and BP-RP, for stars without GSPC (fainter than G 17.65, or no
# XP spectrum). Gaia DR3 documentation, section 5.5.1 (Carrasco & Bellazzini), Table 5.8 "SDSS12 relationships"
# (G - x as a polynomial in C = BP-RP, coefficients c0..c3/c4, and the fit's scatter sigma) and Table 5.10 (range of
# applicability). Above BP-RP 2.0 the G-g and G-r fits follow M giants only (Table 5.10 notes f, g), so for the
# dwarfs that make most comps they stop at 2.0. Outside the range: no magnitude.
#   band: (coefficients c0, c1, ..., sigma, (C min, C max))
GAIA_SDSS_POLY = {
    "SG": ((0.2199, -0.6365, -0.1548, 0.0064), 0.0745, (0.3, 2.0)),
    "SR": ((-0.09837, 0.08592, 0.1907, -0.1701, 0.02263), 0.03776, (0.0, 2.0)),
    "SI": ((-0.293, 0.6404, -0.09609, -0.002104), 0.04092, (0.5, 2.0)),
    "SZ": ((-0.4619, 0.8992, -0.08271, 0.005029), 0.041161, (-0.5, 4.5)),
}
GSPC_SDSS_COLUMNS = {"SU": "u_sdss_mag", "SG": "g_sdss_mag", "SR": "r_sdss_mag", "SI": "i_sdss_mag", "SZ": "z_sdss_mag"}


def sdss_to_prime(mags: dict) -> dict:
    """2.2.17 (item 1): SDSS 2.5 m ugriz (what Gaia's GSPC and the Gaia DR3 relations give) to the u'g'r'i'z' standard
    system (APASS, AAVSO SG/SR/SI), inverting the SDSS transformation (Tucker et al. 2006, AN 327, 821; SDSS DR7
    "jeg_photometric_eq_dr1"): g' = g - 0.060 ((g-r) - 0.53), r' = r - 0.035 ((r-i) - 0.21), i' = i - 0.041 ((r-i) - 0.21),
    z' = z + 0.030 ((i-z) - 0.09), u' = u. A band whose partner color is missing is left as it is (the change is a
    few hundredths, below the G and BP-RP relations' scatter). Keys SU/SG/SR/SI/SZ. The published equations use the
    primed colors; using the SDSS colors instead (the inverse to first order) differs by about 1 mmag."""
    g, r, i, z = (mags.get(k) for k in ("SG", "SR", "SI", "SZ"))
    out = dict(mags)
    if g is not None and r is not None:
        out["SG"] = g - 0.060 * ((g - r) - 0.53)
    if r is not None and i is not None:
        out["SR"] = r - 0.035 * ((r - i) - 0.21)
        out["SI"] = i - 0.041 * ((r - i) - 0.21)
    if i is not None and z is not None:
        out["SZ"] = z + 0.030 * ((i - z) - 0.09)
    return out


def sloan_from_gaia_g(g: float | None, bp_rp: float | None) -> dict:
    """2.2.17 (item 1): {band: (magnitude on the primed system, sigma)} from Gaia G and BP-RP with the Gaia DR3
    relations (GAIA_SDSS_POLY); bands outside their BP-RP range are left out."""
    if g is None or bp_rp is None or not (math.isfinite(g) and math.isfinite(bp_rp)):
        return {}
    raw, sig = {}, {}
    for band, (coef, sigma, (lo, hi)) in GAIA_SDSS_POLY.items():
        if lo < bp_rp < hi:
            raw[band] = g - sum(c * bp_rp ** k for k, c in enumerate(coef))
            sig[band] = sigma
    prime = sdss_to_prime(raw)
    return {b: (prime[b], sig[b]) for b in raw}


GAIA_OUT_OF_RANGE = "outside Gaia's validated range"   # 2.4.0 Fable G-3
# 2.4.0 #135: where a Gaia magnitude came from (gaia_mag_kind; the merge order MAG_SLOTS)
GAIA_SYNTH, GAIA_SYNTH_OUT, GAIA_FROM_G = "synthetic", "synthetic, outside range", "from G"
PAIR_KIND_SHARE = 0.02   # 2.4.0 #135: a pair member brighter than this share of the light sets the pair's kind


def gaia_flag_false(value) -> bool:
    """2.4.0 Fable G-3: a GSPC _flag that says no (DR4 answers true/false, DR3 1/0); empty is not "no"."""
    return str(value if value is not None else "").strip().lower() in ("false", "0", "f")


def gaia_flag_true(value) -> bool:
    return str(value if value is not None else "").strip().lower() in ("true", "1", "t")


def gaia_sloan_note(sigma: float) -> str:
    """2.2.17 (item 1): the note a Sloan magnitude from G and BP-RP carries (screen, log, report notes)."""
    return f"from Gaia G and BP-RP, \u00b1{sigma:.2f}"


def _add_gaia_sloan(mags: dict, notes: dict, row_get, g, bp_rp) -> None:
    """2.2.17 (item 1): a Gaia star's Sloan magnitudes into mags (and their notes): GSPC's standardised SDSS where the
    archive gave it (converted to the primed system), else the G and BP-RP relations."""
    gspc = {b: _num(row_get(c)) for b, c in GSPC_SDSS_COLUMNS.items()} if row_get is not None else {}
    gspc = {b: v for b, v in gspc.items() if v is not None}
    if gspc:
        for b, v in sdss_to_prime(gspc).items():
            mags[b] = v
            notes[b] = "Gaia synthetic SDSS (GSPC)"
            col = GSPC_SDSS_COLUMNS.get(b, "")
            if col and row_get is not None and gaia_flag_false(row_get(col.replace("_mag", "_flag"))):
                notes[b] += ", " + GAIA_OUT_OF_RANGE   # 2.4.0 Fable G-3
    for b, (v, sigma) in sloan_from_gaia_g(g, bp_rp).items():
        if b not in mags:
            mags[b] = v
            notes[b] = gaia_sloan_note(sigma)


def cap_brightest(stars: list[dict], max_rows: int) -> list[dict]:
    """2.2.14 (item 5): the brightest `max_rows` stars (by 'bright', the catalog's own broad-band magnitude)."""
    if len(stars) <= max_rows:
        return stars
    return sorted(stars, key=lambda s: (s.get("bright") is None, s.get("bright") or 0.0))[:int(max_rows)]


def catalog_depth(stars: list[dict], max_rows: int | None = None) -> dict:
    """2.2.14 (item 5): {n, faintest (its 'bright' magnitude), capped (the row cap was reached, so the list stops
    at 'faintest' rather than at the magnitude cut)}."""
    vals = [float(s["bright"]) for s in stars if s.get("bright") is not None]
    return {"n": len(stars), "faintest": max(vals) if vals else None,
            "capped": bool(max_rows) and len(stars) >= int(max_rows)}


def combine_gaia(esa: list[dict], deep: list[dict], max_rows: int) -> list[dict]:
    """2.2.14 (item 5): one Gaia list from the archive's GSPC answer and VizieR's deep one: a star in both keeps the
    archive's entry (GSPC B, V, R); the brightest `max_rows` are kept.
    2.4.0 step 9b: the two may be different releases (DR4 from the archive, DR3 from VizieR), whose identifiers
    differ: a deep star within GAIA_SAME_STAR_ARCSEC of an archive star (both moved to now) is that star."""
    have = {s.get("auid") for s in esa}
    grid: dict = {}
    cell = 1.5 * GAIA_SAME_STAR_ARCSEC / 3600.0   # review: wider than the match, so a pair never lies two cells apart
    placed = [s_ for s_ in esa if s_.get("ra") is not None and s_.get("dec") is not None]
    # ONE reference RA and cos(Dec) for the whole field, RA unwrapped around it (as merge_catalogs, review 2.2.13:
    # a per-star cos(Dec) far from RA 0 moves a star several cells for a sub-arcsecond change of Dec)
    ra0 = float(placed[0]["ra"]) if placed else 0.0
    cos0 = max(math.cos(math.radians(float(np.median([float(s_["dec"]) for s_ in placed])))), 0.05) if placed else 1.0

    def key(ra, dec):
        dra = ((ra - ra0 + 180.0) % 360.0) - 180.0
        return int(math.floor(dec / cell)), int(math.floor(dra * cos0 / cell))

    for s_ in placed:
        grid.setdefault(key(s_["ra"], s_["dec"]), []).append(s_)

    # 2.4.0 step 9c fix (Fable r2 S1): a deep star within GAIA_PAIR_MERGE_ARCSEC of an archive star and brighter
    # than the archive list's faintest is a twin (the archive would list it itself): dropped, never summed into the
    # pair by merge_catalogs (three equal DR4 stars with one bright DR3 entry; a twin 1.5" off for want of proper
    # motion). Fainter companions are kept, and merge_catalogs adds their light.
    esa_faint = max((float(s_["bright"]) for s_ in placed if s_.get("bright") is not None), default=None)
    pair_cells = int(math.ceil(GAIA_PAIR_MERGE_ARCSEC / (cell * 3600.0)))

    def near(st):
        if st.get("ra") is None or st.get("dec") is None:
            return False
        g1 = st.get("bright")
        # (Fable r3 N1: 0.1 mag inside the list's limit, as DR3's and DR4's G differ by a few hundredths there)
        twin_reach = (GAIA_PAIR_MERGE_ARCSEC if (g1 is not None and esa_faint is not None
                                                 and float(g1) < esa_faint - 0.1) else 0.0)
        reach = max(1, pair_cells) if twin_reach else 1
        # (Fable r3 N2: near the pole the field's one cos(Dec) understates this star's RA cells)
        reach_ra = reach if not twin_reach else int(math.ceil(
            reach * cos0 / max(math.cos(math.radians(float(st["dec"]))), 1e-3)))
        cd, cr = key(st["ra"], st["dec"])
        for dd in range(-reach, reach + 1):
            for dr in range(-reach_ra, reach_ra + 1):
                for o in grid.get((cd + dd, cr + dr), ()):
                    sep = sky_separation_arcsec(st["ra"], st["dec"], o["ra"], o["dec"])
                    if twin_reach and sep <= twin_reach:
                        return True
                    if sep > GAIA_SAME_STAR_ARCSEC:
                        continue
                    g2 = o.get("bright")
                    if g1 is not None and g2 is not None and abs(float(g1) - float(g2)) >= 1.0:
                        continue   # review: a faint companion under 1" of a bright star is another star
                    return True
        return False
    cross = any(gaia_release_of(s_.get("catalog")) != gaia_release_of(d.get("catalog"))
                for s_ in esa[:1] for d in deep[:1])
    out = list(esa) + [s for s in deep if s.get("auid") not in have and not (cross and near(s))]
    return cap_brightest(out, max(int(max_rows), len(esa)))


# 9b regression (John 2 Dec): when the Gaia ESA archive answers "too many requests" (HTTP 429; on DR4's release day
# its anonymous queue stayed full for hours), it is left alone for a while (_gaia_busy_hold: 5 min, 30 min when busy
# again within 2 h, or its own Retry-After): every Gaia request in that time goes straight to VizieR's Gaia DR3 (said,
# as DR4 not answering is), instead of waiting on the archive again.
GAIA_BUSY_HOLD_S = 30 * 60
GAIA_BUSY_FIRST_S = 5 * 60   # the first "busy" of a while holds 5 min; another within 2 h holds GAIA_BUSY_HOLD_S
_GAIA_BUSY_UNTIL = [0.0]     # time.monotonic() until which the archive is not asked
_GAIA_BUSY_LAST = [-1e9]     # time.monotonic() of the last "busy" answer
# 2.4.0 nit (John 12 Dec, a: with every catalog cached, a solve still waited 25.6 s for the archive's DR4 until it
# timed out, solve after solve): an archive that does not answer in time is left alone the same way as a busy one
_GAIA_HELD_WHY = ["busy"]    # "busy" (too many requests) or "no answer" (timed out)


def _gaia_busy_hold(retry_after=None, why: str = "busy") -> int:
    """Seconds to leave the archive alone after a "busy" answer: its own Retry-After when it gives one (1-30 min),
    else 5 min, or GAIA_BUSY_HOLD_S when it was busy within the last 2 h too. why: "busy" or "no answer" (2.4.0 nit
    a: a timeout holds the same way)."""
    import time as _t
    now = _t.monotonic()
    _GAIA_HELD_WHY[0] = why
    try:
        hold = int(float(retry_after)) if retry_after not in (None, "") else None
    except (TypeError, ValueError):
        hold = None
    if hold is None:
        hold = GAIA_BUSY_HOLD_S if now - _GAIA_BUSY_LAST[0] < 2 * 3600 else GAIA_BUSY_FIRST_S
    hold = min(max(hold, 60), GAIA_BUSY_HOLD_S)
    _GAIA_BUSY_LAST[0] = now
    _GAIA_BUSY_UNTIL[0] = now + hold
    return hold


class GaiaArchiveBusy(RuntimeError):
    """The archive said "too many requests", or (2.4.0 nit a) did not answer in time, now or within its hold."""


def gaia_archive_held() -> float:
    """Seconds left before the held archive (busy, or not answering in time) is asked again (0 when it may be)."""
    import time as _t
    return max(0.0, _GAIA_BUSY_UNTIL[0] - _t.monotonic())


class GaiaQueryRefused(RuntimeError):
    """2.4.0 step 9b: the archive answered, but refused the query (HTTP 4xx other than 429): another release on the
    same server may still answer."""


def _gaia_esa_answer(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, timeout, release, status=None):
    """2.4.0 step 9b (review S1): the archive's answer for `release`; when it refuses a DR4 query (not busy, not
    down), its DR3 is asked at once, so the night still has GSPC B, V, R. Returns (stars, the release that answered);
    status gets release/fallback when it was DR3."""
    try:
        return _gaia_esa(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, timeout, release), release
    except GaiaQueryRefused as exc:
        if release == "DR3":
            raise
        stars = _gaia_esa(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, timeout, "DR3")
        if status is not None:
            status.update(release="DR3", fallback=f"{str(exc)[:120]}; the archive's DR3 answered")
        return stars, "DR3"


def _gaia_esa(ra_deg: float, dec_deg: float, radius_deg: float, band: str, glimit: float, max_rows: int,
              timeout: float, release: str = "DR3") -> list[dict]:
    """The ESA archive's answer; 2.4.0 Fable G-7: for DR4, when the archive is busy or does not answer (not when it
    refuses the query), its ARI Heidelberg mirror is asked before the night drops to DR3 (gaia_dr4_mirror)."""
    import time as _time
    t0 = _time.monotonic()
    try:
        return _gaia_esa_main(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, timeout, release)
    except GaiaQueryRefused:
        raise
    except Exception as exc:
        if release != "DR4":
            raise
        left = GAIA_ESA_BUDGET_S - (_time.monotonic() - t0)
        if left < GAIA_MIRROR_MIN_S:
            raise   # independent review R1-5: a slow archive leaves no time for the mirror; VizieR's DR3 answers
        try:
            return gaia_dr4_mirror(ra_deg, dec_deg, radius_deg, band, glimit, max_rows,
                                   min(GAIA_MIRROR_TIMEOUT_S, left))
        except Exception:
            raise exc   # the archive's own failure (its type says busy or down); the mirror did not answer either


# 2.4.0 Fable G-7 (live 6 Dec): of ESA's DR4 partner centres, ARI Heidelberg's TAP serves gaiadr4.gaia_source,
# vari_summary, spurious_signal, all_source_flags and dr3_neighbourhood, but no synthetic photometry (so every V is
# from G and BP-RP, as the VizieR DR3 fallback's already were) and its ADQL wants an unqualified ORDER BY; AIP's
# answered 502. Its vari_summary does not answer by source_id within a minute (no G spreads there), while
# all_source_flags + spurious_signal answer 106 stars in about 1 s: so the class comes with the stars and the binary /
# instrumental answer by source_id; a flagged star with no named class only fills in (its spread is not known). A mirror answer keeps the night on DR4 (and the constancy gate on) but is never cached: the next solve
# asks ESA again for the synthetic magnitudes.
GAIA_MIRROR_TAP = "https://gaia.ari.uni-heidelberg.de/tap/sync"
GAIA_MIRROR_NAME = "ARI Heidelberg mirror"
GAIA_MIRROR_TIMEOUT_S = 15.0
# independent review R1-5: the ESA archive and its mirror together leave the VizieR DR3 fallback its 18 s inside the
# solve's 45 s (CATALOG_TIMEOUT_S); the mirror is asked only when at least GAIA_MIRROR_MIN_S of that is left
GAIA_ESA_BUDGET_S = 45.0 - 18.0
GAIA_MIRROR_MIN_S = 5.0


def gaia_mirror_adql(ra_deg, dec_deg, radius_deg, glimit, max_rows) -> str:
    return (f"SELECT TOP {int(max_rows)} source_id, ra, dec, pmra, pmdec, ref_epoch, phot_g_mean_mag, bp_rp, "
            "phot_variable_flag, phot_variable_score, phot_variable_best_class, unreliable_g_photometry "
            "FROM gaiadr4.gaia_source "
            f"WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra_deg:.6f}, {dec_deg:.6f}, {radius_deg:.4f})) "
            f"AND phot_g_mean_mag < {glimit:.2f} ORDER BY phot_g_mean_mag")


def gaia_dr4_mirror(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, timeout):
    """Gaia DR4 from the ARI mirror: the stars with their variability class (V from G), then the binary /
    instrumental answer by source_id. No G spreads (see above). The list's .mirror names it."""
    import time as _time
    import urllib.parse

    t_end = _time.monotonic() + float(timeout)

    def left():
        return max(2.0, t_end - _time.monotonic())

    def ask(adql):
        data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv",
                                       "QUERY": adql}).encode("ascii")
        body = _http_post(GAIA_MIRROR_TAP, data, timeout=left())
        why = archive_answer_problem(body, None, "the ARI Gaia mirror")
        if why:
            raise RuntimeError(why)
        return body.decode("utf-8", errors="replace")

    text = ask(gaia_mirror_adql(ra_deg, dec_deg, radius_deg, min(float(glimit), GAIA_ESA_G), max_rows))
    if not text.strip() or "source_id" not in text.splitlines()[0]:
        raise RuntimeError("the ARI Gaia mirror's answer is not a star list")
    stars = CatalogRows(parse_gaia_csv(text, band, release="DR4"))
    for st in stars:
        st["service"] = str(st.get("service") or "").replace("ESA Gaia archive (DR4)",
                                                             f"Gaia DR4 ({GAIA_MIRROR_NAME})")
    stars.mirror = GAIA_MIRROR_NAME
    details = GaiaVarDetails()
    for st in stars:
        gv = st.get("gaia_var") or {}
        if gv.get("flag") not in (None, "", "NON_VARIABLE", "NOT_AVAILABLE"):
            details[str(st["auid"]).rsplit(" ", 1)[-1]] = (str(gv.get("cls") or "").strip(), None)
    ids = gaia_var_extra_ids(details)
    if ids:
        _ask_gaia_var_extra(details, ids, left(), url=GAIA_MIRROR_TAP)
    else:
        details.extra_why = ""
    out = add_gaia_var_details(stars, (details, ""))
    for st in out:
        gv = st.get("gaia_var") or {}
        if gv.get("flag") == "VARIABLE" and str(gv.get("cls") or "").upper() in GAIA_FILL_CLASSES:
            gv["details"] = False   # its G spread is not known here: it only fills in
    if details:
        out.var_missing = f"the {GAIA_MIRROR_NAME} gives no G spreads"
    out.mirror = GAIA_MIRROR_NAME
    return out


def _gaia_esa_main(ra_deg: float, dec_deg: float, radius_deg: float, band: str, glimit: float, max_rows: int,
                   timeout: float, release: str = "DR3") -> list[dict]:
    import time as _time
    import urllib.parse

    t_main = _time.monotonic()
    held = gaia_archive_held()
    if held > 0:
        raise GaiaArchiveBusy(("the Gaia ESA archive did not answer in time" if _GAIA_HELD_WHY[0] == "no answer"
                               else "the Gaia ESA archive was busy (too many requests)")
                              + f"; it is asked again in about {max(1, round(held / 60))} min")
    adql = gaia_adql(ra_deg, dec_deg, radius_deg, glimit, max_rows, sloan=is_sloan(band),
                     release=release)   # 2.2.17 (item 1); 2.4.0 step 9b (release)
    import urllib.error

    query = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": adql})
    var_job = _start_gaia_var_details(ra_deg, dec_deg, radius_deg, glimit, timeout) if release == "DR4" else None
    try:
        body = _http_get("https://gea.esac.esa.int/tap-server/tap/sync?" + query, timeout=timeout)
    except urllib.error.HTTPError as exc:
        # 2.4.0 step 9a: "too many requests" (DR4 release day) or a server error, in plain words
        why = archive_answer_problem(b"", exc.code, "the Gaia ESA archive")
        if exc.code == 429:
            hold = _gaia_busy_hold((exc.headers or {}).get("Retry-After") if exc.headers is not None else None)
            raise GaiaArchiveBusy("the Gaia ESA archive is busy (too many requests); Gaia DR3 from VizieR for the "
                                  f"next {max(1, round(hold / 60))} min") from None
        if not why and 400 <= exc.code < 500:
            # 2.4.0 step 9b: the query itself was refused (a table or column this release does not have)
            raise GaiaQueryRefused(f"the Gaia ESA archive refused the {release} query (HTTP {exc.code})") from None
        raise RuntimeError(why or f"the Gaia ESA archive answered HTTP {exc.code}") from None
    except Exception as exc:
        # 2.4.0 nit (John 12 Dec, a): no answer in time: left alone like a busy archive (5 min, 30 when it happens
        # again within 2 h), so the next solves go straight on (the mirror, else VizieR's DR3) instead of waiting
        import socket
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(reason, (TimeoutError, socket.timeout)) \
                or "timed out" in str(exc).lower():
            hold = _gaia_busy_hold(why="no answer")
            raise TimeoutError(f"the Gaia ESA archive did not answer in {float(timeout):.0f} s; it is left alone for "
                               f"{max(1, round(hold / 60))} min") from None
        raise
    why = archive_answer_problem(body, None, "the Gaia ESA archive")
    if why:
        # 2.4.0 step 9a (John 28 Nov: the archive closed for DR4 answered 200 with its notice page, and the log said
        # "field larger than field limit (131072)")
        raise RuntimeError(why)
    text = body.decode("utf-8", errors="replace")
    stars = parse_gaia_csv(text, band, release=release)
    # #143: a late ask whose main answer came after the on-time wait: its side questions get the late time
    late_side = _esa_is_late(timeout) and (_time.monotonic() - t_main) > GAIA_ESA_TIMEOUT_S
    side_timeout = float(timeout) if late_side else min(float(timeout), GAIA_ESA_TIMEOUT_S)
    if release == "DR4":
        # 2.4.0 Fable G-3 (b); independent review R1-5: inside what is left of this query's own timeout
        # #143: when the main answer itself came late (nobody is waiting any more), the side questions get
        # GAIA_ESA_LATE_SIDE_S, so the late answer comes back whole and is kept; an answer on time keeps the on-time
        # caps, so a slow side question never costs a night the archive answered in time (Fable R1 M2)
        if late_side:
            stars = add_dr3_b(stars, GAIA_ESA_LATE_SIDE_S)
        else:
            stars = add_dr3_b(stars, min(GAIA_DR3_B_TIMEOUT_S,
                                         max(2.0, side_timeout - (_time.monotonic() - t_main))))
    if var_job is not None:
        # Fable R1 m2: on a late answer the details get GAIA_ESA_LATE_SIDE_S past the main answer, not only what is
        # left of the main query's timeout
        stars = add_gaia_var_details(stars, var_job.result(var_job.elapsed() + GAIA_ESA_LATE_SIDE_S,
                                                           after=GAIA_ESA_LATE_SIDE_S)
                                     if late_side else var_job.result(side_timeout))
    return stars


# 2.4.0 Fable G-3 (b): ESA's DR4 known issue: synthetic B was published only for BP-RP 0.5 to 2.8 (should be -0.5 to
# 2.8), so blue stars have V and R but no B. Such a star's B comes from its Gaia DR3 entry (dr3_neighbourhood,
# probable_match), named Gaia DR3 (mag_from; #144). Live 6 Dec (S033 field, 0.5 deg, G < 15): 2 of 736 stars, both
# BP-RP 0.4-0.45, and DR3 flags their B outside its validated range too (said).
GAIA_DR3_B_TIMEOUT_S = 10.0
# 2.4.0 #144 (15 Dec, from the DR4 synthetic photometry paper, Bellazzini et al. 2026, arXiv 2612.05304): the DR4
# GSPC gives JKC V, R, I only for G 10.0-18.8, and leaves out stars its quality cuts drop (RUWE, variability, too few
# transits); the paper sends users to DR3's standardized photometry for them. Live 15 Dec, HD 219134 field: 26 of the
# 36 stars brighter than G 11 had no DR4 GSPC V, and DR3 GSPC had V for 35 of them (HD 219134 itself: 5.564), agreeing
# with DR4 to a few mmag where both have it. So the DR3 side question also asks DR3 GSPC V, R, I (and B) for the DR4
# stars whose V would otherwise come from G, within DR3's GSPC range (G <= GAIA_DR3_GSPC_G_MAX): their place in the
# #135 order is then Gaia DR3 GSPC (before APASS DR9), as the order says.
GAIA_DR3_GSPC_G_MAX = 17.65
GAIA_DR4_GSPC_G_MIN = 10.0   # DR4 GSPC JKC V/R/I start here (paper Table 1)
# Fable R1 (#144) S1: only the stars brighter than DR4's limit are asked: a star in DR4's range that DR4's quality
# cuts left out (variable, RUWE, flux excess) is left out on purpose, and its DR3 synthetic V is often a blend (live:
# 100 % blended BP transits, up to 0.7 mag too bright); it keeps V from G, after APASS DR9.
GAIA_DR3_MATCH_DMAG = 0.1   # Fable R1 M2: a DR4-DR3 match whose G differs more than this is not used
DR3_GSPC_BANDS = ("V", "B", "R", "I")
GAIA_DR3_NAME = "Gaia DR3"   # Fable R1 M1: the source a DR3 value is named by (panel, series, colors)


def dr3_b_adql(source_ids) -> str:
    """The DR3 side question: DR3 GSPC B (#G-3) and, 2.4.0 #144, V, R, I with their flags, by DR4 source id, nearest
    probable match first (Fable R1 M2)."""
    ids = ",".join(str(int(x)) for x in source_ids)
    return ("SELECT n.source_id, n.angular_distance, n.magnitude_difference, s.v_jkc_mag, s.v_jkc_flag, s.b_jkc_mag, "
            "s.b_jkc_flag, s.r_jkc_mag, s.r_jkc_flag, s.i_jkc_mag, s.i_jkc_flag FROM gaiadr4.dr3_neighbourhood AS n "
            "JOIN gaiadr3.synthetic_photometry_gspc AS s ON s.source_id = n.dr3_source_id "
            f"WHERE n.probable_match = 'true' AND n.source_id IN ({ids}) ORDER BY n.source_id, n.angular_distance")


def _dr3_gspc_wanted(st) -> str:
    """#144: what a DR4 star needs from DR3 GSPC: "all" (V from G and brighter than DR4's GSPC limit, G 10), "B" (GSPC
    V but no B: the DR4 GSPC's blue-star gap; within DR3's G 17.65, Fable R1 m1), or ""."""
    m = st.get("mags") or {}
    try:
        g = float(st.get("bright"))
    except (TypeError, ValueError):
        g = None
    if gaia_mag_kind(st, "V") == GAIA_FROM_G or "V from G" in str(st.get("service") or ""):
        return "all" if g is not None and g < GAIA_DR4_GSPC_G_MIN else ""
    if "V" in m and "B" not in m:
        return "" if g is not None and g > GAIA_DR3_GSPC_G_MAX else "B"
    return ""


# Fable R1 (#144) S2: DR3's synthetic magnitudes never change, so each answer is kept by DR4 source id in a small
# file beside the field cache (pruned with it after CATALOG_CACHE_DAYS without a new answer, and removed by Clear
# cached catalogs; held in memory only while the cache is off): a later solve whose side question fails still has
# them, and a star's V does not flip between solves. {"<DR4 source id>": row (the answer's columns) or {} (none)}.
# Fable R2 M1: one lock around reading and writing it (two solves' archive threads can meet here, #143).
_DR3_GSPC_MEMO: dict = {}
_DR3_GSPC_LOCK = threading.Lock()
DR3_GSPC_STORE = "dr3_gspc_by_dr4_id.json"


def _dr3_gspc_store_path() -> str:
    return os.path.join(CATALOG_CACHE_DIR, DR3_GSPC_STORE)


def _dr3_gspc_load() -> dict:
    """A copy of the kept DR3 answers (read from the file once per cache folder)."""
    with _DR3_GSPC_LOCK:
        if catalog_cache_active() and _DR3_GSPC_MEMO.get("__loaded__") != _dr3_gspc_store_path():
            fresh = {}
            try:
                with open(_dr3_gspc_store_path(), encoding="utf-8") as f:
                    got = json.load(f)
                if isinstance(got, dict):
                    fresh = {k: v for k, v in got.items() if isinstance(v, dict)}
            except (OSError, ValueError):
                pass
            fresh.update({k: v for k, v in _DR3_GSPC_MEMO.items() if k != "__loaded__"})
            _DR3_GSPC_MEMO.clear()
            _DR3_GSPC_MEMO.update(fresh)
            _DR3_GSPC_MEMO["__loaded__"] = _dr3_gspc_store_path()
        return dict(_DR3_GSPC_MEMO)


def _dr3_gspc_save(new: dict) -> None:
    _dr3_gspc_load()
    with _DR3_GSPC_LOCK:
        _DR3_GSPC_MEMO.update(new)
        if not catalog_cache_active():
            return
        data = {k: v for k, v in _DR3_GSPC_MEMO.items() if k != "__loaded__"}
        try:
            os.makedirs(CATALOG_CACHE_DIR, exist_ok=True)
            tmp = f"{_dr3_gspc_store_path()}.{os.getpid()}.{threading.get_ident()}.part"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, _dr3_gspc_store_path())
        except OSError as exc:
            CATALOG_CACHE_ERRORS.append(f"the Gaia DR3 synthetic magnitudes ({exc})")


def dr3_gspc_forget() -> None:
    """Fable R2 m1: Clear cached catalogs also clears the kept DR3 answers in memory."""
    with _DR3_GSPC_LOCK:
        _DR3_GSPC_MEMO.clear()


def add_dr3_b(stars, timeout: float):
    """The DR3 side question for a DR4 answer: fills B for the DR4 stars with GSPC V but no B (Fable G-3), and (2.4.0
    #144) V, R, I and B from DR3 GSPC for the stars brighter than DR4's GSPC limit (G 10), whose V would otherwise come
    from G. Their source is named Gaia DR3 (rec["mag_dr3"]); they take the Gaia-synthetic place before APASS DR9. Each
    answer is kept by DR4 source id (they never change); only the stars not yet kept are asked. A failure leaves those
    stars as they were and says why in .b_missing (that answer is used tonight, not cached)."""
    want = {}
    for st in stars:
        need = _dr3_gspc_wanted(st)
        if need:
            sid = str(st.get("auid") or "").rsplit(" ", 1)[-1]
            if sid.isdigit():
                want[sid] = (st, need)
    if not want:
        return stars
    out = stars if isinstance(stars, CatalogRows) else CatalogRows(stars)
    memo = _dr3_gspc_load()
    for sid in [k for k in want if k in memo]:
        _fill_dr3(*want.pop(sid), memo[sid])
    if not want:
        return out
    import csv
    import io
    import urllib.parse

    data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv",
                                   "QUERY": dr3_b_adql(want)}).encode("ascii")
    try:
        body = _http_post("https://gea.esac.esa.int/tap-server/tap/sync", data, timeout=timeout)
        why = archive_answer_problem(body, None, "the Gaia ESA archive")
        if why:
            raise RuntimeError(why)
        reader = csv.DictReader(io.StringIO(body.decode("utf-8", errors="replace")))
        if "source_id" not in (reader.fieldnames or []):
            raise RuntimeError("the Gaia ESA archive did not answer the DR3 synthetic-magnitude question")
        rows: dict = {}
        for row in reader:
            sid = str(row.get("source_id") or "").strip()
            if sid not in want or sid in rows:
                continue   # nearest probable match first (ORDER BY); the rest of a star's rows are not used
            dmag = _num(row.get("magnitude_difference"))
            if dmag is not None and abs(dmag) > GAIA_DR3_MATCH_DMAG:
                rows[sid] = {}   # Fable R1 M2: not the same star (a blend or a split): not used
                continue
            rows[sid] = {k: v for k, v in row.items() if k.endswith(("_jkc_mag", "_jkc_flag"))}
        rows.update({sid: {} for sid in want if sid not in rows})   # DR3 has none for them: not asked again
        for sid, (st, need) in want.items():
            _fill_dr3(st, need, rows[sid])
        try:
            _dr3_gspc_save(rows)
        except Exception as exc:   # never a reason to call tonight's answer missing (Fable R2 M1)
            CATALOG_CACHE_ERRORS.append(f"the Gaia DR3 synthetic magnitudes ({exc})")
    except Exception as exc:
        out.b_missing = (str(exc).splitlines() or [exc.__class__.__name__])[0][:160]
    return out


def _fill_dr3(st, need, row) -> None:
    """#144: one star's DR3 GSPC answer (row: the answer's columns, {} when DR3 has none) into its DR4 record."""
    if not row:
        return
    if need == "B":
        b = _num(row.get("b_jkc_mag"))
        if b is not None and "B" not in st["mags"]:
            _set_dr3_mag(st, "B", b, row.get("b_jkc_flag"), "")   # Fable R2 m2: named Gaia DR3, no second note
        return
    vals = {k: _num(row.get(f"{k.lower()}_jkc_mag")) for k in DR3_GSPC_BANDS}
    if vals["V"] is None:
        return   # no DR3 GSPC V either: V from G stays
    st["mags"].pop("V", None)
    st.setdefault("mag_kind", {}).pop("V", None)
    for k in DR3_GSPC_BANDS:
        if vals[k] is not None:
            _set_dr3_mag(st, k, vals[k], row.get(f"{k.lower()}_jkc_flag"), "")
    st["service"] = _re.sub(r" \(V from G[^)]*\)", "", str(st.get("service") or "")) + \
        " (Johnson from Gaia DR3 GSPC)"


def _set_dr3_mag(st, band, value, flag, note):
    """#144: one DR3 GSPC magnitude into a DR4 star's record (its kind, the DR3 mark, its note, the star's mag on that
    band's night)."""
    st["mags"][band] = value
    out_of_range = gaia_flag_false(flag)
    text = ", ".join(x for x in (note, GAIA_OUT_OF_RANGE if out_of_range else "") if x)
    if text:
        st.setdefault("mag_notes", {})[band] = text
    else:
        (st.get("mag_notes") or {}).pop(band, None)
    st.setdefault("mag_kind", {})[band] = GAIA_SYNTH_OUT if out_of_range else GAIA_SYNTH   # 2.4.0 #135
    if band not in st.setdefault("mag_dr3", []):
        st["mag_dr3"].append(band)   # Fable R1 M1: named Gaia DR3 where the source is said
    if st.get("band") == band:
        st["mag"] = value
        st["label"] = f"{value:.1f}"


def mag_from(rec: dict, band: str, catalog: str) -> str:
    """#144 (Fable R1 M1): the name of where a record's magnitude in `band` came from: Gaia DR3 for a DR3 value in a
    DR4 record, else the catalog."""
    return GAIA_DR3_NAME if is_gaia(catalog) and band in (rec.get("mag_dr3") or ()) else catalog


def fetch_gaia_dr3(ra_deg: float, dec_deg: float, radius_deg: float, band: str = "V", glimit: float = 17.0,
                   max_rows: int = 3000, polygon=None, status: dict | None = None, wait_s: float | None = None,
                   on_late=None, cache_key: dict | None = None) -> list[dict]:
    """Gaia DR3 (fetch_gaia with release='DR3'); kept under its old name."""
    return fetch_gaia(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, polygon, status, wait_s, on_late,
                      cache_key, release="DR3")


def _half_keepable(got) -> bool:
    """A Gaia half's answer that may be saved for its field: whole, with every DR4 side answer (2.2.16 item 2; 2.4.0
    step 9c, Fable G-2/G-3/G-7/G-10; #143: one rule for a half on time and a late one)."""
    return bool(got and got[0] == "ok" and got[1] and not getattr(got[1], "incomplete", "")
                and not getattr(got[1], "var_missing", "") and not getattr(got[1], "var_extra_missing", "")
                and not getattr(got[1], "b_missing", "") and not getattr(got[1], "mirror", ""))


def fetch_gaia(ra_deg: float, dec_deg: float, radius_deg: float, band: str = "V", glimit: float = 17.0,
               max_rows: int = 3000, polygon=None, status: dict | None = None, wait_s: float | None = None,
               on_late=None, cache_key: dict | None = None, release: str = "DR4") -> list[dict]:
    """Gaia (DR4 by default from 2.4.0 step 9b; DR3 for a series made with it) from the ESA archive, with
    Johnson-Kron-Cousins synthetic photometry (GSPC) where it exists. Positions are at each row's ref_epoch (DR4
    2017.5, DR3 2016.0) and are moved to now with Gaia proper motions.
    2.2.14 (item 5): asked deeper than the archive's 3000 brightest (glimit > 17, more rows, or the frame's
    footprint `polygon`), the archive's GSPC part and VizieR's deep part are fetched at the same time and combined
    (see GAIA_DEEP_G); either one alone still answers. Stars without GSPC get V from G and BP-RP (no B, R: colors
    only from GSPC, item 1).
    2.2.16 (item 2): wait_s caps how long the deep half is waited for (the solve's own deadline); with on_late, a
    deep half still running then is not lost: it gets its own longer timeout, finishes in the background, and
    on_late(combined stars or None, error text or "") is called when it ends. The answer returned meanwhile is the
    archive half alone and status["deep"] says "still running". cache_key (the field cache's key for this request):
    each half is read from / saved to the cache on its own, so a half that answered is kept even when the other
    did not (the ESA archive sometimes refuses a big field), and only the missing half is asked next time.
    2.4.0 step 9b: release 'DR4' asks the archive's DR4 (the deep half stays VizieR's Gaia DR3, which has no DR4
    copy yet: those stars stay "Gaia DR3", combined by position); when DR4's archive half does not answer, the
    whole answer is Gaia DR3 (status["release"] says which release answered, status["fallback"] why)."""
    import threading
    import time as _time

    band = _band_for(band)
    release = release if release in GAIA_RELEASES else "DR4"
    if status is not None:
        status["release"] = release
    deep = glimit > GAIA_ESA_G or max_rows > GAIA_ESA_ROWS or bool(polygon)
    if not deep:
        try:
            got = _gaia_esa_answer(ra_deg, dec_deg, radius_deg, band, glimit, max_rows, GAIA_ESA_TIMEOUT_S, release,
                                   status)[0]
            if status is not None and getattr(got, "var_missing", ""):
                status["var_missing"] = got.var_missing   # 2.4.0 step 9c: said in the catalog Log line
            if status is not None and getattr(got, "var_extra_missing", ""):
                status["var_extra_missing"] = got.var_extra_missing   # 2.4.0 Fable G-2/G-10
            if status is not None and getattr(got, "mirror", ""):
                status["mirror"] = got.mirror   # 2.4.0 Fable G-7
            if status is not None and getattr(got, "b_missing", ""):
                status["b_missing"] = got.b_missing   # independent review R1-5: said in the catalog Log line
            return got
        except Exception as exc:
            # ESA archive slow or down (25 s, 2.2.13: so the fallback still fits in the solve's 45 s): same stars from
            # the VizieR copy of Gaia DR3 (2.4.0 step 9b: also when DR4 was asked; said in status).
            if status is not None and release != "DR3":
                status.update(release="DR3", fallback=f"Gaia {release} did not answer ({str(exc).splitlines()[0][:120]})")
            try:
                return fetch_gaia_dr3_vizier(ra_deg, dec_deg, radius_deg, band, glimit, max_rows)
            except Exception as exc2:
                raise ConnectionError(f"Gaia archive: {exc}\nVizieR Gaia DR3: {exc2}") from exc2
    # The archive part on the circle through the frame's corners (from the frame's center) when they are known.
    esa_radius = (max(sky_separation_arcsec(ra_deg, dec_deg, r, d) for r, d in polygon) / 3600.0
                  if polygon else radius_deg)
    box = footprint_box(polygon, ra_deg, dec_deg) if polygon else None
    results: dict = {}

    def run(key, fn):
        try:
            results[key] = ("ok", fn())
        except Exception as exc:
            results[key] = ("error", exc)

    # 2.2.16 (item 2): with a background finish (on_late) the deep half gets its own, longer timeout; on 15 Oct the
    # 18 s one (per VizieR host) most likely cut it off and only the archive's 3000 stars to G 17.2 came back.
    deep_timeout = GAIA_VIZIER_LATE_TIMEOUT_S if on_late is not None else GAIA_VIZIER_TIMEOUT_S
    times: dict = {}
    t0 = _time.monotonic()

    def run_timed(key, fn):
        run(key, fn)
        times[key] = _time.monotonic() - t0

    # The archive half does not depend on the deep cut or the row cap.
    # 2.4.0 step 9b: the archive half's cache is per release (the deep half is always VizieR's DR3)
    half_keys = ({"esa": dict({k: v for k, v in cache_key.items() if k not in ("max_rows", "glimit")}, half="esa"),
                  # the deep half is VizieR's DR3 whichever release was asked: one cache entry for both
                  "deep": dict({k: v for k, v in cache_key.items() if k not in ("release", "var")}, half="deep",
                               catalog="Gaia DR3",   # Fable G: the DR3 half keeps DR3's cache version
                               v=CATALOG_CACHE_VERSION_BY.get("Gaia DR3", CATALOG_CACHE_VERSION))}
                 if cache_key else {})
    from_cache = {}
    for h, hk in half_keys.items():
        hit = catalog_cache_load(hk)
        if hit is not None:
            results[h] = ("ok", hit)
            times[h] = 0.0
            from_cache[h] = True
    esa_release = {}   # 2.4.0 step 9b: the release the archive half answered with (DR3 when it refused DR4)
    esa_status: dict = {}
    # 2.4.0 #143: with a background finish the archive half is asked with the late timeout (it may answer after the
    # solve); one ask per field at a time: a solve while an earlier one is still out waits for that one instead
    esa_late = on_late is not None
    esa_timeout = GAIA_ESA_LATE_TIMEOUT_S if esa_late else GAIA_ESA_TIMEOUT_S
    flight = _esa_flight_key(half_keys.get("esa")) if (esa_late and "esa" not in from_cache) else None
    earlier, own = None, None
    if flight:
        # Fable R1 M1/m1: check and mark under one lock; a solve of the same field while an ask is out waits on
        # that ask's result (a stand-in job below), so it gets the stars too; a stale mark is replaced
        with _ESA_FLIGHT_LOCK:
            entry = _ESA_IN_FLIGHT.get(flight)
            if entry is not None and _time.monotonic() - entry["t0"] < _esa_late_wait():
                earlier = entry
            else:
                own = {"t0": _time.monotonic(), "done": threading.Event(), "result": None, "release": None,
                       "esa_status": {}, "saved": None}
                _ESA_IN_FLIGHT[flight] = own
    esa_earlier = earlier is not None

    def esa_job():
        args = (ra_deg, dec_deg, esa_radius, band, min(glimit, GAIA_ESA_G), GAIA_ESA_ROWS, esa_timeout)
        try:
            esa_release["r"] = release
            return _gaia_esa(*args, release)
        except GaiaQueryRefused as exc:
            if release == "DR3":
                raise
            # review: the archive refused DR4: its DR3 half (kept under the DR3 half's own key, so the night's later
            # solves read it instead of fetching it again)
            dr3_key = ({k: v for k, v in dict(half_keys["esa"], catalog="Gaia DR3",
                                              v=CATALOG_CACHE_VERSION_BY.get("Gaia DR3", CATALOG_CACHE_VERSION)
                                              ).items() if k != "var"}
                       if half_keys else None)   # (9c review S8: the DR3 archive half's own key)
            stars = catalog_cache_load(dr3_key) if dr3_key else None
            if stars is None:
                stars = _gaia_esa(*args, "DR3")
                if dr3_key and stars and not getattr(stars, "incomplete", ""):
                    catalog_cache_save(dr3_key, stars)
            esa_release["r"] = "DR3"
            esa_status.update(release="DR3", fallback=f"{str(exc)[:120]}; the archive's DR3 answered")
            return stars

    def run_esa():
        # #143: the in-flight mark comes off however the ask ends (only this ask's own mark: Fable R1 m1), and the
        # solves waiting on it get its result
        try:
            run_timed("esa", esa_job)
        finally:
            if own is not None:
                got = results.get("esa")
                saved_own = None
                # Fable R2 N1: the asking solve alone writes the field's archive half (whether on time or late);
                # the solves waiting on it read what it did
                if half_keys and esa_release.get("r", release) == release and _half_keepable(got):
                    saved_own = catalog_cache_save(half_keys["esa"], got[1])
                own.update(result=got, release=esa_release.get("r", release), esa_status=dict(esa_status),
                           saved=saved_own)
                with _ESA_FLIGHT_LOCK:
                    if _ESA_IN_FLIGHT.get(flight) is own:
                        _ESA_IN_FLIGHT.pop(flight, None)
                own["done"].set()

    def wait_earlier():
        # #143 (Fable R1 M1): this solve's archive half is the earlier ask's answer, when it comes
        earlier["done"].wait(max(1.0, _esa_late_wait() - (_time.monotonic() - earlier["t0"])))
        got = earlier.get("result")
        if got and got[0] == "ok":
            # Fable R2 nit: this solve's own star dicts (the list keeps its notes: b_missing, mirror, ...)
            rows = copy.copy(got[1])
            rows[:] = [dict(st) for st in got[1]]
            got = ("ok", rows)
        esa_release["r"] = earlier.get("release") or release
        esa_status.update(earlier.get("esa_status") or {})
        times["esa"] = _time.monotonic() - t0
        results["esa"] = got if got else ("error", TimeoutError("the earlier ask for this field did not finish"))

    jobs = {"esa": threading.Thread(target=wait_earlier if esa_earlier else run_esa, daemon=True),
            "deep": threading.Thread(target=run_timed, daemon=True, args=("deep", lambda: fetch_gaia_dr3_vizier(
                ra_deg, dec_deg, radius_deg, band, glimit, max_rows, box, deep=True, timeout=deep_timeout)))}
    jobs = {h: t for h, t in jobs.items() if h not in from_cache}
    for t in jobs.values():
        t.start()
    limit = GAIA_ESA_TIMEOUT_S + 2.0 * GAIA_VIZIER_TIMEOUT_S if wait_s is None else max(float(wait_s), 1.0)
    for h, t in jobs.items():
        lim = limit
        if h == "esa" and esa_earlier:
            # Fable R2 N3: a solve waiting on an earlier ask holds only what is left of the on-time wait from that
            # ask's start; the stars then come with the late report
            lim = min(limit, max(0.5, GAIA_ESA_TIMEOUT_S - (_time.monotonic() - earlier["t0"])))
        t.join(max(0.0, lim - (_time.monotonic() - t0)))
    snap = dict(results)   # #143: read once; a half that answers after this is a late one
    saved_halves = {}
    entry = own if own is not None else earlier   # #143: the in-flight ask this solve's archive half comes from
    for h in jobs:
        got = snap.get(h)
        if h == "esa" and esa_release.get("r", release) != release:
            continue   # 2.4.0 step 9b: DR3 stars are never kept as this release's archive half
        if h == "esa" and entry is not None:
            if got is not None and entry["done"].wait(5.0) and entry.get("saved") is not None:
                saved_halves[h] = entry["saved"]   # Fable R2 N1: written once, by the asking solve
            continue
        if h in half_keys and _half_keepable(got):
            saved_halves[h] = catalog_cache_save(half_keys[h], got[1])   # 2.2.16 (item 2): each half on its own
    esa_pending = esa_late and "esa" in jobs and "esa" not in snap   # #143: still being asked, in the background
    esa = snap.get("esa", ("error", TimeoutError("no answer")))
    viz_now = snap.get("deep")   # 2.2.16 (review): read once, then decide whether it is still running
    pending = viz_now is None and "deep" in jobs and jobs["deep"].is_alive() and on_late is not None
    viz = viz_now or ("error", TimeoutError("no answer"))
    if status is not None and esa_status:
        status.update(esa_status)   # the archive refused DR4 and answered DR3
    if status is not None and esa[0] == "ok" and getattr(esa[1], "var_missing", ""):
        status["var_missing"] = esa[1].var_missing   # 2.4.0 step 9c: said in the catalog Log line
    if status is not None and esa[0] == "ok" and getattr(esa[1], "var_extra_missing", ""):
        status["var_extra_missing"] = esa[1].var_extra_missing   # 2.4.0 Fable G-2/G-10
    if status is not None and esa[0] == "ok" and getattr(esa[1], "mirror", ""):
        status["mirror"] = esa[1].mirror   # 2.4.0 Fable G-7
    if status is not None and esa[0] == "ok" and getattr(esa[1], "b_missing", ""):
        status["b_missing"] = esa[1].b_missing   # independent review R1-5
    if status is not None and esa_pending:
        # #143: the archive is slow: tonight starts with the deep half's Gaia DR3, the archive's stars come later.
        # "esa_wait" says it (the catalog line's words); a DR4 ask also says DR3 stands in for now (Fable R1 M4: a
        # DR3 ask is still DR3, no "in place of")
        secs = _time.monotonic() - t0
        wait_words = ((f"Gaia {release} is still answering an earlier ask for this field"
                       if esa_earlier else
                       f"Gaia {release} has not answered yet after {secs:.0f} s (the ESA archive is slow)")
                      + "; its stars are put to use by themselves when they come")
        status["esa_wait"] = wait_words
        if release != "DR3":
            status.update(release="DR3", fallback=wait_words)
    elif status is not None and esa[0] != "ok" and release != "DR3":
        # 2.4.0 step 9b: DR4's archive half did not answer: tonight's Gaia stars are the deep half's Gaia DR3
        status.update(release="DR3", fallback=f"Gaia {release} did not answer "
                                              f"({str(esa[1]).splitlines()[0][:120]})")
    if status is not None:
        # 2.2.14 (review S3): which half answered, so the solve can say what is missing tonight.
        status.update({"esa": "ok" if esa[0] == "ok" else ("still running" if esa_pending   # #143
                                                            else str(esa[1]).splitlines()[0][:120]),
                       "deep": "ok" if viz[0] == "ok" else ("still running" if pending
                                                            else str(viz[1]).splitlines()[0][:120]),
                       "esa_faintest": max((s_.get("bright") or 0.0 for s_ in esa[1]), default=None) if esa[0] == "ok"
                       else None,
                       # 2.2.16 (item 2): per-half timings and counts for the log
                       "esa_s": times.get("esa"), "deep_s": times.get("deep"),
                       "esa_n": len(esa[1]) if esa[0] == "ok" else None,
                       "deep_n": len(viz[1]) if viz[0] == "ok" else None,
                       "esa_cached": bool(from_cache.get("esa")), "deep_cached": bool(from_cache.get("deep")),
                       "cache_failed": [h for h, ok in saved_halves.items() if not ok],
                       "incomplete": {h: getattr(snap[h][1], "incomplete", "") for h in ("esa", "deep")
                                      if snap.get(h, ("",))[0] == "ok" and getattr(snap[h][1], "incomplete", "")}})
    late_halves = [h for h, on in (("esa", esa_pending), ("deep", pending)) if on]
    if late_halves:
        esa_now, viz_then = esa, viz

        def finish():
            # 2.2.16 (item 2): the deep half, past the solve's deadline; #143: the archive half too (either or both).
            waits = {"deep": deep_timeout * 2.0 + 5.0, "esa": _esa_late_wait() + 5.0}
            for h in late_halves:
                jobs[h].join(waits[h])
            gone = f"no answer within {_time.monotonic() - t0:.0f} s"
            late = {h: results.get(h, ("error", TimeoutError(gone))) for h in late_halves}
            saved = {}   # per late half: True / False whether it was written (absent: no cache in use, or not kept)
            for h, got in late.items():
                if h == "esa" and esa_release.get("r", release) != release:
                    continue   # step 9b: DR3 stars are never kept as this release's archive half
                if h == "esa" and entry is not None:
                    entry["done"].wait(5.0)
                    if entry.get("saved") is not None:
                        saved[h] = entry["saved"]   # Fable R2 N1: written once, by the asking solve
                    continue
                if h in half_keys and _half_keepable(got):
                    saved[h] = catalog_cache_save(half_keys[h], got[1])
            esa_fin = late.get("esa", esa_now)
            viz_fin = late.get("deep", viz_then)
            if status is not None:
                if "deep" in late:
                    status["deep_late"] = "ok" if late["deep"][0] == "ok" else str(late["deep"][1]).splitlines()[0][:120]
                    status["deep_s"] = times.get("deep")
                if "esa" in late:
                    status["esa_late"] = "ok" if late["esa"][0] == "ok" else str(late["esa"][1]).splitlines()[0][:120]
                    status["esa_s"] = times.get("esa")
            # 2.2.16 (review): what really happened: cached or not, and the archive half's state, said apart.
            # "cached" (Fable R1 m4): None when no save was tried for any late half (no cache in use, or nothing
            # whole to keep); else True only when every late half was written; each half also on its own below
            cached = (None if not saved else
                      (all(saved.values()) and all(h in saved for h in late_halves)))
            incomplete = "; ".join(str(getattr(late[h][1], "incomplete", "")) for h in late_halves
                                   if late[h][0] == "ok" and getattr(late[h][1], "incomplete", ""))
            extra = {"cached": cached, "incomplete": incomplete, "halves": list(late_halves),
                     "deep_cached": saved.get("deep"),   # #143: the deep half on its own, when both came late
                     "esa_cached": saved.get("esa"),     # Fable R1 M5: the archive half on its own
                     "no_cache": not half_keys,          # Fable R1 m5: the field cache is off
                     "archive_missing": "" if esa_fin[0] == "ok" else str(esa_fin[1]).splitlines()[0][:160]}
            if "esa" in late:
                e = late["esa"]
                extra.update(esa_arrived=e[0] == "ok", esa_release=esa_release.get("r", release),
                             esa_earlier=esa_earlier,   # Fable R2 nit: the ask was an earlier solve's
                             esa_error="" if e[0] == "ok" else str(e[1]).splitlines()[0][:160],
                             esa_n=len(e[1]) if e[0] == "ok" else 0,
                             n_gspc=sum(1 for st in e[1] if (st.get("mags") or {}).get("V") is not None
                                        and gaia_mag_kind(st, "V") != GAIA_FROM_G) if e[0] == "ok" else 0,
                             # Fable R3 n2: a write that failed (saved False) is worded by the app's own branch
                             esa_not_kept=("" if e[0] != "ok" or saved.get("esa") is not None or not half_keys else
                                           (f"from the {e[1].mirror}, with no synthetic photometry"
                                            if getattr(e[1], "mirror", "") else
                                            "; ".join(x for x in (getattr(e[1], "b_missing", ""),
                                                                  getattr(e[1], "var_missing", ""),
                                                                  getattr(e[1], "var_extra_missing", ""),
                                                                  getattr(e[1], "incomplete", "")) if x))
                                           or ("the archive refused DR4; its DR3 answered"
                                               if esa_release.get("r", release) != release else "not saved")))
            try:
                if any(late[h][0] == "ok" for h in late_halves):   # a late half that answered (else None: none)
                    on_late(combine_gaia(esa_fin[1] if esa_fin[0] == "ok" else [],
                                         viz_fin[1] if viz_fin[0] == "ok" else [], max_rows),
                            "" if all(late[h][0] == "ok" for h in late_halves) else
                            "; ".join(str(late[h][1]).splitlines()[0][:160] for h in late_halves
                                      if late[h][0] != "ok"), extra)
                else:
                    on_late(None, "; ".join(str(late[h][1]).splitlines()[0][:160] for h in late_halves), extra)
            except Exception:
                pass

        threading.Thread(target=finish, daemon=True).start()
    if esa[0] != "ok" and viz[0] != "ok":
        # Fable R1 m3: each half worded on its own
        esa_words = (("still answering an earlier ask for this field" if esa_earlier else
                      "still being asked in the background") if esa_pending else str(esa[1]))
        viz_words = "still being asked in the background" if pending else str(viz[1])
        raise ConnectionError(f"Gaia archive ({release}): {esa_words}\nVizieR Gaia DR3: {viz_words}")
    return combine_gaia(esa[1] if esa[0] == "ok" else [], viz[1] if viz[0] == "ok" else [], max_rows)


def parse_gaia_csv(text: str, band: str = "V", release: str = "DR3") -> list[dict]:
    """The ESA archive's CSV answer as SHOBS-P star records (2.2.14: split out of fetch_gaia_dr3 for testing).
    2.4.0 step 9b: named and labelled by release ("Gaia DR4 <source_id>"); proper motion from each row's own
    ref_epoch (DR4 2017.5), never an assumed 2016.0; the variability flag and score kept ("gaia_var")."""
    import csv
    import io

    band = _band_for(band)
    column = {"V": "v_jkc_mag", "B": "b_jkc_mag", "R": "r_jkc_mag"}.get(band)
    sloan = is_sloan(band)   # 2.2.17 (item 1)
    stars = []
    for row in csv.DictReader(io.StringIO(text)):
        ra = _num(row.get("ra"))
        dec = _num(row.get("dec"))
        g = _num(row.get("phot_g_mean_mag"))
        if ra is None or dec is None or g is None:
            continue
        epoch = _num(row.get("ref_epoch")) or GAIA_REF_EPOCH.get(release, 2016.0)   # 2.4.0 step 9b
        pos0 = (ra, dec, epoch)   # 2.2.16 (item 2)
        ra, dec = _pm_to_now(ra, dec, row.get("pmra"), row.get("pmdec"), epoch)
        mags = {k: _num(row.get(c)) for k, c in (("V", "v_jkc_mag"), ("B", "b_jkc_mag"), ("R", "r_jkc_mag"),
                                                 ("I", "i_jkc_mag"))}   # 2.4.0 Fable G-3: I kept in the record
        mags = {k: v for k, v in mags.items() if v is not None}
        notes: dict = {}
        kinds = {k: GAIA_SYNTH for k in mags}   # 2.4.0 #135
        for k in list(mags):
            if gaia_flag_false(row.get(f"{k.lower()}_jkc_flag")):
                notes[k] = GAIA_OUT_OF_RANGE   # 2.4.0 Fable G-3: said in the star's line, used as before
                kinds[k] = GAIA_SYNTH_OUT   # 2.4.0 #135: GSPC still (keeps its place before APASS DR9)
        v_note = ""
        if "V" not in mags:
            # 2.2.14 (item 5): no synthetic photometry (fainter than G 17.65, or no XP spectrum): V from G and BP-RP.
            v_g = v_from_gaia_g(g, _num(row.get("bp_rp")))
            if v_g is not None:
                mags = {"V": v_g}
                notes = {}
                kinds = {"V": GAIA_FROM_G}   # 2.4.0 #135
                # 2.4.0 step 9b: with DR4 photometry the relation is still DR3's (Riello et al. 2021) until ESA
                # publishes DR4's; said in the star's service line
                v_note = " (V from G)" if release == "DR3" else " (V from G, DR3 relation)"
        if sloan:
            _add_gaia_sloan(mags, notes, row.get, g, _num(row.get("bp_rp")))   # 2.2.17 (item 1)
        mag = mags.get(band) if band == "V" or sloan else _num(row.get(column))
        cat = gaia_catalog(release)
        star = {"auid": f"{cat} {row.get('source_id', '')}", "label": f"{mag:.1f}" if mag is not None else "",
                "ra": ra, "dec": dec, "mag": mag, "mags": mags, "band": band, "catalog": cat, "bright": g,
                "service": f"ESA Gaia archive ({release})" + v_note,
                "pm": (_num(row.get("pmra")), _num(row.get("pmdec"))), "pos0": pos0}
        kinds = {k: v for k, v in kinds.items() if k in mags}
        if kinds:
            star["mag_kind"] = kinds   # 2.4.0 #135
        if gaia_flag_true(row.get("unreliable_g_photometry")):
            star["gaia_unreliable_g"] = True   # 2.4.0 Fable G-14 (7): never a suggested comp (gaia_gate: out)
        flag = str(row.get("phot_variable_flag") or "").strip()
        score = _num(row.get("phot_variable_score"))
        if flag or score is not None:
            star["gaia_var"] = {"flag": flag, "score": score, "release": release}   # step 9c's constancy gate
            if "phot_variable_best_class" in row or "iqr_mag_g_fov" in row:
                # 2.4.0 step 9c: the class and G spread when the answer carries them (tests; the archive gets them
                # from gaia_var_details_adql, merged in by add_gaia_var_details)
                star["gaia_var"].update(cls=str(row.get("phot_variable_best_class") or "").strip(),
                                        iqr=_num(row.get("iqr_mag_g_fov")), details=True)
        if notes:
            star["mag_notes"] = notes
        stars.append(star)
    if not stars and "error" in text.lower():
        raise ValueError("Gaia archive: " + text.strip()[:300])
    return stars


# ---- 2.4.0 step 9c (#69): the Gaia DR4 constancy gate ---------------------------------------------------------
# John, 4 Dec 2026 (19:24): TIERED. Gaia DR4 flags about a quarter of the bright stars VARIABLE, most of them
# SOLARLIKE (spots) or unclassified with a G spread of a few mmag (S033 field, 1 deg, G < 14: 1323 NON_VARIABLE,
# 141 POSSIBLE ~6 mmag, 229 SOLARLIKE ~8 mmag, 191 unclassified ~36 mmag, 51 S, 30 LPV, 17 ECL, 6 DSCT). So:
#   out   - a named periodic class (anything but SOLARLIKE / S / no class), or a G spread (IQR of the G field-of-view
#           photometry, vari_summary.iqr_mag_g_fov) of GAIA_GATE_IQR or more: never a suggested comp or check;
#   fill  - POSSIBLE, or VARIABLE as SOLARLIKE / S / no class under that spread: used only when the clean stars run
#           short (the S line says so);
#   clean - NON_VARIABLE, NOT_AVAILABLE, or no DR4 entry at all (a DR3 night, VizieR's deep stars).
# Only DR4 counts (DR3's flag has no class or spread). Without the details answer a flagged star is only "fill".
GAIA_GATE_IQR = 0.020
GAIA_FILL_CLASSES = ("", "SOLARLIKE", "S")
GAIA_CLASS_WORDS = {
    "SOLARLIKE": "solar-like (starspots)", "S": "short-timescale", "ECL": "eclipsing binary",
    "LPV": "long-period variable", "DSCT|SXPHE": "δ Scuti / SX Phe", "DSCT": "δ Scuti", "ELL": "ellipsoidal",
    "ACV": "α² CVn", "RR": "RR Lyrae", "CEP": "Cepheid", "T2CEP": "type II Cepheid", "ACEP": "anomalous Cepheid",
    "YSO": "young stellar object", "RS": "RS CVn", "BCEP": "β Cephei", "SPB": "slowly pulsating B star",
    "GDOR": "γ Doradus", "CV": "cataclysmic variable", "WD": "white dwarf", "BE|GCAS|SDOR|WR": "eruptive (Be/γ Cas)",
    "RCB": "R CrB", "MICROLENSING": "microlensing event", "SN": "supernova", "AGN": "AGN", "QSO": "quasar",
}
GAIA_VAR_DETAILS_ROWS = 20000
GAIA_VAR_AFTER_S = 8.0   # how long the details may come after the main answer (they usually come together)
# 2.4.0 Fable review G-2 / G-10 (John 6 Dec): a second, short question about the flagged stars the gate would
# otherwise keep or put out by spread alone (no named class): Gaia's own instrumental-signal indicators
# (gaiadr4.spurious_signal: Spearman correlation of the G photometry with the IPD model and with the flux excess
# factor; ESA: 16 % of VARIABLE sources have scan-law periods, treat as a flag) and its non-single-star bits
# (gaiadr4.all_source_flags.non_single_star: 1 astrometric, 2 spectroscopic, 4 eclipsing, 8 resolved pair; checked
# live 6 Dec on the S033 field: every eclipsing-bit star there is also VARIABLE / ECL).
#   - a G spread of GAIA_GATE_IQR up to GAIA_SPURIOUS_MAX_IQR with |correlation| >= GAIA_SPURIOUS_CORR: "fill", not
#     "out" ("spread may be instrumental"); a bigger spread stays out (live 6 Dec, S033 and HAT-P-32 b fields: those
#     are 0.1-0.9 mag spreads, crowded or blended stars); about 3 stars a 1-degree field move;
#   - the eclipsing bit: "out"; any other bit: a plain note in the words, the tier unchanged.
# The 20 mmag spread cut stays as it is (John 6 Dec: comps are G 9-14, where it works).
GAIA_SPURIOUS_CORR = 0.5
GAIA_SPURIOUS_MAX_IQR = 0.100
GAIA_NSS_ECLIPSING = 4
GAIA_NSS_WORDS = {1: "astrometric", 2: "spectroscopic", 4: "eclipsing", 8: "resolved pair"}
GAIA_EXTRA_TIMEOUT_S = 20.0


def gaia_var_details_adql(ra_deg: float, dec_deg: float, radius_deg: float, glimit: float = 17.0) -> str:
    """2.4.0 step 9c: the class and G spread of every star DR4 does not call NON_VARIABLE in the circle. Asked beside
    the main query, not joined into it: the join made the main query about three times slower (12 s -> 31-43 s on
    the S033 field, 4 Dec), this one alone takes about as long as the main one and runs at the same time."""
    return (
        f"SELECT TOP {GAIA_VAR_DETAILS_ROWS} g.source_id, g.phot_variable_best_class, v.iqr_mag_g_fov "
        "FROM gaiadr4.gaia_source AS g LEFT OUTER JOIN gaiadr4.vari_summary AS v ON v.source_id = g.source_id "
        f"WHERE 1 = CONTAINS(POINT('ICRS', g.ra, g.dec), CIRCLE('ICRS', {ra_deg:.6f}, {dec_deg:.6f}, {radius_deg:.4f})) "
        f"AND g.phot_g_mean_mag < {glimit:.2f} AND g.phot_variable_flag <> 'NON_VARIABLE' "
        "ORDER BY g.phot_g_mean_mag"
    )


def parse_gaia_var_details(text: str) -> dict:
    """{source_id: (class, iqr or None)} from the details answer's CSV. An answer without the source_id column (an
    error page, an empty body) raises, so it is never taken for "no star varies here" (review M3)."""
    import csv
    import io

    reader = csv.DictReader(io.StringIO(text))
    if "source_id" not in (reader.fieldnames or []):
        raise ValueError("Gaia archive (variability): " + (text.strip()[:200] or "an empty answer"))
    out = GaiaVarDetails()
    for row in reader:
        sid = str(row.get("source_id") or "").strip()
        if sid:
            out[sid] = (str(row.get("phot_variable_best_class") or "").strip(), _num(row.get("iqr_mag_g_fov")))
    return out


class GaiaVarDetails(dict):
    """{source_id: (class, iqr)}; 2.4.0 Fable G-2/G-10: .extra {source_id: (non_single_star or None, ipd, exf)} from
    gaia_var_extra_adql, .extra_why why it is missing ("" when asked and answered)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.extra: dict = {}
        self.extra_why = "not asked"


# 2.4.0 Fable G-9 (a): Gaia DR4's transit candidates (gaiadr4.vari_planetary_transit, 1,007 stars, live 6 Dec): kept
# whole on disk (48 kB; a release table, asked again after GAIA_TRANSITS_DAYS), so a comp candidate that Gaia lists as
# a transit candidate is named and left out. Never used as an ephemeris (the reference times are 2016-2018 and the
# table has no errors: G-9 (b)).
GAIA_TRANSITS_FILE = os.path.join(os.path.expanduser("~"), ".shobs_p_cache", "gaia_dr4_transits.json")
GAIA_TRANSITS_DAYS = 180.0
_GAIA_TRANSITS: dict = {}


GAIA_TRANSITS_RETRY_S = 3600.0   # independent review R1-5: a failed fetch is tried again after an hour, not every solve


def gaia_transit_table_in_background() -> None:
    """independent review R1-5: gaia_transit_table(fetch=True) on a daemon thread, one at a time."""
    import threading
    if _GAIA_TRANSITS.get("busy"):
        return
    _GAIA_TRANSITS["busy"] = True

    def run():
        try:
            gaia_transit_table(fetch=True)
        finally:
            _GAIA_TRANSITS["busy"] = False
    threading.Thread(target=run, daemon=True).start()


def gaia_transit_table(fetch: bool = True, timeout: float = 15.0) -> dict | None:
    """{source_id: (period d, depth mmag)} from memory, the file, or (fetch=True) the ESA archive; None when not
    known (a failed fetch is not remembered as "no candidates")."""
    import time as _time
    if "t" in _GAIA_TRANSITS:
        return _GAIA_TRANSITS["t"]
    if not fetch and _time.monotonic() - _GAIA_TRANSITS.get("looked", -1e9) < 60.0:
        return _GAIA_TRANSITS.get("old")   # (the gate asks for every star: the file is looked at once a minute at most)
    _GAIA_TRANSITS["looked"] = _time.monotonic()
    try:
        with open(GAIA_TRANSITS_FILE, encoding="utf-8") as fh:
            payload = json.load(fh)
        table = {str(k): (float(v[0]), float(v[1])) for k, v in (payload.get("rows") or {}).items()}
        if _time.time() - float(payload.get("created", 0)) <= GAIA_TRANSITS_DAYS * 86400.0:
            _GAIA_TRANSITS["t"] = table
            return table
        # independent review R1-5: an expired file is kept in use until a new table is in (a release table does not
        # change; the refresh only picks up a corrected release)
        _GAIA_TRANSITS["old"] = table
    except Exception:
        pass
    if not fetch or _time.monotonic() - _GAIA_TRANSITS.get("failed", -1e9) < GAIA_TRANSITS_RETRY_S:
        return _GAIA_TRANSITS.get("old")
    import csv
    import io
    import urllib.parse
    data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY":
                                   "SELECT source_id, transit_period, transit_depth FROM gaiadr4.vari_planetary_transit"
                                   }).encode("ascii")
    try:
        body = _http_post("https://gea.esac.esa.int/tap-server/tap/sync", data, timeout=timeout)
        reader = csv.DictReader(io.StringIO(body.decode("utf-8", errors="replace")))
        if "source_id" not in (reader.fieldnames or []):
            raise ValueError("no table")
        table = {}
        for row in reader:
            p_, d_ = _num(row.get("transit_period")), _num(row.get("transit_depth"))
            if str(row.get("source_id") or "").strip() and p_ is not None and d_ is not None:
                table[str(row["source_id"]).strip()] = (p_, d_)
        if len(table) < 100:
            raise ValueError("cut short")   # a cut-off answer is never kept as the whole table
    except Exception:
        _GAIA_TRANSITS["failed"] = _time.monotonic()   # independent review R1-5: not asked again at every solve
        return _GAIA_TRANSITS.get("old")
    _GAIA_TRANSITS["t"] = table
    try:
        os.makedirs(os.path.dirname(GAIA_TRANSITS_FILE), exist_ok=True)
        tmp = GAIA_TRANSITS_FILE + f".{os.getpid()}.part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"created": _time.time(), "rows": {k: list(v) for k, v in table.items()}}, fh)
        os.replace(tmp, GAIA_TRANSITS_FILE)
    except Exception:
        pass
    return table


GAIA_EXTRA_MAX_IDS = 1000   # independent review R1-5: about 10 s live (6 Dec); the rest are judged as before


def gaia_var_extra_ids(details) -> list:
    """The flagged stars whose verdict the extra answer can change: no named class (or SOLARLIKE / S). At most
    GAIA_EXTRA_MAX_IDS: those the answer can rescue (G spread 20 to 100 mmag) first, then the rest."""
    ids = [sid for sid, (cls, _iqr) in details.items() if str(cls or "").strip().upper() in GAIA_FILL_CLASSES]

    def rescuable(sid):
        iqr = details[sid][1]
        try:
            return GAIA_GATE_IQR <= float(iqr) < GAIA_SPURIOUS_MAX_IQR
        except (TypeError, ValueError):
            return False
    ids.sort(key=lambda sid: not rescuable(sid))
    return ids[:GAIA_EXTRA_MAX_IDS]


def gaia_var_extra_adql(source_ids) -> str:
    """2.4.0 Fable G-2/G-10: non-single-star bits and the two instrumental correlations, by source_id (about 10 s
    for 1,000 stars, live 6 Dec; a position join took 51 s)."""
    ids = ",".join(str(int(x)) for x in source_ids)
    return (
        "SELECT f.source_id, f.non_single_star, s.phot_g_corr_ipd, s.phot_g_corr_exf "
        "FROM gaiadr4.all_source_flags AS f LEFT OUTER JOIN gaiadr4.spurious_signal AS s ON s.source_id = f.source_id "
        f"WHERE f.source_id IN ({ids})"
    )


def parse_gaia_var_extra(text: str) -> dict:
    """{source_id: (non_single_star or None, ipd or None, exf or None)}; refuses a non-answer like the details."""
    import csv
    import io

    reader = csv.DictReader(io.StringIO(text))
    if "source_id" not in (reader.fieldnames or []):
        raise ValueError("Gaia archive (binaries, instrumental signal): " + (text.strip()[:200] or "an empty answer"))
    out = {}
    for row in reader:
        sid = str(row.get("source_id") or "").strip()
        if not sid:
            continue
        nss = _num(row.get("non_single_star"))
        out[sid] = (int(nss) if nss is not None else None, _num(row.get("phot_g_corr_ipd")),
                    _num(row.get("phot_g_corr_exf")))
    return out


class _GaiaVarJob:
    """The details query on its own thread; result(timeout) gives ({source_id: (class, iqr)} or None, why)."""

    def __init__(self, fn):
        import threading
        import time as _time

        self._t0 = _time.monotonic()
        self._out = (None, "no answer")
        self._thread = threading.Thread(target=self._run, args=(fn,), daemon=True)
        self._thread.start()

    def _run(self, fn):
        try:
            self._out = (fn(self._partial), "")
        except Exception as exc:
            if self._out[0] is None:
                self._out = (None, (str(exc).splitlines() or [exc.__class__.__name__])[0][:160])

    def elapsed(self) -> float:
        """Seconds since the details were asked (#143: a late answer's wait is counted from here)."""
        import time as _time
        return _time.monotonic() - self._t0

    def _partial(self, details):
        """2.4.0 Fable G-2/G-10: the details are kept as soon as they are in, so a slow extra question never costs
        them (their .extra_why says the extra answer is still out)."""
        self._out = (details, "")

    def result(self, timeout: float, after: float = GAIA_VAR_AFTER_S):
        """Waits until `timeout` from the start, and at most `after` seconds from now (review nit: the main answer
        is back; a slow details answer does not hold the solve, it is asked again next time)."""
        import time as _time

        left = float(timeout) - (_time.monotonic() - self._t0)
        self._thread.join(max(0.5, min(left, float(after))))
        if self._thread.is_alive():
            if self._out[0] is not None:
                return self._out   # the details are in; the extra answer is not (its .extra_why says so)
            return None, f"no answer within {_time.monotonic() - self._t0:.0f} s"
        return self._out


def _start_gaia_var_details(ra_deg, dec_deg, radius_deg, glimit, timeout):
    import urllib.parse

    import urllib.error

    def fetch(partial=lambda d: None):
        adql = gaia_var_details_adql(ra_deg, dec_deg, radius_deg, min(float(glimit), GAIA_ESA_G))
        query = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": adql})
        try:
            body = _http_get("https://gea.esac.esa.int/tap-server/tap/sync?" + query, timeout=timeout)
        except urllib.error.HTTPError as exc:
            # review S9: in plain words. (No hold of its own: it is only ever asked beside the main query, which
            # sets the hold on its own 429 and is not asked at all during one, so neither is this.)
            if exc.code == 429:
                raise RuntimeError("the Gaia ESA archive is busy (too many requests)") from None
            raise RuntimeError(archive_answer_problem(b"", exc.code, "the Gaia ESA archive")
                               or f"the Gaia ESA archive answered HTTP {exc.code}") from None
        why = archive_answer_problem(body, None, "the Gaia ESA archive")
        if why:
            raise RuntimeError(why)
        details = parse_gaia_var_details(body.decode("utf-8", errors="replace"))
        ids = gaia_var_extra_ids(details)
        if not ids:
            details.extra_why = ""
        else:
            details.extra_why = "no answer yet"
            # independent review R1-13: the solve thread gets a copy, never the object the extra answer fills
            partial(copy.copy(details))
            _ask_gaia_var_extra(details, ids, min(float(timeout), GAIA_ESA_LATE_SIDE_S if _esa_is_late(timeout)
                                                  else GAIA_EXTRA_TIMEOUT_S))   # #143: late ask
        return details

    if gaia_transit_table(fetch=False) is None:
        # 2.4.0 Fable G-9 (a); independent review R1-5: on its own thread, so it never holds the details or the solve;
        # a table that comes later than tonight's answer is used from the next solve on
        gaia_transit_table_in_background()
    return _GaiaVarJob(fetch)


def _ask_gaia_var_extra(details, ids, timeout, url: str = "https://gea.esac.esa.int/tap-server/tap/sync"):
    """2.4.0 Fable G-2/G-10: fills details.extra; on any failure leaves it empty with .extra_why in plain words (the
    gate then judges by class and spread alone, as before: nothing gets in that would not have)."""
    import urllib.error
    import urllib.parse

    data = urllib.parse.urlencode({"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv",
                                   "QUERY": gaia_var_extra_adql(ids)}).encode("ascii")
    try:
        body = _http_post(url, data, timeout=timeout)
        why = archive_answer_problem(body, None, "the Gaia ESA archive")
        if why:
            raise RuntimeError(why)
        details.extra = parse_gaia_var_extra(body.decode("utf-8", errors="replace"))
        details.extra_why = ""
    except urllib.error.HTTPError as exc:
        details.extra_why = (archive_answer_problem(b"", exc.code, "the Gaia ESA archive")
                             or f"the Gaia ESA archive answered HTTP {exc.code}")
    except Exception as exc:
        details.extra_why = (str(exc).splitlines() or [exc.__class__.__name__])[0][:160]


def add_gaia_var_details(stars: list, answer) -> list:
    """Each DR4 star's class and G spread from the details answer ((details, why), as _GaiaVarJob.result gives).
    Without it the stars are kept, flagged stars get details=False (gaia_gate then only lets them fill in), and the
    list says why in .var_missing, so it is used tonight but never cached (_cacheable, fetch_gaia's halves)."""
    details, why = answer if isinstance(answer, tuple) else (answer, "")
    out = stars if isinstance(stars, CatalogRows) else CatalogRows(stars)
    if isinstance(stars, CatalogRows):
        out.incomplete = stars.incomplete
    missing = 0
    transits = gaia_transit_table(fetch=False) or {}   # 2.4.0 Fable G-9 (a)
    for st in out:
        gv = st.get("gaia_var")
        if not gv or gv.get("release") != "DR4":
            continue
        flagged = gv.get("flag") not in ("NON_VARIABLE", "NOT_AVAILABLE", "")
        sid = str(st.get("auid") or "").rsplit(" ", 1)[-1]
        if sid in transits:
            gv["transit"] = {"period": transits[sid][0], "depth": transits[sid][1]}
        if details is None or (flagged and sid not in details):
            # review M3: a flagged star the answer does not list (cut short) is never taken as "no class, no spread"
            if flagged:
                gv["details"] = False
                missing += details is not None
            continue
        cls, iqr = details.get(sid, ("", None))
        gv.update(cls=cls, iqr=iqr, details=True)
        extra = getattr(details, "extra", None)
        if extra and sid in extra:   # 2.4.0 Fable G-2/G-10
            nss, ipd, exf = extra[sid]
            gv.update(nss=nss, ipd=ipd, exf=exf)
    extra_why = getattr(details, "extra_why", "") if details is not None else ""
    if extra_why and extra_why != "not asked":
        out.var_extra_missing = extra_why   # 2.4.0 Fable G-2/G-10
    if details is None:
        out.var_missing = why or "no answer"
    elif missing:
        out.var_missing = f"the answer left out {missing} flagged star{'s' if missing != 1 else ''}"
    elif len(details) >= GAIA_VAR_DETAILS_ROWS:
        out.var_missing = f"the answer stopped at {GAIA_VAR_DETAILS_ROWS:,} rows"
    return out


# ---- 2.4.0 step 9c fix (John 4 Dec 20:44, call A): Gaia DR4 close pairs -------------------------------------------
# DR4 resolves pairs DR3 listed as one star (9c regression, S033 2Dec26: S4 = Gaia DR4 439075232527136896, G 13.87,
# is half of a 0.44" pair with ...137024, G 13.44; DR3 had one star, G 13.40). Both halves fall in one aperture, so a
# half's own V (14.18) was about a magnitude fainter than what the aperture measures. Gaia stars closer than
# GAIA_PAIR_MERGE_ARCSEC (under any night's seeing at SHOBS-P's scales) become one catalog star: summed light in
# every band all members have, the brightest member's name, the light-weighted position. Fable r1 S4 / John 21:40:
# DR3 lists too (pairs DR3 itself resolves, ~0.6-2"), and DR4 + DR3 deep stars together: done in merge_catalogs, on
# every Gaia list (cached or not; the caches keep the catalogs' own rows), after combine_gaia has dropped the deep
# DR3 twins of the archive's stars star by star.
GAIA_PAIR_MERGE_ARCSEC = 2.0
# 2.4.0 Fable G-14 (pitfall 5): ESA lists 118,920 pairs under 120 mas in DR4's gaia_source that are one star listed
# twice; summing them would count its light twice. Two entries of the same release under GAIA_DUPLICATE_ARCSEC with
# G within GAIA_DUPLICATE_DG are one star: the second is dropped, not added.
GAIA_DUPLICATE_ARCSEC = 0.12
GAIA_DUPLICATE_DG = 0.10
_GATE_RANK = {"clean": 0, "fill": 1, "out": 2}


def _sum_mags(values) -> float:
    return -2.5 * math.log10(sum(10.0 ** (-0.4 * float(m)) for m in values))


def merge_close_gaia_pairs(stars: list, sep_arcsec: float = GAIA_PAIR_MERGE_ARCSEC, ours=None) -> list:
    """2.4.0 step 9c fix (call A): Gaia stars (any release, mixed too) closer than sep_arcsec to each other merged
    into one star (groups chain: A-B and B-C are one star). Other stars, and lone ones, are kept as they are. The
    combined star keeps the brightest member's name, proper motion and record keys; its mags are the summed light of
    the bands every member has (a band one member lacks is dropped: its sum is not known); its position is the
    light-weighted mean (by "bright": Gaia's G, Tycho-2's VT; pos0 moved by the same offset); its Gaia DR4 variability record is the member's that the
    constancy gate ranks worst (a varying half varies the pair; "of" names that member); "pair" names the others and
    the farthest one's separation from the brightest. The answer keeps the list's type and its incomplete /
    var_missing notes. ours: which catalogs' stars are paired (default: Gaia's; merge_close_tycho_pairs: Tycho-2's, where
    "pair" also has "parts", each star's own name and magnitudes, the brightest first)."""
    ours = ours or is_gaia
    idx = [k for k, s_ in enumerate(stars) if ours(s_.get("catalog")) and s_.get("ra") is not None
           and s_.get("dec") is not None and s_.get("bright") is not None]
    if len(idx) < 2:
        return stars
    ra0 = float(stars[idx[0]]["ra"])
    cos0 = max(math.cos(math.radians(float(np.median([float(stars[k]["dec"]) for k in idx])))), 0.05)
    cell = 1.5 * sep_arcsec / 3600.0   # Fable r1 S2: wider than the match (one cos(Dec) for the field)

    def unwrap(ra):
        return ((float(ra) - ra0 + 180.0) % 360.0) - 180.0

    grid: dict = {}
    for k in idx:
        s_ = stars[k]
        grid.setdefault((int(math.floor(float(s_["dec"]) / cell)), int(math.floor(unwrap(s_["ra"]) * cos0 / cell))),
                        []).append(k)
    # 2.4.0 Fable G-14 (5): duplicates first (dropped, never summed)
    dup: set = set()
    for (cd, cr), ks in grid.items():
        for dd in (-1, 0, 1):
            for dr in (-1, 0, 1):
                for j in grid.get((cd + dd, cr + dr), ()):
                    for k in ks:
                        if j <= k or j in dup or k in dup:
                            continue
                        a, b = stars[k], stars[j]
                        if (a.get("catalog") == b.get("catalog") and is_gaia(a.get("catalog"))
                                and abs(float(a["bright"]) - float(b["bright"])) <= GAIA_DUPLICATE_DG
                                and sky_separation_arcsec(a["ra"], a["dec"], b["ra"], b["dec"])
                                <= GAIA_DUPLICATE_ARCSEC):
                            dup.add(j if float(a["bright"]) <= float(b["bright"]) else k)
    if dup:
        idx = [k for k in idx if k not in dup]
        grid = {key: [k for k in ks if k not in dup] for key, ks in grid.items()}
    parent = {k: k for k in idx}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for (cd, cr), ks in grid.items():
        for dd in (-1, 0, 1):
            for dr in (-1, 0, 1):
                for j in grid.get((cd + dd, cr + dr), ()):
                    for k in ks:
                        if j <= k:
                            continue
                        a, b = stars[k], stars[j]
                        if sky_separation_arcsec(a["ra"], a["dec"], b["ra"], b["dec"]) <= sep_arcsec:
                            parent[find(j)] = find(k)
    groups: dict = {}
    for k in idx:
        groups.setdefault(find(k), []).append(k)
    groups = {g: ks for g, ks in groups.items() if len(ks) > 1}
    if not groups and not dup:
        return stars
    merged_at, drop = {}, set(dup)
    for ks in groups.values():
        ks = sorted(ks, key=lambda k_: float(stars[k_]["bright"]))
        members = [stars[k_] for k_ in ks]
        head = members[0]
        new = dict(head)
        w_ = np.array([10.0 ** (-0.4 * float(m["bright"])) for m in members])
        w_ = w_ / w_.sum()
        new_ra = (ra0 + float(np.sum(w_ * np.array([unwrap(m["ra"]) for m in members])))) % 360.0
        new_dec = float(np.sum(w_ * np.array([float(m["dec"]) for m in members])))
        if head.get("pos0") is not None:
            r0, d0, ep = head["pos0"]
            new["pos0"] = ((float(r0) + unwrap(new_ra) - unwrap(head["ra"])) % 360.0,
                           float(d0) + new_dec - float(head["dec"]), ep)
        new["ra"], new["dec"] = new_ra, new_dec
        new["bright"] = _sum_mags(m["bright"] for m in members)
        mags = {}
        for band_ in (head.get("mags") or {}):
            vals = [(m.get("mags") or {}).get(band_) for m in members]
            if vals[0] is not None and not is_gaia(head.get("catalog")):
                # 2.4.0 #173: a Tycho-2 star without BT has no V or B of its own: taken to have the head's color (in
                # V the color term is 0.09 x (BT - VT), so that moves the sum by hundredths at most)
                vals = [v if v is not None else float(m["bright"]) + float(vals[0]) - float(head["bright"])
                        for v, m in zip(vals, members)]
            if all(v is not None and math.isfinite(float(v)) for v in vals):
                mags[band_] = _sum_mags(vals)
        new["mags"] = mags
        if head.get("mag_dr3"):
            new["mag_dr3"] = [b_ for b_ in head["mag_dr3"] if b_ in mags]   # #144 (Fable R2 nit)
        band = head.get("band")
        new["mag"] = mags.get(band) if band in mags else (
            _sum_mags(m["mag"] for m in members) if all(m.get("mag") is not None for m in members) else None)
        new["label"] = f"{new['mag']:.1f}" if new["mag"] is not None else ""
        notes = {}
        for m in members:   # Fable r1 N3: a member's note (e.g. a magnitude from G and BP-RP) carries over
            for b_, n_ in (m.get("mag_notes") or {}).items():
                if b_ in mags:
                    notes.setdefault(b_, n_)
        if notes:
            new["mag_notes"] = notes
        else:
            new.pop("mag_notes", None)
        # 2.4.0 #135: the pair's magnitude is as good as its head's, or worse when the mates of a worse kind give
        # together more than PAIR_KIND_SHARE of the pair's light in the band (a GSPC V summed with a bright V from G
        # is not a synthetic V; a faint companion's V from G barely moves it: Fable R1 finding 2, R2 finding 3).
        # Johnson bands only.
        rank = {GAIA_SYNTH: 0, GAIA_SYNTH_OUT: 1, GAIA_FROM_G: 2}
        kinds = {}
        for b_ in (x for x in mags if x in JOHNSON_BANDS and is_gaia(head.get("catalog"))):
            light = [10.0 ** (-0.4 * float(m["mags"][b_])) for m in members]
            tot = sum(light) or 1.0
            kind = gaia_mag_kind(head, b_)
            for worse in (GAIA_SYNTH_OUT, GAIA_FROM_G):
                share = sum(w for m, w in zip(members, light)
                            if m is not head and rank[gaia_mag_kind(m, b_)] >= rank[worse]) / tot
                if rank[worse] > rank[kind] and share > PAIR_KIND_SHARE:
                    kind = worse
            kinds[b_] = kind
        if kinds:
            new["mag_kind"] = kinds
        else:
            new.pop("mag_kind", None)
        worst = max(members, key=lambda m: _GATE_RANK.get(gaia_gate(m)[0], 0))
        if worst.get("gaia_var") is not None:
            new["gaia_var"] = dict(worst["gaia_var"])
            if worst is not head:
                new["gaia_var"]["of"] = str(worst.get("auid") or "")   # Fable r1 N4
                # independent review R1-2: a transit candidate found by the worst member's OWN source_id (a cached
                # field) is carried, not looked up again under the head's id
                if not isinstance(new["gaia_var"].get("transit"), dict):
                    sid = _gaia_dr4_sid(worst)
                    hit = (gaia_transit_table(fetch=False) or {}).get(sid) if sid else None
                    if hit:
                        new["gaia_var"]["transit"] = {"period": hit[0], "depth": hit[1]}
        if any(_gaia_unreliable_g(m) for m in members):
            new["gaia_unreliable_g"] = True   # independent review R1-2: the flag sits on the star, not in gaia_var
        widest = max(sky_separation_arcsec(head["ra"], head["dec"], m["ra"], m["dec"]) for m in members[1:])
        others = [str(m.get("auid") or "") for m in members[1:]]
        new["pair"] = {"names": others, "sep": widest}
        if not is_gaia(head.get("catalog")):   # #173: each star's own magnitudes, for a series' star records
            new["pair"]["parts"] = [{"name": str(m.get("auid") or ""), "mags": dict(m.get("mags") or {})} for m in members]
        n = len(others)
        # 2.4.0 #135 (Fable R2 finding 1): "V from G for part of the pair" only when that part moves the pair's V
        # (its kind is V from G while the head's own V is not)
        who = "Gaia" if is_gaia(head.get("catalog")) else str(head.get("catalog") or "")
        v_g = not (kinds.get("V") == GAIA_FROM_G and gaia_mag_kind(head, "V") != GAIA_FROM_G)
        new["service"] = (str(head.get("service") or "")
                          + ("" if v_g else " (V from G for part of the pair)")   # Fable r1 N3
                          + f"; with {n} star{'s' if n != 1 else ''} within {widest:.1f}″ ({', '.join(others)}) "
                          f"counted as one: {who} lists them apart, one aperture measures them together")
        merged_at[ks[0]] = new
        drop.update(ks[1:])
    out = type(stars)() if isinstance(stars, CatalogRows) else []
    if isinstance(stars, CatalogRows):
        out.incomplete, out.var_missing = stars.incomplete, stars.var_missing
        out.var_extra_missing, out.b_missing = stars.var_extra_missing, stars.b_missing
        out.mirror = stars.mirror
    for k, s_ in enumerate(stars):
        if k in drop:
            continue
        out.append(merged_at.get(k, s_))
    return out


def merge_close_tycho_pairs(stars: list, sep_arcsec: float = GAIA_PAIR_MERGE_ARCSEC) -> list:
    """2.4.0 #173 (John, 1 Jan): Tycho-2 stars closer than sep_arcsec to each other are one star, as Gaia's are: one
    aperture measures both. HD 219134's LCO comp TYC 4006-454-1 (V 7.109) has TYC 4006-454-2 (V 9.120) about 1 arcsec
    away: V 6.950 together."""
    return merge_close_gaia_pairs(stars, sep_arcsec, ours=lambda c: c == "Tycho-2")


def gaia_variability(star: dict | None) -> dict | None:
    """The Gaia DR4 variability record of a (merged) catalog star, or None (no DR4 entry, a DR3 night)."""
    if not star:
        return None
    gv = star.get("gaia_var")
    if gv and gv.get("release") == "DR4":
        return gv
    for src in (star.get("sources") or {}).values():
        gv = (src or {}).get("gaia_var") if isinstance(src, dict) else None
        if gv and gv.get("release") == "DR4":
            return gv
    return None


def _gaia_dr4_sid(star: dict | None) -> str:
    """The Gaia DR4 source_id of a (merged) catalog star, or ""."""
    if not star:
        return ""
    names = [str(star.get("auid") or "")] if str(star.get("catalog") or "") == "Gaia DR4" else []
    rec = (star.get("sources") or {}).get("Gaia DR4")
    if isinstance(rec, dict):
        names.append(str(rec.get("auid") or ""))
    for n in names:
        if n.startswith("Gaia DR4 "):
            return n.rsplit(" ", 1)[-1]
    return ""


def gaia_constant_record(star: dict | None, asked: str | None = None) -> dict | None:
    """2.4.0 Fable G-4: what the constancy gate said of a star on the night it was chosen, for the star record's
    `constant` slot: {"value": clean?, "tier", "words", "flag", "cls", "iqr", "source": "Gaia DR4 <id>", "asked"};
    None when Gaia DR4 says nothing of it (no DR4 entry, a DR3 night)."""
    gv = gaia_variability(star)
    if gv is None and not _gaia_unreliable_g(star):
        return None
    tier, words = gaia_gate(star)
    src = ""
    if str((star or {}).get("catalog") or "") == "Gaia DR4":
        src = str(star.get("auid") or "")
    for cat, rec in ((star or {}).get("sources") or {}).items():
        if not src and cat == "Gaia DR4" and isinstance(rec, dict):
            src = str(rec.get("auid") or "")
    if asked is None:
        import datetime as _dt
        asked = _dt.date.today().isoformat()
    gv = gv or {}
    if "not known tonight" in words:
        return None   # independent review R1-3: never frozen half-known; asked again at the next solve
    flag = str(gv.get("flag") or "").upper()
    value = tier == "clean"
    if tier == "clean" and flag != "NON_VARIABLE":
        # independent review R1-3: NOT_AVAILABLE (fewer than 5 clean G transits) or no flag = Gaia gave no verdict
        value, words = None, "not assessed by Gaia DR4"
    elif tier == "clean":
        words = "not flagged variable by Gaia DR4"
    return {"value": value, "tier": tier, "words": words, "flag": flag,
            "cls": str(gv.get("cls") or ""), "iqr": gv.get("iqr"), "source": src or "Gaia DR4", "asked": asked}


def gaia_constant_words(rec_constant: dict | None) -> str:
    """2.4.0 Fable G-4: a star record's constant slot in a report's words: "constant" / the gate's words, and when
    it was asked."""
    c = rec_constant if isinstance(rec_constant, dict) else None
    if not c:
        return ""
    words = str(c.get("words") or "")
    if c.get("value") is True:
        # independent review R1-3: NON_VARIABLE is "not flagged", not a guarantee (older records said "constant")
        what = "not flagged variable"
    elif c.get("value") is None:
        what = "not assessed"
    else:
        what = words.replace("Gaia DR4: ", "") or str(c.get("tier") or "flagged variable")
    return f"{what} (Gaia DR4, asked {c.get('asked') or 'when chosen'})"


def _gaia_unreliable_g(star: dict | None) -> bool:
    """2.4.0 Fable G-14 (7): DR4's unreliable_g_photometry on the star or on its Gaia DR4 source record."""
    if not star:
        return False
    if star.get("gaia_unreliable_g"):
        return True
    return any(isinstance(src, dict) and src.get("gaia_unreliable_g") for src in (star.get("sources") or {}).values())


def gaia_gate(star: dict | None) -> tuple[str, str]:
    """2.4.0 step 9c (John 4 Dec): ("clean" | "fill" | "out", plain words) for a comp or check candidate (see
    GAIA_GATE_IQR). The words name what Gaia DR4 says, e.g. "Gaia DR4: variable, eclipsing binary, G spread
    52 mmag"; "" for a clean star."""
    if _gaia_unreliable_g(star):
        return "out", "Gaia DR4: its G photometry is flagged unreliable"   # 2.4.0 Fable G-14 (7)
    gv = gaia_variability(star)
    if not gv:
        return "clean", ""
    flag = str(gv.get("flag") or "").upper()
    tr = gv.get("transit") if isinstance(gv.get("transit"), dict) else None
    if tr is None:
        # (a cached field's stars were saved before the table was known: looked up here, by the DR4 source_id)
        sid = _gaia_dr4_sid(star)
        hit = (gaia_transit_table(fetch=False) or {}).get(sid) if sid else None
        tr = {"period": hit[0], "depth": hit[1]} if hit else None
    if tr:
        # 2.4.0 Fable G-9 (a): a Gaia DR4 transit candidate (whatever its flag): its dips would show in every
        # comparison it touches
        try:
            return "out", (f"Gaia DR4: transit candidate (P {float(tr['period']):.4g} d, depth "
                           f"{float(tr['depth']):.0f} mmag)")
        except (TypeError, ValueError, KeyError):
            return "out", "Gaia DR4: transit candidate"
    if flag in ("", "NON_VARIABLE", "NOT_AVAILABLE"):
        return "clean", ""
    cls = str(gv.get("cls") or "").strip().upper()
    iqr = gv.get("iqr")
    try:
        iqr = float(iqr) if iqr is not None and math.isfinite(float(iqr)) else None
    except (TypeError, ValueError):
        iqr = None
    what = "variable" if flag == "VARIABLE" else "possibly variable"
    bits = [what]
    if cls:
        bits.append(GAIA_CLASS_WORDS.get(cls, cls.lower()))
    if iqr is not None:
        bits.append(f"G spread {iqr * 1000:.0f} mmag" if iqr < 0.1 else f"G spread {iqr:.2f} mag")
    nss = gv.get("nss")
    try:
        nss = int(nss) if nss is not None else 0
    except (TypeError, ValueError):
        nss = 0
    if nss:
        # 2.4.0 Fable G-10: Gaia's non-single-star tables
        kinds = [w for b, w in GAIA_NSS_WORDS.items() if nss & b]
        bits.append(f"in Gaia's binary tables ({', '.join(kinds)})" if kinds else "in Gaia's binary tables")
    spurious = _gaia_spurious(gv)
    if spurious and iqr is not None and GAIA_GATE_IQR <= iqr < GAIA_SPURIOUS_MAX_IQR:
        bits.append("spread may be instrumental")
    words = "Gaia DR4: " + ", ".join(bits)
    if nss & GAIA_NSS_ECLIPSING:
        return "out", words   # 2.4.0 Fable G-10: an eclipsing binary passes the gate between eclipses otherwise
    if not gv.get("details", False) and flag == "VARIABLE":
        return "fill", words + (" (spread not known tonight)" if cls else " (class and spread not known tonight)")
    # John 4 Dec (review S11): a named class is out whatever the flag (POSSIBLE with ECL too)
    if cls not in GAIA_FILL_CLASSES:
        return "out", words
    if iqr is not None and iqr >= GAIA_GATE_IQR:
        # 2.4.0 Fable G-2 (John 6 Dec): a spread up to GAIA_SPURIOUS_MAX_IQR that Gaia's own instrumental indicators
        # explain only fills in; a bigger one stays out
        return ("fill", words) if spurious and iqr < GAIA_SPURIOUS_MAX_IQR else ("out", words)
    return "fill", words


def _gaia_spurious(gv: dict) -> bool:
    """2.4.0 Fable G-2: |IPD| or |flux excess| correlation of the G photometry >= GAIA_SPURIOUS_CORR."""
    for k in ("ipd", "exf"):
        try:
            v = float(gv.get(k))
        except (TypeError, ValueError):
            continue
        if math.isfinite(v) and abs(v) >= GAIA_SPURIOUS_CORR:
            return True
    return False


def gaia_gate_tier(star: dict | None) -> str:
    return gaia_gate(star)[0]


def fetch_gaia_dr3_vizier(ra_deg: float, dec_deg: float, radius_deg: float, band: str = "V", glimit: float = 17.0,
                          max_rows: int = 3000, box_deg=None, deep: bool = False,
                          timeout: float = GAIA_VIZIER_TIMEOUT_S) -> list[dict]:
    """Gaia DR3 from VizieR (I/355/gaiadr3). V comes from G and BP-RP with the Gaia DR3
    photometric relation (Riello et al. 2021): G - V = -0.02704 + 0.01424 C - 0.2156 C^2 + 0.01426 C^3,
    good to about 0.03 mag. Only V is given this way; B and R are left empty.
    2.2.14 (item 5): the G cut is asked of VizieR (not only applied here), the frame's box when known, and the row
    cap, brightest first. deep=True: the deep half of fetch_gaia_dr3 (not a fallback)."""
    rows = _vizier_query(
        "I/355/gaiadr3", ra_deg, dec_deg, radius_deg,
        ["Source", "RA_ICRS", "DE_ICRS", "pmRA", "pmDE", "Gmag", "BP-RP"], "Gmag", max_rows,
        box_deg=box_deg, constraints={"Gmag": f"<{glimit:.2f}"}, timeout=timeout,
    )
    return _with_incomplete(parse_gaia_vizier_rows(rows, band, glimit, max_rows,
                                                   "VizieR I/355 (V from G and BP-RP)" if deep else
                                                   "VizieR I/355 (ESA archive unavailable; V from G only)"),
                            rows, max_rows)   # 2.2.16 (review)


def parse_gaia_vizier_rows(rows: list[dict], band: str = "V", glimit: float = 17.0, max_rows: int = 3000,
                           service: str = "VizieR I/355 (ESA archive unavailable; V from G only)") -> list[dict]:
    band = _band_for(band)
    stars = []
    for row in rows:
        ra = _num(row.get("RA_ICRS"))
        dec = _num(row.get("DE_ICRS"))
        g = _num(row.get("Gmag"))
        if ra is None or dec is None or g is None or g > glimit:
            continue
        pos0 = (ra, dec, 2016.0)   # 2.2.16 (item 2)
        ra, dec = _pm_to_now(ra, dec, row.get("pmRA"), row.get("pmDE"), 2016.0)
        v_from_g = v_from_gaia_g(g, _num(row.get("BP-RP")))
        mags = {"V": v_from_g} if v_from_g is not None else {}
        notes: dict = {}
        if is_sloan(band):
            _add_gaia_sloan(mags, notes, None, g, _num(row.get("BP-RP")))   # 2.2.17 (item 1)
        mag = v_from_g if band == "V" else mags.get(band) if is_sloan(band) else None
        star = {"auid": f"Gaia DR3 {row.get('Source', '')}", "label": f"{mag:.1f}" if mag is not None else "",
                "ra": ra, "dec": dec, "mag": mag, "mags": mags,
                "band": band, "catalog": "Gaia DR3", "bright": g,
                "service": service,
                "pm": (_num(row.get("pmRA")), _num(row.get("pmDE"))), "pos0": pos0}
        if v_from_g is not None:
            star["mag_kind"] = {"V": GAIA_FROM_G}   # 2.4.0 #135
        if notes:
            star["mag_notes"] = notes
        stars.append(star)
    return cap_brightest(stars, max_rows)


def fetch_comparison_stars(catalog: str, ra_hours: float, dec_deg: float, fov_arcmin: float, band: str = "V",
                           depth: dict | None = None) -> tuple[list[dict], str]:
    """Stars for chart matching and click-to-fill. Returns (stars, chart_id). chart_id is '' for non-AAVSO catalogs.
    2.2.14 (item 5): depth (from field_depth) sets Gaia's G cut and row cap and the frame's footprint for Gaia and
    APASS; without it the 2.2.13 query is made."""
    ra_deg = ra_hours * 15.0
    radius_deg = fov_arcmin / 60.0 / 2.0 * 1.15
    depth = depth or {}
    polygon = depth.get("polygon")
    box = footprint_box(polygon, ra_deg, dec_deg) if polygon else None
    if is_gaia(catalog):   # 2.4.0 step 9b: the release the catalog name says
        return fetch_gaia(ra_deg, dec_deg, radius_deg, band, float(depth.get("glimit", 17.0)),
                          int(depth.get("max_rows", 3000)), polygon, depth.get("status"),
                          depth.get("wait_s"), depth.get("on_late"), depth.get("cache_key"),
                          release=gaia_release_of(catalog)), ""   # 2.2.16 (item 2)
    if catalog == "APASS DR9":
        return fetch_apass9(ra_deg, dec_deg, radius_deg, band, int(depth.get("max_rows", 3000)), box), ""
    if catalog == "Tycho-2":
        return fetch_tycho2(ra_deg, dec_deg, radius_deg, band), ""
    payload = fetch_aavso_chart(ra_hours, dec_deg, fov_arcmin, 16)
    stars = chart_stars(payload, band)
    for star in stars:
        star["catalog"] = "AAVSO"
        star["bright"] = star["mag"]
        star["service"] = "AAVSO VSP"
    if payload.get("_cache_note"):
        # 2.2.21 (#21): from the lookup cache (VSP did not answer); the chart ID is the cached chart's.
        stars = CatalogRows(stars)
        stars.cache_note = payload["_cache_note"]
    return stars, str(payload.get("chartid") or "")


# ---- 2.2.13: one star list from every catalog ---------------------------------------------------------------
# Which catalog a star's name and magnitudes come from, best first (John, 13 Oct). Names: Tycho, then APASS, then
# Gaia, so the names already in John's series stay the same; an AAVSO sequence star keeps its AUID and chart label
# alongside. Magnitudes (2.2.13): the AAVSO sequence (vetted, what AAVSO reports expect), then APASS (Johnson B, V),
# then Gaia's Johnson-Kron-Cousins synthetic photometry, then Tycho converted to Johnson; from 2.4.0 #135 Gaia's
# synthetic photometry comes before APASS (MAG_SLOTS, below).
NAME_ORDER = ("Tycho-2", "APASS DR9", "Gaia DR4", "Gaia DR3", "AAVSO sequence")   # 9b: DR4 before DR3
# 2.4.0 #135 (John, 14 Dec 2026 08:39): a magnitude's place goes by WHERE IT CAME FROM, not only by catalog. Gaia's
# synthetic Johnson-Kron-Cousins photometry (GSPC, from the XP spectra; DR4 and DR3 standardized against external
# standards to 0.01-0.03 mag) comes before APASS DR9 (real Johnson but uneven field to field, poor faint and crowded);
# a Gaia magnitude worked out from G and BP-RP (no GSPC: fainter stars, the ARI mirror, VizieR I/355) comes after
# APASS. A GSPC magnitude Gaia flags outside its validated range keeps the GSPC place (John 14 Dec 09:4x, from the
# Landolt check: Gaia DR3 GSPC V against 579 Landolt (2009, 2013) standards, the 61 flagged ones (mostly G <= 10 and
# very red) scatter 0.005-0.012 mag with none off by 0.1, where APASS at G <= 10 scatters 0.030 with 9 % off by 0.1);
# its source line still says "outside Gaia's validated range". Johnson-Cousins bands only (V, B, R, I); Sloan keeps the
# order it had (MAG_ORDER_SLOAN).
MAG_SLOTS = (("AAVSO sequence", None), ("Gaia DR4", GAIA_SYNTH), ("Gaia DR3", GAIA_SYNTH), ("APASS DR9", None),
             ("Gaia DR4", GAIA_FROM_G), ("Gaia DR3", GAIA_FROM_G), ("Tycho-2", None))
MAG_ORDER_SLOAN = ("AAVSO sequence", "APASS DR9", "Gaia DR4", "Gaia DR3", "Tycho-2")   # as before 2.4.0 #135
MAG_ORDER = tuple(dict.fromkeys(c for c, _k in MAG_SLOTS))   # catalogs, best first (Johnson; kept for readers of
# the catalog order: the merge itself goes by MAG_SLOTS)
JOHNSON_BANDS = ("V", "B", "R", "I")


def gaia_mag_kind(rec: dict, band: str) -> str:
    """2.4.0 #135: where a Gaia record's magnitude in `band` came from: GAIA_SYNTH (GSPC), GAIA_SYNTH_OUT (GSPC that
    Gaia flags outside its validated range) or GAIA_FROM_G (worked out from G and BP-RP). Read from the record's own
    "mag_kind" (parse_gaia_csv / parse_gaia_vizier_rows set it); a record without it (a catalog cache written before)
    goes by its service line ("V from G") and its magnitude note (outside Gaia's validated range)."""
    kind = (rec.get("mag_kind") or {}).get(band)
    if kind in (GAIA_SYNTH, GAIA_SYNTH_OUT, GAIA_FROM_G):
        return kind
    if band == "V" and "V from G" in str(rec.get("service") or ""):
        return GAIA_FROM_G
    if str((rec.get("mag_notes") or {}).get(band) or "") == GAIA_OUT_OF_RANGE:
        return GAIA_SYNTH_OUT
    return GAIA_SYNTH


def gaia_slot_kind(rec: dict, band: str) -> str:
    """2.4.0 #135: the MAG_SLOTS place of a Gaia record's magnitude: GAIA_SYNTH (GSPC, also when Gaia flags it outside
    its validated range) or GAIA_FROM_G. A star whose G photometry DR4 calls unreliable (gaia_unreliable_g; never a
    suggested comp) takes the after-APASS place too (Fable R1 finding 6: its photometry is in doubt)."""
    if rec.get("gaia_unreliable_g"):
        return GAIA_FROM_G
    return GAIA_FROM_G if gaia_mag_kind(rec, band) == GAIA_FROM_G else GAIA_SYNTH


def mag_slot_order(band: str):
    """2.4.0 #135: the (catalog, Gaia kind or None) slots a band's magnitude is taken from, best first."""
    if band in JOHNSON_BANDS:
        return MAG_SLOTS
    return tuple((c, None) for c in MAG_ORDER_SLOAN)
MERGE_ARCSEC = 3.0


def _pm_back(star: dict, to_year: float, now_year: float | None = None):
    """A PM-corrected (now-epoch) catalog position moved back to another epoch, or None without a proper motion."""
    pm = star.get("pm") or (None, None)
    try:
        pmra, pmde = float(pm[0]), float(pm[1])
    except (TypeError, ValueError, IndexError):
        return None
    if not (math.isfinite(pmra) and math.isfinite(pmde)):
        return None
    if now_year is None:
        return None
    years = to_year - now_year
    dec = star["dec"] + pmde * years / 3_600_000.0
    ra = star["ra"] + pmra * years / (3_600_000.0 * max(math.cos(math.radians(star["dec"])), 0.01))
    return ra % 360.0, dec


def merge_catalogs(by_catalog: dict, band: str = "V", tol_arcsec: float = MERGE_ARCSEC) -> list[dict]:
    """One entry per star from several catalogs' star lists ({catalog: [star, …]}), matched by sky position.

    Gaia (complete, with proper motions) is the backbone; Tycho is already moved to the epoch; AAVSO and APASS
    positions are J2000-ish without proper motion, so they are matched against each star's position now AND at
    J2000 (HD 219134 has moved ~55" since 2000). A match also needs the V magnitudes to agree within 1 mag when both
    are known, so a faint Gaia neighbor never takes a bright star's name. Each entry keeps the keys the rest of
    SHOBS-P reads (auid, label, ra, dec, mag, mags, band, catalog, bright, service) plus: sources {catalog: that
    catalog's own entry}, aka (every other name), seq (AAVSO sequence label, AUID, chart) and mag_source per band."""
    band = _band_for(band)
    # 2.4.0 step 9c fix (call A; Fable r1 S1/S4): Gaia stars under GAIA_PAIR_MERGE_ARCSEC apart are one star, in
    # every Gaia list (DR4, DR3, DR4 with VizieR's DR3 deep stars), whatever was cached
    # 2.4.0 #173: and so are Tycho-2's (with Gaia down, V was the brighter star's alone)
    by_catalog = {c: (merge_close_gaia_pairs(v) if is_gaia(c) and v else
                      merge_close_tycho_pairs(v) if c == "Tycho-2" and v else v) for c, v in by_catalog.items()}
    merged: list[dict] = []
    order = [c for c in ("Gaia DR4", "Gaia DR3", "Tycho-2", "APASS DR9", "AAVSO sequence") if c in by_catalog]
    order += [c for c in by_catalog if c not in order]
    cells: dict = {}
    cell = 10.0 / 3600.0
    every = [st for c in order for st in (by_catalog.get(c) or []) if st.get("ra") is not None and st.get("dec") is not None]
    if not every:
        return []
    # The search grid uses ONE reference RA and cos(Dec) for the whole field (review 2.2.13: a per-star cos(Dec)
    # at RA ~350 deg moved a star a cell or two for a few arcsec of Dec, so true pairs were never compared), with RA
    # unwrapped around the field center (fields across 0h). The match itself uses the exact separation.
    ra0 = float(every[0]["ra"])
    dec0 = float(np.median([float(st["dec"]) for st in every]))
    cos0 = max(math.cos(math.radians(dec0)), 0.05)
    try:
        epoch_now = pm_epoch() if any(st.get("pm") for st in every) else None
    except Exception:
        epoch_now = None

    def key(ra, dec):
        dra = ((ra - ra0 + 180.0) % 360.0) - 180.0
        return (int(math.floor(dec / cell)), int(math.floor(dra * cos0 / cell)))

    def add_to_grid(entry, ra, dec):
        cells.setdefault(key(ra, dec), []).append(entry)

    def nearby(ra, dec):
        ky, kx = key(ra, dec)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                yield from cells.get((ky + dy, kx + dx), [])

    for cat in order:
        j2000 = cat in ("AAVSO sequence", "APASS DR9")
        taken = set()
        for st in by_catalog.get(cat) or []:
            if st.get("ra") is None or st.get("dec") is None:
                continue
            st = dict(st)
            # 2.4.0 step 9b: a Gaia star keeps its own release (the DR4 list carries VizieR's DR3 deep stars, and is
            # all DR3 on a fallback night), so its magnitudes are never credited to the other release
            own = st.get("catalog") if is_gaia(cat) and is_gaia(st.get("catalog")) else cat
            st["catalog"] = own
            v_new = (st.get("mags") or {}).get("V")
            best = None
            for entry in nearby(st["ra"], st["dec"]):
                if (own in entry["sources"] or id(entry) in taken
                        or (is_gaia(own) and any(is_gaia(c) for c in entry["sources"]))):
                    continue
                d = sky_separation_arcsec(st["ra"], st["dec"], entry["ra"], entry["dec"])
                if j2000 and entry.get("_pos2000"):
                    d = min(d, sky_separation_arcsec(st["ra"], st["dec"], *entry["_pos2000"]))
                if d > tol_arcsec:
                    continue
                v_old = (entry.get("mags") or {}).get("V")
                if v_new is not None and v_old is not None and abs(v_new - v_old) > 1.0:
                    continue
                if best is None or d < best[0]:
                    best = (d, entry)
            if best is None:
                entry = {"ra": st["ra"], "dec": st["dec"], "sources": {}, "bright": st.get("bright"), "mags": {}}
                p2000 = _pm_back(st, 2000.0, epoch_now)
                if p2000:
                    entry["_pos2000"] = p2000
                    entry["pm"] = st.get("pm")
                merged.append(entry)
                add_to_grid(entry, st["ra"], st["dec"])
                if p2000:
                    add_to_grid(entry, *p2000)
            else:
                entry = best[1]
            taken.add(id(entry))
            entry["sources"][own] = st
            if not entry.get("mags", {}).get("V") and v_new is not None:
                entry.setdefault("mags", {})["V"] = v_new   # for the magnitude test of later catalogs
    out = []
    for entry in merged:
        src = entry["sources"]
        names = [str(src[c].get("auid") or "") for c in NAME_ORDER if c in src and src[c].get("auid")]
        mags, mag_src = {}, {}
        mag_named = {}   # #144 (Fable R1 M1): where each band's magnitude came from, as said to the user
        mag_notes = {}
        for b in ("V", "B", "R", "I") + (SLOAN_BANDS if is_sloan(band) else ()):   # 2.2.17 (item 1)
            for c, kind in mag_slot_order(b):   # 2.4.0 #135: by where the magnitude came from
                m = (src.get(c, {}).get("mags") or {}).get(b)
                if kind is not None and m is not None and gaia_slot_kind(src[c], b) != kind:
                    continue
                if m is not None and math.isfinite(float(m)):
                    mags[b], mag_src[b] = float(m), c
                    mag_named[b] = mag_from(src[c], b, c)
                    note = (src[c].get("mag_notes") or {}).get(b)
                    if note:
                        mag_notes[b] = note
                    break
        seq = None
        if "AAVSO sequence" in src:
            a = src["AAVSO sequence"]
            seq = {"label": str(a.get("label") or ""), "auid": str(a.get("auid") or ""),
                   "chartid": str(a.get("chartid") or "")}
        bright = next((src[c].get("bright") for c in ("Gaia DR4", "Gaia DR3", "Tycho-2", "APASS DR9", "AAVSO sequence")
                       if c in src and src[c].get("bright") is not None), None)
        mag = mags.get(band)
        catalog = mag_src.get(band) or next(iter(src))
        star = {"auid": names[0] if names else "", "aka": names[1:], "ra": entry["ra"], "dec": entry["dec"],
                "mag": mag, "mags": mags, "mag_source": mag_src, "mag_from": mag_named, "band": band, "catalog": catalog,
                "bright": bright, "service": str(src[catalog].get("service") or catalog),
                "sources": src, "seq": seq,
                "label": (seq["label"] if seq and seq["label"] else (f"{mag:.1f}" if mag is not None else ""))}
        if entry.get("pm"):
            star["pm"] = entry["pm"]
        if mag_notes:
            star["mag_notes"] = mag_notes   # 2.2.17 (item 1): e.g. a Sloan magnitude from Gaia G and BP-RP
        # 2.2.14 (item 1): every catalog's own magnitudes, and the colors taken from ONE catalog each
        # ({"bv": [B-V, catalog], "vr": [V-R, catalog]}); "mags" stays the best magnitude per band (MAG_SLOTS).
        star["cat_mags"] = {c: dict(src[c].get("mags") or {}) for c in src}
        star["colors"] = star_colors(star)
        out.append(star)
    return out


def star_names(star: dict) -> list[str]:
    """Every name a (merged) catalog star answers to: its ID, other catalogs' IDs, the AAVSO AUID and label."""
    names = [str(star.get("auid") or "")] + [str(n) for n in star.get("aka") or []]
    # 2.4.0 step 9c fix (Fable r1 N5): a Gaia star counted into a pair still answers to its own name
    for rec in [star] + [v for v in (star.get("sources") or {}).values() if isinstance(v, dict)]:
        names += [str(n) for n in ((rec.get("pair") or {}).get("names") or [])]
    seq = star.get("seq") or {}
    names += [seq.get("auid", ""), seq.get("label", "")]
    if not seq:
        names.append(str(star.get("label") or ""))
    return [n for n in names if n]


CATALOG_TIMEOUT_S = 45.0   # 2.2.13: a catalog slower than this is left out of this solve (Solve again retries)


def field_depth(n_peaks: int | None, frame_shape, scale_arcsec: float | None, fov_arcmin: float,
                polygon=None, glimit: float = GAIA_DEEP_G) -> dict:
    """2.2.14 (item 5): how deep to ask the catalogs for one frame: {glimit, max_rows, polygon}. The query area is
    the RA/Dec box around the frame's footprint (polygon, from a plate solution; what VizieR is asked for) or the
    circle fetch_comparison_stars asks for."""
    if polygon:
        ra_c = float(np.degrees(np.arctan2(np.mean(np.sin(np.radians([r for r, _d in polygon]))),
                                           np.mean(np.cos(np.radians([r for r, _d in polygon])))))) % 360.0
        dec_c = float(np.mean([d for _r, d in polygon]))
        bw, bh = footprint_box(polygon, ra_c, dec_c)
        query_area = bw * bh
    else:
        query_area = math.pi * (fov_arcmin / 60.0 / 2.0 * 1.15) ** 2
    try:
        h, w = frame_shape
        frame_area = float(h) * float(w) * (float(scale_arcsec) / 3600.0) ** 2
    except (TypeError, ValueError):
        frame_area = None
    out = {"glimit": float(glimit), "max_rows": gaia_row_cap(n_peaks, frame_area, query_area)}
    if polygon:
        out["polygon"] = [(float(r), float(d)) for r, d in polygon]
    return out


# ---- 2.2.16 (item 2): per-field catalog cache --------------------------------------------------------------
# A series comes back to the same field night after night; its catalog answers are kept on disk for
# CATALOG_CACHE_DAYS. Each entry is ONE catalog's answer to ONE request, stored with every star's own catalog
# position and epoch ("pos0") and proper motion, so the night's epoch (PM_EPOCH_YEAR) is applied again on reading:
# a hit gives the same star list as asking the server again. To make tonight's request the same as last night's, the
# request is put on a grid while the cache is in use: the center on a CATALOG_CACHE_GRID_DEG grid (the field and box
# widened by the shift, so the frame is still covered), sizes rounded up, Gaia's row cap up to the next CACHE_ROWS
# step. A larger or deeper request is another key, so it is fetched. Only real network fetches are cached (not the
# test fakes); SHOBS_P_NO_CATALOG_CACHE=1 turns it off.
CATALOG_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".shobs_p_cache", "catalogs")
CATALOG_CACHE_DAYS = 30.0
CATALOG_CACHE_GRID_DEG = 0.05
CATALOG_CACHE_VERSION = 1
# 2.4.0 Fable G-2/G-3/G-14: a Gaia DR4 answer now carries I, the GSPC validity flags, unreliable_g_photometry, DR3 B
# for blue stars and the binary / instrumental-signal answer, so DR4 entries cached before are asked again (the other
# catalogs' entries are unchanged and stay in use)
CATALOG_CACHE_VERSION_BY = {"Gaia DR4": 3}   # 3: 2.4.0 #144 (DR3 GSPC Johnson for DR4 stars with V from G)
CACHE_ROWS = (3000, 4000, 5000, 6000, 8000, 10000, 12000, 16000, 20000, 24000, 30000)
CATALOG_SHORT = {"AAVSO sequence": "AAVSO", "APASS DR9": "APASS", "Gaia DR3": "Gaia", "Gaia DR4": "Gaia",
                 "Tycho-2": "Tycho"}
_CACHE_SLUG = dict(CATALOG_SHORT, **{"Gaia DR4": "Gaia4"})   # 2.4.0 step 9b: cache file names keep the release
CATALOG_CACHE_FORCE = None   # tests: True / False overrides the "real network fetch only" check


def catalog_cache_active() -> bool:
    """2.2.16 (item 2): cache only real network answers (a test that swaps in fake fetches never reads or writes it)."""
    if os.environ.get("SHOBS_P_NO_CATALOG_CACHE"):
        return False
    if CATALOG_CACHE_FORCE is not None:
        return bool(CATALOG_CACHE_FORCE)
    real = _REAL_FETCHERS
    return bool(real) and all(globals().get(name) is fn for name, fn in real.items())


def _ceil_step(v: float, step: float) -> float:
    return round(math.ceil(float(v) / step - 1e-9) * step, 6)


def canonical_field_request(ra_hours: float, dec_deg: float, fov_arcmin: float, depth: dict | None = None):
    """2.2.16 (item 2): the request on the cache grid: (ra_hours, dec_deg, fov_arcmin, depth). The center moves to
    the nearest grid point; the field (and the footprint box) grows by twice the largest such shift, so it still
    holds the frame; Gaia/APASS row caps go up to the next CACHE_ROWS step. The footprint becomes the RA/Dec box's corners."""
    step = CATALOG_CACHE_GRID_DEG
    dec_c = max(-90.0, min(90.0, round(round(float(dec_deg) / step) * step, 6)))
    ra_step = step / max(math.cos(math.radians(dec_c)), 0.05)
    ra_c = round((round(float(ra_hours) * 15.0 / ra_step) * ra_step) % 360.0, 6)
    # The widening uses the largest shift a grid cell allows (not tonight's), so the same frame gives the same
    # request wherever in the cell it points.
    shift_deg = math.hypot(step / 2.0, step / 2.0)
    fov_c = _ceil_step(float(fov_arcmin) + 2.0 * shift_deg * 60.0, 1.0)
    out_depth = None
    if depth is not None:
        out_depth = {k: v for k, v in depth.items() if k not in ("polygon", "max_rows", "glimit")}
        if "glimit" in depth:
            out_depth["glimit"] = round(float(depth["glimit"]), 2)
        # 2.2.16 (review): the widened area gets proportionally more rows, so the frame itself keeps as many stars
        # as the request before widening would have given it.
        area_ratio = (fov_c / max(float(fov_arcmin), 1e-6)) ** 2
        if depth.get("polygon"):
            # The frame's own box (around tonight's center), widened by the largest shift, rounded up.
            bw0, bh0 = footprint_box(depth["polygon"], float(ra_hours) * 15.0, float(dec_deg))
            bw, bh = _ceil_step(bw0 + 2.0 * shift_deg, step), _ceil_step(bh0 + 2.0 * shift_deg, step)
            area_ratio = (bw * bh) / max(bw0 * bh0, 1e-9)
            cosd = max(math.cos(math.radians(dec_c)), 0.01)
            hw, hh = bw / 2.0 / cosd, bh / 2.0
            out_depth["polygon"] = [((ra_c - hw) % 360.0, dec_c - hh), ((ra_c + hw) % 360.0, dec_c - hh),
                                    ((ra_c + hw) % 360.0, dec_c + hh), ((ra_c - hw) % 360.0, dec_c + hh)]
            out_depth["_box"] = (bw, bh)
        if "max_rows" in depth:
            rows = int(math.ceil(int(depth["max_rows"]) * max(area_ratio, 1.0)))
            out_depth["max_rows"] = next((r for r in CACHE_ROWS if r >= rows), CACHE_ROWS[-1])
    return ra_c / 15.0, dec_c, fov_c, out_depth


def catalog_cache_key(catalog: str, ra_hours: float, dec_deg: float, fov_arcmin: float, band: str,
                      depth: dict | None) -> dict:
    """2.2.16 (item 2): what one catalog's answer depends on (after canonical_field_request)."""
    key = {"v": CATALOG_CACHE_VERSION_BY.get(catalog, CATALOG_CACHE_VERSION), "catalog": catalog, "ra": round(float(ra_hours) * 15.0, 5),
           "dec": round(float(dec_deg), 5), "fov": round(float(fov_arcmin), 2), "band": _band_for(band)}
    depth = depth or {}
    if (is_gaia(catalog) or catalog == "APASS DR9") and depth:
        key["max_rows"] = int(depth.get("max_rows", 3000))
        if depth.get("_box"):
            key["box"] = [round(float(x), 4) for x in depth["_box"]]
            # #147/#148 build (a), John 17 Dec: with the frame's box known, Gaia (both halves) and APASS are asked for
            # the box, never the circle, so the field's width is no part of the answer. It was in the key, and a solve
            # with the target marked (the circle reaches from the target) and one without (from the center, wider)
            # gave one field two keys: S033's DR4 archive half was asked twice, fov 49 and 41, 2 min apart (and in
            # October 40/49, 48/49). Entries kept before with a width are asked once more.
            key.pop("fov", None)
    if is_gaia(catalog) and depth:
        key["glimit"] = round(float(depth.get("glimit", 17.0)), 2)
    if catalog == "Gaia DR4":
        key["var"] = 1   # 2.4.0 step 9c: with the class and G spread (9b's DR4 entries had neither)
    return key


def _cache_path(key: dict) -> str:
    import hashlib

    text = json.dumps(key, sort_keys=True)
    slug = _CACHE_SLUG.get(key.get("catalog"), "cat")
    return os.path.join(CATALOG_CACHE_DIR, f"{slug}_{hashlib.sha1(text.encode()).hexdigest()[:20]}.json")


CATALOG_CACHE_ERRORS: list = []   # 2.2.16 (review): save failures, logged once by the next fetch_field_catalogs


def _json_safe(v):
    """2.2.16 (review): numpy scalars to Python numbers, NaN / inf to None, tuples to lists (JSON, allow_nan=False)."""
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _replace_retry(src: str, dst: str, tries: int = 6, pause: float = 0.15) -> None:
    """2.2.16 (review): os.replace, retried briefly on PermissionError (Windows: the target or a file in a folder is
    open in another thread, an antivirus scan or the search indexer right after writing)."""
    import time as _time

    for k in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if k == tries - 1:
                raise
            _time.sleep(pause * (k + 1))


def catalog_cache_save(key: dict, stars: list[dict], now: float | None = None) -> bool:
    """2.2.16 (item 2): one catalog's answer, written atomically (.part, then os.replace). False on any failure (the
    reason goes to CATALOG_CACHE_ERRORS for the log)."""
    import time as _time

    path = _cache_path(key)
    tmp = f"{path}.{os.getpid()}.{threading_ident()}.part"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rows = [_json_safe({k: v for k, v in st.items() if k != "status"}) for st in stars]
        payload = {"key": _json_safe(key), "created": float(now if now is not None else _time.time()), "stars": rows}
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, allow_nan=False)
        _replace_retry(tmp, path)
        return True
    except Exception as exc:
        CATALOG_CACHE_ERRORS.append(f"{key.get('catalog', '?')}{' ' + key['half'] if key.get('half') else ''}: "
                                    f"{type(exc).__name__}: {exc}"[:200])
        try:
            os.remove(tmp)
        except Exception:
            pass
        return False


def threading_ident() -> int:
    import threading
    return threading.get_ident()


def catalog_cache_load(key: dict, now: float | None = None) -> list[dict] | None:
    """2.2.16 (item 2): the cached answer for this exact request, younger than CATALOG_CACHE_DAYS, with every
    proper motion applied again for tonight's epoch (pm_epoch()); None when missing, old, or unreadable."""
    import time as _time

    path = _cache_path(key)
    try:
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        if not isinstance(payload, dict) or payload.get("key") != json.loads(json.dumps(key)):
            return None
        age = float(now if now is not None else _time.time()) - float(payload["created"])
        if not (0.0 <= age <= CATALOG_CACHE_DAYS * 86400.0):
            return None
        rows = payload["stars"]
        if not isinstance(rows, list) or not rows:
            return None
        stars = []
        for row in rows:
            st = dict(row)
            if st.get("pm") is not None:
                st["pm"] = tuple(st["pm"])
            if st.get("pos0") is not None:
                ra0, dec0, ep0 = (float(x) for x in st["pos0"])
                st["pos0"] = (ra0, dec0, ep0)
                pm = st.get("pm") or (None, None)
                st["ra"], st["dec"] = _pm_to_now(ra0, dec0, pm[0], pm[1], ep0)
            if st.get("ra") is None or st.get("dec") is None:
                return None
            stars.append(st)
    except Exception:
        return None
    if key.get("catalog") == "APASS DR9":
        try:
            why = apass_stars_damage(stars)
        except Exception:
            return None   # Fable S5: a hand-edited or corrupt saved copy counts as unreadable
        if why:
            # 2.3.3 (#64 item 1): a copy saved from a damaged catalog answer (10 Nov 2026) is not used: asked again
            CATALOG_NOTES.append(f"APASS DR9 saved copy for this field looked wrong ({why}); not used, asking again")
            return None
    return stars


def catalog_cache_prune(now: float | None = None) -> int:
    """2.2.16 (item 2): delete cache files older than CATALOG_CACHE_DAYS (and stale .part files)."""
    import time as _time

    now = float(now if now is not None else _time.time())
    n = 0
    try:
        names = os.listdir(CATALOG_CACHE_DIR)
    except OSError:
        return 0
    for name in names:
        path = os.path.join(CATALOG_CACHE_DIR, name)
        try:
            if now - os.path.getmtime(path) > CATALOG_CACHE_DAYS * 86400.0 or (
                    name.endswith(".part") and now - os.path.getmtime(path) > 3600.0):
                os.remove(path)
                n += 1
        except OSError:
            pass
    return n


def _cacheable(catalog: str, stars: list[dict], status: dict | None) -> bool:
    """2.2.16 (item 2): only a complete answer is kept: never Gaia with a half missing or the VizieR fallback."""
    if not stars or getattr(stars, "incomplete", ""):
        return False   # 2.2.16 (review): VizieR said the answer was cut short
    if (getattr(stars, "var_missing", "") or getattr(stars, "var_extra_missing", "")
            or getattr(stars, "b_missing", "") or getattr(stars, "mirror", "")):
        return False   # 2.4.0 step 9c (+ Fable G-2/G-10): DR4's details did not all answer (asked again next time)
    if is_gaia(catalog):
        st = status or {}
        # (a deep answer's halves; 9b: status always carries "release", so a plain answer is told apart by "esa")
        if "esa" in st and (st.get("esa") != "ok" or st.get("deep") != "ok"):
            return False
        if st and st.get("fallback"):
            return False   # 2.4.0 step 9b: DR4 was asked and DR3 came back: not kept as tonight's DR4 field
        if any("unavailable" in str(s.get("service") or "") for s in stars):
            return False
    return True


def fetch_field_catalogs(ra_hours: float, dec_deg: float, fov_arcmin: float, band: str = "V",
                         catalogs=None, timeout: float = CATALOG_TIMEOUT_S, cancel=None,
                         depth: dict | None = None, progress=None, info: dict | None = None) -> tuple[dict, dict]:
    """2.2.13: every catalog for one field, asked at the same time. Returns ({catalog: stars}, {catalog: error
    text}); a catalog that fails, or has not answered within `timeout` seconds, costs only its own stars. Daemon
    threads, so a slow server never holds the solve (or closing the program) hostage; `cancel` (an Event) stops
    the wait. 2.2.14 (item 5): depth (field_depth) goes to fetch_comparison_stars.
    2.2.16 (item 2): the per-field cache (catalog_cache_active), progress(catalog, state, detail) from the worker
    threads ("cached", "ok", "error", "tick" with catalog None and the seconds so far, and "late" when Gaia's deep
    half arrives after the deadline: detail {"n", "error", "seconds"}), and info filled with {"times": {catalog:
    seconds}, "cached": {catalog: True}, "gaia": Gaia's half status}."""
    import threading
    import time as _time

    catalogs = list(catalogs or CATALOGS)
    results: dict = {}
    t0 = _time.monotonic()
    use_cache = catalog_cache_active()
    if use_cache:
        ra_hours, dec_deg, fov_arcmin, depth = canonical_field_request(ra_hours, dec_deg, fov_arcmin, depth)
    info = info if info is not None else {}
    info.setdefault("times", {})
    info.setdefault("cached", {})
    info["cache"] = bool(use_cache)
    if depth and depth.get("max_rows"):
        info["max_rows"] = int(depth["max_rows"])   # 2.2.16 (review): the row cap actually asked

    def tell(cat, state, detail=None):
        if isinstance(detail, dict):   # #147/#148 build (b): server errors ready to go inside a sentence
            detail = {k: (error_clause(v) if k in ("error", "archive_missing", "esa_error") and isinstance(v, str)
                          else v) for k, v in detail.items()}
        elif state == "error" and isinstance(detail, str):
            detail = error_clause(detail)
        if progress is not None:
            try:
                progress(cat, state, detail)
            except Exception:
                pass
    try:
        import inspect
        takes_depth = bool(depth) and "depth" in inspect.signature(fetch_comparison_stars).parameters
    except (TypeError, ValueError):
        takes_depth = False

    def one(cat):
        key = catalog_cache_key(cat, ra_hours, dec_deg, fov_arcmin, band, depth) if use_cache else None
        # Gaia asked deep with a depth: its two halves are cached one by one inside fetch_gaia_dr3 (cache_key).
        gaia_halves = is_gaia(cat) and takes_depth and depth is not None
        if key is not None and not gaia_halves:
            hit = catalog_cache_load(key)
            if hit is not None:
                info["times"][cat] = _time.monotonic() - t0
                info["cached"][cat] = True
                results[cat] = ("ok", hit)
                tell(cat, "cached", len(hit))
                return
        cat_depth = depth
        status = None
        if is_gaia(cat) and takes_depth and depth is not None:
            cat_depth = dict(depth)
            status = depth.get("status")
            if status is None:
                status = cat_depth["status"] = {}
            # 2.2.16 (item 2): Gaia answers before this call's deadline (its archive half at least); a deep half still
            # running then finishes in the background and is cached / reported (no silent loss).
            cat_depth["wait_s"] = max(0.5, timeout - (_time.monotonic() - t0) - min(1.5, 0.25 * timeout))

            def late(stars, error, extra=None):
                secs = _time.monotonic() - t0
                extra = extra or {}
                if stars is not None:
                    for st in stars:
                        if not is_gaia(st.get("catalog")):   # 9b: a Gaia star keeps its own release
                            st["catalog"] = cat
                # 2.2.16 (review): "cached" is the real save result (None when the cache is not in use).
                tell(cat, "late", {"n": len(stars) if stars is not None else 0, "error": error, "seconds": secs,
                                   "arrived": stars is not None, "cached": extra.get("cached"),
                                   "archive_missing": extra.get("archive_missing", ""),
                                   "incomplete": extra.get("incomplete", ""),
                                   # #143: which halves came late, and the archive half's own outcome
                                   "halves": list(extra.get("halves") or ["deep"]),
                                   **{k: extra[k] for k in ("esa_arrived", "esa_release", "esa_error", "esa_n",
                                                            "deep_cached", "esa_cached", "no_cache", "esa_earlier",
                                                            "n_gspc", "esa_not_kept") if k in extra}})
            cat_depth["on_late"] = late
            if key is not None:
                cat_depth["cache_key"] = key
        try:
            stars, chart_id = (fetch_comparison_stars(cat, ra_hours, dec_deg, fov_arcmin, band, depth=cat_depth)
                               if takes_depth else fetch_comparison_stars(cat, ra_hours, dec_deg, fov_arcmin, band))
            for st in stars:
                if not (is_gaia(cat) and is_gaia(st.get("catalog"))):   # 9b: a Gaia star keeps its own release
                    st["catalog"] = cat
                if cat == "AAVSO sequence":
                    st["chartid"] = chart_id
            with gave_up_lock:
                # 2.2.19 (#11, review): an answer after the solve stopped waiting is reported late, never both used
                # and reported.
                late = cat == "AAVSO sequence" and gave_up.is_set()
                if not late:
                    results[cat] = ("ok", stars)
            if late:
                tell(cat, "late", {"n": len(stars), "error": None, "seconds": _time.monotonic() - t0,
                                   "arrived": True, "retry": 0})
                return
            info["times"][cat] = _time.monotonic() - t0
            if status is not None:
                info["gaia"] = dict(status)
            if getattr(stars, "cache_note", ""):
                # 2.2.21 (#21): an answer from the lookup cache: said in the log and on the page, never saved again
                # as tonight's field (it would look new).
                info.setdefault("from_cache", {})[cat] = stars.cache_note
            elif gaia_halves:
                if status and status.get("esa_cached") and status.get("deep_cached"):
                    info["cached"][cat] = True
                    tell(cat, "cached", len(stars))
                    return
            elif key is not None and _cacheable(cat, stars, status):
                catalog_cache_save(key, stars)
            if getattr(stars, "incomplete", ""):
                info.setdefault("incomplete", {})[cat] = stars.incomplete
            # 2.4.0 nit (John 12 Dec, c): Gaia DR4 asked and DR3 answered shows as such on the strip, not a clean tick
            tell(cat, "fallback" if (is_gaia(cat) and status and status.get("fallback")) else "ok", len(stars))
        except Exception as exc:
            results[cat] = ("error", error_clause(str(exc))[:200] or exc.__class__.__name__)   # (b)
            info["times"][cat] = _time.monotonic() - t0
            tell(cat, "error", results[cat][1])
            if cat == "AAVSO sequence" and isinstance(exc, VSPError) and exc.retryable \
                    and fetch_aavso_chart is _REAL_FETCHERS.get("fetch_aavso_chart", fetch_aavso_chart) \
                    and not (cancel is not None and cancel.is_set()):
                # 2.2.19 (#11): a 5xx or a timeout: ask again in the background (2, 5, 15 s); the solve goes on.
                info.setdefault("retrying", {})[cat] = len(VSP_RETRY_DELAYS)

                def retried(payload, error, tries):
                    secs = _time.monotonic() - t0
                    if payload is None:
                        tell(cat, "late", {"n": 0, "error": error.short() if isinstance(error, VSPError) else
                                           str(error or "no answer"), "seconds": secs, "arrived": False,
                                           "retry": tries})
                        return
                    n = len(chart_stars(payload, band))
                    tell(cat, "late", {"n": n, "error": None, "seconds": secs, "arrived": True, "retry": tries,
                                       "chartid": str(payload.get("chartid") or "")})

                vsp_retry_in_background(ra_hours, dec_deg, fov_arcmin, retried, delays=VSP_RETRY_DELAYS)

    gave_up = threading.Event()   # 2.2.19 (#11): set when the solve stops waiting (a later AAVSO answer is "late")
    gave_up_lock = threading.Lock()
    threads = [threading.Thread(target=one, args=(c,), daemon=True) for c in catalogs]
    for t in threads:
        t.start()
    deadline = t0 + timeout
    last_tick = 0
    for t in threads:
        while t.is_alive() and _time.monotonic() < deadline and not (cancel is not None and cancel.is_set()):
            t.join(0.2)
            secs = int(_time.monotonic() - t0)
            if secs != last_tick:   # 2.2.16 (item 2): the status line's seconds
                last_tick = secs
                tell(None, "tick", secs)
    with gave_up_lock:
        gave_up.set()   # review: from here a thread's answer is reported late, not added to `results`
    if use_cache:
        try:
            catalog_cache_prune()
        except Exception:
            pass
    # 2.2.16 (review): cache writes that failed (one log line each in the app)
    while CATALOG_CACHE_ERRORS:
        try:
            info.setdefault("cache_errors", []).append(CATALOG_CACHE_ERRORS.pop(0))
        except IndexError:
            break
    # 2.3.3 (#64 item 1): damaged catalog answers turned away (one log line each in the app)
    while CATALOG_NOTES:
        try:
            info.setdefault("catalog_notes", []).append(CATALOG_NOTES.pop(0))
        except IndexError:
            break
    found, errors = {}, {}
    for cat in catalogs:
        state = results.get(cat)
        if state is None:
            errors[cat] = "canceled" if cancel is not None and cancel.is_set() else f"no answer within {timeout:.0f} s"
        elif state[0] == "ok":
            found[cat] = state[1]
        else:
            errors[cat] = state[1]
    return found, errors


def frame_pointing(header: dict):
    """2.2.13: where one frame points: the center of its plate solution, else its RA/Dec keywords, else None."""
    wcs = header_wcs(header or {})
    if wcs is not None:
        try:
            return tuple(float(v) for v in wcs_center(wcs, (int(header.get("NAXIS2")), int(header.get("NAXIS1")))))
        except (TypeError, ValueError):
            pass
    return header_pointing(header or {})


def pointing_groups(pointings: list, gap_deg: float = 1.0) -> list[list[int]]:
    """Frames grouped by where they point: indices whose pointings lie within gap_deg of a group's first frame
    (frames with no pointing are left out). Largest group first."""
    groups: list[tuple[tuple[float, float], list[int]]] = []
    for i, p in enumerate(pointings):
        if p is None:
            continue
        for centre, members in groups:
            if sky_separation_arcsec(p[0], p[1], centre[0], centre[1]) / 3600.0 <= gap_deg:
                members.append(i)
                break
        else:
            groups.append(((float(p[0]), float(p[1])), [i]))
    return [m for _c, m in sorted(groups, key=lambda g: -len(g[1]))]


GENERIC_OBJECTS = ("", "fov", "light", "object", "target", "unknown", "none", "test", "flat", "dark", "bias")


def same_object_name(a: str, b: str) -> bool:
    """2.2.13: two spellings of one object name ('HAT-P-23 b', 'HAT-P-23b', 'hatp23'; 'HD219134' and 'HD 219134');
    a planet's name and its star's count as the same field, and so do a candidate's number and its star's (2.4.0 #153:
    'toi-3711.01' and 'TOI-3711', 'TIC 355008856.01', 'K00217.01'). Real aliases (HIP vs HD) need a lookup."""
    import re

    def norm(t):
        t = re.sub(r"(?i)^(\s*(?:c?toi|tic|koi|k|epic)[\s_\-]*\d+)\.\d{1,2}\s*$", r"\1", str(t or ""))
        t = re.sub(r"[\s_\-.]+", "", str(t or "").lower())
        return re.sub(r"(?<=\d)[b-h]$", "", t)
    return bool(norm(a)) and norm(a) == norm(b)


def header_pointing(header: dict):
    """Where the telescope pointed, from the FITS header: (RA deg, Dec deg), or None.
    Reads RA/DEC in degrees (NINA, ASIAIR, SharpCap), OBJCTRA/OBJCTDEC as 'HH MM SS' / '+DD MM SS', or a WCS
    reference point (CRVAL1/CRVAL2)."""
    def sexa(text, hours):
        parts = str(text).replace(":", " ").replace("h", " ").replace("m", " ").replace("s", " ").replace("d", " ").split()
        try:
            vals = [float(p) for p in parts]
        except ValueError:
            return None
        if not vals:
            return None
        sign = -1.0 if str(text).strip().startswith("-") else 1.0
        v = abs(vals[0]) + (vals[1] if len(vals) > 1 else 0) / 60 + (vals[2] if len(vals) > 2 else 0) / 3600
        return sign * v * (15.0 if hours else 1.0)

    ra = dec = None
    for key in ("RA", "OBJRA", "RA_OBJ"):
        v = header.get(key)
        if v is None:
            continue
        try:
            ra = float(v)
        except (TypeError, ValueError):
            ra = sexa(v, hours=True)
        if ra is not None:
            break
    for key in ("DEC", "OBJDEC", "DEC_OBJ"):
        v = header.get(key)
        if v is None:
            continue
        try:
            dec = float(v)
        except (TypeError, ValueError):
            dec = sexa(v, hours=False)
        if dec is not None:
            break
    if ra is not None and header.get("OBJCTRA") is not None and 0.0 <= ra <= 24.0:
        # 2.4.0 (Fable P1c, seen in passing): a plain-number RA is taken as degrees (NINA, ASIAIR, SharpCap and the
        # MicroObservatory headers checked on John's W: drive all write degrees), but a program that writes decimal
        # hours is told apart by its own OBJCTRA: when that agrees with RA x 15 and not with RA, RA is hours
        objct = sexa(header.get("OBJCTRA"), hours=True)
        if objct is not None:
            off_deg = abs((objct - ra + 180.0) % 360.0 - 180.0)
            off_hours = abs((objct - ra * 15.0 + 180.0) % 360.0 - 180.0)
            if off_hours < 1.0 < off_deg:
                ra = ra * 15.0
    if ra is None and header.get("OBJCTRA") is not None:
        ra = sexa(header.get("OBJCTRA"), hours=True)
    if dec is None and header.get("OBJCTDEC") is not None:
        dec = sexa(header.get("OBJCTDEC"), hours=False)
    if (ra is None or dec is None) and header.get("CRVAL1") is not None and header.get("CRVAL2") is not None:
        try:
            ra, dec = float(header["CRVAL1"]), float(header["CRVAL2"])
        except (TypeError, ValueError):
            pass
    if ra is None or dec is None or not (-90 <= dec <= 90):
        return None
    return ra % 360.0, dec


def header_equinox_year(header: dict):
    """The year the header's RA/Dec are given for, when the header says so and it is not J2000: EQUINOX (or the
    older EPOCH) as a number or 'J2026.5' / 'B1950'. None when the header does not say, or says 2000 / ICRS."""
    for key in ("EQUINOX", "EPOCH"):
        v = header.get(key)
        if v is None or isinstance(v, bool):
            continue
        try:
            year = float(str(v).strip().lstrip("JjBb"))
        except (TypeError, ValueError):
            continue
        if not (1800.0 <= year <= 2200.0):
            continue
        return None if abs(year - 2000.0) < 0.01 else year
    return None


def header_pointing_j2000(header: dict):
    """header_pointing, brought to J2000 when the header says its coordinates are of another equinox (a mount that
    writes the coordinates of the date: about 0.37° from J2000 in 2026). For comparing with a J2000 target; a
    header that does not name its equinox is taken as it stands."""
    point = header_pointing(header)
    if point is None:
        return None
    year = header_equinox_year(header)
    if year is None:
        return point
    try:
        from astropy.coordinates import FK5, SkyCoord
        from astropy.time import Time
        import astropy.units as u
        c = SkyCoord(point[0] * u.deg, point[1] * u.deg, frame=FK5(equinox=Time(year, format="jyear")))
        c = c.transform_to(FK5(equinox=Time(2000.0, format="jyear")))
        ra, dec = float(c.ra.deg), float(c.dec.deg)
        if math.isfinite(ra) and math.isfinite(dec):
            return ra % 360.0, dec
    except Exception:
        pass
    return point


def _triangles(pts: np.ndarray, k: int = 6):
    """Triangles from each point and pairs of its k nearest neighbors: vertex indices ordered so that vertex 0 is
    opposite the shortest side and vertex 2 opposite the longest, plus the scale-free shape (L1/L3, L2/L3)
    and the longest side."""
    n = len(pts)
    if n < 3:
        return np.zeros((0, 3), int), np.zeros((0, 2)), np.zeros(0)
    d = np.hypot(pts[:, None, 0] - pts[None, :, 0], pts[:, None, 1] - pts[None, :, 1])
    tris = set()
    for i in range(n):
        near = np.argsort(d[i])[1:k + 1]
        for a in range(len(near)):
            for b in range(a + 1, len(near)):
                tris.add(tuple(sorted((i, int(near[a]), int(near[b])))))
    out_idx, out_shape, out_long = [], [], []
    for tri in tris:
        i, j, m = tri
        sides = {i: d[j, m], j: d[i, m], m: d[i, j]}          # side opposite each vertex
        order = sorted(tri, key=lambda v: sides[v])
        l1, l2, l3 = (sides[v] for v in order)
        if l3 <= 0 or l1 / l3 < 0.05:
            continue
        out_idx.append(order)
        out_shape.append((l1 / l3, l2 / l3))
        out_long.append(l3)
    return np.array(out_idx, int), np.array(out_shape, float), np.array(out_long, float)


def _fit_placement(e: np.ndarray, n: np.ndarray, x: np.ndarray, y: np.ndarray, mirrored: bool):
    """Least-squares (tx, ty, angle, scale factor) in place_stars's convention, e and n already in pixels at the
    nominal scale. Returns (params, rms)."""
    ee = -e if mirrored else e
    # x = tx - a*ee - b*n ;  y = ty + b*ee - a*n   with a = cos/f, b = sin/f
    rows = len(e)
    A = np.zeros((2 * rows, 4))
    rhs = np.concatenate([x, y])
    A[:rows, 0] = 1.0
    A[:rows, 2] = -ee
    A[:rows, 3] = -n
    A[rows:, 1] = 1.0
    A[rows:, 2] = -n
    A[rows:, 3] = ee
    sol, *_ = np.linalg.lstsq(A, rhs, rcond=None)
    tx, ty, a, b = sol
    resid = A @ sol - rhs
    f = 1.0 / max(math.hypot(a, b), 1e-12)
    return {"tx": float(tx), "ty": float(ty), "angle": math.degrees(math.atan2(b, a)) % 360.0, "scale_factor": f,
            "mirrored": mirrored}, float(np.sqrt(np.mean(resid ** 2)))


SOLVE_RETRY_HITS = 8         # 2.2.17 (item 1): the app accepts a field solve from 8 matched stars
SOLVE_POINTING_SLACK_ARCMIN = 3.0
SOLVE_STRONG_HITS = 20      # 2.2.17 (round 2): a retry with this many matches needs rms < tolerance only
SOLVE_RETRY_FRACTION = 0.15  # 2.2.17 (review S3): a retry needs 15% of the catalog stars it tried matched


def solve_field(sources: list, stars: list[dict], ra_deg: float, dec_deg: float, scale_arcsec: float,
                tolerance_px: float = 3.0, scale_range: float = 0.3, n_src: int = 30, n_cat: int = 45,
                frame_shape=None) -> dict | None:
    """Field solve without a target (_solve_field_once). 2.2.17 (item 1, Moeller's 22' frames): the catalog is
    fetched for a circle well beyond the frame, so on a small field many of the brightest catalog stars fall off the
    image and too few triangles agree (7 of the 8 needed on TOI-4028, 3 on the dense TOI-5933 field). When that
    happens and the frame's size is known (frame_shape, h x w px), the solve is tried again on the same footprint on
    both sides: the image stars inside the frame's inscribed circle and the catalog stars inside that circle around
    the pointing, first with the usual numbers of stars, then with twice as many; last, twice as many on the frame's
    whole circle (half-diagonal x 1.1 plus SOLVE_POINTING_SLACK_ARCMIN). A retry counts only with SOLVE_RETRY_FRACTION
    of its catalog stars matched and a tight fit (review S3); the best answer is kept, so a field that
    solved before is unchanged (the retries run only below SOLVE_RETRY_HITS)."""
    best = _solve_field_once(sources, stars, ra_deg, dec_deg, scale_arcsec, tolerance_px, scale_range, n_src, n_cat)
    if frame_shape is None or (best is not None and best.get("hits", 0) >= SOLVE_RETRY_HITS):
        return best
    try:
        h, w = float(frame_shape[0]), float(frame_shape[1])
        r_in = min(h, w) / 2.0
        reach = math.hypot(w, h) / 2.0 * float(scale_arcsec) * 1.1 + SOLVE_POINTING_SLACK_ARCMIN * 60.0
    except (TypeError, ValueError, IndexError):
        return best
    sep = {id(st): sky_separation_arcsec(ra_deg, dec_deg, st["ra"], st["dec"]) for st in stars
           if st.get("ra") is not None and st.get("dec") is not None}
    cat_in = [st for st in stars if sep.get(id(st), 1e9) < r_in * float(scale_arcsec)]
    cat_frame = [st for st in stars if sep.get(id(st), 1e9) < reach]
    cx, cy = (w - 1.0) / 2.0, (h - 1.0) / 2.0
    src_in = [p for p in sources if math.hypot(p[0] - cx, p[1] - cy) < r_in]
    tries = ((src_in, cat_in, n_src, n_cat), (src_in, cat_in, 2 * n_src, 2 * n_cat),
             (sources, cat_frame, 2 * n_src, 2 * n_cat))
    for src_k, cat_k, ns, nc in tries:
        if len(src_k) < 6 or len(cat_k) < 6:
            continue
        again = _solve_field_once(src_k, cat_k, ra_deg, dec_deg, scale_arcsec, tolerance_px, scale_range, ns, nc)
        # 2.2.17 (review S3): more catalog stars give a chance match more room, so a retry is kept only with
        # SOLVE_RETRY_FRACTION of the catalog stars tried matched (at least SOLVE_RETRY_HITS) and a tight fit
        # (rms under half the match tolerance). Wrong fields reached 5-6 of 90 on the dense TOI-5933 field;
        # the right Moeller fields match 35-52.
        if again is None:
            continue
        need = max(SOLVE_RETRY_HITS, math.ceil(SOLVE_RETRY_FRACTION * min(nc, len(cat_k))))
        # Round 2: the right TOI-4028 solution has rms 2.2-2.4 px against tol 4.9, so a strong match (20+ stars, which
        # a chance match never reaches) only needs rms under the tolerance; marginal counts keep the tight limit.
        hits, rms = again.get("hits", 0), again.get("rms", float("inf"))
        if hits < need or not (rms < 0.5 * tolerance_px or (hits >= max(need, SOLVE_STRONG_HITS) and rms < tolerance_px)):
            continue
        if best is None or again.get("hits", 0) > best.get("hits", 0):
            best = again
        break
    return best


def _solve_field_once(sources: list, stars: list[dict], ra_deg: float, dec_deg: float, scale_arcsec: float,
                      tolerance_px: float = 3.0, scale_range: float = 0.3, n_src: int = 30,
                      n_cat: int = 45) -> dict | None:
    """Find the field without a target: match triangles of bright stars between the image and the catalog
    (shape is unchanged by shift, rotation, mirror, and scale), then fit the placement and count all matches.

    (ra_deg, dec_deg) only needs to be near the field (the header pointing); the solution returns where that
    point falls on the image as 'target_xy', in the same convention as match_chart / place_stars."""
    src = np.asarray(sources[:n_src], dtype=float)
    cat = [s for s in stars if s.get("ra") is not None and s.get("dec") is not None]
    cat.sort(key=lambda s: s.get("bright", s.get("mag", 99)) if s.get("bright", s.get("mag")) is not None else 99)
    cat = cat[:n_cat]
    if len(src) < 6 or len(cat) < 6:
        return None
    e, n = std_coords([s["ra"] for s in cat], [s["dec"] for s in cat], ra_deg, dec_deg)   # P1c-1: tangent plane
    e, n = e / scale_arcsec, n / scale_arcsec
    catxy = np.column_stack([e, n])
    si, sshape, slong = _triangles(src)
    ci, cshape, clong = _triangles(catxy)
    if len(si) == 0 or len(ci) == 0:
        return None
    dshape = np.hypot(sshape[:, None, 0] - cshape[None, :, 0], sshape[:, None, 1] - cshape[None, :, 1])
    ratio = slong[:, None] / clong[None, :]
    ok = (dshape < 0.012) & (ratio > 1.0 - scale_range) & (ratio < 1.0 + scale_range)
    pairs = np.argwhere(ok)
    if len(pairs) == 0:
        return None
    # Most-similar triangles first; stop early on a clear winner.
    pairs = pairs[np.argsort(dshape[ok])][:4000]
    all_src = np.asarray(sources, dtype=float)
    best = None
    for p, q in pairs:
        s_idx, c_idx = si[p], ci[q]
        for mirrored in (False, True):
            par, rms = _fit_placement(e[c_idx], n[c_idx], src[s_idx, 0], src[s_idx, 1], mirrored)
            if rms > 2.0 * tolerance_px or abs(par["scale_factor"] - 1.0) > scale_range:
                continue
            theta = math.radians(par["angle"])
            ct, st = math.cos(theta), math.sin(theta)
            ee = (-e if mirrored else e) / par["scale_factor"]
            nn = n / par["scale_factor"]
            px = par["tx"] - ee * ct - nn * st
            py = par["ty"] + ee * st - nn * ct
            dist = np.hypot(px[:, None] - all_src[None, :, 0], py[:, None] - all_src[None, :, 1])
            hit = dist.min(axis=1) < 2.0 * tolerance_px
            if best is None or hit.sum() > best[0]:
                best = (int(hit.sum()), par, mirrored)
        if best is not None and best[0] >= max(12, 0.5 * len(cat)):
            break
    if best is None or best[0] < 6:
        return None
    # Refine on every matched star, then report in match_chart's form.
    _hits, par, mirrored = best
    for _ in range(2):
        theta = math.radians(par["angle"])
        ct, st = math.cos(theta), math.sin(theta)
        ee = (-e if mirrored else e) / par["scale_factor"]
        nn = n / par["scale_factor"]
        px = par["tx"] - ee * ct - nn * st
        py = par["ty"] + ee * st - nn * ct
        dist = np.hypot(px[:, None] - all_src[None, :, 0], py[:, None] - all_src[None, :, 1])
        j = dist.argmin(axis=1)
        hit = dist.min(axis=1) < tolerance_px
        if hit.sum() < 4:
            break
        par, _rms = _fit_placement(e[hit], n[hit], all_src[j[hit], 0], all_src[j[hit], 1], mirrored)
    theta = math.radians(par["angle"])
    ct, st = math.cos(theta), math.sin(theta)
    ee = (-e if mirrored else e) / par["scale_factor"]
    nn = n / par["scale_factor"]
    px = par["tx"] - ee * ct - nn * st
    py = par["ty"] + ee * st - nn * ct
    dist = np.hypot(px[:, None] - all_src[None, :, 0], py[:, None] - all_src[None, :, 1])
    j = dist.argmin(axis=1)
    hit = dist.min(axis=1) < tolerance_px
    placed = [(float(all_src[j[i], 0]), float(all_src[j[i], 1]), cat[i]) for i in range(len(cat)) if hit[i]]
    d_hit = dist.min(axis=1)[hit]
    return {"hits": int(hit.sum()), "angle": par["angle"], "mirrored": mirrored, "scale_factor": par["scale_factor"],
            "placed": placed, "target_xy": (par["tx"], par["ty"]), "score": (int(hit.sum()), 0.0),
            "match_count": len(cat),
            # 2.2.17 (review S3): rms of the matched stars' offsets, px (the retry's acceptance test)
            "rms": float(np.sqrt(np.mean(d_hit ** 2))) if d_hit.size else float("inf")}


def _wcs_route(solution: dict, target_xy=None, ra_deg=None, dec_deg=None) -> bool:
    """2.4.0 (Fable P1c-1): True when a solution carries the header's plate solution and the call is about the
    same anchor and reference point it was made for (anything else uses the fitted placement)."""
    if not solution or not solution.get("wcs") or not solution.get("wcs_ref") or not solution.get("wcs_factor"):
        return False
    if target_xy is not None:
        txy = solution.get("target_xy")
        if txy is None or abs(float(target_xy[0]) - float(txy[0])) > 1e-6 or abs(float(target_xy[1]) - float(txy[1])) > 1e-6:
            return False
    if ra_deg is not None and dec_deg is not None:
        r0, d0 = solution["wcs_ref"]
        if abs(float(ra_deg) - r0) > 1e-9 or abs(float(dec_deg) - d0) > 1e-9:
            return False
    return True


def place_stars(stars: list[dict], solution: dict, target_xy: tuple[float, float], ra_deg: float, dec_deg: float, scale_arcsec: float) -> list[tuple[float, float, dict]]:
    """Put catalog stars on the image using a match_chart solution (through the header's own plate solution when
    the solution came from one)."""
    stars = list(stars)
    if stars and _wcs_route(solution, target_xy, ra_deg, dec_deg):
        sx, sy = wcs_sky_to_pixel(solution["wcs"], [s_["ra"] for s_ in stars], [s_["dec"] for s_ in stars])
        ix, iy = wcs_to_image(sx, sy, solution["wcs_factor"])
        dx, dy = solution.get("wcs_shift") or (0.0, 0.0)
        ix, iy = np.atleast_1d(ix) + dx, np.atleast_1d(iy) + dy
        if np.all(np.isfinite(ix)) and np.all(np.isfinite(iy)):
            return [(float(x), float(y), star) for x, y, star in zip(ix.tolist(), iy.tolist(), stars)]
    factor = solution.get("scale_factor", 1.0)
    theta = math.radians(solution["angle"])
    ct, st = math.cos(theta), math.sin(theta)
    if not stars:
        return []
    # 2.4.0 (Fable P1c-1): tangent-plane coordinates about the reference point, not dRA x cos(Dec0) / dDec
    ee, nn = std_coords([s_["ra"] for s_ in stars], [s_["dec"] for s_ in stars], ra_deg, dec_deg)
    ee, nn = np.atleast_1d(ee) / (scale_arcsec * factor), np.atleast_1d(nn) / (scale_arcsec * factor)
    if solution.get("mirrored"):
        ee = -ee
    out = []
    for star, e, n in zip(stars, ee.tolist(), nn.tolist()):
        out.append((target_xy[0] - e * ct - n * st, target_xy[1] + e * st - n * ct, star))
    return out


def _segment_key(obs: Obs) -> tuple:
    # 2.4.0 step 8 (#66): a re-center (obs.jump) splits a night as a flip does
    return (obs.night, obs.segment, int(getattr(obs, "jump", 0) or 0))


SEGMENT_MIN_POINTS = 5   # a re-center segment is lined up on its own only with this many usable points (as a step)


def _segment_keys(observations: list[Obs], usable: list[bool], min_points: int = SEGMENT_MIN_POINTS) -> list[tuple]:
    """Review S5: each point's segment key for lining segments up, with a re-center segment of fewer than min_points
    usable points folded into the re-center segment before it in time on its side of the flip (else the one after
    it): too few points give no level of their own, so such a part moves with its neighbor and is never shifted by
    itself. Nights and flip sides without a re-center keep their own key whatever their size, as before 2.4.0."""
    keys = [_segment_key(o) for o in observations]
    count: dict[tuple, int] = {}
    first: dict[tuple, float] = {}
    for o, key, ok in zip(observations, keys, usable):
        count[key] = count.get(key, 0) + (1 if ok else 0)
        jd = o.jd if o.jd is not None and math.isfinite(o.jd) else float("inf")
        first[key] = min(first.get(key, float("inf")), jd)
    sides: dict[tuple, list] = {}
    for key in count:
        sides.setdefault(key[:2], []).append(key)
    fold = {}
    for parts in sides.values():
        if len(parts) < 2:
            continue
        parts.sort(key=lambda k: (first[k], k[2]))
        big = [k for k in parts if count[k] >= min_points]
        last = None
        for k in parts:
            if count[k] >= min_points:
                last = k
            else:
                fold[k] = last if last is not None else (big[0] if big else parts[0])
    return [fold.get(k, k) for k in keys] if fold else keys


def apply_night_zero_point(observations: list[Obs]) -> list[float]:
    """Remove zero-point jumps between nights, and between the two sides of a meridian flip,
    using the check star. Stored mags are not changed.

    check_std is the check star reduced against the comps. Each segment's median of it,
    minus the median over the whole series, is that segment's offset. Segments without a
    check star are left as they are.
    """
    by_seg: dict[tuple, list[float]] = {}
    has = [obs.check_std is not None and math.isfinite(obs.check_std) for obs in observations]
    keys = _segment_keys(observations, has)   # review S5: no re-center segment of under 5 points on its own
    for obs, key, ok in zip(observations, keys, has):
        if ok:
            by_seg.setdefault(key, []).append(obs.check_std)
    if not by_seg:
        return [obs.mag for obs in observations]
    # Each night / flip segment counts once, however many frames it has, so one long
    # night cannot set the reference for all the others.
    seg_meds = {key: float(np.median(vals)) for key, vals in by_seg.items()}
    series_med = float(np.median(list(seg_meds.values())))
    offsets = {key: med - series_med for key, med in seg_meds.items()}
    return [obs.mag - offsets.get(key, 0.0) for obs, key in zip(observations, keys)]


def normalize_segments(observations: list[Obs], values: list[float] | None = None) -> list[float]:
    """Shift each night / flip segment so its median matches the median of the whole series.

    For transit-style work, where only relative changes inside a segment matter. This also
    removes the offset a meridian flip leaves in the target that the check star does not see.
    """
    vals = list(values) if values is not None else [obs.mag for obs in observations]
    if not vals:
        return []
    groups: dict[tuple, list[float]] = {}
    keys = _segment_keys(observations, [math.isfinite(v) for v in vals])   # review S5
    for key, v in zip(keys, vals):
        if math.isfinite(v):
            groups.setdefault(key, []).append(v)
    seg_meds = {key: float(np.median(v)) for key, v in groups.items()}
    overall = float(np.median(list(seg_meds.values()))) if seg_meds else 0.0
    shift = {key: med - overall for key, med in seg_meds.items()}
    return [v - shift.get(key, 0.0) for key, v in zip(keys, vals)]


SIDEREAL_DAY = 0.99726957


def period_alias_text(period_days: float, tolerance: float = 0.05) -> str:
    """2.2.3: a note when a period sits within `tolerance` (fraction) of 1, 1/2 or 1/3 day (solar or sidereal),
    where observing at about the same time every night makes false peaks. '' otherwise."""
    if not (period_days and math.isfinite(period_days) and period_days > 0):
        return ""
    for k, name in ((1, "1 day"), (2, "1/2 day"), (3, "1/3 day")):
        for base, kind in ((1.0, ""), (SIDEREAL_DAY, " (sidereal)")):
            ref = base / k
            if abs(period_days - ref) / ref < tolerance:
                return (f"{period_days:.4f} d is within {abs(period_days - ref) / ref * 100:.1f}% of {name}{kind}: "
                        "nights observed at the same time of evening make false peaks there. Treat it as a likely "
                        "sampling alias unless a single night shows the variation itself.")
    return ""


def period_leave_one_out(jd: np.ndarray, values: np.ndarray, nights: list[str], best: dict,
                         min_period: float, max_period: float) -> dict:
    """2.2.3: does the best period depend on one night alone? The search is repeated with each night left out.

    A night "carries" the period when, without it, the best peak moves more than 5% away from the period AND the
    power at the period falls to under half. Returns {"carried_by": [nights], "checked": n_nights}."""
    t = np.asarray(jd, dtype=float)
    y = np.asarray(values, dtype=float)
    labels = np.asarray(nights)
    uniq = sorted(set(nights))
    out = {"carried_by": [], "checked": 0}
    if len(uniq) < 3 or not best:
        return out
    p0 = float(best["period_days"])
    f0 = 1.0 / p0
    p_power0 = float(best["power"])
    for night in uniq:
        keep = labels != night
        if keep.sum() < 8:
            continue
        try:
            res = lomb_scargle(t[keep], y[keep], min_period, max_period)
        except Exception:
            res = None
        if not res:
            continue
        out["checked"] += 1
        freqs = np.asarray(res["freqs"])
        power = np.asarray(res["power_spectrum"])
        order = np.argsort(freqs)
        at_p = _power_at(res, f0, freqs[order], power[order])   # 2.4.0 (#134): exact (a long grid is thinned)
        moved = abs(res["period_days"] - p0) / p0 > 0.05
        if moved and at_p < 0.5 * p_power0:
            out["carried_by"].append(night)
    return out


# ---- 2.2.17 (item 10): airmass / color check before a period is called significant -----------------------------
AIRMASS_TREND_MIN_NIGHTS = 5     # nights with a mean and an airmass before the trend is judged
AIRMASS_TREND_P = 0.01           # review: two-sided p of the slope's t statistic (n - 2 dof) below this: follows
AIRMASS_TREND_SIGMA = 3.0        # (the t threshold for many nights; few nights need more, see airmass_t_limit)
AIRMASS_TREND_MIN_SPREAD = 0.05  # nights' median airmasses must spread at least this much
NIGHT_MIN_POINTS = 3


def nightly_means(values, nights, airmass=None) -> list[dict]:
    """2.2.17 (item 10): each night's mean value and median airmass (NaN when the night has none), in night order:
    [{"night", "mean", "airmass", "n"}]. Nights with fewer than NIGHT_MIN_POINTS finite values are left out."""
    v = np.asarray(values, dtype=float)
    labels = list(nights)
    am = np.full(len(v), np.nan) if airmass is None else np.asarray(
        [np.nan if a is None else float(a) for a in airmass], dtype=float)
    out = []
    for night in dict.fromkeys(labels):
        k = np.array([n == night for n in labels], dtype=bool) & np.isfinite(v)
        if k.sum() < NIGHT_MIN_POINTS:
            continue
        a = am[k][np.isfinite(am[k])]
        out.append({"night": night, "mean": float(np.mean(v[k])), "airmass": float(np.median(a)) if a.size else
                    float("nan"), "n": int(k.sum())})
    return out


def airmass_t_limit(dof: int, p: float = AIRMASS_TREND_P) -> float:
    """2.2.17 (review): |t| above which a slope fitted with `dof` degrees of freedom is significant at two-sided p
    (Student's t; 3 dof: 5.84, 8 dof: 3.36). A fixed 3 sigma let 5-6-night series of real 1-3 d variables trip."""
    if dof < 1:
        return float("inf")
    try:
        from scipy.stats import t as student_t
        return float(student_t.ppf(1.0 - p / 2.0, dof))
    except Exception:   # scipy missing: the p = 0.01 table
        table = {1: 63.66, 2: 9.925, 3: 5.841, 4: 4.604, 5: 4.032, 6: 3.707, 7: 3.499, 8: 3.355, 9: 3.250,
                 10: 3.169, 12: 3.055, 15: 2.947, 20: 2.845, 30: 2.750}
        for d in sorted(table, reverse=True):
            if dof >= d:
                return table[d]
        return table[1]


def airmass_trend(means: list[dict]) -> dict:
    """2.2.17 (item 10): a straight-line fit of the nightly means against each night's median airmass (ordinary
    least squares; the slope's error from the scatter about the line, since night-to-night offsets are not photon
    noise). Returns {"n", "slope" (mag per airmass), "slope_err", "sigma" (|slope| / error), "sd_before",
    "sd_after", "intercept", "ref_airmass", "follows" (True when >= AIRMASS_TREND_MIN_NIGHTS nights and sigma above
    the Student-t limit for n - 2 dof at p = AIRMASS_TREND_P, airmass_t_limit), "t_limit", "skip" (why not judged,
    or '')}."""
    rows = [m for m in means if math.isfinite(m.get("airmass", float("nan"))) and math.isfinite(m["mean"])]
    out = {"n": len(rows), "slope": float("nan"), "slope_err": float("nan"), "sigma": 0.0, "follows": False,
           "sd_before": float("nan"), "sd_after": float("nan"), "intercept": float("nan"),
           "ref_airmass": float("nan"), "skip": ""}
    if len(rows) < AIRMASS_TREND_MIN_NIGHTS:
        out["skip"] = (f"{len(rows)} night(s) with an airmass" if any(math.isfinite(m.get("airmass", float("nan")))
                                                                      for m in means) else "no airmass")
        return out
    a = np.array([m["airmass"] for m in rows])
    y = np.array([m["mean"] for m in rows])
    if float(a.max() - a.min()) < AIRMASS_TREND_MIN_SPREAD:
        out["skip"] = f"the nights' airmasses spread only {a.max() - a.min():.2f}"
        return out
    design = np.vstack([np.ones_like(a), a]).T
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ coef
    dof = len(y) - 2
    s2 = float(np.sum(resid ** 2) / dof) if dof > 0 else float("nan")
    try:
        cov = s2 * np.linalg.inv(design.T @ design)
        err = math.sqrt(cov[1, 1]) if cov[1, 1] > 0 else float("nan")
    except np.linalg.LinAlgError:
        err = float("nan")
    slope = float(coef[1])
    sigma = abs(slope) / err if (math.isfinite(err) and err > 0) else (float("inf") if abs(slope) > 0 else 0.0)
    out.update(slope=slope, slope_err=err, sigma=float(sigma), intercept=float(coef[0]),
               ref_airmass=float(np.median(a)), sd_before=float(np.std(y)), sd_after=float(np.std(resid)),
               t_limit=airmass_t_limit(dof), follows=bool(sigma > airmass_t_limit(dof)))
    return out


def airmass_trend_text(trend: dict) -> str:
    """2.2.17 (item 10): the warning when the nightly means follow airmass; '' otherwise."""
    if not trend or not trend.get("follows"):
        return ""
    return (f"Nightly means follow airmass ({trend['slope']:+.3f} ± {trend['slope_err']:.3f} mag per airmass, "
            f"{trend['n']} nights): a period may come from which nights ran low, not from the star. Night-to-night "
            f"spread {trend['sd_before']:.3f} mag, {trend['sd_after']:.3f} after taking the trend out.")


def fap_baluev(power: float, n_points: float, t, min_period: float, max_period: float) -> float:
    """2.2.17 (item 10): the false-alarm probability of a Lomb-Scargle peak (standard normalization), Baluev (2008)
    as in astropy (VanderPlas 2018), with the number of points given (period_night_fap counts N - k + 1 after the
    nights' own means are taken out). NaN when it cannot be worked out."""
    try:
        z = float(power)
        n = float(n_points)
        t = np.asarray(t, dtype=float)
        t = t[np.isfinite(t)]
        if not (0.0 < z < 1.0) or n <= 4 or t.size < 2 or not (0 < min_period < max_period):
            return float("nan")
        nh, nk = n - 1.0, n - 3.0
        fmax = 1.0 / min_period
        w = fmax * math.sqrt(4.0 * math.pi * float(np.var(t)))
        gamma = math.sqrt(2.0 / nh) * math.exp(math.lgamma(nh / 2.0) - math.lgamma((nh - 1.0) / 2.0))
        tau = gamma * w * (1.0 - z) ** (0.5 * (nk - 1.0)) * math.sqrt(0.5 * nh * z)
        single = (1.0 - z) ** (0.5 * nk)                           # P(power > z) at one frequency
        fap = 1.0 - (1.0 - single) * math.exp(-tau)
        return float(min(max(fap, 0.0), 1.0))
    except (ValueError, OverflowError, ZeroDivisionError):
        return float("nan")


NIGHT_PERM_EXACT = 5040   # all orderings of the nightly means up to 7 nights; random orderings above
NIGHT_PERM_RANDOM = 3000


NIGHT_PERM_MAX_FREQS = 400   # review: frequency grid cap for the nightly means (k means have about k independent peaks)
NIGHT_PERM_CHUNK = 250       # review: orderings per block, so memory stays small


def _night_perm_fap(t_mean: np.ndarray, y_mean: np.ndarray, f_lo: float, f_hi: float, seed: int = 0) -> float:
    """2.2.17 (review): permutation false-alarm probability of the highest Lomb-Scargle power among the nightly means
    (floating mean, frequencies f_lo..f_hi): the means are shuffled among the nights' times and the search repeated.
    With no period, night offsets are exchangeable, so this is calibrated whatever their size; with k nights the
    smallest possible FAP is 1/k! (5 nights 0.008, 6 nights 0.0014). NaN under 4 nights (not judged).
    The grid is 8x oversampled on the means' span but capped at NIGHT_PERM_MAX_FREQS frequencies: the observed and
    the shuffled means are searched on the same grid, so the calibration holds; orderings run in blocks of
    NIGHT_PERM_CHUNK (60 nights over 700 d: a fraction of a second, a few MB)."""
    import itertools
    k = t_mean.size
    if k < 4:
        return float("nan")
    span = float(t_mean.max() - t_mean.min())
    if not (span > 0 and f_hi > f_lo > 0):
        return float("nan")
    step = max(1.0 / (8.0 * span), (f_hi - f_lo) / NIGHT_PERM_MAX_FREQS)
    freqs = np.arange(f_lo, f_hi, step)
    if freqs.size < 2:
        freqs = np.array([f_lo, f_hi])
    tt = t_mean - t_mean.mean()
    # sine and cosine at every frequency, each made orthogonal to the mean, then to each other (Gram-Schmidt): the
    # power of centered values is their squared projection on the two (the floating-mean Lomb-Scargle power).
    ph = 2 * math.pi * np.outer(tt, freqs)                    # (k, F)
    sn, cs = np.sin(ph), np.cos(ph)
    sn -= sn.mean(axis=0)
    cs -= cs.mean(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        sn /= np.sqrt((sn ** 2).sum(axis=0))
        cs -= sn * (cs * sn).sum(axis=0)
        cs /= np.sqrt((cs ** 2).sum(axis=0))

    def max_power(ys: np.ndarray) -> np.ndarray:              # ys: (m, k)
        out = np.empty(ys.shape[0])
        for a in range(0, ys.shape[0], NIGHT_PERM_CHUNK):
            yc = ys[a:a + NIGHT_PERM_CHUNK]
            yc = yc - yc.mean(axis=1, keepdims=True)
            tot = (yc ** 2).sum(axis=1)
            with np.errstate(invalid="ignore", divide="ignore"):
                out[a:a + NIGHT_PERM_CHUNK] = np.nanmax((yc @ sn) ** 2 + (yc @ cs) ** 2, axis=1) / tot
        return out
    observed = float(max_power(y_mean[None, :])[0])
    if not math.isfinite(observed):
        return float("nan")
    if math.factorial(k) <= NIGHT_PERM_EXACT:
        perms = np.array(list(itertools.permutations(range(k))))
        powers = max_power(y_mean[perms])
        return float(np.mean(powers >= observed - 1e-12))
    rng = np.random.default_rng(seed)
    perms = np.array([rng.permutation(k) for _ in range(NIGHT_PERM_RANDOM)])
    powers = max_power(y_mean[perms])
    return float((np.sum(powers >= observed - 1e-12) + 1) / (NIGHT_PERM_RANDOM + 1))


def in_night_changes(jd, values, nights, min_points: int = 20, chunks: int = 6, nsigma: float = 5.0,
                     min_mag: float = 0.01) -> list:
    """2.4.0 fit-in F4 (nit, MP UMa 17 Nov): nights on which the star clearly changes, though no period is
    significant. The Period box said "the star looks constant at this precision" for a W UMa star that moved
    0.08 mag in one night, because two short nights cannot pin its period down. For each night with min_points or
    more points: the point-to-point noise (from the differences of neighbors, so a slow change does not count as
    noise), the night cut into `chunks` parts in time, and the range of their means. A night changes when that
    range is over nsigma times the error of a difference of two such means, and over min_mag.
    Returns [{"night", "range", "noise"}] (largest range first); [] when no night qualifies. Display only."""
    t = np.asarray(jd, dtype=float)
    y = np.asarray(values, dtype=float)
    labels = np.asarray(list(nights))
    out = []
    for night in dict.fromkeys(labels.tolist()):
        sel = (labels == night) & np.isfinite(t) & np.isfinite(y)
        if int(sel.sum()) < max(min_points, 3 * chunks):
            continue
        order = np.argsort(t[sel])
        yy = y[sel][order]
        d = np.diff(yy)
        noise = float(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2.0))
        if not (math.isfinite(noise) and noise > 0):
            continue
        parts = [p for p in np.array_split(yy, chunks) if p.size >= 3]
        if len(parts) < 3:
            continue
        means = np.array([float(np.mean(p)) for p in parts])
        n_part = min(p.size for p in parts)
        rng = float(means.max() - means.min())
        if rng > max(min_mag, nsigma * noise * math.sqrt(2.0 / n_part)):
            out.append({"night": night, "range": rng, "noise": noise})
    return sorted(out, key=lambda r: -r["range"])


FAP_SHOWN_FLOOR = 1e-99   # below this a false-alarm probability is printed as "< 1e-99" (it read "0.0e+00")


def fap_text(fap, floor=None, nights=None) -> str:
    """2.4.0 fit-in F4 (nit, John 15 Nov): a false-alarm probability as text. A value too small for the number format
    (it underflows to 0 on thousands of points) reads "< 1e-99", never "0.0e+00". floor / nights: the permutation
    test on nightly means cannot go below 1/k!; a value sitting on that floor says so."""
    try:
        fap = float(fap)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(fap):
        return ""
    if fap < FAP_SHOWN_FLOOR:
        return "< 1e-99"
    text = f"{fap:.1e}"
    try:
        if floor is not None and math.isfinite(floor) and fap <= floor * (1 + 1e-9):
            text += f" (the lowest {int(nights)} nights can show)" if nights else " (the lowest this test can show)"
    except (TypeError, ValueError):
        pass
    return text


def period_night_fap(jd, values, nights, best: dict, min_period: float, max_period: float) -> dict:
    """2.2.17 (item 10; review): a false-alarm probability that counts nights, as a conservative heuristic next to
    the point FAP (points of a night share offsets from clouds, extinction and calibration, so ten nights cannot give
    a FAP of 1e-14).
    - Best period longer than twice the median night's span (a night shows only part of a cycle): the evidence is
      the nightly means, so the FAP is a permutation test on them (_night_perm_fap; with 5-7 nights only a strong
      signal can pass, since 1/k! is the smallest FAP possible; under 4 nights NaN: not judged, and the 2.2.3
      leave-one-night-out / one-short-night rules decide as before).
    - Shorter periods (a night shows a cycle or more): each night's own mean is taken out, so night offsets cannot
      make the peak, and the sine's share of the remaining scatter at the best period gives a Baluev FAP with
      N - k + 1 points (k nights).
    An earlier version (Kish N_eff of the points after the fitted sine) let 16-51% of constant stars with night
    offsets through in simulations, and failed real short periods on 3 nights. Returns {"fap", "n_eff" (the number
    of points the FAP counts: nights, or N - k + 1), "n", "method": "nightly means" / "within nights", "nights"}."""
    out = {"fap": float("nan"), "n_eff": float("nan"), "n": 0, "method": "", "nights": 0}
    if not best:
        return out
    t = np.asarray(jd, dtype=float)
    y = np.asarray(values, dtype=float)
    labels = np.asarray(list(nights))
    ok = np.isfinite(t) & np.isfinite(y)
    t, y, labels = t[ok], y[ok], labels[ok]
    if t.size < 8:
        return out
    p0 = float(best["period_days"])
    names = [n for n in dict.fromkeys(labels.tolist()) if int(np.sum(labels == n)) >= NIGHT_MIN_POINTS]
    keep = np.isin(labels, names)
    t, y, labels = t[keep], y[keep], labels[keep]
    k = len(names)
    out.update(nights=k, n=int(t.size))
    if k == 0 or t.size < 8:
        return out
    spans = [float(np.ptp(t[labels == n])) for n in names]
    night_span = float(np.median(spans))
    if p0 > 2.0 * night_span:
        t_mean = np.array([float(np.mean(t[labels == n])) for n in names])
        y_mean = np.array([float(np.mean(y[labels == n])) for n in names])
        f_hi = min(1.0 / min_period, 1.0 / max(2.0 * night_span, 1e-6))
        out.update(method="nightly means", n_eff=float(k), fap=_night_perm_fap(t_mean, y_mean, 1.0 / max_period, f_hi))
        # 2.4.0 fit-in F4 (nit): the lowest value this test can give (every ordering of k nights, or the random
        # orderings above 7 nights), so the page can say "the lowest 6 nights can show" beside a FAP that sits on it
        out["floor"] = (1.0 / math.factorial(k) if 4 <= k and math.factorial(k) <= NIGHT_PERM_EXACT
                        else 1.0 / (NIGHT_PERM_RANDOM + 1) if k >= 4 else float("nan"))
        return out
    yc = y.copy()
    for n in names:
        sel = labels == n
        yc[sel] -= np.mean(y[sel])
    w = 2.0 * math.pi / p0
    design = np.column_stack([np.sin(w * (t - t[0])), np.cos(w * (t - t[0]))])
    try:
        coef, *_ = np.linalg.lstsq(design, yc, rcond=None)
        tot = float(np.sum(yc ** 2))
        power = 1.0 - float(np.sum((yc - design @ coef) ** 2)) / tot if tot > 0 else float("nan")
    except np.linalg.LinAlgError:
        power = float("nan")
    n_use = float(t.size - k + 1)
    # Deliberately conservative: the Baluev bandwidth is the whole search range (1 / min_period) over the whole
    # baseline, though the peak was picked from the raw points and only this one frequency is tested here.
    out.update(method="within nights", n_eff=n_use, fap=fap_baluev(power, n_use, t, min_period, max_period))
    return out


def period_airmass_check(jd, values, nights, night_airmass: dict, best: dict, min_period: float, max_period: float,
                         trend: dict, name=None) -> dict:
    """2.2.17 (item 10): does the best period come from the airmass of the nights? Only asked when the nightly means
    follow airmass (trend["follows"]). Two tests, each with the leave-one-night-out rule of 2.2.3 (the best peak
    moves more than 5% AND the power at the period falls under half):
    1. each night's points shifted by the trend (slope x (night airmass - median)), the search run again;
    2. the high-airmass nights (the top third by median airmass, at least one) left out, the search run again
       (only when at least AIRMASS_TREND_MIN_NIGHTS nights remain).
    A search that fails counts as "not gone": an optional check never demotes on its own failure.
    jd/values/nights: the series the period search used (points or bins); night_airmass: {night: median airmass};
    name: night key -> the name shown (optional).
    Returns {"demoted": bool, "why": plain text or '', "detrended_period", "without_high_period", "high_nights"}."""
    out = {"demoted": False, "why": "", "detrended_period": None, "without_high_period": None, "high_nights": []}
    if not best or not trend or not trend.get("follows"):
        return out
    t = np.asarray(jd, dtype=float)
    y = np.asarray(values, dtype=float)
    labels = np.asarray(list(nights))
    night_am = {n: float(a) for n, a in (night_airmass or {}).items() if a is not None and math.isfinite(a)}
    p0 = float(best["period_days"])
    f0 = 1.0 / p0
    power0 = float(best["power"])

    def gone(res) -> bool:
        if not res:
            return False   # review: a failed optional search never changes the verdict
        freqs = np.asarray(res["freqs"])
        power = np.asarray(res["power_spectrum"])
        order = np.argsort(freqs)
        at_p = _power_at(res, f0, freqs[order], power[order])   # 2.4.0 (#134): exact (a long grid is thinned)
        return abs(res["period_days"] - p0) / p0 > 0.05 and at_p < 0.5 * power0

    shift = np.array([trend["slope"] * (night_am[n] - trend["ref_airmass"]) if n in night_am else 0.0
                      for n in labels.tolist()])
    try:
        res1 = lomb_scargle(t, y - shift, min_period, max_period)
    except Exception:
        res1 = None
    out["detrended_period"] = res1["period_days"] if res1 else None
    ranked = sorted(night_am, key=lambda n: night_am[n], reverse=True)
    high = ranked[:max(1, len(ranked) // 3)]
    out["high_nights"] = high
    keep = ~np.isin(labels, high)
    res2 = None
    # review: at least AIRMASS_TREND_MIN_NIGHTS nights must remain, or this test is skipped (never demotes)
    if keep.sum() >= 8 and len(set(labels[keep].tolist())) >= AIRMASS_TREND_MIN_NIGHTS:
        try:
            res2 = lomb_scargle(t[keep], y[keep], min_period, max_period)
        except Exception:
            res2 = None
        out["without_high_period"] = res2["period_days"] if res2 else None
    why = []
    if gone(res1):
        why.append("with the airmass trend taken out of the nightly means")
    if res2 is not None and gone(res2):
        label = name or (lambda n: str(n))
        why.append(f"without the {len(high)} highest-airmass night{'s' if len(high) > 1 else ''} "
                   f"({', '.join(label(n) for n in high)})")
    if why:
        out["demoted"] = True
        out["why"] = ("The period disappears " + " and ".join(why) + ": it is consistent with the airmass, not "
                      "shown to be the star.")
    return out


def _power_at(res: dict, f: float, freqs_sorted, power_sorted) -> float:
    """2.4.0 (#134): a search result's power at frequency f: exact from its LombScargle when it has one, else read
    off its grid."""
    fn = res.get("power_at")
    if fn is not None:
        try:
            return float(np.asarray(fn(np.array([float(f)])), float)[0])
        except Exception:
            pass
    return float(np.interp(f, freqs_sorted, power_sorted))


def lomb_scargle(jd: np.ndarray, mag: np.ndarray, min_period: float, max_period: float, nfreq: int = 2000):
    """Astropy LombScargle. Power is the standard normalization."""
    t = np.asarray(jd, dtype=float)
    y = np.asarray(mag, dtype=float)
    mask = np.isfinite(t) & np.isfinite(y)
    t = t[mask]
    y = y[mask]
    if len(t) < 8:
        return None
    if not (0 < min_period < max_period):
        # 2.4.0 fit-in F4 (sheet sweep): shown after "Period search: " on the status line; says what to fix
        raise ValueError("the min period must be above 0 and below the max period; correct the two Period search "
                         "boxes")
    ls = LombScargle(t, y, normalization="standard")
    # 2.4.0 (#134): the same grid as before, searched 100,000 frequencies at a time, so a series spanning years cannot
    # hold a million-frequency grid in memory; what comes back is thinned, with the best peak at full resolution.
    frequency, power, _parts = period_grid.search(ls, 1.0 / max_period, 1.0 / min_period, samples_per_peak=8)
    best = int(np.argmax(power))
    period = 1.0 / float(frequency[best])
    # Fable P3-10: the peak is refined (a parabola through the top three grid points; the grid has 8 samples per
    # peak, so the highest point alone is up to 1/16 of a peak width off) and given a ± from the sinusoid's
    # amplitude and the residual scatter (Montgomery & O'Donoghue 1999: sigma_f = sqrt(6/N) sigma / (pi T A)).
    f_best = float(frequency[best])
    if 0 < best < len(power) - 1:
        y0, y1, y2 = float(power[best - 1]), float(power[best]), float(power[best + 1])
        den = y0 - 2.0 * y1 + y2
        if den < 0:
            shift = 0.5 * (y0 - y2) / den
            if abs(shift) < 1.0:
                f_best = float(frequency[best]) + shift * float(frequency[best + 1] - frequency[best])
    period = 1.0 / f_best
    period_err = float("nan")
    try:
        fit = ls.model(t, f_best)
        phase_grid = np.linspace(0.0, 1.0 / f_best, 200)
        model_curve = ls.model(t.min() + phase_grid, f_best)
        amp = 0.5 * float(np.max(model_curve) - np.min(model_curve))
        sigma = float(np.std(y - fit, ddof=1))
        span = float(t.max() - t.min())
        if amp > 0 and span > 0 and len(t) > 3:
            sigma_f = math.sqrt(6.0 / len(t)) * sigma / (math.pi * span * amp)
            period_err = sigma_f / (f_best * f_best)
    except Exception:
        period_err = float("nan")
    bright = int(np.argmin(y))
    try:
        fap = float(ls.false_alarm_probability(power[best], minimum_frequency=1.0 / max_period, maximum_frequency=1.0 / min_period))
    except Exception:
        fap = float("nan")
    edge = None
    if period >= 0.9 * max_period:
        edge = "max"
    elif period <= 1.05 * min_period:
        edge = "min"
    return {
        "period_days": period,
        "period_err_days": period_err,   # Fable P3-10 (formal; NaN when it cannot be worked out)
        "edge": edge,
        "min_period": float(min_period),
        "max_period": float(max_period),
        "power": float(power[best]),
        "fap": fap,
        "epoch_jd": float(t[bright]),
        "baseline_days": float(t.max() - t.min()),
        "freqs": np.asarray(frequency),
        "power_spectrum": np.asarray(power),
        "power_at": ls.power,   # 2.4.0 (#134): the exact power at any frequency (a long grid comes back thinned)
    }


def _field(text, limit: int = 30) -> str:
    text = str(text if text is not None else "").replace(",", " ").strip()
    return text[:limit] if text else "na"


AAVSO_NAME_LIMIT = 20   # Fable P3-5: AAVSO Extended Format: CNAME and KNAME 20 characters (STARID 30, CHART 20)


def aavso_star_field(name, limit: int = AAVSO_NAME_LIMIT) -> str:
    """Fable P3-5: a comp or check name cut to AAVSO's 20 characters in a way that still identifies the star:
    'Gaia DR3 929011703982360448' -> 'G929011703982360448', 'APASS J024816.7+504250' -> 'J024816.7+504250',
    '2MASS J02481220+5052548' -> '2M J02481220+5052548'; AUIDs, TYC names and other short names are unchanged.
    Anything else still too long loses its spaces, then is cut. The full name goes in NOTES (aavso_report)."""
    text = _field(name, 200)
    if len(text) <= limit:
        return text
    m = _re.match(r"(?i)^gaia\s*(?:dr\d+|edr\d+)?\s*(\d+)$", text)
    if m and len(m.group(1)) + 1 <= limit:
        return "G" + m.group(1)
    m = _re.match(r"(?i)^apass\s+(J[0-9.+-]+)$", text)
    if m and len(m.group(1)) <= limit:
        return m.group(1)
    m = _re.match(r"(?i)^2mass\s+(J[0-9.+-]+)$", text)
    if m and len(m.group(1)) + 3 <= limit:
        return "2M " + m.group(1)
    return text.replace(" ", "")[:limit]


def flip_offsets(observations: list[Obs], values: list[float], use: list[bool] | None = None,
                 min_points: int = 5) -> dict[str, dict]:
    """Each night's meridian-flip step: median after the flip minus median before it.

    Only nights with at least min_points usable points on both sides get an offset.
    Returns {night: {"offset": mag, "n_before": n, "n_after": n}}.
    2.4.0 step 8 (#66): on a night that also has a re-center, the step is taken right at the flip (the segment
    after it minus the segment before it), from night_steps."""
    out = {}
    for night, steps in night_steps(observations, values, use=use, min_points=min_points).items():
        for st in steps:
            if st["kind"] == "flip":
                out[night] = {"offset": st["offset"], "n_before": st["n_before"], "n_after": st["n_after"]}
                break
    return out


def align_flips(observations: list[Obs], values: list[float], offsets: dict[str, dict]) -> list[float]:
    """Move each night's after-flip points onto that night's before-flip level. Nights are not
    moved against each other, so slow changes from night to night survive (unlike
    normalize_segments, which lines up every night as well)."""
    return [v - offsets[obs.night]["offset"] if obs.segment == "flip" and obs.night in offsets else v
            for obs, v in zip(observations, values)]


# ---- 2.4.0 step 8 (#66): re-centers (a pointing jump without a flip) as segments ---------------------------------
RECENTER_ARCSEC = 20.0   # a jump between two consecutive frames of at least this much on the sky ...
RECENTER_PX = 10.0       # ... AND at least this many pixels of the stored frame starts a new segment (John, 23 Nov)
RECENTER_HOLD = 5        # ... when the new pointing then holds for at least this many measured frames (review M1)
STEP_FLIP, STEP_RECENTER = "flip", "re-center"


def _recenter_scale(scale_arcsec, px_factor) -> tuple:
    try:
        scale = float(scale_arcsec) if scale_arcsec is not None else None
        scale = scale if scale and math.isfinite(scale) and scale > 0 else None
    except (TypeError, ValueError):
        scale = None
    try:
        factor = float(px_factor)
        factor = factor if math.isfinite(factor) and factor > 0 else 1.0
    except (TypeError, ValueError):
        factor = 1.0
    return scale, factor


def _reg_xy(reg):
    """(dx, dy, flipped) of a frame's registration, or None when it has none."""
    if not reg:
        return None
    try:
        cur = (float(reg["dx"]), float(reg["dy"]), bool(reg.get("flipped")))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return cur if math.isfinite(cur[0]) and math.isfinite(cur[1]) else None


def pointing_far(a, b, scale: float, factor: float = 1.0) -> bool:
    """Are two field positions (registered-image pixels) apart by at least RECENTER_ARCSEC and at least RECENTER_PX
    stored pixels? Both limits must be passed."""
    d = math.hypot(a[0] - b[0], a[1] - b[1])
    return d * factor >= RECENTER_PX and d * scale >= RECENTER_ARCSEC


def pointing_jumps(regs: list, scale_arcsec: float | None = None, px_factor: float = 1.0) -> list[dict]:
    """Where the pointing jumped between two consecutive frames. regs: each measured frame's registration against
    the reference frame ({"dx", "dy", "flipped"}; None for a frame that was not aligned), in time order.
    scale_arcsec: arcseconds per pixel of the registered image; px_factor: stored-frame pixels per pixel of the
    registered image (software binning x the color camera's 2x2 superpixel).

    A jump is a move of the field of at least RECENTER_ARCSEC and at least RECENTER_PX stored pixels from one frame
    to the next (both must be passed; small dithers and drift pass neither). A meridian flip (the two frames differ
    in "flipped") is not a jump. Review M1: without a plate scale nothing is a jump (the sky limit cannot be tested,
    and pixels alone called every dither one). A jump is not yet a re-center: see recenter_segments.
    Returns [{"index": k (the first frame after the jump), "px", "arcsec", "dx", "dy" (stored pixels)}]."""
    scale, factor = _recenter_scale(scale_arcsec, px_factor)
    out = []
    if scale is None:
        return out
    prev = None
    for k, reg in enumerate(regs):
        cur = _reg_xy(reg)
        if cur is None:
            continue
        if prev is not None and prev[2] == cur[2] and pointing_far(cur, prev, scale, factor):
            ddx, ddy = cur[0] - prev[0], cur[1] - prev[1]
            d = math.hypot(ddx, ddy)
            out.append({"index": k, "px": d * factor, "arcsec": d * scale, "dx": ddx * factor, "dy": ddy * factor})
        prev = cur
    return out


def recenter_segments(regs: list, scale_arcsec: float | None = None, px_factor: float = 1.0, sides: list | None = None,
                      min_hold: int = RECENTER_HOLD) -> dict:
    """Review M1: a night's re-center segments, defined by where the field IS, not by counting jumps.

    regs / scale_arcsec / px_factor as in pointing_jumps; sides: optionally one value per frame that already splits
    the night (the points' flip segment, a field scan's flip / rotator segment); frames are only compared within one
    side and one "flipped" state. The frames are cut into runs at every jump between consecutive frames. Then:
      (a) a run opens a segment only when it HOLDS: at least min_hold measured frames, the first min_hold of them
          within the limits of each other. A shorter excursion (one bad registration, a few frames away and back)
          is no re-center: its frames stay in the segment they sit beside, so no segment has under min_hold frames;
      (b) a run that holds within the limits of an EARLIER segment of the same side (where that segment ended, or its
          middle) rejoins it under the same number instead of opening a new one;
      (a2) (2.4.0 fit-in F4, step 8 nit N1) a short run that already sits at the pointing of the NEXT run that holds
          (and away from the one it left) takes that run's number: one bad registration just after a re-center no
          longer leaves 1-4 frames of the new pointing under the old number;
      (c) with no plate scale nothing is looked for ("checked" False): pixels alone cannot tell a dither from a
          re-center.
    Returns {"labels": each frame's segment number (0 = the first pointing; the same number means the same pointing),
    "recenters": [{"index": the first frame of the run that moved, "from": the last frame of the pointing it left,
    "px", "arcsec", "dx", "dy" (stored pixels, from where the old segment ended), "returned": True when it rejoined an
    earlier segment}], "checked": bool, "short": [moves that did not hold (2.4.0 cleanup, F4 card 2 E):
    {"index": first frame, "frames": [frames], "px", "arcsec" (from where the segment it sits beside ended)}]}."""
    n = len(regs)
    labels = [0] * n
    scale, factor = _recenter_scale(scale_arcsec, px_factor)
    if scale is None:
        return {"labels": labels, "recenters": [], "checked": False, "short": []}
    min_hold = max(int(min_hold), 1)
    xy = [_reg_xy(r) for r in regs]
    user = [sides[k] if sides is not None else None for k in range(n)]
    side = [(user[k], xy[k][2]) if xy[k] is not None else None for k in range(n)]

    def far(a, b):
        return pointing_far(a, b, scale, factor)

    def middle(frames):
        return (float(np.median([xy[k][0] for k in frames])), float(np.median([xy[k][1] for k in frames])))

    runs = []   # [side, frames, first of its block?]
    prev = None
    for k in range(n):
        if xy[k] is None:
            continue
        if prev is None or side[k] != side[prev]:
            runs.append([side[k], [k], True])
        elif far(xy[k], xy[prev]):
            runs.append([side[k], [k], False])
        else:
            runs[-1][1].append(k)
        prev = k
    segs: dict[tuple, list] = {}   # (side, number) -> the frames of its runs that held
    found = []
    short = []   # 2.4.0 cleanup (E): a real move that held under min_hold frames (GSC 13 Nov frames 95-97, 64")
    done = [False] * n
    carry, cur, pending = 0, None, []
    loose = []   # 2.4.0 fit-in F4 (step 8 nit N1): short runs given the segment they left, until the next run that holds

    def give(frames, label):
        for k in frames:
            labels[k] = label
            done[k] = True

    for run_side, frames, new_block in runs:
        if new_block:
            for fr in pending:   # a block without a run that held: no re-center in it
                give(fr, carry)
            cur, pending, loose = None, [], []
        head = frames[:min_hold]
        start = middle(head)
        if len(frames) < min_hold or any(far(xy[k], start) for k in head):
            if cur is None:
                pending.append(frames)
            else:
                give(frames, cur)   # (a) an excursion stays with the segment it left
                loose.append(frames)
                was = middle(segs[(run_side, cur)][-min_hold:])
                if far(start, was):
                    d = math.hypot(start[0] - was[0], start[1] - was[1])
                    short.append({"index": frames[0], "frames": list(frames), "px": d * factor, "arcsec": d * scale,
                                  "side": run_side, "label": cur})
            continue
        best = None
        for (seg_side, label), seg_frames in segs.items():
            if seg_side != run_side:
                continue
            ends = (middle(seg_frames[-min_hold:]), middle(seg_frames))
            if all(far(start, e) for e in ends):
                continue
            d = min(math.hypot(start[0] - e[0], start[1] - e[1]) for e in ends)
            if best is None or d < best[0]:
                best = (d, label)
        if best is not None:
            label = best[1]   # (b) back at an earlier pointing (or still at this one, after an excursion)
        elif cur is None and (run_side, carry) not in segs:
            label = carry     # the first pointing of the night, or of the other side of a flip
        else:
            label = max(lab for _side, lab in segs) + 1
        if cur is not None and label != cur:
            was = middle(segs[(run_side, cur)][-min_hold:])
            ddx, ddy = start[0] - was[0], start[1] - was[1]
            d = math.hypot(ddx, ddy)
            found.append({"index": frames[0], "from": segs[(run_side, cur)][-1], "px": d * factor, "arcsec": d * scale,
                          "dx": ddx * factor, "dy": ddy * factor, "returned": best is not None})
        if cur is not None and label != cur:
            # step 8 nit N1: 1-4 frames cut off from this run by one bad registration (B B [bad] B B B B B after a
            # re-center) already sit at the new pointing: they take its number, not the number of the one they left
            old = (middle(segs[(run_side, cur)][-min_hold:]), middle(segs[(run_side, cur)]))
            for fr in loose:
                if all(not far(xy[k], start) for k in fr) and all(far(xy[k], e) for k in fr for e in old):
                    give(fr, label)
                    short[:] = [x for x in short if x["frames"] != fr]   # (it is this re-center's start, not a move)
                    if found:   # this run's own record (appended just above): the move starts at these frames
                        found[-1]["index"] = min(found[-1]["index"], fr[0])
        segs.setdefault((run_side, label), []).extend(frames)
        give(frames, label)
        for fr in pending:
            give(fr, label)
        cur, carry, pending, loose = label, label, [], []
    for fr in pending:
        give(fr, carry)
    # a frame that was not aligned takes the number of the measured frame before it on its side, else the one after
    for k in range(n):
        if done[k]:
            continue
        near = next((m for m in range(k - 1, -1, -1) if done[m] and xy[m] is not None and user[m] == user[k]), None)
        if near is None:
            near = next((m for m in range(k + 1, n) if done[m] and xy[m] is not None and user[m] == user[k]), None)
        labels[k] = labels[near] if near is not None else 0
    short = [{k_: v for k_, v in x.items() if k_ not in ("side", "label")} for x in short]
    return {"labels": labels, "recenters": found, "checked": True, "short": short}


def short_move_text(moves: list, frame_no=None, min_hold: int = RECENTER_HOLD) -> str:
    """2.4.0 cleanup (F4 card 2, E): one plain line for the pointing moves that held under min_hold frames (not a
    re-center segment of their own; their frames stay with the pointing they sit beside). frame_no(k) turns a frame
    index into the number shown to the user (default k + 1). '' when there is none."""
    if not moves:
        return ""
    num = frame_no or (lambda k: k + 1)
    parts = []
    for m in moves:
        fr = [num(k) for k in m["frames"]]
        where = f"frame {fr[0]}" if len(fr) == 1 else f"frames {fr[0]}–{fr[-1]}"
        parts.append(f"{where} ({m['arcsec']:.0f}″)")
    n = len(moves)
    return (f"The pointing moved at {', '.join(parts)} but held for fewer than {min_hold} frames, so "
            + ("it is" if n == 1 else "they are") + " not a re-center segment of "
            + ("its" if n == 1 else "their") + " own: those frames stay with the pointing before them, and a step "
            "there is not lined up. A move that short is usually a bad alignment or the end of the night.")


def mark_recenters(observations: list[Obs], regs: list, scale_arcsec: float | None = None,
                   px_factor: float = 1.0, out_short: list | None = None) -> list[dict]:
    """Set each point's `jump` (the number of its re-center segment in the night, 0 = the first pointing) from the
    frames' registrations and return the re-centers found: recenter_segments' records plus "before" / "after" (the
    Obs on each side). observations: one night's measured points; regs: their registrations, in the same order. A
    jump at the meridian flip itself (the points' segment changes there, also a flip found from the rotator
    readings) is the flip, not a re-center. Review M1: a re-center is a pointing that holds (see recenter_segments),
    a return to an earlier pointing rejoins that segment, and without a plate scale nothing is looked for (every
    point's jump is 0)."""
    order = sorted(range(len(observations)), key=lambda k: observations[k].jd)
    pts = [observations[k] for k in order]
    res = recenter_segments([regs[k] for k in order], scale_arcsec, px_factor, sides=[o.segment or "" for o in pts])
    for o, label in zip(pts, res["labels"]):
        o.jump = int(label)
    found = [dict(j, before=pts[j["from"]], after=pts[j["index"]]) for j in res["recenters"]]
    if out_short is not None:   # 2.4.0 cleanup (E): the moves that did not hold, with their points
        out_short.extend(dict(m, points=[pts[k] for k in m["frames"]]) for m in res.get("short") or [])
    return found


def frame_jump(reg, segment: str, others: list, scale_arcsec: float | None = None, px_factor: float = 1.0):
    """Review S4: the re-center segment number for one frame measured later (Measure skipped frames), from its own
    registration: the number of the nearest segment on its side of the flip whose position (the middle of its frames'
    registrations) is within the limits. others: [(reg, segment, jump)] for the night's points measured before.
    None when it cannot be told (no plate scale, no registration, or no segment within the limits)."""
    scale, factor = _recenter_scale(scale_arcsec, px_factor)
    cur = _reg_xy(reg)
    if scale is None or cur is None:
        return None
    groups: dict[int, list] = {}
    for oreg, oseg, ojump in others:
        o = _reg_xy(oreg)
        if o is not None and o[2] == cur[2] and (oseg or "") == (segment or ""):
            groups.setdefault(int(ojump or 0), []).append(o)
    best = None
    for jump, pos in groups.items():
        mid = (float(np.median([p[0] for p in pos])), float(np.median([p[1] for p in pos])))
        if pointing_far(cur, mid, scale, factor):
            continue
        d = math.hypot(cur[0] - mid[0], cur[1] - mid[1])
        if best is None or d < best[0]:
            best = (d, jump)
    return best[1] if best is not None else None


def recenter_text(jump: dict) -> str:
    """'64″ (237 px)' for a re-center record."""
    px = f"{jump['px']:.0f} px"
    return f"{jump['arcsec']:.0f}″ ({px})" if jump.get("arcsec") is not None else px


def _night_part(obs: Obs) -> tuple:
    return (obs.segment or "", int(getattr(obs, "jump", 0) or 0))


def night_steps(observations: list[Obs], values: list[float], use: list[bool] | None = None,
                min_points: int = 5) -> dict[str, list[dict]]:
    """2.4.0 step 8 (#66): every step inside a night, at its meridian flip and at each re-center.

    A night's points fall into parts (before / after the flip, and between re-centers), in time order. Each part
    with at least min_points usable points, after the first such part, gives one step:
    {"kind": "flip" or "re-center", "part": (segment, jump), "offset": its median minus the median of the usable
    part before it, "shift": its median minus the night's first usable part's, "n_before", "n_after"}.
    Returns {night: [steps in time order]}; nights without a measurable step are left out."""
    parts: dict[str, dict[tuple, list[tuple[float, float]]]] = {}
    for i, (obs, v) in enumerate(zip(observations, values)):
        if not math.isfinite(v) or (use is not None and not use[i]):
            continue
        jd = obs.jd if obs.jd is not None and math.isfinite(obs.jd) else float(i)
        parts.setdefault(obs.night, {}).setdefault(_night_part(obs), []).append((float(jd), float(v)))
    out = {}
    for night, by_part in parts.items():
        # Review S1 (step 8 re-review): a re-center that comes back rejoins its earlier part, so a part is not one
        # stretch of time. Parts are taken in order of their first point, and each later part is compared with the
        # part whose points come latest before it begins (for A -> B -> back to A -> flip, the flip's 'before' is A).
        usable = sorted(((key, pts) for key, pts in by_part.items() if len(pts) >= min_points),
                        key=lambda kp: (min(p[0] for p in kp[1]), kp[0][0] == "flip", kp[0]))
        if len(usable) < 2:
            continue
        first = float(np.median([p[1] for p in usable[0][1]]))
        steps = []
        for k in range(1, len(usable)):
            key, pts = usable[k]
            start = min(p[0] for p in pts)
            prev, prev_t = usable[k - 1], -math.inf
            for cand in usable[:k]:
                before = [p[0] for p in cand[1] if p[0] < start]
                if before and max(before) > prev_t:
                    prev, prev_t = cand, max(before)
            pkey, ppts = prev
            med = float(np.median([p[1] for p in pts]))
            steps.append({"kind": STEP_FLIP if key[0] != pkey[0] else STEP_RECENTER, "part": key, "prev": pkey,
                          "offset": med - float(np.median([p[1] for p in ppts])), "shift": med - first,
                          "n_before": len(ppts), "n_after": len(pts)})
        out[night] = steps
    return out


def align_steps(observations: list[Obs], values: list[float], steps: dict[str, list[dict]]) -> list[float]:
    """Move every later part of a night (after the flip, after each re-center) onto the level of the night's first
    part. Nights are not moved against each other ('Line up flip/re-center only (keep nights)')."""
    shift = {(night, st["part"]): st["shift"] for night, sts in steps.items() for st in sts}
    return [v - shift.get((obs.night, _night_part(obs)), 0.0) for obs, v in zip(observations, values)]


def variable_night_steps(observations: list[Obs], values: list[float], use: list[bool] | None = None,
                         min_points: int = 5) -> dict[str, list[dict]]:
    """2.4.0 step 9a (John 1 Dec, GSC 03308-00462 30Nov26: 're-center +0.045 ⚠' with no jump in the light curve; the
    re-center fell at the star's own minimum with ~6 points after it, so the target's own pulsation was read as a
    step): the steps inside a night for a VARIABLE target never come from the raw target's part medians.
    - Across a boundary where the check star (reduced against the same comps: the same instrument step, none of the
      target's variation) has points on both sides, the step is the check's ("from": "check"), and it counts only
      when it stands out of the check's own scatter (over CHECK_STEP_SIGMA x its error, Fable 9a S1).
    - Elsewhere the step is read on the target right at the boundary (local_step: a line through the points each
      side, "from": "boundary"), which a smooth change of the star does not move, and it counts only when it stands
      out of the fit's error (Fable 9a M2: a real step on a quiet target still counts).
    A step that does not count is "constrained": False: shown with its value, never ⚠, never held, never lined up.
    "error" is the step's 1-sigma error. The shifts for lining up are rebuilt from the steps that count
    (applied_steps)."""
    kvals = [o.check_std if (o.check_std is not None and math.isfinite(o.check_std)) else float("nan")
             for o in observations]
    by_check = night_steps(observations, kvals, use=use, min_points=min_points)
    by_target = night_steps(observations, values, use=use, min_points=min_points)
    pts, kpts = {}, {}
    for i, (obs, v) in enumerate(zip(observations, values)):
        if use is not None and not use[i]:
            continue
        jd = obs.jd if obs.jd is not None and math.isfinite(obs.jd) else float(i)
        key = (obs.night, _night_part(obs))
        if math.isfinite(v):
            pts.setdefault(key, []).append((float(jd), float(v)))
        if math.isfinite(kvals[i]):
            kpts.setdefault(key, []).append((float(jd), float(kvals[i])))

    def spread_err(a, b):
        def rs(vals):
            v = np.asarray(vals, dtype=float)
            return 1.4826 * float(np.median(np.abs(v - np.median(v)))) if v.size >= 2 else float("nan")
        sa, sb = rs([x[1] for x in a]), rs([x[1] for x in b])
        if not (math.isfinite(sa) and math.isfinite(sb)) or not a or not b:
            return float("nan")
        # re-review S3: a median's error is about 1.25 x sigma / sqrt(n)
        return 1.25 * math.sqrt(sa ** 2 / len(a) + sb ** 2 / len(b))
    out = {}
    nights = list(dict.fromkeys(list(by_target) + list(by_check)))
    for night in nights:
        steps = by_target.get(night) or by_check.get(night) or []
        ksteps = by_check.get(night) or []
        got = []
        for st in steps:
            k = next((x for x in ksteps if x["part"] == st["part"] and x.get("prev") == st.get("prev")), None)
            if k is not None:
                kb, ka = kpts.get((night, k["prev"])) or [], kpts.get((night, k["part"])) or []
                # re-review S1: the check read at the boundary too (a slow drift of the check is not a step); its
                # medians only when the line fits cannot be made
                local = local_step(kb, ka)
                if local is not None:
                    off, err = local
                else:
                    off, err = k["offset"], spread_err(kb, ka)
                sure = math.isfinite(err) and abs(off) > _step_sigma(len(kb), len(ka)) * max(err, 1e-6)
                got.append(dict({kk: vv for kk, vv in k.items() if kk != "shift"},
                                **{"offset": off, "from": "check", "constrained": bool(sure), "error": err,
                                   "median_offset": k["offset"]}))
                continue
            plain = {kk: vv for kk, vv in st.items() if kk != "shift"}   # re-review N5: applied_steps sets it
            tb, ta = pts.get((night, st["prev"])) or [], pts.get((night, st["part"])) or []
            local = local_step(tb, ta)
            if local is None:
                got.append(dict(plain, **{"from": "target", "constrained": False, "error": float("nan")}))
                continue
            sure = abs(local[0]) > _step_sigma(min(len(tb), LOCAL_STEP_POINTS),
                                               min(len(ta), LOCAL_STEP_POINTS)) * max(local[1], 1e-6)
            got.append(dict(plain, **{"offset": local[0], "from": "boundary", "constrained": bool(sure),
                                      "error": local[1], "median_offset": st["offset"]}))
        if got:
            out[night] = got
    return out


CHECK_STEP_SIGMA = 3.0   # 2.4.0 step 9a: a check-star or boundary step counts when over this many sigma


def _step_sigma(n_before: int, n_after: int) -> float:
    """2.4.0 step 9a (re-review S3): CHECK_STEP_SIGMA, widened when a side has few points (its scatter is then
    itself uncertain): x (1 + 2 / (n - 1)) for the smaller side, so 3 sigma at many points, about 4 at 7."""
    n = max(min(int(n_before), int(n_after)), 2)
    return CHECK_STEP_SIGMA * (1.0 + 2.0 / (n - 1))


def applied_steps(steps: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """2.4.0 step 9a (Fable M1, S2): the steps as Line up flip/re-center applies them. Each part's shift is built
    along its chain of earlier parts ("prev") from the steps that count: a step that does not count ("constrained":
    False) moves its part by exactly as much as the part before it (no new step is made at an uncounted boundary), and
    a counted step moves its part by the part before it's shift plus its own offset (the check's or the boundary fit's
    value, not the raw target's medians). Steps of a constant target (night_steps, all counted) come out as before."""
    out = {}
    for night, sts in (steps or {}).items():
        shift = {}
        got = []
        for st in sts:
            base = shift.get(st.get("prev"), 0.0)
            here = base + (st["offset"] if st.get("constrained", True) and math.isfinite(st["offset"]) else 0.0)
            shift[st["part"]] = here
            got.append(dict(st, shift=here))
        out[night] = got
    return out


LOCAL_STEP_POINTS = 8   # 2.4.0 step 9a: points each side of a step for the local before/after line fits


def local_step(before: list, after: list, n: int = LOCAL_STEP_POINTS):
    """2.4.0 step 9a: the step right at a boundary: a straight line through the last n points before it and one
    through the first n after it, both read at the boundary (half-way between the two parts' nearest points). A star
    that only brightens or fades smoothly across the boundary gives ~0 here, where the parts' medians (night_steps)
    read its own change as a step. Returns (step, its 1-sigma error), or None with under 3 points a side or when a
    side bends (a parabola fits it clearly better than a line: a fast pulsation, re-review S2)."""
    a = sorted(before)[-n:]
    b = sorted(after)[:n]
    if len(a) < 3 or len(b) < 3:
        return None
    tb = 0.5 * (a[-1][0] + b[0][0])

    def at(p):
        t = np.array([x[0] for x in p]) - tb
        y = np.array([x[1] for x in p])
        try:
            coef, cov = np.polyfit(t, y, 1, cov="unscaled")
        except (np.linalg.LinAlgError, ValueError, TypeError):
            return None
        res = y - np.polyval(coef, t)
        dof = max(len(p) - 2, 1)
        s2 = float(np.sum(res ** 2)) / dof
        if len(p) >= 5:
            # re-review S2: a fast, large pulsation bends inside the fit window, and a straight line then reads a
            # step that is not there: when a parabola fits clearly better (residuals under half), no step is read
            try:
                q = np.polyfit(t, y, 2)
                s2q = float(np.sum((y - np.polyval(q, t)) ** 2)) / max(len(p) - 3, 1)
                if s2q < 0.5 * s2 and s2 > 0:
                    return "curved"
            except (np.linalg.LinAlgError, ValueError, TypeError):
                pass
        var = max(float(cov[1][1]) * s2, 1e-12)
        return float(coef[1]), var
    fa, fb = at(a), at(b)
    if fa is None or fb is None or fa == "curved" or fb == "curved":
        return None
    return fb[0] - fa[0], math.sqrt(fa[1] + fb[1])


def night_steps_text(steps: list[dict] | None, mark: float | None = None) -> str:
    """A night's steps for the night table: '+0.012' for a flip alone (as before 2.4.0); with a re-center each step
    says what it is ('flip +0.012, re-center +0.050'). A step over `mark` (FLIP_STEP_MARK) gets ' ⚠'. '—' = none.
    2.4.0 step 9a: a variable target's step measured on the check star says '(check)'; a step that does not stand out
    of its noise says so ('(check, within its noise)', '(within the noise)', '(not constrained)') and never gets ⚠."""
    if not steps:
        return "—"
    mark = FLIP_STEP_MARK if mark is None else mark
    plain = len(steps) == 1 and steps[0]["kind"] == STEP_FLIP
    words = []
    for st in steps:
        sure = st.get("constrained", True)
        frm = st.get("from")
        if frm == "check":
            tag = " (check)" if sure else " (check, within its noise)"
        elif frm == "boundary":
            tag = "" if sure else " (within the noise)"
        else:
            tag = "" if sure else " (not constrained)"
        words.append(("" if plain else st["kind"] + " ") + f"{st['offset']:+.3f}" + tag
                     + (" ⚠" if sure and abs(st["offset"]) > mark else ""))
    return ", ".join(words)


# ---- Choosing comparison stars after the fact (1.8) -------------------------------------

def fill_base_values(observations: list[Obs], comp_catalog_mean: float | None) -> int:
    """Series reduced before 1.8 lack the target's instrumental magnitude. It follows from the
    stored magnitude, the comps' instrumental mean, and their catalog mean:
    target_inst = mag - comp_cat + cmag. Only call this on points that still carry the
    original comps (they always do until a comp selection is applied). Returns how many were filled."""
    filled = 0
    for obs in observations:
        if not math.isfinite(obs.comp_cat) and comp_catalog_mean is not None and math.isfinite(comp_catalog_mean):
            obs.comp_cat = float(comp_catalog_mean)
        if not math.isfinite(obs.target_inst) and math.isfinite(obs.comp_cat) and math.isfinite(obs.mag) \
                and math.isfinite(obs.cmag):
            obs.target_inst = obs.mag - obs.comp_cat + obs.cmag
            filled += 1
    return filled


def star_inst(obs: Obs, name: str, comp_names: list[str], aliases: dict | None = None) -> float:
    """Instrumental magnitude of a comp (by its position in comp_names) or a spare, NaN if absent.
    aliases (2.2.3): {name: [other catalog names of the same star]}; when the star was not measured under `name`
    in this frame, its measurement under another name is used (one star, labeled from two catalogs)."""
    v = _own_inst(obs, name, comp_names)
    if not math.isfinite(v) and aliases:
        for other in aliases.get(name, ()):
            v = _own_inst(obs, other, comp_names)
            if math.isfinite(v):
                break
    return v


def check_instrumental(obs: Obs) -> float:
    """2.2.14 (item 8): the check star's instrumental differential magnitude (check minus the comp ensemble, both
    instrumental), NaN when the check was not measured. Used when the check has no catalog magnitude, so there is
    no reduced check magnitude (check_std) to plot; it still shows whether the check stayed steady."""
    k, c = obs.kmag, obs.cmag
    if k is None or c is None or not math.isfinite(k) or not math.isfinite(c):
        return float("nan")
    return float(k - c)


ZP_WARN_MAG = 0.025      # 2.2.14 (item 10): "a few hundredths"
ZP_NEAR_MAG = 1.0        # comps within this many magnitudes count as "near the target's brightness"


def ensemble_zero_point_check(observations: list[Obs], selection: list[str], comp_names: list[str],
                              catalog: dict, aliases: dict | None = None, limit: float = ZP_WARN_MAG,
                              near: float = ZP_NEAR_MAG) -> dict | None:
    """2.2.14 (item 10): does the chosen comp ensemble move the night's level compared with the comps nearest the
    target's brightness?

    Faint comps can carry a color term, a non-linearity or a sky-subtraction bias that bright comps do not, and
    in an ensemble that shifts the whole night (13 Oct, HD 219134: 6 comps incl. 11-13 mag stars gave 5.383, the
    8.7 mag comp alone 5.501). The reference set is the chosen comps within `near` mag of the target's median;
    when no comp is that close (a bright target), within `near` mag of the comp nearest the target in brightness.
    Comps of the run that are not in use count only when no chosen comp is at that level. Frame by frame the target is reduced against both sets (only frames without
    flags, with every star measured), and the night's median difference is the shift.

    Returns None when there is nothing to compare (fewer than two chosen comps with catalog magnitudes, or the
    reference set is the chosen set), else {"reference": [names], "selection": [names], "nights": {night:
    {"shift", "level_sel", "level_ref", "sigma_sel", "sigma_ref", "n"}}, "warn": [nights over the limit],
    "text": [one plain line per warned night]}. Positive shift = the chosen ensemble makes the target fainter."""
    def cat(n):
        try:
            v = float(catalog.get(n))
        except (TypeError, ValueError):
            return float("nan")
        return v

    sel = [n for n in selection if math.isfinite(cat(n))]
    if len(sel) < 2:
        return None
    pool = list(dict.fromkeys(sel + [n for n in comp_names if math.isfinite(cat(n))]))
    clean = [o for o in observations if not o.flag and math.isfinite(o.mag)]
    if not clean:
        return None
    target = float(np.median([o.mag for o in clean]))
    # The brightness level to compare at: the target's, or (a bright target) the nearest comp's.
    if any(abs(cat(n) - target) <= near for n in pool):
        anchor = target
    else:
        # 2.2.14 review 2: the chosen comps set the level first, so a comp dropped on purpose does not come back.
        anchor = cat(min(sel, key=lambda n: abs(cat(n) - target)))
    # 2.2.14 review: comps left out on purpose (Use comps…) are not the reference while a chosen comp is at that
    # level; they come back (named "not in use") only when none of the chosen comps is.
    ref = [n for n in sel if abs(cat(n) - anchor) <= near]
    if not ref:
        ref = [n for n in pool if abs(cat(n) - anchor) <= near]
    if not ref or set(ref) == set(sel):
        return None
    sel_cat = float(np.mean([cat(n) for n in sel]))
    ref_cat = float(np.mean([cat(n) for n in ref]))
    by_night: dict = {}
    for o in clean:
        if not math.isfinite(o.target_inst):
            continue
        si = [star_inst(o, n, comp_names, aliases) for n in sel]
        ri = [star_inst(o, n, comp_names, aliases) for n in ref]
        if not all(math.isfinite(v) for v in si + ri):
            continue
        by_night.setdefault(o.night, []).append((sel_cat + o.target_inst - float(np.mean(si)),
                                                 ref_cat + o.target_inst - float(np.mean(ri))))
    out = {"reference": ref, "selection": sel, "nights": {}, "warn": [], "text": []}
    for night, pairs in by_night.items():
        if len(pairs) < 5:
            continue
        a = np.array(pairs)
        shift = float(np.median(a[:, 0] - a[:, 1]))
        out["nights"][night] = {"shift": shift, "level_sel": float(np.median(a[:, 0])),
                                "level_ref": float(np.median(a[:, 1])), "sigma_sel": robust_sigma(a[:, 0]),
                                "sigma_ref": robust_sigma(a[:, 1]), "n": len(pairs)}
        if abs(shift) > limit:
            out["warn"].append(night)
    if not out["nights"]:
        return None
    ref_text = ", ".join(f"{n} (V {cat(n):.2f}{'' if n in sel else ', not in use'})" for n in ref)
    # #121 (John 4 Dec, WASP-43 b): name the comps that are NOT at the target's level, and say whether they are
    # brighter or fainter (the old words always said "much fainter", also when the comp that moved it was brighter)
    far = [n for n in sel if n not in ref]
    far_b = [n for n in far if cat(n) < anchor]
    far_f = [n for n in far if cat(n) > anchor]
    parts = []
    if far_b:
        parts.append(", ".join(far_b) + (" is" if len(far_b) == 1 else " are") + f" more than {near:g} mag brighter")
    if far_f:
        parts.append(", ".join(far_f) + (" is" if len(far_f) == 1 else " are") + f" more than {near:g} mag fainter")
    why = (" and ".join(parts) + " than the target" if anchor == target else
           " and ".join(parts) + " than the comp nearest the target in brightness") if parts else ""
    for night in sorted(out["warn"]):
        r = out["nights"][night]
        out["text"].append(
            f"{night}: the {len(sel)} chosen comps put the target at {r['level_sel']:.3f} (σ {r['sigma_sel']:.3f}); "
            f"the comp(s) nearest its brightness, {ref_text}, at {r['level_ref']:.3f} (σ {r['sigma_ref']:.3f}): "
            f"{r['shift']:+.3f} mag apart. "
            + (f"In the chosen set {why}; comps far from the target's brightness can shift the zero point "
               if why else "Comps far from the target's brightness can shift the zero point ")
            + "(color, linearity, sky); compare both sets in Use comps… before reporting.")
    out["far_brighter"], out["far_fainter"] = far_b, far_f
    return out


def _own_inst(obs: Obs, name: str, comp_names: list[str]) -> float:
    if name in comp_names:
        k = comp_names.index(name)
        if k < len(obs.comp_insts) and math.isfinite(obs.comp_insts[k]):
            return float(obs.comp_insts[k])
    v = obs.spare_insts.get(name)
    return float(v) if v is not None else float("nan")


def same_star_aliases(coords: dict, tol_arcsec: float = 3.0) -> dict:
    """2.2.3: names that are one star in two catalogs (e.g. TYC 4006-956-1 and APASS J231144.7+570632).

    coords: {name: (ra_deg, dec_deg)}. Two names within `tol_arcsec` are the same star. Returns
    {name: [the other names of that star]} for names with at least one alias."""
    items = [(n, float(rd[0]), float(rd[1])) for n, rd in coords.items()
             if rd and rd[0] is not None and rd[1] is not None
             and math.isfinite(float(rd[0])) and math.isfinite(float(rd[1]))]
    out: dict[str, list[str]] = {}
    for i, (a, ra1, de1) in enumerate(items):
        for b, ra2, de2 in items[i + 1:]:
            dra = (ra1 - ra2) * math.cos(math.radians((de1 + de2) / 2.0))
            if math.hypot(dra, de1 - de2) * 3600.0 <= tol_arcsec:
                out.setdefault(a, []).append(b)
                out.setdefault(b, []).append(a)
    return out


def ensemble_merr(obs: Obs, selection: list[str], comp_names: list[str], aliases: dict | None = None) -> float:
    """2.2.3: the photon-noise error of a point when the comparison is the mean of `selection`.

    The target's variance and each original comp's were stored at photometry time. A spare's variance was not, so
    it is scaled from the nearest-in-brightness original comp as photon noise scales (variance x 10^(0.4 dm)), which
    is close for stars well above the sky. NaN when the pieces are missing (series saved before 2.2.3), so the caller
    keeps the old error."""
    if not math.isfinite(obs.target_var) or not obs.comp_vars:
        return float("nan")
    refs = [(float(obs.comp_insts[k]), float(obs.comp_vars[k])) for k in range(min(len(obs.comp_insts), len(obs.comp_vars)))
            if math.isfinite(obs.comp_insts[k]) and math.isfinite(obs.comp_vars[k]) and obs.comp_vars[k] > 0]
    if not refs:
        return float("nan")
    parts = []   # step 6c: summed order-free (math.fsum), as omean
    for name in selection:
        own_var = (float(obs.comp_vars[comp_names.index(name)])
                   if name in comp_names and comp_names.index(name) < len(obs.comp_vars) else float("nan"))
        if math.isfinite(own_var) and math.isfinite(_own_inst(obs, name, comp_names)):
            v = own_var
        else:
            # A spare, or (2.2.19 #34, review) a series comp this night measured as a spare (remap_night_comps
            # leaves its variance NaN): scaled from the nearest original comp, as for a spare.
            m = star_inst(obs, name, comp_names, aliases)
            if not math.isfinite(m):
                return float("nan")
            m_ref, v_ref = min(refs, key=lambda r: abs(r[0] - m))
            v = v_ref * 10 ** (0.4 * (m - m_ref))
        if not math.isfinite(v):
            return float("nan")
        parts.append(float(v))
    total = math.fsum(parts)
    # 2.2.17 (item 8, review): a point keeps the model it was measured with: the fixed 0.005 mag only for points
    # reduced before 2.2.17 (e_model 0), so a comps change never invents a third error model.
    floor = OLD_ERR_FLOOR ** 2 if not getattr(obs, "e_model", 0) else 0.0
    return math.sqrt(obs.target_var + total / len(selection) ** 2 + floor)


# 2.4.0 fit-in F4 (#79 item 4, m218; John 14 and 26 Nov): ONE COMP SET PER NIGHT. A chosen comp that is not measured
# in every frame of a night (off the frame edge, clipped, no flux), or whose raw peak reaches the linear limit in
# any frame, is left out of that WHOLE night; the night stands on the comps measured in every frame. This replaces
# the 2.3.0 (#50) tie-in, which kept a part-night comp by putting each frame on the night's scale.
# The two old numbers stay as names only (transit_core keeps the same pair; tests/test_235.py).
COMP_TIE_MIN_FRAMES = 5
COMP_NIGHT_SHARE = 0.5
NIGHT_SET_MIN = 2        # fewer comps than this left for a night is worth a ⚠ (one comp has no cross-check)


def night_set(m: np.ndarray, over=None, rows=None, soft=None) -> dict:
    """2.4.0 fit-in F4 (#79 item 4): the one comp set of a night from m (frames x comps instrumental magnitudes, NaN
    = not measured in that frame). over: optional frames x comps booleans (raw peak at or over the linear limit).

    Frames that count: `rows` (booleans; the frames with the target measured) when given, else those with at
    least one of the comps measured. A comp counts for the night only when it is measured in every such frame and
    is over the limit in none. When that leaves no comp at all (every comp is missing somewhere), the comps
    measured in the most frames are kept ("few") and the frames without them get no comparison.
    Returns {"keep": [column numbers], "missing": {column: frames missing}, "over": {column: frames over},
    "few": [columns kept although not in every frame], "frames": the frames that count}.
    F4 review S1: soft (frames x comps booleans) marks a comp missing from a frame for that frame's own reason (no
    flux above sky: a cloud frame, a faint comp), not because it left the frame. Such a frame does not put the comp
    out of the night: it stays in the set and that frame gets no comparison (as any frame without all the comps)."""
    m = np.asarray(m, dtype=float)
    if m.ndim != 2 or m.shape[0] == 0 or m.shape[1] == 0:
        return {"keep": [], "missing": {}, "over": {}, "few": [], "frames": 0}
    ok = np.isfinite(m)
    rows = ok.any(axis=1) if rows is None else (np.asarray(rows, dtype=bool) | ok.any(axis=1))
    n_rows = int(rows.sum())
    lost = ~ok
    if soft is not None:
        sf = np.asarray(soft, dtype=bool)
        if sf.shape == m.shape:
            lost = lost & ~sf
    miss = {j: int(lost[rows, j].sum()) for j in range(m.shape[1])}
    hot = {j: 0 for j in range(m.shape[1])}
    if over is not None:
        ov = np.asarray(over, dtype=bool)
        if ov.shape == m.shape:
            hot = {j: int(ov[:, j].sum()) for j in range(m.shape[1])}
    measured = [j for j in range(m.shape[1]) if ok[:, j].any()]
    keep = [j for j in measured if miss[j] == 0 and hot[j] == 0]
    few = []
    if not keep:
        # no comp is clean in every frame: stand on the best there is, and say so
        cand = [j for j in measured if hot[j] == 0] or measured
        if cand:
            best = min(miss[j] for j in cand)
            few = [j for j in cand if miss[j] == best]
            keep = list(few)
    return {"keep": keep, "missing": {j: c for j, c in miss.items() if c and j in measured},
            "over": {j: c for j, c in hot.items() if c}, "few": few, "frames": n_rows}


def night_set_reason(missing: int, over: int, frames: int, edge: bool = True, ring: bool = False) -> str:
    """2.4.0 fit-in F4: why a comp is out for the night, in plain words. F4 review S1: edge=False when SHOBS-P has no
    reason on file for the missing frames (a night reduced before 2.3.0): it does not say the star left the frame.
    2.4.0 cleanup (#119): ring=True when every missing frame is the one edge rule's (sky ring past the edge)."""
    parts = []
    if missing and edge and ring:
        parts.append(f"its sky ring runs past the frame edge in {missing} of {frames} frame{'s' if frames != 1 else ''}")
    elif missing and edge:
        parts.append(f"missing from {missing} of {frames} frame{'s' if frames != 1 else ''} (off the frame or "
                     "its edge)")
    elif missing:
        parts.append(f"not measured in {missing} of {frames} frame{'s' if frames != 1 else ''}")
    if over:
        parts.append(f"over the linear limit in {over} frame{'s' if over != 1 else ''}")
    return " and ".join(parts)


def _edge_drop_reason(reason: str) -> bool:
    """F4 review S1: a comp_drop reason that means the comp left the frame (aperture_clip_reason and
    reduce_frame's outside-the-frame words), not a reason of that frame alone (no flux above sky)."""
    r = str(reason or "").lower()
    return "edge" in r or "outside the frame" in r or "off the frame" in r


def night_ensemble(points: list[Obs], selection: list[str], comp_names: list[str], aliases: dict | None = None,
                   absent_out: bool = False, min_frames: int = COMP_TIE_MIN_FRAMES,
                   linear_limit: float | None = None) -> dict:
    """The comp ensemble frame by frame for ONE night.

    2.4.0 fit-in F4 (#79 item 4, m218): one comp set per night (night_set). A chosen comp missing from any frame
    of the night, or (with linear_limit, raw ADU) with its raw peak at or over the limit in any frame, is "out":
    left out of the whole night. Every frame is then the plain mean of the same comps, so nothing has to be tied
    and the light curve cannot step when a comp leaves the frame. (2.3.0 #50 tied a part-night comp in; min_frames
    is kept for old callers and no longer used.)

    Comps with no measurement on the night are "absent" (absent_out False: every frame of the night is left without
    a comparison, as before; True: left out like the others).
    Returns {"ens": [ensemble inst mag per point, NaN = no comp], "present": [[names used per point]],
    "use": [the comps the night's ensemble stands on], "out": [...], "absent": [...], "few": [comps kept although
    not in every frame, because no comp was], "why": {name: plain reason it is out}}."""
    n = len(points)
    sel = list(dict.fromkeys(selection))
    m = np.array([[star_inst(o, name, comp_names, aliases) for name in sel] for o in points], dtype=float)
    m = m.reshape(n, len(sel))
    counts = np.isfinite(m).sum(axis=0) if n else np.zeros(len(sel), dtype=int)
    absent = [name for name, c in zip(sel, counts) if c == 0]
    over = None
    if linear_limit is not None and math.isfinite(float(linear_limit)) and n:
        aliases_ = aliases or {}
        over = np.zeros(m.shape, dtype=bool)
        for f, o in enumerate(points):
            peaks = getattr(o, "raw_peaks", None) or {}
            if not peaks:
                continue
            for j, name in enumerate(sel):
                v = next((peaks.get(k) for k in [name] + list(aliases_.get(name, ())) if peaks.get(k) is not None),
                         None)
                try:
                    over[f, j] = v is not None and math.isfinite(float(v)) and float(v) >= float(linear_limit)
                except (TypeError, ValueError):
                    pass
    # F4 review S1: why each comp is missing from each frame (Obs.comp_drop, 2.3.0 on): a frame's own reason (no
    # flux) is "soft" and never puts the comp out of the night; no reason on file = an older night
    soft = np.zeros(m.shape, dtype=bool)
    unknown = np.zeros(m.shape, dtype=bool)
    ring = np.zeros(m.shape, dtype=bool)   # 2.4.0 cleanup (#119): missing by the one edge rule (ring past the edge)
    for f, o in enumerate(points):
        drops = getattr(o, "comp_drop", None) or {}
        for j, name in enumerate(sel):
            if math.isfinite(m[f, j]):
                continue
            r = next((drops.get(k) for k in [name] + list((aliases or {}).get(name, ())) if drops.get(k)), None)
            if r is None:
                unknown[f, j] = True
            elif not _edge_drop_reason(r):
                soft[f, j] = True
            elif str(r) == RING_PAST_EDGE:
                ring[f, j] = True
    rows = [math.isfinite(o.target_inst) for o in points]
    ns = night_set(m, over, rows=rows, soft=soft)
    rws = np.asarray(rows, dtype=bool) | np.isfinite(m).any(axis=1) if n else np.zeros(0, dtype=bool)
    miss_f = ~np.isfinite(m) & ~soft & rws[:, None] if n else np.zeros(m.shape, dtype=bool)
    why = {sel[j]: night_set_reason(ns["missing"].get(j, 0), ns["over"].get(j, 0), ns["frames"],
                                    edge=not bool((unknown[rws, j]).any()),
                                    ring=bool(miss_f[:, j].any()) and bool(ring[miss_f[:, j], j].all()))
           for j in set(ns["missing"]) | set(ns["over"]) if j not in ns["keep"]}
    out = [name for name in sel if name in why]
    few = [sel[j] for j in ns["few"]]
    if absent and not absent_out:
        return {"ens": [float("nan")] * n, "present": [[] for _ in points], "use": [], "out": out, "absent": absent,
                "few": [], "why": why}
    keep = list(ns["keep"])
    if not keep:
        return {"ens": [float("nan")] * n, "present": [[] for _ in points], "use": [], "out": out, "absent": absent,
                "few": few, "why": why}
    mk = m[:, keep]
    full = np.isfinite(mk).all(axis=1)
    use = [sel[j] for j in keep]
    ens = [omean(mk[f]) if full[f] else float("nan") for f in range(n)]   # step 6c: order-free, as reduce_frame
    present = [list(use) if full[f] else [] for f in range(n)]
    return {"ens": ens, "present": present, "use": use, "out": out, "absent": absent, "few": few, "why": why}


def recompute_with_comps(observations: list[Obs], selection: list[str], comp_names: list[str],
                         catalog: dict[str, float], aliases: dict | None = None, absent_out: bool = False,
                         linear_limit: float | None = None) -> dict:
    """Re-derive every magnitude (and the check star) from the chosen comps.

    selection: names of the comps / spares to use as the ensemble.
    catalog: catalog magnitude for each name, in the band measured.
    2.4.0 fit-in F4 (#79 item 4, m218): night by night, ONE comp set per night (night_ensemble). A chosen comp that
    is missing from any frame of a night (off the frame edge, clipped), or over linear_limit (raw ADU, when given)
    in any frame, is left out of that whole night; every frame of the night is the plain mean of the same comps.
    A frame with none of them, or a night where a chosen star was never measured (another field's comp;
    absent_out=True treats it as left out of the night instead), gets mag NaN and the flag 'nocomp'.
    Returns {"done": n, "missing": n, "missing_nights": [...], "partial": 0 (no frame is derived from fewer comps
    any more), "night_out": {night: [comps left out of the whole night]}, "night_why": {night: {comp: reason}},
    "night_use": {night: [the night's comps]}, "night_few": {night: [comps kept although not in every frame]}}.
    """
    if not selection:
        raise ValueError("Choose at least one comparison star")
    for name in selection:
        if catalog.get(name) is None or not math.isfinite(catalog[name]):
            raise ValueError(f"{name} has no catalog magnitude")
    done = missing = partial = 0
    missing_nights = set()
    night_out = {}
    night_few = {}   # comps kept although not measured in every frame (no comp of the night was)
    night_why, night_use = {}, {}   # 2.4.0 fit-in F4: why each comp is out, and the night's set
    by_night: dict = {}
    for obs in observations:
        by_night.setdefault(obs.night, []).append(obs)
    for night, pts in by_night.items():
        ne = night_ensemble(pts, selection, comp_names, aliases, absent_out=absent_out, linear_limit=linear_limit)
        if ne["out"] or (absent_out and ne["absent"]):
            night_out[night] = list(ne["out"]) + (list(ne["absent"]) if absent_out else [])
        if ne.get("why"):
            night_why[night] = dict(ne["why"])
        night_use[night] = list(ne["use"])
        if ne.get("few"):
            night_few[night] = list(ne["few"])
        use = ne["use"]
        ens_cat = omean([catalog[n] for n in use]) if use else float("nan")
        for obs, ens, names in zip(pts, ne["ens"], ne["present"]):
            words = [w for w in obs.flag.split() if w != "nocomp"]
            if not math.isfinite(obs.target_inst) or not math.isfinite(ens):
                obs.mag = float("nan")
                obs.comps_in_use = []   # 2.4.0 (#140)
                words.append("nocomp")
                missing += 1
                missing_nights.add(obs.night)
            else:
                obs.mag = ens_cat + obs.target_inst - ens
                obs.cmag = ens
                obs.comp_cat = ens_cat
                obs.n_comps = len(names)
                obs.comps_in_use = [str(n) for n in names]   # 2.4.0 (#140): the comps that made this point
                if len(names) < len(use):
                    partial += 1
                new_err = ensemble_merr(obs, names, comp_names, aliases)
                if math.isfinite(new_err):
                    obs.merr = new_err
                if obs.kmag is not None and math.isfinite(obs.kmag):
                    obs.check_std = ens_cat + obs.kmag - ens
                else:
                    obs.check_std = None   # 2.3.0 (#50): no check value in a frame without the check star
                done += 1
            obs.flag = " ".join(words)
    return {"done": done, "missing": missing, "missing_nights": sorted(missing_nights), "partial": partial,
            "night_out": night_out, "night_few": night_few, "night_why": night_why, "night_use": night_use}


def night_out_lines(result: dict, night_label=None, min_comps: int = NIGHT_SET_MIN) -> list:
    """2.4.0 fit-in F4 (#79 item 4, m218): one line per night with a comp left out, from recompute_with_comps'
    result. Plain ("  …") while the night keeps min_comps comps or more, "⚠ …" when it is left with fewer (or stands
    on comps that are not in every frame). night_label(night) -> the night's name on the page."""
    lab = night_label or (lambda nt: str(nt))
    lines = []
    for night in sorted(set(result.get("night_out") or {}) | set(result.get("night_few") or {}), key=str):
        names = list((result.get("night_out") or {}).get(night) or [])
        why = (result.get("night_why") or {}).get(night) or {}
        use = list((result.get("night_use") or {}).get(night) or [])
        few = list((result.get("night_few") or {}).get(night) or [])
        said = "; ".join(f"{n}: {why[n]}" if why.get(n) else f"{n}: not measured that night" for n in names)
        k = len(use)
        if few:
            lines.append(f"⚠ {lab(night)}: no comp was measured in every frame. The night stands on "
                         f"{', '.join(few)}; the frames without {'it' if len(few) == 1 else 'them'} have no "
                         "magnitude. Choose comps that stay on the frame all night (Use comps…)."
                         + (f" Left out: {said}." if said else ""))
        elif names and k < min_comps:
            lines.append(f"⚠ {lab(night)}: left out of the whole night: {said}. That leaves "
                         + (f"only {use[0]}" if k == 1 else "no comp") + ". Add a comp that stays on the frame and "
                         "under the linear limit all night (Use comps…, or a spare comp).")
        elif names:
            lines.append(f"  {lab(night)}: left out of the whole night: {said}. The night uses "
                         f"{', '.join(use)} in every frame.")
    return lines


def clear_out_comp_flags(points: list[Obs], use: list[str], comp_names: list[str], sat_limit: float) -> int:
    """2.4.0 fit-in F4 (#79 item 4): a frame flagged 'compsat' only because of a comp that is now out for the whole
    night is not a saturated measurement any more: the flag comes off when none of the night's comps (use) has a
    raw peak at or over sat_limit in that frame. Frames with no per-star raw peaks are left alone. Returns the
    frames changed."""
    changed = 0
    use = set(use)
    for o in points:
        words = o.flag.split()
        peaks = getattr(o, "raw_peaks", None) or {}
        if "compsat" not in words or not peaks or not use:
            continue
        hot = False
        for name in comp_names:
            v = peaks.get(name)
            if name in use and v is not None and math.isfinite(float(v)) and float(v) >= sat_limit:
                hot = True
        if not hot:
            o.flag = " ".join(w for w in words if w != "compsat")
            o.saturated = "sat" in words
            changed += 1
    return changed


def comp_drop_summary(points: list[Obs], labels: list[str] | None = None) -> dict:
    """2.3.0 (#50): which comps were left out of which frames in a run, and why. points: the night's points as
    measured (Obs.comp_drop); labels: each point's frame label (default: its place, 1 …).
    Returns {name: {"frames": [labels], "reasons": {reason: count}}}, plus "check" for the check star when it was
    missing in some frames ({"frames", "reasons"})."""
    labels = list(labels) if labels is not None else [str(k + 1) for k in range(len(points))]
    out: dict = {}
    for o, lab in zip(points, labels):
        for name, why in (getattr(o, "comp_drop", None) or {}).items():
            rec = out.setdefault(name, {"frames": [], "reasons": {}})
            rec["frames"].append(lab)
            rec["reasons"][why] = rec["reasons"].get(why, 0) + 1
        lost = getattr(o, "check_lost", "")
        if lost:
            rec = out.setdefault("check", {"frames": [], "reasons": {}})
            rec["frames"].append(lab)
            rec["reasons"][lost] = rec["reasons"].get(lost, 0) + 1
    return out


def fill_comp_flux(points: list[Obs], comp_names: list[str], catalog: dict) -> int:
    """2.3.0 (#50): a frame measured without some of its comps carries the light of the comps present only
    (Obs.flux_comp), which the cloud check would read as lost light. Here flux_comp becomes the light the full set
    would have given: each missing comp's instrumental magnitude estimated as catalog - (frame's zero point) on the
    night's scale (cmag and comp_cat from recompute_with_comps). Returns the points changed."""
    changed = 0
    for o in points:
        if not getattr(o, "comp_drop", None) or not math.isfinite(o.cmag) or not math.isfinite(o.comp_cat):
            continue
        exp = o.exptime if o.exptime and o.exptime > 0 else 1.0
        zp = o.comp_cat - o.cmag   # catalog minus instrumental, on the night's ensemble scale
        parts = []
        for k, name in enumerate(comp_names):
            v = o.comp_insts[k] if k < len(o.comp_insts) else float("nan")
            if not math.isfinite(v):
                cat = catalog.get(name)
                if cat is None or not math.isfinite(float(cat)):
                    continue
                v = float(cat) - zp
            parts.append(exp * 10 ** (-0.4 * v))
        total = math.fsum(parts)   # step 6c: order-free
        if total > 0:
            o.flux_comp = float(total)
            changed += 1
    return changed


# 2.4.0 (#94): a frame that cannot be read is named in plain words; the library's own text goes to the log file only.
READ_ERR_DAMAGED = "not a readable FITS file (damaged or cut short)"
READ_ERR_EMPTY = "an empty file (0 bytes: the save or the copy did not finish)"
READ_ERR_GONE = "the file is no longer there (moved, renamed or deleted)"
READ_ERR_LOCKED = "the file can't be opened (in use by another program, or no permission)"
READ_ERR_MEMORY = "not enough memory to read this frame"
READ_ERR_DISK = "the file can't be read (disk or network error)"
READ_ERR_NO_IMAGE = "no image in the file"
# review (2.4.0 step 1): a message that reading a damaged file can give, and so can the work on a frame after it
# was read; without knowing which, no cause is claimed
READ_ERR_UNSURE = "could not be read (the error does not show whether the file or the work on it was at fault)"   # independent review R4-7: no "see the log"
READ_ERR_WORDS = (READ_ERR_DAMAGED, READ_ERR_EMPTY, READ_ERR_GONE, READ_ERR_LOCKED, READ_ERR_MEMORY, READ_ERR_DISK,
                  READ_ERR_NO_IMAGE, READ_ERR_UNSURE)
_READ_ERR_TEXT = (   # (words found in the library's message, lower case; the plain reason)
    (("no simple card", "ignore_missing_simple", "does not appear to be a valid fits", "missing end card",
      "corrupt fits", "may have been truncated",
      "unexpected end of file", "header is not a multiple", "unparsable card", "not a valid fits",
      "invalid xisf", "not an xisf"), READ_ERR_DAMAGED),
    (("empty or corrupt", "empty file"), READ_ERR_EMPTY),
    (("no such file", "cannot find the file", "cannot find the path", "winerror 2]", "winerror 3]"), READ_ERR_GONE),
    (("permission denied", "being used by another process", "access is denied", "winerror 5]", "winerror 32]"),
     READ_ERR_LOCKED),
    (("unable to allocate", "out of memory", "cannot allocate memory"), READ_ERR_MEMORY),
    (("input/output error", "i/o error", "network name", "network path", "device is not ready", "errno 5]"),
     READ_ERR_DISK),
    (("is not a 2-d image (shape ())", "no image data"), READ_ERR_NO_IMAGE),
)
# Loose words: numpy and the system say these for a cut-short file or a failing disk, and also for trouble in the
# processing of a frame that was read well. The plain cause is given only when the error was raised inside the file
# reader (_raised_while_reading); otherwise READ_ERR_UNSURE.
_READ_ERR_LOOSE = (
    (("buffer is too small", "cannot reshape array"), READ_ERR_DAMAGED),
    (("errno 22]",), READ_ERR_DISK),
)
_READER_FUNCS = ("read_fits", "read_xisf", "read_header")


def _raised_while_reading(err) -> bool:
    """Was this exception raised inside the file reader (read_fits / read_xisf / read_header here, or astropy's
    FITS reader)? False for a text, or an exception that was never raised."""
    tb = getattr(err, "__traceback__", None)
    here = os.path.normcase(os.path.abspath(__file__))
    fits_dir = os.path.join("astropy", "io", "fits")
    while tb is not None:
        code = tb.tb_frame.f_code
        name = os.path.normcase(os.path.abspath(code.co_filename))
        if (name == here and code.co_name in _READER_FUNCS) or fits_dir in name:
            return True
        tb = tb.tb_next
    return False


def plain_read_error(err, path: str = "") -> str:
    """2.4.0 (#94): a frame-read error in plain words ("not a readable FITS file (damaged or cut short)"), or ""
    when `err` (an exception or its text) is not a read error we know: the caller then keeps the text it has.
    Already-plain reasons come back as they are. path: when given, a 0-byte file is named as empty."""
    text = str(err or "")
    if text in READ_ERR_WORDS:
        return text
    if isinstance(err, FileNotFoundError):
        return READ_ERR_GONE
    if isinstance(err, PermissionError):
        return READ_ERR_LOCKED
    if isinstance(err, MemoryError):
        return READ_ERR_MEMORY
    low = text.lower()
    found = ""
    for words, plain in _READ_ERR_TEXT:
        if any(w in low for w in words):
            found = plain
            break
    if not found:
        for words, plain in _READ_ERR_LOOSE:
            if any(w in low for w in words):
                found = plain if _raised_while_reading(err) else READ_ERR_UNSURE
                break
    if not found and isinstance(err, EOFError):
        found = READ_ERR_DAMAGED
    if found in (READ_ERR_DAMAGED, READ_ERR_EMPTY) and path:
        try:
            found = READ_ERR_EMPTY if os.path.getsize(path) == 0 else READ_ERR_DAMAGED
        except OSError:
            pass
    elif found == READ_ERR_EMPTY:
        found = READ_ERR_DAMAGED   # "Empty or corrupt FITS file" without the file to look at
    return found


def skip_reason_word(why: str) -> str:
    """2.3.0 (#50): a skipped frame's reason in a few words, so frames with the same cause group together ('target
    not on the frame', 'every comp lost', 'could not align', else the reason itself without numbers)."""
    import re
    w = str(why or "")
    if "is not on this frame" in w:
        return "target not on the frame"
    if w.startswith("every comp was lost"):
        return "every comp lost (" + ", ".join(sorted({r for r in re.findall(r": ([^;)]+)", w)})) + ")"
    if w.startswith("could not align"):
        return "could not align"
    plain = plain_read_error(w)   # 2.4.0 (#94): also for series saved before 2.4.0 (the library's raw text)
    if plain:
        return plain
    return re.sub(r"\s*\([^)]*\d[^)]*\)", "", w).strip() or "skipped"


# 2.3.0 (item 10): on an alt-az night, a turn of the field between two frames closer than this to 180° is a meridian
# flip (a German equatorial mount set as Alt-az), not field rotation: a real alt-az field turns smoothly.
FLIP_LIKE_TURN_DEG = 150.0


FLIP_LIKE_EXCESS_DEG = 90.0   # ... and this much more than the night's own rotation rate explains for that gap


def flip_like_turns(angles: list[float], labels: list[str], times: list[float] | None = None,
                    min_turn: float = FLIP_LIKE_TURN_DEG, excess: float = FLIP_LIKE_EXCESS_DEG) -> list[dict]:
    """2.3.0 (item 10): the gaps between consecutive aligned frames where the field turned by about 180° at once.

    The rule: the turn in one gap (wrapped to ±180°) is at least min_turn degrees, AND it is at least `excess` degrees
    more than the night's own field rotation explains for that gap (the median rate of the other gaps, in degrees per
    day, times the gap's length; times = each frame's JD, in the same order as angles). A real alt-az field turns
    smoothly (well under a degree per frame; tens of degrees only over long gaps or right at the zenith), so a
    half-turn in one gap that its neighbors do not share is a meridian flip. The frames are sorted by time when times
    are given (ASIAIR restarts its numbering after a flip). Returns [{"before": label, "after": label, "turn": deg}]."""
    n = min(len(angles), len(labels))
    idx = list(range(n))
    have_t = times is not None and len(times) >= n and all(t is not None and math.isfinite(t) for t in times[:n])
    if have_t:
        idx.sort(key=lambda k: times[k])
    steps = []
    for p, q in zip(idx[:-1], idx[1:]):
        a, b = angles[p], angles[q]
        if a is None or b is None or not (math.isfinite(a) and math.isfinite(b)):
            continue
        d = ((float(b) - float(a) + 180.0) % 360.0) - 180.0
        dt = float(times[q] - times[p]) if have_t else 1.0
        steps.append((p, q, d, dt))
    out = []
    for k, (p, q, d, dt) in enumerate(steps):
        if abs(d) < min_turn:
            continue
        rates = [abs(s[2]) / s[3] for j, s in enumerate(steps) if j != k and s[3] > 0 and abs(s[2]) < min_turn]
        expected = float(np.median(rates)) * dt if rates else 0.0
        if abs(d) - expected >= excess:
            out.append({"before": labels[p], "after": labels[q], "turn": abs(d)})
    return out


def mark_flip_by_turn(points: list[Obs]) -> int:
    """2.4.0 fit-in F4 (#79 item 8d): on a night whose alignment followed the field's turn (Mount set to Alt-az)
    and that held a ~180° turn in one frame gap (flip_like_turns), the frames turned by more than 90° against the
    reference frame are the meridian flip's other side: their segment becomes "flip", as a German-mount run marks
    them. Each point's turn is its _turn (degrees against the reference; None = not known, left alone). Returns
    the frames marked."""
    n = 0
    for o in points:
        a = getattr(o, "_turn", None)
        if a is None or not math.isfinite(float(a)):
            continue
        d = ((float(a) + 180.0) % 360.0) - 180.0
        if abs(d) > 90.0:
            if o.segment != "flip":
                o.segment = "flip"
            n += 1
    return n


def remap_night_comps(points: list[Obs], night_comps: list[str], series_comps: list[str]) -> int:
    """2.2.19 (#34): put one night's points into the series' comp layout. comp_insts / comp_vars / pos["c"] are
    positional (the k-th comp of the run), so a night measured with other comps than the series' comps_used (the
    Photometry page following a Use comps… choice) would make star_inst read the wrong star on the older nights once
    comps_used changed. Here each series comp takes its value from the night's comps or spares (by name; NaN when
    the night did not measure it), and the night's comps that are not series comps become spares. Magnitudes, errors
    and flags are not touched (the caller re-derives them with the comps in use). Returns the points changed."""
    night_comps, series_comps = list(night_comps or []), list(series_comps or [])
    if not series_comps or night_comps == series_comps:
        return 0
    nan = float("nan")
    changed = 0
    for o in points:
        vals = {n: float(o.comp_insts[k]) for k, n in enumerate(night_comps) if k < len(o.comp_insts)}
        had_vars = bool(o.comp_vars)
        vars_ = {n: float(o.comp_vars[k]) for k, n in enumerate(night_comps) if k < len(o.comp_vars)}
        pos = dict(o.pos or {})
        cpos = list(pos.get("c") or [])
        spos = dict(pos.get("s") or {})
        cpos_by = {n: cpos[k] for k, n in enumerate(night_comps) if k < len(cpos)}
        insts, var_list, new_cpos = [], [], []
        for n in series_comps:
            if n in vals:
                insts.append(vals[n])
                var_list.append(vars_.get(n, nan))
                new_cpos.append(cpos_by.get(n))
            else:
                v = o.spare_insts.pop(n, None)
                insts.append(float(v) if v is not None else nan)
                var_list.append(nan)    # a spare's variance is not stored (ensemble_merr scales one)
                new_cpos.append(spos.pop(n, None))
        for n in night_comps:
            if n not in series_comps and n in vals:
                o.spare_insts[n] = vals[n]
                if cpos_by.get(n) is not None:
                    spos[n] = cpos_by[n]
        o.comp_insts = insts
        o.comp_names = list(series_comps)   # 2.4.0 (#140): the CSV's comp columns follow the layout
        o.comp_vars = var_list if had_vars else []
        if pos:
            pos["c"] = new_cpos
            if spos or "s" in pos:
                pos["s"] = spos
            o.pos = pos
        changed += 1
    return changed


def apply_catalog_mags(observations: list[Obs], changes: dict, comp_sets: dict | None = None,
                       default_set: list[str] | None = None, aliases: dict | None = None) -> dict:
    """2.2.18 (item 3): shift the points for catalog magnitudes typed in Use comps… (whole series).

    changes: {star: (old catalog mag, new catalog mag)}. A point's comparison is the mean of its comp set: comp_sets
    {night: [names]} (the comps that night was reduced with), else default_set. Its mag, comp_cat and check_std move
    by sum over the changed stars in that set of (new - old) / len(set): only the catalog deltas, never a mean
    rebuilt from positional comp_insts (a night reduced with other comps than the series' last run). Errors, flags
    and instrumental values stay as they are; points flagged nocomp or without a finite comp_cat are left alone.
    Returns {"changed": points moved, "shift": {night: median shift (mag)}}."""
    deltas = {}
    for name, pair in (changes or {}).items():
        try:
            d = float(pair[1]) - float(pair[0])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(d) and d != 0.0:
            deltas[name] = d

    def delta_of(name):
        if name in deltas:
            return deltas[name]
        for other in (aliases or {}).get(name, ()):
            if other in deltas:
                return deltas[other]
        return 0.0

    changed = 0
    shifts: dict = {}
    for obs in observations:
        if not math.isfinite(obs.comp_cat) or "nocomp" in obs.flag.split():
            continue
        names = list((comp_sets or {}).get(obs.night) or default_set or [])
        if not names:
            continue
        d = sum(delta_of(n) for n in names) / len(names)
        if abs(d) < 1e-12:
            continue
        obs.comp_cat = float(obs.comp_cat) + d
        if math.isfinite(obs.mag):
            obs.mag = float(obs.mag) + d
        if obs.check_std is not None and math.isfinite(obs.check_std):
            obs.check_std = float(obs.check_std) + d
        changed += 1
        shifts.setdefault(obs.night, []).append(d)
    return {"changed": changed, "shift": {n: float(np.median(v)) for n, v in shifts.items()}}


# ---- Vetting comparison stars against known and suspected variables (2.0) ---------------

RED_LIMIT_BV = 1.5
# SIMBAD object types that mean "varies or probably varies". Condensed labels, as SIMBAD shows them.
VARIABLE_OTYPES = {
    "V*": "variable star", "V*?": "suspected variable", "Ir*": "irregular variable", "Er*": "eruptive variable",
    "Ro*": "rotating variable", "BY*": "BY Dra variable (spotted star)", "RS*": "RS CVn variable",
    "Pu*": "pulsating variable", "RR*": "RR Lyrae variable", "Ce*": "Cepheid", "cC*": "classical Cepheid",
    "WV*": "type II Cepheid", "dS*": "delta Scuti variable", "SX*": "SX Phe variable", "gD*": "gamma Dor variable",
    "bC*": "beta Cep variable", "RV*": "RV Tauri variable", "LP*": "long-period variable", "Mi*": "Mira variable",
    "sr*": "semi-regular variable", "SR*": "semi-regular variable", "EB*": "eclipsing binary",
    "Al*": "Algol-type eclipsing binary", "bL*": "beta Lyr eclipsing binary", "WU*": "W UMa eclipsing binary",
    "El*": "ellipsoidal variable", "Fl*": "flare star", "Or*": "Orion-type variable", "TT*": "T Tauri star",
    "Ae*": "Herbig Ae/Be star", "CV*": "cataclysmic variable", "No*": "nova", "AB*": "AGB red giant (these usually vary)",
    "C*": "carbon star (these usually vary)", "S*": "S-type star (these usually vary)",
    "LP?": "long-period variable candidate", "Mi?": "Mira candidate", "RR?": "RR Lyrae candidate",
    "Ce?": "Cepheid candidate", "EB?": "eclipsing binary candidate", "BY?": "BY Dra candidate",
    "RS?": "RS CVn candidate", "Pu?": "pulsating variable candidate", "AB?": "AGB red giant candidate (these usually vary)",
    "C*?": "carbon star candidate", "S*?": "S-type star candidate", "CV?": "cataclysmic variable candidate",
    "TT?": "T Tauri candidate", "Ae?": "Herbig Ae/Be candidate", "sv?": "suspected variable",
}


# 2.2.14 (item 1): a star's color comes from ONE catalog, never B from one and V from another (2.2.13's merge picks
# each band separately, so B could be Gaia's and V APASS's, and V-R was nearly always APASS V against Gaia R; the
# mixed zero points add scatter and a bias to the color fit and the comps' catalog colors). B-V: the AAVSO sequence
# or APASS when that catalog has both bands, else Gaia's synthetic Johnson B and V (GSPC), else Tycho-2 (B and V both
# from BT, VT). V-R: the AAVSO sequence when it has V and Rc, else Gaia (APASS has no R). The magnitude itself (V)
# keeps MAG_SLOTS.
# 2.4.0 #135 (John 14 Dec, after Fable R1 finding 1): B-V follows the magnitudes' order: Gaia's synthetic B and V
# (GSPC, DR4 then DR3) before APASS, so a new comp's V, B and B-V come from one catalog. A Gaia record has B only from
# GSPC (V from G never comes with a B), so a star whose V Gaia only worked out from G takes APASS's B-V as before.
COLOR_BANDS = {"bv": ("B", "V"), "vr": ("V", "R")}
COLOR_ORDER = {"bv": ("AAVSO sequence", "Gaia DR4", "Gaia DR3", "APASS DR9", "Tycho-2"),
               "vr": ("AAVSO sequence", "Gaia DR4", "Gaia DR3")}


def _pair_from(mags: dict, first: str, second: str):
    try:
        a, b = float(mags[first]), float(mags[second])
    except (KeyError, TypeError, ValueError):
        return None
    return a - b if math.isfinite(a) and math.isfinite(b) else None


def catalog_color(star: dict, key: str = "bv") -> tuple[float | None, str]:
    """2.2.14 (item 1): (color, catalog it came from) for key "bv" or "vr", both bands from one catalog; (None, "")
    when no catalog has both. Reads, in turn: a stored pick ("colors": {key: [value, catalog]}, kept on comps, spares
    and watch stars), a merged star's per-catalog entries ("sources"), or a single catalog's own "mags"."""
    if not star:
        return None, ""
    first, second = COLOR_BANDS[key]
    if isinstance(star.get("colors"), dict):
        # A stored pick is final, also when it is empty (no catalog had both bands): never fall back to the merged
        # "mags", whose bands may come from different catalogs.
        pick = star["colors"].get(key)
        if isinstance(pick, (list, tuple)) and len(pick) == 2 and pick[0] is not None:
            return float(pick[0]), str(pick[1] or "")
        return None, ""
    src = star.get("sources")
    if isinstance(src, dict) and src:
        order = COLOR_ORDER[key]
        if any((src.get(c) or {}).get("gaia_unreliable_g") for c in order if is_gaia(c)) and "APASS DR9" in order:
            # 2.4.0 #135 (Fable R2 finding 2): as its magnitudes, an unreliable-G Gaia star's color after APASS
            bad = tuple(c for c in order if is_gaia(c) and (src.get(c) or {}).get("gaia_unreliable_g"))
            order = tuple(c for c in order if c not in bad)
            i = order.index("APASS DR9") + 1
            order = order[:i] + bad + order[i:]
        # (2.2.14 review: brighter than APASS's V 10 Gaia came first; from 2.4.0 #135 it always does)
        for cat in order:
            entry = src.get(cat)
            if not entry:
                continue
            value = _pair_from(entry.get("mags") or {}, first, second)
            if value is not None:
                both_dr3 = first in (entry.get("mag_dr3") or ()) and second in (entry.get("mag_dr3") or ())
                return value, (GAIA_DR3_NAME if is_gaia(cat) and both_dr3 else cat)   # #144 (Fable R1 M1)
        return None, ""
    # One catalog's own star (not merged): its own bands are one catalog by construction.
    cat = str(star.get("catalog") or "")
    if cat and cat not in COLOR_ORDER[key] and cat != "AAVSO":
        return None, ""
    value = _pair_from(star.get("mags") or {}, first, second)
    return (value, cat) if value is not None else (None, "")


def star_colors(star: dict) -> dict:
    """2.2.14 (item 1): {"bv": [value, catalog], "vr": [...]} for the keys a star has, ready to store (JSON)."""
    out = {}
    for key in COLOR_BANDS:
        value, cat = catalog_color(star, key)
        if value is not None:
            out[key] = [round(float(value), 4), cat]
    return out


def catalog_bv(star: dict) -> float | None:
    """B-V from one catalog (2.2.14 item 1: see catalog_color)."""
    return catalog_color(star, "bv")[0]


def fetch_simbad_variables(ra_deg: float, dec_deg: float, radius_deg: float) -> list[dict]:
    """Known and suspected variables in a circle, from SIMBAD's TAP service (one query per field)."""
    import csv
    import io
    import urllib.parse

    types = ", ".join("'" + t.replace("'", "''") + "'" for t in VARIABLE_OTYPES)
    adql = (
        "SELECT main_id, ra, dec, otype FROM basic "
        f"WHERE CONTAINS(POINT('ICRS', ra, dec), CIRCLE('ICRS', {ra_deg:.6f}, {dec_deg:.6f}, {radius_deg:.4f})) = 1 "
        f"AND otype IN ({types})"
    )
    query = urllib.parse.urlencode({"request": "doQuery", "lang": "adql", "format": "csv", "query": adql})
    text, errors = None, []
    for host, wait in _simbad_hosts():   # 2.2.20: CDS, then the IDIA mirror
        try:
            # 2.2.21 (nit c): 20 s, not 30, for a host (a failed one is asked last for 10 minutes anyway)
            text = _http_get(host + "/simbad/sim-tap/sync?" + query, timeout=max(wait, 20)).decode("utf-8", "replace")
            break
        except Exception as exc:
            _simbad_failed(host)
            errors.append(f"{host}: {exc}")
    if text is None:
        raise ConnectionError("SIMBAD did not answer.\n" + "\n".join(errors))
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        ra, dec = _num(row.get("ra")), _num(row.get("dec"))
        otype = (row.get("otype") or "").strip()
        if ra is None or dec is None:
            continue
        out.append({"name": (row.get("main_id") or "").strip(), "type": otype, "source": "SIMBAD",
                    "desc": VARIABLE_OTYPES.get(otype, otype), "ra": ra, "dec": dec})
    return out


class CheckSources(list):
    """2.2.21 (#48): the services that answered the variable check (a list of names, as before), with notes:
    .notes (plain sentences: a VSX list from the cache or from AAVSO's API) and .vsx_error (why VSX was not reached)."""
    notes: list = []
    vsx_error = ""


def error_clause(err) -> str:
    """#147/#148 build (b), John 17 Dec: an error's words ready to go inside a sentence: its first line, without a
    closing '.' ('VizieR request failed.' -> 'VizieR request failed'), so '(… failed., 138 s)' never shows. An
    ellipsis is kept."""
    text = (str(err or "").strip().splitlines() or [""])[0].strip()
    return text[:-1].rstrip() if text.endswith(".") and not text.endswith("..") else text


def check_sources_text(sources) -> str:
    """2.2.21 (#48): 'VSX + SIMBAD', or 'SIMBAD; VSX not reached' when the check ran without VSX."""
    names = [str(s) for s in (sources or [])]
    text = " + ".join(names)
    if names and "VSX" not in names:
        text += "; VSX not reached"
    return text


def not_in_sources_text(sources) -> str:
    """2.2.21 (#48): the Output page's VSX column for a star no catalog lists: 'not in VSX or SIMBAD', or
    'VSX not reached' when VSX did not answer (so it never reads as if VSX had been checked)."""
    names = [str(s) for s in (sources or ["VSX"])]
    if "VSX" not in names:
        return "VSX not reached"
    return "not in " + " or ".join(names)


def field_variables(ra_deg: float, dec_deg: float, radius_deg: float) -> tuple[list[dict], list[str]]:
    """Known and suspected variables from AAVSO VSX and SIMBAD. Returns (variables, sources that answered).
    2.2.21 (#48): the sources are a CheckSources (notes on cached / API answers, and why VSX was not reached).
    2.2.21 (nit c): VSX and SIMBAD are asked at the same time, so a dead server costs one wait, not two in a row."""
    import threading
    answered = CheckSources()
    answered.notes = []
    got: dict = {}

    def ask(name, fn):
        try:
            got[name] = ("ok", fn(ra_deg, dec_deg, radius_deg))
        except (ConnectionError, OSError, TimeoutError) as exc:
            got[name] = ("error", exc)
        except Exception as exc:   # independent review R3-14: an answer that could not be read is not "not reached"
            got[name] = ("fault", exc)

    threads = [threading.Thread(target=ask, args=(n, f), daemon=True)
               for n, f in (("VSX", fetch_vsx_cone), ("SIMBAD", fetch_simbad_variables))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    found = []
    state, rows = got.get("VSX", ("error", ConnectionError("VSX not reached")))
    if state == "ok":
        for v in rows:
            per = f", P = {v['period']:g} d" if v.get("period") else ""
            found.append({"name": v["name"], "type": v.get("type", ""), "source": "VSX",
                          "desc": f"VSX {v.get('type', '') or 'variable'}{per}", "ra": v["ra"], "dec": v["dec"],
                          "period": v.get("period"),   # 2.2.19 (#19): for the period-range check
                          "max": str(v.get("max") or ""), "min": str(v.get("min") or "")})   # 2.4.0 #147
        answered.append("VSX")
        if getattr(rows, "cache_note", ""):
            answered.notes.append(rows.cache_note)
        elif getattr(rows, "via", ""):
            answered.notes.append("VSX from AAVSO's VSX API (VizieR did not answer).")
    else:
        answered.vsx_error = error_clause(str(rows))[:200] or rows.__class__.__name__   # #147/#148 build (b)
        answered.vsx_fault = state == "fault"
    state, rows = got.get("SIMBAD", ("error", None))
    if state == "ok":
        found.extend(rows)
        answered.append("SIMBAD")
    return found, answered


def merge_known_variables(known: list[dict], tol_arcsec: float, pos=None) -> list[dict]:
    """2.4.0 cleanup (F4 card 3, G): one entry per star. Entries (VSX, SIMBAD, or two VSX names) within tol_arcsec of
    each other are the same star: merged into the first (a VSX entry first), with every name ("name": "A / B"),
    every source ("source": "VSX + SIMBAD"), the descriptions joined, and the originals in "members". A list that
    was merged already is returned as it is (idempotent). pos(entry) -> (x, y): a flat position in the units of
    tol_arcsec instead of the sky's (2.4.0 #147, Fable R2 N4: the late field check groups its marks in pixels on the
    image); an entry without a readable position is a star of its own. Each entry is compared with every group at
    once (numpy; Fable R3 3: a Milky Way field's thousands of entries, on the window's thread)."""
    order = sorted(range(len(known)), key=lambda i: (not str(known[i].get("source") or "").startswith("VSX"), i))
    groups: list[list[dict]] = []
    gx, gy = np.full(len(known), np.nan), np.full(len(known), np.nan)   # each group's first entry
    for i in order:
        k = known[i]
        try:
            a, b = (float(k["ra"]), float(k["dec"])) if pos is None else (float(v) for v in pos(k))
        except (KeyError, TypeError, ValueError):
            a = b = math.nan
        hit = None
        ng = len(groups)
        if ng and math.isfinite(a) and math.isfinite(b):
            if pos is None:   # the same separation as sky_separation_arcsec
                d_ra = np.radians(((gx[:ng] - a + 180.0) % 360.0) - 180.0) * np.cos(np.radians((gy[:ng] + b) / 2.0))
                d = np.degrees(np.hypot(d_ra, np.radians(gy[:ng] - b))) * 3600.0
            else:
                d = np.hypot(gx[:ng] - a, gy[:ng] - b)
            within = np.nonzero(d <= tol_arcsec)[0]   # NaN never is
            if within.size:
                hit = int(within[0])
        if hit is None:
            gx[ng], gy[ng] = a, b
            groups.append([k])
        else:
            groups[hit].append(k)
    out = []
    for g in groups:
        if len(g) == 1:
            out.append(g[0])
            continue
        first = dict(g[0])
        names = list(dict.fromkeys(str(m.get("name") or "") for m in g if m.get("name")))
        sources = list(dict.fromkeys(str(m.get("source") or "") for m in g if m.get("source")))
        descs = []
        for m in g:
            d = (f"{m.get('type', '')} ({m.get('desc', '')})" if m.get("source") == "SIMBAD" else m.get("desc", ""))
            if d and d not in descs:
                descs.append(d)
        first.update(name=" / ".join(names), source=" + ".join(sources), merged_desc="; ".join(descs),
                     members=[dict(m) for m in g])
        if first.get("period") is None:
            first["period"] = next((m.get("period") for m in g if m.get("period")), None)
        if not first.get("max"):   # 2.4.0 #147: the magnitude check uses the first member that has one
            mm = next((m for m in g if m.get("max")), None)
            if mm is not None:
                first["max"], first["min"] = mm.get("max"), mm.get("min", "")
        out.append(first)
    return out


# ---- 2.4.0 #147: tying scan stars to known variables by position AND magnitude --------------------------------------
# A VSX star was matched to the nearest scan star within 8" by position only: in a crowded field (Auriga, 0.27"/px)
# the r 18.8 EW ZTF J051915.07+374302.0 was tied to S286, a V 15.8 star 5.4" away, and reported "steady tonight".
KNOWN_MAG_TOL_NEAR = 1.5   # mag: both bands near V (V, G, g, r, R, clear, Hipparcos ...)
KNOWN_MAG_TOL_FAR = 3.0    # mag: either band is B, U or I-like, or the star is a red long-period variable
KNOWN_MAG_NO_MIN = 1.0     # mag: added on the faint side when VSX gives no faint limit
KNOWN_BANDS_NEAR = {"v", "vis", "cv", "cr", "clear", "tg", "tr", "g", "gp", "r", "rc", "rp", "hp", "o", "c", "w",
                    "sg", "sr", "zg", "zr", "gaia", "unfiltered", "pv"}
KNOWN_BANDS_FAR = {"b", "u", "i", "ic", "ip", "su", "sz", "si", "z", "zi", "y", "t", "tess", "bp", "ui", "p", "pg"}
# Fable R1 m1: Miras, semiregulars, slow irregulars and long-period variables (whole VSX type names: 'MISC' is not one)
KNOWN_RED_TYPES = {"M", "SR", "SRA", "SRB", "SRC", "SRD", "SRS", "L", "LB", "LC", "LPV"}


def _vsx_mag_text(value, band, limit="", amplitude=False) -> str:
    """'18.798' + 'r' -> '18.798 r'; with amplitude '(0.443) r', with a limit '<14.0 V' (as the VSX API gives them;
    VizieR keeps the band, the amplitude flag f_min = 'Y' and the limit flags l_max / l_min in columns of their own)."""
    value, band, limit = str(value or "").strip(), str(band or "").strip(), str(limit or "").strip()
    if not value:
        return ""
    if amplitude and not value.startswith("("):
        value = f"({value})"
    elif limit in ("<", ">") and value[0] not in "<>(":
        value = limit + value
    return f"{value} {band}" if band and band not in value.split() else value


def parse_vsx_mag(text) -> tuple:
    """2.4.0 #147: (magnitude, band, is_amplitude, limit) from a VSX max/min ('18.798 r', '<15.2 V', '(0.443) r',
    '15.2: V', '11.20'); limit is '<', '>' or ''. (None, '', False, '') when there is no number."""
    text = str(text or "").strip()
    if not text:
        return None, "", False, ""
    amp = text.startswith("(")
    m = _re.match(r"^\(?\s*([<>]?)\s*([+-]?\d+(?:\.\d*)?)\)?[:\s]*(.*)$", text)
    if not m:
        return None, "", False, ""
    try:
        value = float(m.group(2))
    except ValueError:
        return None, "", False, ""
    band = m.group(3).strip().strip(":").strip()
    return value, band, amp, m.group(1)


def _band_key(band) -> str:
    """'g′', "r'", 'R1' -> 'g', 'r', 'r' (Fable R1 m2: primes and a plate number are not a band of their own)."""
    key = str(band or "").strip().lower().replace("'", "").replace("′", "").rstrip(".")
    if key not in KNOWN_BANDS_NEAR | KNOWN_BANDS_FAR and len(key) > 1 and key[-1].isdigit():
        key = key[:-1]
    return key


def known_mag_range(entry: dict):
    """2.4.0 #147: what VSX says of a known variable's brightness: {"bright", "faint" (None: no faint limit to test),
    "faint_known", "band"}, or None when there is nothing to judge by (SIMBAD; no magnitude; no band, as in a VSX
    answer kept from before 2.4.0; an amplitude only). A '<' limit on the minimum ("fainter than") is no faint limit;
    any limit on the maximum is no bright one ("bright" None)."""
    if not isinstance(entry, dict):
        return None
    hi, band, amp, hi_lim = parse_vsx_mag(entry.get("max"))
    if hi is None or amp or not band or not 0.0 < hi < 30.0:
        return None
    lo, _lo_band, lo_amp, lo_lim = parse_vsx_mag(entry.get("min"))
    faint, faint_known = hi, False
    if lo is not None:
        if lo_amp and 0.0 <= lo < 15.0:
            faint, faint_known = hi + lo, True
        elif not lo_amp and lo >= hi:
            faint, faint_known = lo, True
        if lo_lim == "<":
            faint, faint_known = None, False   # Fable R1 M2: '<14.0' = fainter than 14: no faint-side test
    return {"bright": None if hi_lim else hi, "faint": faint, "faint_known": faint_known, "band": band}


def known_mag_check(scan_mag, entry: dict, scan_band: str = "V"):
    """2.4.0 #147: is a scan star of magnitude scan_mag (the scan's catalog scale, in scan_band) this known variable,
    by brightness? Returns (ok, side, text): side '' (ok, or no check possible), 'brighter' (the scan star is far
    brighter than the variable ever gets: a neighbor) or 'fainter' (far fainter than it ever gets). The tolerance is
    KNOWN_MAG_TOL_NEAR when both bands are near V, KNOWN_MAG_TOL_FAR when either is B, U or I-like or the star is a
    red long-period variable (a VSX type in KNOWN_RED_TYPES); bands that are neither (infrared ...) are not judged."""
    rng = known_mag_range(entry)
    try:
        sm = float(scan_mag)
    except (TypeError, ValueError):
        return True, "", ""
    if rng is None or not math.isfinite(sm):
        return True, "", ""
    keys = {_band_key(rng["band"]), _band_key(scan_band or "V")}
    if not keys <= (KNOWN_BANDS_NEAR | KNOWN_BANDS_FAR):
        return True, "", ""   # J, H, K, ...: too far from the scan's band to judge
    # a type can be 'SRB:', 'M|SR' or 'L+EA': any of its names counts
    red = bool(set(_re.split(r"[|+/,:\s]+", str(entry.get("type") or "").strip().upper())) & KNOWN_RED_TYPES)
    tol = KNOWN_MAG_TOL_FAR if (keys & KNOWN_BANDS_FAR or red) else KNOWN_MAG_TOL_NEAR
    band = rng["band"]
    if rng["bright"] is not None and sm < rng["bright"] - tol:
        return False, "brighter", f"{band} {rng['bright']:.2f} at its brightest"
    faint = rng["faint"]
    if faint is not None and sm > faint + tol + (0.0 if rng["faint_known"] else KNOWN_MAG_NO_MIN):
        return False, "fainter", (f"{band} {faint:.2f} at its faintest" if rng["faint_known"]
                                  else f"{band} {faint:.2f} at its brightest")
    return True, "", ""


def known_entry_key(entry: dict) -> tuple:
    """2.4.0 #147 (Fable R2 M3): a catalog entry's identity (source, name), the same for the field check's own entry
    and every copy of it (a scan's, a merged entry's members), so entries are compared by name, never by object."""
    return str(entry.get("source") or ""), str(entry.get("name") or "")


def known_entry_keys(entry: dict) -> set:
    """known_entry_key of every member of a merged entry (or of the entry itself)."""
    return {known_entry_key(m) for m in (entry.get("members") or [entry])}


KNOWN_TWIN_ARCSEC = 2.0   # Fable R3 2: a member this near a member with a magnitude is that star again (a twin)


def _member_judges(members: list) -> list:
    """Fable R2 M2: the member whose brightness judges each member: its own, when VSX gives it one. A member without
    one is judged by the nearest member that has one only when it is that star's twin (a SIMBAD entry, or within
    KNOWN_TWIN_ARCSEC of it); any other (Fable R3 2: a VSX variable of its own with no usable magnitude) is judged
    by position only (None), never by a different variable's brightness."""
    rated = [m for m in members if known_mag_range(m) is not None]
    out = []
    for m in members:
        if known_mag_range(m) is not None:
            out.append(m)
            continue
        near, d_near = None, math.inf
        for r in rated:
            try:
                d = sky_separation_arcsec(float(m["ra"]), float(m["dec"]), float(r["ra"]), float(r["dec"]))
            except (KeyError, TypeError, ValueError):
                continue
            if d < d_near:
                near, d_near = r, d
        twin = near is not None and (str(m.get("source") or "") == "SIMBAD" or d_near <= KNOWN_TWIN_ARCSEC)
        out.append(near if twin else None)
    return out


def _sky_distances(radec):
    """dist(entry) -> the separation (arcsec) of the entry's position from every scan star, one numpy pass (the same
    formula as flag_variables); NaN for a star without a position."""
    arr = np.full((len(radec), 2), np.nan)
    for i, p in enumerate(radec):
        try:
            arr[i] = (float(p[0]), float(p[1]))
        except (TypeError, ValueError, IndexError):
            pass
    ra, dec = arr[:, 0], arr[:, 1]

    def dist(entry):
        vra, vdec = float(entry["ra"]), float(entry["dec"])
        d_ra = np.radians(((ra - vra + 180.0) % 360.0) - 180.0) * np.cos(np.radians((dec + vdec) / 2.0))
        return np.degrees(np.hypot(d_ra, np.radians(dec - vdec))) * 3600.0
    return dist


def known_match_radius(scale_arcsec: float, fwhm_px=None) -> float:
    """2.4.0 #147: how near (arcsec) a scan star must be to a known variable's position: 2.5 x the seeing (FWHM) when
    it is known, between 4" (older VSX positions are often a few arcsec off) and 8" (the old fixed radius), and never
    under 3 pixels."""
    scale = float(scale_arcsec)
    r = 8.0
    try:
        f = float(fwhm_px)
        if math.isfinite(f) and f > 0:
            r = min(8.0, max(4.0, 2.5 * f * scale))
    except (TypeError, ValueError):
        pass
    return float(max(r, 3.0 * scale))


def match_known_variables(radec, mags, known, tol_arcsec: float, scan_band: str = "V", skip=(), dist=None) -> dict:
    """2.4.0 #147: tie each scan star to a known variable by position within tol_arcsec AND by brightness
    (known_mag_check; mags None: position only; star indices in skip, e.g. saturated ones, whose magnitude is not
    real: position only).
    Fable R2 M2: every member of a merged entry is judged by its OWN position and its own brightness, never one
    member's position with another's brightness. A member without a magnitude is judged by its twin's (a SIMBAD
    entry, or one within KNOWN_TWIN_ARCSEC of a member that has one), else by position only (_member_judges).
    Fable R2 M1: a merged entry can hold two different variables (two VSX names inside the radius); each can take a
    star of its own. A second star goes to a VSX member only when its own position is nearer that star than every
    star the entry already has (so a duplicate VSX name never marks a second star, and a SIMBAD twin never does);
    the entry is then split, one entry per star ("split").
    A star takes the nearest member that fits; a member goes to its nearest fitting star only (Fable R1 m9); a star too
    bright or too faint for every entry near it keeps its own status.
    dist(entry) -> distance of the entry's position to every scan star (an array; NaN: not comparable); by default
    the sky separation from radec, in arcsec (the late field check passes its own, in pixels, with tol in pixels).
    Returns {"matches": [entry or None per scan star], "refused": {id(entry): {"entry", "star", "sep", "side",
    "text"}} (an entry that had a scan star within reach but was refused on brightness and matched no star), "split":
    {id(entry): [the entries it was split into]}}."""
    n = len(radec)
    mags = list(mags) if mags is not None else [None] * n
    skip = set(skip or ())
    star_mag = [None if (i in skip or i >= len(mags)) else mags[i] for i in range(n)]
    dist = dist or _sky_distances(radec)
    pairs, refused, member_d = [], {}, {}
    for ki, k in enumerate(known):
        members = k.get("members") or [k]
        judges = _member_judges(members)
        for mi, m in enumerate(members):
            try:
                d = np.asarray(dist(m), dtype=float)
            except (KeyError, TypeError, ValueError):
                continue
            member_d[(ki, mi)] = d
            for i in np.nonzero(d < tol_arcsec)[0]:   # NaN is never within reach
                i, di = int(i), float(d[i])
                ok, side, text = ((True, "", "") if judges[mi] is None
                                  else known_mag_check(star_mag[i], judges[mi], scan_band))
                if ok:
                    pairs.append((di, i, ki, mi))
                    continue
                old = refused.get(ki)
                if old is None or di < old["sep"]:
                    refused[ki] = {"entry": k, "star": i, "sep": di, "side": side, "text": text}
    stars_of: dict = {}   # ki -> {mi: star}
    taken = [False] * n
    # nearest pairs first, so each member goes to its nearest fitting star and each star to its nearest free member
    for _d, i, ki, mi in sorted(pairs, key=lambda p: (p[0], p[1], p[2], p[3])):
        got = stars_of.get(ki)
        if taken[i] or (got and mi in got):
            continue
        if got:
            members = known[ki].get("members") or [known[ki]]
            dm = member_d[(ki, mi)]
            if str(members[mi].get("source") or "") == "SIMBAD" or not all(dm[i] < dm[s] for s in got.values()):
                continue   # the same catalog star again (a twin, a duplicate name): not a second star
        taken[i] = True
        stars_of.setdefault(ki, {})[mi] = i
    matches, split = [None] * n, {}
    for ki, got in stars_of.items():
        k = known[ki]
        stars = sorted(set(got.values()))
        if len(stars) == 1:
            matches[stars[0]] = k
            continue
        members = k["members"]
        groups = {s: [] for s in stars}
        for mi, m in enumerate(members):
            if mi in got:
                groups[got[mi]].append(m)
                continue
            d = member_d.get((ki, mi))   # a member that took no star stays with the star nearest its position
            groups[min(stars, key=lambda s: d[s] if d is not None and math.isfinite(d[s]) else math.inf)].append(m)
        subs = []
        for s in stars:
            sub = merge_known_variables([dict(m) for m in groups[s]], 1.0, pos=lambda _m: (0.0, 0.0))[0]   # R3 9
            matches[s] = sub
            subs.append(sub)
        split[id(k)] = subs
    refused = {id(v["entry"]): v for ki, v in refused.items() if ki not in stars_of}
    return {"matches": matches, "refused": refused, "split": split}


def apply_known_split(entries: list, split: dict) -> list:
    """The entries with each split one (match_known_variables' "split") replaced by its parts, in place in the order."""
    out = []
    for k in entries or ():
        out.extend(split.get(id(k), [k]))
    return out


def known_refused_why(ref: dict, label: str, scan_mag, base_why: str = "", scan_band: str = "V") -> str:
    """2.4.0 #147: the Known variables window's words for a variable whose nearest scan star is another star:
    'not measured: S286, 5.4″ away, is a brighter star (V 15.80; this variable is r 18.80 at its brightest), so it
    was not taken for this one; the variable itself: …' (why the variable itself has no scan star, from base_why)."""
    try:
        mag = (f"{band_label(scan_band or 'V')} {float(scan_mag):.2f}; " if math.isfinite(float(scan_mag)) else "")
    except (TypeError, ValueError):
        mag = ""
    side = ref.get("side") or "different"
    text = (f"not measured: {label}, {ref['sep']:.1f}″ away, is a {side} star ({mag}this variable is "
            f"{ref.get('text') or 'of another brightness'}), so it was not taken for this one")
    rest = str(base_why or "")
    if rest.startswith("not measured: "):
        rest = rest[len("not measured: "):]
    elif rest == "not measured":
        rest = ""
    return text + (f"; the variable itself: {rest}" if rest else "")


def known_not_measured_why(xy, left_out, shape, edge: float, tol_px: float, cap_reached: bool, cap: int) -> str:
    """2.4.0 cleanup (F4 card 3, G): why a known variable in the frame has no scan star, in the words of the Known
    variables window. xy: its pixel position; left_out: [(x, y, "edge" / "crowded" / "excluded")] for the detected
    stars the scan did not measure; edge: the scan's edge margin (px); tol_px: how near a detected star must be."""
    x, y = float(xy[0]), float(xy[1])
    h, w = int(shape[0]), int(shape[1])
    near = None
    for lx, ly, why in left_out or ():
        d = math.hypot(lx - x, ly - y)
        if d <= tol_px and (near is None or d < near[0]):
            near = (d, why)
    if near is not None:
        return {"edge": f"not measured: too near the frame edge (within {edge:.0f} px, where its sky ring is cut)",
                "crowded": "not measured: left out as crowded (a neighbor's light reaches its aperture or sky ring; "
                           "untick 'Leave out crowded stars' to measure it)",
                "excluded": "not measured: left out by hand (Exclude)"}.get(near[1], "not measured")
    if not (edge <= x < w - edge and edge <= y < h - edge):
        return f"not measured: too near the frame edge (within {edge:.0f} px, where its sky ring is cut)"
    if cap_reached:
        return (f"not measured: fainter than the brightest {cap} stars the scan measured (raise Most stars to "
                "measure), or not detected")
    return "not measured: not detected on the reference frame (too faint, or merged with a brighter neighbor)"


def flag_variables(stars: list[dict], variables: list[dict], tol_arcsec: float = 6.0) -> int:
    """Mark catalog stars that sit on a known or suspected variable: star['variable'] = [matches]."""
    flagged = 0
    # 2.2.14 (item 5): one numpy pass per variable over all stars (a deeper Gaia list made the star x variable
    # loop in Python take seconds in a Milky Way field); the same separation formula as sky_separation_arcsec.
    have = [k for k, st in enumerate(stars) if st.get("ra") is not None and st.get("dec") is not None]
    ra = np.array([float(stars[k]["ra"]) for k in have], dtype=float)
    dec = np.array([float(stars[k]["dec"]) for k in have], dtype=float)
    near: dict[int, list] = {}
    for v in variables:
        try:
            vra, vdec = float(v["ra"]), float(v["dec"])
        except (KeyError, TypeError, ValueError):
            continue
        d_ra = np.radians(((ra - vra + 180.0) % 360.0) - 180.0) * np.cos(np.radians((dec + vdec) / 2.0))
        sep = np.degrees(np.hypot(d_ra, np.radians(dec - vdec))) * 3600.0
        for i in np.nonzero(sep <= tol_arcsec)[0]:
            near.setdefault(int(have[i]), []).append(v)
    for k, star in enumerate(stars):
        if star.get("ra") is None or star.get("dec") is None:
            continue
        hits = near.get(k, [])
        if hits:
            star["variable"] = hits
            flagged += 1
        else:
            star.pop("variable", None)
    return flagged


def variable_text(star: dict) -> str:
    """'SIMBAD LP? (long-period variable candidate); VSX ...' for a flagged star, '' otherwise."""
    parts = []
    for v in star.get("variable") or []:
        label = f"{v['source']}: {v['name']}"
        if v["source"] == "SIMBAD":
            label += f" {v['type']} ({v['desc']})"
        else:
            label += f" ({v['desc']})"
        parts.append(label)
    return "; ".join(parts)


# ---- Aperture suggestion (2.0) ------------------------------------------------------------

def suggest_apertures(fwhm: float) -> dict:
    """Aperture radius 1.8 x FWHM, sky ring starting at the largest of r + 3, 3.2 x FWHM and r + 1.5 x FWHM, and a sky
    ring with four times the aperture's area."""
    r = max(3.0, round(1.8 * fwhm, 1))
    sky_in = sky_inner_radius(r, fwhm)
    sky_out = float(math.ceil(math.sqrt(sky_in ** 2 + 4.0 * r ** 2)))
    return {"radius": r, "sky_in": sky_in, "sky_out": sky_out}


def donut_apertures(defocus: dict) -> dict | None:
    """2.2.19 (#30): apertures for a defocused (donut) field from field_defocus: r = the radius holding 95 % of the
    light, at least 1.5 x the donut's (quarter-maximum) radius, rounded up to 0.5 px; the sky ring outside the light
    (from r + 3 and 2.2 x the donut radius) with four times the aperture's area. "clip_below" = 1.5 x the donut
    radius: a smaller aperture clips the ring. The FWHM of a Gaussian fit means little on a donut (K2-29 b: 8.24 px).
    None when the field is not defocused."""
    if not defocus or not defocus.get("donut"):
        return None
    rq = float(defocus.get("radius") or float("nan"))
    r95 = float(defocus.get("r95") or float("nan"))
    if not math.isfinite(rq):
        return None
    clip = 1.5 * rq
    r = max(clip, r95 if math.isfinite(r95) else clip, 3.0)
    r = math.ceil(r * 2.0) / 2.0
    sky_in = float(math.ceil(max(r + 3.0, 2.2 * rq)))
    sky_out = float(math.ceil(math.sqrt(sky_in ** 2 + 4.0 * r ** 2)))
    return {"radius": r, "sky_in": sky_in, "sky_out": sky_out, "clip_below": round(clip, 1),
            "r95": r95, "donut_radius": rq}


def sky_inner_radius(r: float, fwhm: float) -> float:
    """2.2.16 (item 1): the sky ring starts at least 1.5 x FWHM outside the aperture (and r + 3, 3.2 x FWHM as before),
    so the star's wings stay out of the sky; the outer radius then keeps the ring's area (4 x the aperture's)."""
    return float(math.ceil(max(r + 3.0, 3.2 * fwhm, r + 1.5 * fwhm)))


def robust_sigma(values) -> float:
    v = np.asarray([x for x in values if x is not None and math.isfinite(x)], dtype=float)
    if v.size < 5:
        return float("nan")
    return float(1.4826 * np.median(np.abs(v - np.median(v))))


DEFAULT_MIN_PERIOD = 0.02   # 2.2.19 (#19): days; many HADS / SX Phe stars have periods of 0.03-0.05 d


def period_range_check(expected, lo: float, hi: float):
    """2.2.19 (#19): expected periods ([(label, days)], e.g. the VSX period and the "Mark periods") that lie outside
    the search range lo-hi. Returns (outside [(label, days)], suggested (lo, hi) that covers them, or None). The
    suggested minimum is DEFAULT_MIN_PERIOD (or 0.8 x a still shorter period), the maximum 1.25 x a longer one."""
    out = []
    for label, p in expected or ():
        try:
            p = float(p)
        except (TypeError, ValueError):
            continue
        if math.isfinite(p) and p > 0 and not (lo <= p <= hi):
            out.append((label, p))
    if not out:
        return [], None
    shortest = min(p for _l, p in out)
    longest = max(p for _l, p in out)
    new_lo = lo if shortest >= lo else min(DEFAULT_MIN_PERIOD, float(f"{0.8 * shortest:.2g}"))
    new_hi = hi if longest <= hi else float(f"{1.25 * longest:.2g}")
    return out, (new_lo, new_hi)


def _round_range(v: float, up: bool) -> float:
    """v to 2 significant figures, never rounded the wrong way (a widened range must still hold the period)."""
    r = float(f"{v:.2g}")
    if up and r < v:
        r = float(f"{v * 1.05:.2g}")
    if not up and r > v:
        r = float(f"{v * 0.95:.2g}")
    return r


def period_range_follow(lo: float, hi: float, known, span_days: float) -> dict:
    """2.4.0 fit-in F4 (#79 item 8c): the period search follows the known period. known: [(label, days)] (VSX, the
    series file, the saved times, the marked periods). A known period outside lo-hi, or so close to an end that the
    search would call it "at the edge" (lomb_scargle: >= 0.9 x max, <= 1.05 x min), widens the range to hold it
    with room (max 1.25 x the period, min 0.8 x). A period longer than half the data span cannot be tested by any
    range (a Mira's 332 d on 3 nights): the range is left alone for it and it comes back in "too_long".
    Returns {"lo", "hi", "widened": [(label, days)] that moved an end, "too_long": [(label, days)]}."""
    out = {"lo": float(lo), "hi": float(hi), "widened": [], "too_long": []}
    seen = set()
    for label, p in known or ():
        try:
            p = float(p)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(p) and p > 0) or (label, round(p, 9)) in seen:
            continue
        seen.add((label, round(p, 9)))
        if 1.05 * out["lo"] < p < 0.9 * out["hi"]:
            continue
        if not (span_days and math.isfinite(span_days) and p <= span_days / 2.0):
            if not (lo <= p <= hi):
                out["too_long"].append((label, p))
            continue
        if p >= 0.9 * out["hi"]:
            out["hi"] = max(out["hi"], _round_range(1.25 * p, up=True))
        if p <= 1.05 * out["lo"]:
            out["lo"] = min(out["lo"], _round_range(0.8 * p, up=False))
        out["widened"].append((label, p))
    return out


def period_range_note(old: tuple, new: tuple, widened) -> str:
    """The plain line for a search range that followed the known period (Period box row, Log line)."""
    what = ", ".join(f"{lab} {p:.5g} d" for lab, p in widened)
    return (f"searched {new[0]:g}–{new[1]:g} d: widened from {old[0]:g}–{old[1]:g} d to cover {what}")


def period_edge_text(ls: dict) -> str:
    """A plain note when the best period sits at the edge of the search range, or '' when it does not.
    2.4.0 fit-in F4 (8c): a known period (VSX, the series, the saved times) widens the range by itself, so this is
    left for a star with no known period; it says what to do and carries no mark."""
    if not ls or not ls.get("edge"):
        return ""
    if ls["edge"] == "max":
        return (f"The best period ({ls['period_days']:.4g} d) is at the long end of the search (max "
                f"{ls['max_period']:g} d), and no known period says where to look. It may be longer, or a slow "
                "trend and no period at all. To test it, raise the max period and press Refit period; longer "
                "periods need more nights.")
    return (f"The best period ({ls['period_days']:.4g} d) is at the short end of the search (min "
            f"{ls['min_period']:g} d), and no known period says where to look. It may be shorter. To test it, lower "
            "the min period and press Refit period (the frames must be closer together than half the period).")


def aperture_test_stats(mags_by_r: dict, ref_label: str, has_comp2: bool, boot: int = 400, seed: int = 1) -> dict:
    """Scatter of the reference star (check star, comp 2, or target) and the target against the comps, for each
    aperture, with standard errors and how often each aperture is lowest when the frames are resampled.

    mags_by_r: {radius: array (frames x 4) of instrumental mags for target, comp, comp 2, check}.
    The same frames are resampled for every aperture, so the comparison is paired."""
    radii = sorted(mags_by_r)
    if not radii:
        return {"rows": [], "boot": 0}
    n = min(len(mags_by_r[r]) for r in radii)

    def series(m):
        comps = m[:, 1] if (not has_comp2 or ref_label == "comp 2") else np.nanmean(m[:, 1:3], axis=1)
        # 2.4.0 fit-in F4 (m627): "steadiest spare (name)" is judged in the check star's place (column 3)
        judged = ref_label in ("check star", "field star") or ref_label.startswith("steadiest spare")
        other = m[:, 3] if judged else (m[:, 2] if ref_label == "comp 2" else m[:, 0])   # 2.2.19: field star
        return other - comps, m[:, 0] - comps

    ref = np.array([series(mags_by_r[r][:n])[0] for r in radii])
    tgt = np.array([series(mags_by_r[r][:n])[1] for r in radii])
    rng = np.random.default_rng(seed)
    ref_boot = np.full((boot, len(radii)), np.nan)
    tgt_boot = np.full((boot, len(radii)), np.nan)
    for b in range(boot):
        idx = rng.integers(0, n, n)
        for k in range(len(radii)):
            ref_boot[b, k] = robust_sigma(ref[k, idx])
            tgt_boot[b, k] = robust_sigma(tgt[k, idx])

    def wins(arr):
        ok = np.all(np.isfinite(arr), axis=1)
        if not ok.any():
            return np.zeros(arr.shape[1])
        lowest = np.argmin(arr[ok], axis=1)
        return np.bincount(lowest, minlength=arr.shape[1]) / ok.sum()

    ref_win, tgt_win = wins(ref_boot), wins(tgt_boot)
    rows = []
    for k, r in enumerate(radii):
        rows.append({"r": r, "n": int(np.isfinite(ref[k]).sum()),
                     "ref_sigma": robust_sigma(ref[k]), "ref_err": float(np.nanstd(ref_boot[:, k])),
                     "ref_win": float(ref_win[k]),
                     "target_sigma": robust_sigma(tgt[k]), "target_err": float(np.nanstd(tgt_boot[:, k])),
                     "target_win": float(tgt_win[k])})
    finite = [row for row in rows if math.isfinite(row["ref_sigma"])]
    tfinite = [row for row in rows if math.isfinite(row["target_sigma"])]
    return {"rows": rows, "boot": boot,
            "ref_best": max(finite, key=lambda row: row["ref_win"]) if finite else None,
            "target_best": max(tfinite, key=lambda row: row["target_win"]) if tfinite else None}


def pick_spare_comps(placed: list, avoid_xy: list, shape: tuple[int, int], radius: float, sky_outer: float,
                     mag_range: tuple[float, float], max_spares: int = 8,
                     reasons: dict | None = None, gaia_gate: bool = False) -> list[tuple[float, float, dict]]:
    """Labeled chart stars to measure as spare comps: a catalog magnitude in mag_range, inside
    the frame, well away from the target, comps, and check star, and with no catalog star
    brighter than 3 mag fainter within the sky annulus. Brightest first.
    reasons (2.2.2), when given, counts why stars in the magnitude range were turned away.
    gaia_gate (2.4.0 step 9c, John 4 Dec: on a new night, not a loaded series): a star the Gaia DR4 constancy gate
    puts out is never a spare (it could be offered later as a comp)."""
    h, w = shape
    edge = sky_outer + 6
    lo, hi = mag_range
    out = []

    def turned_away(why):
        if reasons is not None:
            reasons[why] = reasons.get(why, 0) + 1

    # 2.2.14 (items 1, 5): the crowding test for all stars at once (k-d tree); with a deeper Gaia list the per-star
    # loop over every placed star became slow.
    crowded_all = crowded_flags(np.array([(float(x), float(y)) for x, y, _st in placed], dtype=float).reshape(-1, 2),
                                np.array([_float_or_nan(st.get("mag")) for _x, _y, st in placed]),
                                sky_outer + radius, 3.0) if placed else np.zeros(0, dtype=bool)
    for k, (x, y, star) in enumerate(placed):
        mag = star.get("mag")
        if mag is None or not (lo <= mag <= hi):
            continue
        if star.get("variable"):
            turned_away("known variable")
            continue
        if gaia_gate and gaia_gate_tier(star) == "out":
            turned_away("varies in Gaia DR4")
            continue
        if (catalog_bv(star) or 0.0) > RED_LIMIT_BV:
            turned_away("very red")
            continue
        if not (edge <= x < w - edge and edge <= y < h - edge):
            turned_away("near the edge")
            continue
        if any(p is not None and math.hypot(x - p[0], y - p[1]) < 2 * sky_outer for p in avoid_xy):
            turned_away("too close to the target, comps or check")
            continue
        if crowded_all[k]:
            turned_away("crowded (a neighbor in the sky ring)")
            continue
        out.append((x, y, star))
    out.sort(key=lambda item: item[2]["mag"])
    return out[:max_spares]


def aavso_report(
    observations: list[Obs],
    observer: str,
    star_id: str,
    comp,
    check: Star | None,
    chart: str,
    software: str = "Shiloh Hill Observatory - Photometry (SHOBS-P)",
    notes: str = "OSC reduced; not transformed",
    filt: str = "CV",
    scint: dict | None = None,
    night_notes: dict | None = None,
    night_comps: dict | None = None,
) -> str:
    """AAVSO Extended File Format, comma delimited, DATE=JD.

    night_notes (2.3.6 run-through item 6): extra NOTES text for the rows of one night only, e.g. the last run's
    findings note, which must not ride on the other nights of a whole-series report.

    comp is one Star or a list of Stars. Two or more comps are reported as an ensemble
    (CNAME=ENSEMBLE, CMAG=na), which AAVSO requires to carry a check star.
    CMAG is the comp's instrumental magnitude (one comp). KMAG is the check star's instrumental magnitude with one
    comp and its calculated magnitude with an ensemble, as AAVSO's format page asks (Fable P3-4).
    night_comps (Fable P3-6): {night: [names of the comps that night stood on]}; a night with fewer comps than the
    series' set is reported with its own (ENSEMBLE / 'ens …' or, left with one, that comp and its CMAG).
    CNAME / KNAME are cut to AAVSO's 20 characters identifiably (aavso_star_field); a name that was cut is given in
    full in NOTES (Fable P3-5). MERR is 'na' when a point has no error (Fable P3-14).
    """
    comps = list(comp) if isinstance(comp, (list, tuple)) else [comp]
    lines = [
        "#TYPE=Extended",
        f"#OBSCODE={observer.strip() or 'na'}",
        f"#SOFTWARE={software}",
        "#DELIM=,",
        "#DATE=JD",
        "#OBSTYPE=CCD",
        created_line(),
        "#NAME,DATE,MAG,MERR,FILT,TRANS,MTYPE,CNAME,CMAG,KNAME,KMAG,AMASS,GROUP,CHART,NOTES",
    ]
    chart_field = _field(chart, 20)
    all_names = [c.name for c in comps]
    kname_full = _field(check.name) if check is not None else "na"
    kname = aavso_star_field(check.name) if check is not None else "na"
    star = _field(star_id)
    base_notes = (notes or "").replace(",", ";").replace("|", ";").strip()

    def night_set(night):
        use = (night_comps or {}).get(night) if night_comps else None
        names = [n for n in all_names if n in use] + [n for n in use if n not in all_names] if use else all_names
        return names or all_names

    def set_words(names):
        """(cname, ensemble, notes text) for one comp set."""
        ens = len(names) > 1
        cname_full = _field(names[0]) if names else "na"
        cname = "ENSEMBLE" if ens else aavso_star_field(names[0] if names else "")
        parts = []
        if ens:
            # 2.4.0 fit-in F4 (nit, 15 Nov): each name in full in the notes
            parts.append("ens " + " ".join(_field(n) for n in names))
        elif cname != cname_full:
            parts.append(f"comp {cname_full}")   # Fable P3-5: the full name of a cut CNAME
        return cname, ens, "; ".join(parts)

    for obs in observations:
        if not math.isfinite(obs.mag):
            continue
        cname, ensemble, set_note = set_words(night_set(obs.night))
        merr = point_err(obs, scint)
        merr_text = f"{merr:.3f}" if math.isfinite(merr) else "na"   # Fable P3-14: 'na', never a perfect 0.000
        if ensemble:
            # Fable P3-4: an ensemble's KMAG is the check star's calculated magnitude
            cs = getattr(obs, "check_std", None)
            kmag = cs if (check is not None and cs is not None and math.isfinite(cs)) else None
        else:
            kmag = obs.kmag if (check is not None and obs.kmag is not None and math.isfinite(obs.kmag)) else None
        am = f"{obs.airmass:.4f}" if obs.airmass is not None and math.isfinite(obs.airmass) else "na"
        cmag = "na" if ensemble or not math.isfinite(obs.cmag) else f"{obs.cmag:.3f}"
        note = base_notes
        if set_note:
            note = (note + "; " if note else "") + set_note
        if kmag is not None and kname != kname_full:
            note = (note + "; " if note else "") + f"check {kname_full}"   # Fable P3-5
        extra = (night_notes or {}).get(obs.night) if obs.night else None
        if extra:
            extra = extra.replace(",", ";").replace("|", ";").strip()
            note = (note + "; " if note else "") + extra
        if obs.night:
            note = (note + "; " if note else "") + f"night {obs.night}"
        if obs.flag:
            note = (note + "; " if note else "") + obs.flag
        lines.append(
            ",".join(
                [
                    star,
                    f"{obs.jd:.5f}",
                    f"{obs.mag:.3f}",
                    merr_text,
                    obs.filt or filt,
                    "NO",
                    "STD",
                    cname,
                    cmag,
                    kname if kmag is not None else "na",
                    f"{kmag:.3f}" if kmag is not None else "na",
                    am,
                    "na",
                    chart_field,
                    note or "na",
                ]
            )
        )
    return "\n".join(lines) + "\n"


def _pos_fields(obs: Obs) -> list[str]:
    """target, comp 1, comp 2, check pixel positions (binned, debayered frame) for the CSV."""
    def xy(p):
        try:
            return [f"{float(p[0]):.1f}", f"{float(p[1]):.1f}"]
        except (TypeError, ValueError, IndexError):
            return ["", ""]
    pos = obs.pos or {}
    comps = list(pos.get("c") or [])
    return (xy(pos.get("t")) + xy(comps[0] if len(comps) > 0 else None)
            + xy(comps[1] if len(comps) > 1 else None) + xy(pos.get("k")))


def _extra_comp_pos_fields(obs: Obs, n_comps: int) -> list[str]:
    """2.2.14 (item 9): pixel positions of comps 3..n_comps, appended after the older columns so a reader that
    looks columns up by name (or by their old place) still works."""
    out = []
    comps = list((obs.pos or {}).get("c") or [])
    for k in range(2, n_comps):
        p = comps[k] if k < len(comps) else None
        try:
            out += [f"{float(p[0]):.1f}", f"{float(p[1]):.1f}"]
        except (TypeError, ValueError, IndexError):
            out += ["", ""]
    return out


def segment_words(observations: list[Obs]) -> list[str]:
    """2.2.2: the segment column in words: "before flip" / "after flip" on a night with a meridian flip,
    "no flip" on a night without one (the stored value stays "" or "flip").
    2.4.0 step 8 (#66): on a night with a re-center the words go on with " / before re-center", " / after
    re-center" or " / after re-center 2" (the second one); other nights read as before. The words name the segment:
    frames that came back to an earlier pointing rejoin its segment (review M1) and read as that segment does."""
    flipped = {o.night for o in observations if o.segment == "flip"}
    jumped = {o.night for o in observations if getattr(o, "jump", 0)}
    out = []
    for o in observations:
        words = "after flip" if o.segment == "flip" else ("before flip" if o.night in flipped else "no flip")
        if o.night in jumped:
            n = int(getattr(o, "jump", 0) or 0)
            words += " / " + ("before re-center" if n == 0 else "after re-center" + (f" {n}" if n > 1 else ""))
        out.append(words)
    return out


CURVE_CSV_IN_FIT_LINE = (
    "# in_fit: the transit fit shown when this file was saved: yes = fitted; trimmed = in a trimmed span (Trim, Trim "
    "high airmass); outlier = left out as a single-point outlier; no = a frame of that night the fit did not use "
    "(flagged, trimmed on the light curve, or without airmass); blank = not part of a transit fit. The fit's own points "
    "are in the fit CSV saved with it from the Transit fit page (..._transit_fit.csv, with the same number as this "
    "file when numbered).")
CURVE_CSV_IN_FIT_BLANK = ("# in_fit: blank (no transit fit of these frames, as now measured, was shown when this file "
                          "was saved).")   # Fable N10, r2


def curve_csv_comp_lines(observations: list[Obs], comp_names: list[str] | None = None) -> list[str]:
    """2.4.0 (#140): comment lines naming the stars in the comp1_x, comp2_x, ... columns (each night's own order, from
    its points; comp_names = the series' comp layout, for points saved before 2.4.0) and saying that the comps_in_use
    column names the comps that made each point."""
    layouts: dict = {}
    for o in observations:
        names = tuple(getattr(o, "comp_names", None) or comp_names or ())
        layouts.setdefault(names, [])
        if o.night not in layouts[names]:
            layouts[names].append(o.night)

    def said(names):
        return ", ".join(f"comp{k + 1} = {str(n).replace(',', ';')}" for k, n in enumerate(names))
    lines = []
    known = [(names, nights) for names, nights in layouts.items() if names]
    if len(known) == 1 and len(layouts) == 1:
        lines.append(f"# comp columns (comp1_x, comp1_y, ...): {said(known[0][0])}.")
    else:
        for names, nights in known:
            lines.append(f"# comp columns, night{'s' if len(nights) != 1 else ''} {' '.join(str(n) for n in nights)}: "
                         f"{said(names)}.")
    lines.append("# comps_in_use: the comps whose mean made each point (after Comparison stars in use, the night's set); "
                 "blank = not recorded (a point measured before SHOBS-P 2.4.0 and never re-derived) or no comp (flag nocomp); a frame with no "
                 "magnitude of its own (noflux) still names the comps it was measured with.")
    return lines


def write_curve_csv(path: str, observations: list[Obs], notes: dict | None = None, scint: dict | None = None,
                    fit_status: dict | None = None, comp_names: list[str] | None = None) -> None:
    """Every measured frame, one row each. 2.4.0 (#122): a last column in_fit, from fit_status ({"night",
    "status": {frame path: word}}, TransitPage.frame_fit_status): that night's frames get their word, every other
    row is blank; no fit_status = the column is blank throughout. A comment line under the Created line says what
    the words mean."""
    corrected = apply_night_zero_point(observations) if observations else []
    n_comps = max([len((o.pos or {}).get("c") or []) for o in observations] + [2])   # 2.2.14 (item 9)
    fs_night = str((fit_status or {}).get("night") or "")
    fs = (fit_status or {}).get("status") or {}

    def in_fit(obs):
        if not fs or obs.night != fs_night:
            return ""
        return fs.get(obs.path, "no")
    with AsciiWriter(path) as fh:
        fh.write(created_line() + "\n")
        fh.write((CURVE_CSV_IN_FIT_LINE if fs else CURVE_CSV_IN_FIT_BLANK) + "\n")
        for line in curve_csv_comp_lines(observations, comp_names):   # 2.4.0 (#140)
            fh.write(line + "\n")
        fh.write(
            "jd,mag,merr,filter,zero_pointed_mag,comp_inst_mag,check_inst_mag,check_reduced_mag,"
            "airmass,exptime,fwhm_px,peak,raw_peak,sky,flag,night,segment,segment_normalized_mag,"
            "b_minus_v,v_minus_r,b_minus_v_diff,v_minus_r_diff,color_calibration,"
            "target_x,target_y,comp1_x,comp1_y,comp2_x,comp2_y,check_x,check_y,night_note,file,scint_mag,err_total"
            # 2.2.14 (item 9): every comp's position, comps 3 and up appended at the end (old columns keep their place).
            + "".join(f",comp{k + 1}_x,comp{k + 1}_y" for k in range(2, n_comps))
            + ",frame"   # 2.2.17 (item 6): the frame's own number from its file name (as on the Blink page), last
            + ",in_fit"   # 2.4.0 (#122): after frame, so the older columns keep their place
            + ",comps_in_use"   # 2.4.0 (#140): last, for the same reason
            + "\n"
        )
        by_night, night_labels, dir_ok = {}, {}, {}
        for obs in observations:
            by_night.setdefault(obs.night, []).append(obs.path)

        def frame_of(obs):
            # The folder's labels; a night whose folder is gone gets frame_labels of its files once (not per point).
            folder = os.path.dirname(obs.path)
            if folder not in dir_ok:   # one directory scan per folder for the whole CSV
                dir_ok[folder] = _folder_frame_labels(folder) if os.path.isdir(folder) else None
            for labels in (dir_ok[folder] or ()):
                if obs.path in labels:
                    return labels[obs.path]
            if obs.night not in night_labels:
                night_labels[obs.night] = frame_labels(by_night[obs.night])
            return frame_label(obs.path, night_labels[obs.night])
        normalized = normalize_segments(observations) if observations else []
        seg_words = segment_words(observations)
        for k, (obs, zp, nm) in enumerate(zip(observations, corrected, normalized)):
            def num(value, fmt="{:.4f}"):
                return "" if value is None or not math.isfinite(value) else fmt.format(value)

            fh.write(
                ",".join([
                    f"{obs.jd:.6f}",
                    num(obs.mag),
                    num(obs.merr),
                    obs.filt,
                    num(zp),
                    num(obs.cmag),
                    num(obs.kmag),
                    num(obs.check_std),
                    num(obs.airmass),
                    f"{obs.exptime:.3f}",
                    num(obs.fwhm, "{:.2f}"),
                    num(obs.peak, "{:.0f}"),
                    num(obs.raw_peak, "{:.0f}"),
                    num(obs.sky, "{:.1f}"),
                    obs.flag.replace(",", " "),
                    obs.night,
                    seg_words[k],
                    num(nm),
                    num(obs.bv),
                    num(obs.vr),
                    num(obs.bv_diff),
                    num(obs.vr_diff),
                    obs.color_cal,
                    *_pos_fields(obs),
                    ((notes or {}).get(obs.night, "") or "").replace(",", ";"),
                    os.path.basename(obs.path).replace(",", "_"),
                    num(scint_mag(obs, scint)),
                    num(point_err(obs, scint)),
                    *_extra_comp_pos_fields(obs, n_comps),
                    frame_of(obs).replace(",", "_"),
                    in_fit(obs),
                    " + ".join(str(n).replace(",", ";") for n in (getattr(obs, "comps_in_use", None) or [])),
                ])
                + "\n"
            )


def obs_to_dict(obs: Obs) -> dict:
    out = _obs_to_dict(obs)
    if getattr(obs, "comp_drop", None):
        out["comp_drop"] = {str(k): str(v) for k, v in obs.comp_drop.items()}   # 2.3.0 (#50)
    if getattr(obs, "check_lost", ""):
        out["check_lost"] = str(obs.check_lost)
    if getattr(obs, "comp_names", None):
        out["comp_names"] = [str(n) for n in obs.comp_names]   # 2.4.0 (#140)
    if getattr(obs, "comps_in_use", None):   # Fable P240-11: also on a pre-2.4.0 point after Use comps…
        out["comps_in_use"] = [str(n) for n in obs.comps_in_use]
    ring = float(getattr(obs, "ring_on", float("nan")))
    if math.isfinite(ring):
        out["ring_on"] = round(ring, 4)   # 2.4.0 (#146)
    return out


def _obs_to_dict(obs: Obs) -> dict:
    return {
        "jd": obs.jd,
        "mag": obs.mag,
        "merr": obs.merr,
        "cmag": obs.cmag,
        "kmag": obs.kmag,
        "airmass": obs.airmass,
        "path": obs.path,
        "exptime": obs.exptime,
        "flux_var": obs.flux_var,
        "flux_comp": obs.flux_comp,
        "night": obs.night,
        "filt": obs.filt,
        "fwhm": obs.fwhm,
        "elong": obs.elong,
        "peak": obs.peak,
        "sky": obs.sky,
        "shift": obs.shift,
        "saturated": obs.saturated,
        "drifted": obs.drifted,
        "check_std": obs.check_std,
        "flag": obs.flag,
        "segment": obs.segment,
        "jump": int(getattr(obs, "jump", 0) or 0),   # 2.4.0 step 8 (#66)
        "raw_peak": obs.raw_peak,
        "bv": obs.bv,
        "vr": obs.vr,
        "bv_diff": obs.bv_diff,
        "vr_diff": obs.vr_diff,
        "comp_insts": list(obs.comp_insts),
        "color_cal": obs.color_cal,
        "target_inst": obs.target_inst,
        "comp_cat": obs.comp_cat,
        "spare_insts": dict(obs.spare_insts),
        "watch_insts": dict(obs.watch_insts),
        "pos": obs.pos,
        "target_var": obs.target_var,
        "comp_vars": list(obs.comp_vars),
        "n_comps": int(obs.n_comps or 0),
        "e_model": int(obs.e_model or 0),   # 2.2.17 (item 8)
        "raw_peaks": {str(k): (float(v) if v is not None and math.isfinite(float(v)) else None)
                      for k, v in (obs.raw_peaks or {}).items()},   # 2.2.19 (#16)
    }


def _int_or_zero(v) -> int:
    try:
        return max(int(v), 0)
    except (TypeError, ValueError):
        return 0


def obs_from_dict(raw: dict) -> Obs:
    return Obs(
        jd=float(raw["jd"]),
        # 2.4.0 (Fable P1c, seen in passing): a missing value written as null (a strict JSON writer) reads as NaN too
        mag=_float_or_nan(raw["mag"]),
        merr=_float_or_nan(raw["merr"]),
        cmag=_float_or_nan(raw["cmag"]),
        kmag=None if raw.get("kmag") is None else float(raw["kmag"]),
        airmass=None if raw.get("airmass") is None else float(raw["airmass"]),
        path=str(raw.get("path", "")),
        exptime=float(raw.get("exptime", 1.0)),
        flux_var=_float_or_nan(raw.get("flux_var", 0.0)),
        flux_comp=_float_or_nan(raw.get("flux_comp", 0.0)),
        night=str(raw.get("night", "")),
        filt=str(raw.get("filt", "CV")),
        fwhm=_float_or_nan(raw.get("fwhm")),
        elong=_float_or_nan(raw.get("elong")),
        peak=_float_or_nan(raw.get("peak")),
        sky=_float_or_nan(raw.get("sky")),
        shift=_float_or_nan(raw.get("shift", 0)),
        saturated=bool(raw.get("saturated", False)),
        drifted=bool(raw.get("drifted", False)),
        check_std=None if raw.get("check_std") is None else float(raw["check_std"]),
        flag=str(raw.get("flag", "")),
        segment=str(raw.get("segment", "")),
        jump=_int_or_zero(raw.get("jump")),   # 2.4.0 step 8 (#66): missing = saved before 2.4.0 (no re-centers)
        raw_peak=float(raw.get("raw_peak", float("nan")) if raw.get("raw_peak") is not None else float("nan")),
        bv=_float_or_nan(raw.get("bv")),
        vr=_float_or_nan(raw.get("vr")),
        bv_diff=_float_or_nan(raw.get("bv_diff")),
        vr_diff=_float_or_nan(raw.get("vr_diff")),
        comp_insts=[_float_or_nan(v) for v in (raw.get("comp_insts") or [])],
        color_cal=str(raw.get("color_cal") or ""),
        target_inst=_float_or_nan(raw.get("target_inst")),
        comp_cat=_float_or_nan(raw.get("comp_cat")),
        spare_insts={str(k): _float_or_nan(v) for k, v in (raw.get("spare_insts") or {}).items()},
        watch_insts={str(k): _float_or_nan(v) for k, v in (raw.get("watch_insts") or {}).items()},
        pos=dict(raw.get("pos") or {}),
        target_var=_float_or_nan(raw.get("target_var")),
        comp_vars=[_float_or_nan(v) for v in (raw.get("comp_vars") or [])],
        n_comps=int(raw.get("n_comps") or 0),
        e_model=int(raw.get("e_model") or 0),   # 2.2.17 (item 8): missing = before 2.2.17
        raw_peaks={str(k): _float_or_nan(v) for k, v in (raw.get("raw_peaks") or {}).items()},   # 2.2.19 (#16)
        comp_drop={str(k): str(v) for k, v in (raw.get("comp_drop") or {}).items()},   # 2.3.0 (#50)
        check_lost=str(raw.get("check_lost") or ""),
        comp_names=[str(n) for n in (raw.get("comp_names") or [])],   # 2.4.0 (#140)
        comps_in_use=[str(n) for n in (raw.get("comps_in_use") or [])],
        ring_on=_float_or_nan(raw.get("ring_on")),   # 2.4.0 (#146): missing = not recorded
    )


def _float_or_nan(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


BETA_SERIES_KEY = "shobs_p_beta"
BETA_SERIES_NOTE = ("Made by a SHOBS-P beta copy: not for submission. Only a beta opens this file; measure the nights "
                    "again in a released SHOBS-P to report them.")


def is_beta_series_file(path: str) -> bool:
    """Beta review M1: True when the file is a series written by a beta copy (its points are under beta keys)."""
    try:
        with open(path, encoding="utf-8") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    return f'"{BETA_SERIES_KEY}"' in head


# Fable review D5 / W-9: the series file names its format, so another SHOBS app (SCHED's comps, DATA's catalogue, a
# fifth app) can tell a series from any other JSON, and a file from a NEWER SHOBS-P is left alone with a plain sentence.
# A file with no "format" key is an older series (format version 1).
SERIES_FORMAT = "shobs-p-series"
SERIES_FORMAT_VERSION = 1


def series_format_problem(payload) -> str:
    """'' when this SHOBS-P reads the payload's format; else the sentence to show (the file is left as it is)."""
    if not isinstance(payload, dict):
        return "it is not a SHOBS-P series file"
    fmt = payload.get("format")
    if fmt is not None and fmt != SERIES_FORMAT:
        return f"it is not a SHOBS-P series file (it is a {fmt!r} file)"
    ver = payload.get("version", 1)
    if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
        # independent review R3-19: "2", 2.0, true or 0 is not a version SHOBS-P wrote
        return f"its series format ({ver!r}) is not one SHOBS-P writes. The file was left as it is."
    if ver > SERIES_FORMAT_VERSION:
        return (f"it is series format {ver}; this SHOBS-P reads up to format {SERIES_FORMAT_VERSION} "
                "(a newer SHOBS-P wrote it: update this one). The file was left as it is.")
    return ""


def save_series(path: str, meta: dict, observations: list[Obs]) -> None:
    points = [obs_to_dict(obs) for obs in observations]
    if BETA_SERIES:
        # Beta review M1: a beta series keeps its meta and points under beta keys, with empty release keys, so the
        # 2.3.6 release (which has no version check) finds no points and no comps in it, and a later release refuses
        # it (load_series). The beta key is written first, so is_beta_series_file finds it in the first bytes.
        # Re-review S1: the one release "point" has a text time, so 2.3.6 (float(raw["jd"])) says "Could not read"
        # and opens nothing, instead of opening an empty series and later saving over this file.
        payload = {BETA_SERIES_KEY: BETA_SERIES_NOTE, "format": SERIES_FORMAT, "version": SERIES_FORMAT_VERSION, "meta": {},
                   "observations": [{"jd": "BETA series: open it with the SHOBS-P beta, not a release"}],
                   "beta_meta": meta, "beta_observations": points}
    else:
        payload = {
            "format": SERIES_FORMAT,
            "version": SERIES_FORMAT_VERSION,
            "meta": meta,
            "observations": points,
        }
    tmp = path + ".tmp"
    # 9b regression (John 2 Dec, a 1.4 s pause saving a 7,000-point series to W:): the text is made in memory and
    # written in one go (json.dump wrote it in thousands of small pieces, each a trip to the drive)
    text = json.dumps(payload, indent=2)
    with open(tmp, "w", encoding="utf-8", buffering=1 << 22) as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_series(path: str) -> tuple[dict, list[Obs]]:
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    why = series_format_problem(payload)
    if why:
        raise ValueError(why[0].upper() + why[1:])
    if isinstance(payload, dict) and BETA_SERIES_KEY in payload:
        if not BETA_SERIES:
            raise ValueError(BETA_SERIES_NOTE)
        payload = {"meta": payload.get("beta_meta") or {}, "observations": payload.get("beta_observations") or []}
    observations = [obs_from_dict(raw) for raw in payload.get("observations", [])]
    observations.sort(key=lambda obs: obs.jd)
    return payload.get("meta", {}), observations


def night_key_jd(jd: float, lon_east_deg: float = 0.0) -> int:
    """2.4.0 (Fable review P1-3): the number in a night's series key ("JD2461319"). The observing night runs from local
    noon to local noon (site longitude, east positive; 0 = UTC); its number is the JD day that holds 18:00 local on
    its evening. That equals the old JD-day key whenever no 12:00 UT falls between 18:00 local and the night's first
    frame (every evening start in the Americas and Europe; in Asia and Australasia, starts before 12:00 UT)."""
    shift = float(lon_east_deg or 0.0) / 360.0
    local_day = math.floor(float(jd) + shift)
    return int(math.floor(local_day + 0.25 - shift))


def same_instrument(a: str, b: str) -> bool:
    """2.4.0 (#159): two '<TELESCOP> / <INSTRUME>' texts name one setup (case and spacing aside). An LCO name with its
    site and the same name as LCO writes it (a night stored before #158) are one setup too; two sites never are."""
    def word(t):
        return " ".join(str(t or "").lower().split())
    a, b = word(a), word(b)
    if a == b:
        return True
    bare_a, bare_b = word(lco_header.bare_name(a)), word(lco_header.bare_name(b))
    return bare_a == bare_b and (a == bare_a or b == bare_b)


def free_night_key(night: str, taken) -> str:
    """2.4.0 (#159): the night's key with the first free letter (JD2461395 -> JD2461395b)."""
    base = str(night)[:9]
    letters = "bcdefghijklmnopqrstuvwxyz"
    free = next((base + c for c in letters if base + c not in taken), None)
    return free or next(base + c + d for c in letters for d in letters if base + c + d not in taken)


NIGHT_META = ("night_binning", "color_cal", "night_notes", "reports_saved", "reports_sent")


def separate_telescope_nights(obs: list, meta: dict, have_setup: dict, have_nights: dict) -> dict:
    """2.4.0 (#159): another series file's nights about to be added. A night whose key the open series already uses
    for ANOTHER telescope or camera (both say which) gets a free key, in the points and in the file's per-night
    records, so the two are not merged into one night. have_nights: {the open series' night: its first JD}. Returns
    {old key: new key}."""
    def inst(info):
        return str(info.get("instrument") or "").strip() if isinstance(info, dict) else ""
    theirs = meta.get("night_binning") or {}
    names = {o.night for o in obs}
    first = {}
    for o in obs:
        if o.jd is not None and math.isfinite(o.jd):
            first[o.night] = min(first.get(o.night, o.jd), o.jd)

    def one_evening(theirs_night, open_night):
        # two evenings can share a key's number (an older series, chapter 10): only runs hours apart are one evening
        a, b = first.get(theirs_night), have_nights.get(open_night)
        return a is not None and b is not None and abs(a - b) < 0.5
    have = {str(n): inst((have_setup or {}).get(n)) for n in have_nights}
    taken, renamed = set(have) | names, {}
    for night in sorted(names):
        mine, base = inst(theirs.get(night)), str(night)[:9]
        if not mine:
            continue
        evening = [n for n in sorted(have) if n[:9] == base]
        # the same telescope's evening may already be here under another letter: that one is its night
        ours = [n for n in evening if have[n] and same_instrument(have[n], mine)]
        if night in ours:
            continue
        same = next((n for n in ours if one_evening(night, n)), None)
        if same is not None:
            new = same
        elif night in have and have[night]:
            new = free_night_key(night, taken)
        else:
            continue
        if new != night:
            renamed[night] = new
            taken.add(new)
    if renamed:
        for o in obs:
            o.night = renamed.get(o.night, o.night)
        for key in NIGHT_META:
            if isinstance(meta.get(key), dict):
                meta[key] = {renamed.get(n, n): v for n, v in meta[key].items()}
        if meta.get("legacy_mixed_nights"):
            meta["legacy_mixed_nights"] = [renamed.get(n, n) for n in meta["legacy_mixed_nights"]]
    return renamed


def merge_nights(existing: list[Obs], new_points: list[Obs]) -> list[Obs]:
    """Append a night, dropping a point already stored at the same JD."""
    kept = list(existing)
    seen = {round(obs.jd, 6) for obs in kept}
    for obs in new_points:
        key = round(obs.jd, 6)
        if key in seen:
            continue
        kept.append(obs)
        seen.add(key)
    kept.sort(key=lambda obs: obs.jd)
    return kept


DEMO_PERIOD_DAYS = 0.12


def write_demo_set(folder: str, n_lights: int = 40) -> dict:
    """Tiny synthetic OSC night: bias, dark, flat, and an RGGB light series with one variable.

    Raw star positions are (70, 90) variable, (140, 100) comparison, (110, 150) check.
    After a superpixel debayer they sit near (35, 45), (70, 50), (55, 75).
    """
    if fits is None:
        raise need_astropy("writing the sample frames")
    rng = np.random.default_rng(7)
    h, w = 180, 220
    bias_level = 100.0
    dark_rate = 0.2  # ADU per second
    light_exp = 30.0
    yy, xx = np.mgrid[0:h, 0:w]
    vignette = 1 - 0.25 * (((xx - w / 2) / w) ** 2 + ((yy - h / 2) / h) ** 2) * 4
    response = np.ones((h, w), dtype=np.float32)
    response[0::2, 0::2] = 0.8   # R
    response[1::2, 1::2] = 0.6   # B
    throughput = (vignette * response).astype(np.float32)

    def save(path, data, header=None):
        fits.PrimaryHDU(np.clip(data, 0, 65535).astype(np.uint16), header=header).writeto(path, overwrite=True)
        forget_header(path)   # 2.4.0: the header cache reads it again

    dirs = {}
    for kind in ("bias", "dark", "flat", "lights"):
        dirs[kind] = os.path.join(folder, kind)
        os.makedirs(dirs[kind], exist_ok=True)
    for i in range(5):
        hdr = fits.Header()
        hdr["EXPTIME"] = 0.0
        save(os.path.join(dirs["bias"], f"bias_{i:02d}.fits"), rng.normal(bias_level, 3, (h, w)), hdr)
    for i in range(5):
        hdr = fits.Header()
        hdr["EXPTIME"] = light_exp
        save(os.path.join(dirs["dark"], f"dark_{i:02d}.fits"), rng.normal(bias_level + dark_rate * light_exp, 3.2, (h, w)), hdr)
    for i in range(5):
        hdr = fits.Header()
        hdr["EXPTIME"] = 2.0
        hdr["BAYERPAT"] = "RGGB"
        signal = 22000 * throughput
        save(os.path.join(dirs["flat"], f"flat_{i:02d}.fits"), bias_level + dark_rate * 2 + rng.normal(signal, np.sqrt(signal)), hdr)

    t0 = datetime_to_jd(datetime(2026, 10, 2, 0, 30, 0, tzinfo=timezone.utc))
    for i in range(n_lights):
        jd_mid = t0 + i * 0.00625
        phase = ((jd_mid - t0) % DEMO_PERIOD_DAYS) / DEMO_PERIOD_DAYS
        delta_mag = 0.35 * math.cos(2 * math.pi * phase)
        sky = np.full((h, w), 300.0)
        stars = np.zeros((h, w))
        for sx, sy, flux in ((70, 90, 60000 * 10 ** (-0.4 * delta_mag)), (140, 100, 90000), (110, 150, 45000)):
            sigma = 1.6
            stars += flux / (2 * math.pi * sigma ** 2) * np.exp(-((xx - sx) ** 2 + (yy - sy) ** 2) / (2 * sigma ** 2))
        electrons = (sky + stars) * throughput
        img = bias_level + dark_rate * light_exp + rng.normal(electrons, np.sqrt(np.maximum(electrons, 1))) + rng.normal(0, 3, (h, w))
        hdr = fits.Header()
        hdr["EXPTIME"] = light_exp
        hdr["BAYERPAT"] = "RGGB"
        hdr["DATE-OBS"] = Time(jd_mid - light_exp / 2 / 86400.0, format="jd", scale="utc").isot
        hdr["RA_HRS"] = 0.75
        hdr["DEC"] = 40.0
        save(os.path.join(dirs["lights"], f"light_{i:03d}.fits"), img, hdr)
    return {
        "bias": dirs["bias"],
        "dark": dirs["dark"],
        "flat": dirs["flat"],
        "lights": dirs["lights"],
        "target_xy": (35.0, 45.0),
        "comp_xy": (70.0, 50.0),
        "check_xy": (55.0, 75.0),
        "period_days": DEMO_PERIOD_DAYS,
    }


# ---- Pre-calibrated frames ------------------------------------------------------------

def precalibration_signs(path: str, header: dict) -> list[str]:
    """Reasons to think a light frame has already been calibrated by other software."""
    import re

    reasons = []
    name = os.path.basename(path)
    if re.search(r"(^|[_\-. ])(cal|calibrated)([_\-. ]|$)", name, flags=re.IGNORECASE):
        reasons.append(f"file name '{name}' marks it as calibrated")
    elif re.search(r"_c(_[a-z]+)?\.xisf$", name):
        reasons.append(f"file name '{name}' ends in _c, PixInsight's mark for a calibrated frame")
    try:
        bitpix = int(header.get("BITPIX", 16))
    except (TypeError, ValueError):
        bitpix = 16
    if bitpix < 0:
        reasons.append("pixel data is floating point (a camera writes whole numbers)")
    for key in ("CALSTAT", "BIASSUB", "DARKSUB", "FLATCOR", "CALIBRAT"):
        if header.get(key) not in (None, "", False):
            reasons.append(f"header has {key} = {header.get(key)}")
    history = " ".join(str(header.get(k, "")) for k in ("HISTORY", "COMMENT")).lower()
    if "imagecalibration" in history or "calibrat" in history:
        reasons.append("header history mentions calibration")
    return reasons


# ---- Transparency ("cloud") flag ------------------------------------------------------

HAZE_FLAG = "haze"   # 2.2.14 (item 18): the flag word for transmission loss (dew/haze), shown in words in the app
# 2.4.0 nit (John 12 Dec, 2: SZ Lyn 11Dec26, P's three 'cloud' frames were DATA's three worst star shapes, elongation
# 1.9/1.6/1.6, no light lost): a light-loss frame whose stars are smeared (tracking, wind) is flagged 'smeared', not
# 'cloud': light spread out of the aperture, not taken by cloud. Left out the same way.
SMEAR_FLAG = "smeared"
SMEAR_FWHM_REL = 1.4     # the target's FWHM this many times the night's median ...
SMEAR_ELONG = 1.25       # ... or its elongation over this and ...
SMEAR_ELONG_REL = 1.2    # ... this many times the night's median
SMEAR_FWHM_FAINT = 1.1   # Fable P240-32: when the night's usual elongation is not measured, also this x its FWHM


def smeared_frames(night_obs: list) -> set:
    """2.4.0 nit (12 Dec, 2): ids of the points whose target is smeared against the night's usual star (FWHM or
    elongation, from #139's aperture-free shape; a frame with no measured shape is never called smeared); empty when
    the night has too few measured shapes to say, or was measured before 2.4.0 (no comp_names)."""
    if not any(getattr(o, "comp_names", None) for o in night_obs):
        return set()   # Fable P240-3: a night measured before 2.4.0 has in-aperture shapes, which grow as a star dims
    fw = [o.fwhm for o in night_obs if math.isfinite(getattr(o, "fwhm", float("nan")))]
    el = [o.elong for o in night_obs if math.isfinite(getattr(o, "elong", float("nan")))]
    if len(fw) < 5:
        return set()
    f_med = float(np.median(fw))
    # Fable P240-28: a faint target's round frames get no elongation (only a clearly long star does), so with under
    # half the night measured the usual is round (1.0), not the trailed frames' own median
    measured = len(el) >= max(5, len(night_obs) // 2)
    e_med = float(np.median(el)) if measured else (1.0 if el else float("nan"))
    # Fable P240-32: when the usual is only taken as round, a measured long star must also be wider than the night's
    # usual star (a real trail widens it; a chance measurement of a star that is long all night does not)
    f_need = 0.0 if measured else SMEAR_FWHM_FAINT * f_med
    out = set()
    for o in night_obs:
        f, e = getattr(o, "fwhm", float("nan")), getattr(o, "elong", float("nan"))
        if (math.isfinite(f) and f_med > 0 and f >= SMEAR_FWHM_REL * f_med) or (
                math.isfinite(e) and math.isfinite(e_med) and e >= SMEAR_ELONG and e >= SMEAR_ELONG_REL * e_med
                and (measured or (math.isfinite(f) and f >= f_need))):   # Fable P240-34: as keyhole_note
            out.add(id(o))
    return out
HAZE_LABEL = "transmission loss (dew/haze?)"
HAZE_SHORT = "dew/haze?"   # 2.2.15 (item 4): the night table's short form (the log keeps HAZE_LABEL)


def _robust_std(values) -> float:
    v = np.asarray([x for x in values if x is not None and math.isfinite(x)], dtype=float)
    if v.size < 2:
        return float("nan")
    return float(1.4826 * np.median(np.abs(v - np.median(v))))


def _star_matrix(night_obs: list[Obs]) -> np.ndarray:
    """Frames x stars instrumental magnitudes of every measured star but the target: each comp, the check and the
    spares seen in at least half the frames. Old series without per-comp values fall back on the comp mean."""
    cols = []
    n_comp = max((len(o.comp_insts) for o in night_obs), default=0)
    for j in range(n_comp):
        cols.append([o.comp_insts[j] if j < len(o.comp_insts) else float("nan") for o in night_obs])
    if not cols:
        cols.append([o.cmag for o in night_obs])
    if sum(1 for o in night_obs if o.kmag is not None and math.isfinite(o.kmag)) >= 0.5 * len(night_obs):
        cols.append([o.kmag if o.kmag is not None else float("nan") for o in night_obs])
    counts: dict[str, int] = {}
    for o in night_obs:
        for name in o.spare_insts:
            counts[name] = counts.get(name, 0) + 1
    for name, n in sorted(counts.items()):
        if n >= 0.5 * len(night_obs):
            cols.append([o.spare_insts.get(name, float("nan")) for o in night_obs])
    data = np.array(cols, dtype=float).T
    data[~np.isfinite(data)] = np.nan
    return data


def light_loss_episodes(night_obs: list[Obs], limit: float = 0.20, min_frames: int = 6) -> list[dict]:
    """2.2.14 (item 18): the night's stretches of lost light (comp light more than `limit` below the night's median),
    each judged as cloud or as transmission loss (dew on the optics, haze).

    Transmission loss: every measured star (comps, check, spares) fades by the same amount, smoothly, and the sky
    stays flat. The differential magnitudes are then fine; only the noise grows. Cloud: the stars lose different
    amounts (patchy), the loss jumps from frame to frame, or the sky jumps or brightens (lit cloud). A stretch shorter
    than min_frames is called cloud. Each episode: {"kind": "transmission" | "cloud", "frames": [indices into the
    time-sorted night], "jd": (first, last), "depth": median loss in mag, "max_depth", "reasons": [...]}."""
    obs = sorted(night_obs, key=lambda o: o.jd)
    n = len(obs)
    rates = np.array([o.flux_comp / o.exptime if o.flux_comp > 0 and o.exptime > 0 else np.nan for o in obs])
    good = np.isfinite(rates)
    if good.sum() < 5 or len({round(r, 6) for r in rates[good]}) < 2 or not limit > 0:
        return []
    median = float(np.median(rates[good]))
    lossy = good & (rates < (1.0 - limit) * median)
    if not lossy.any():
        return []
    clear = good & ~lossy
    stars = _star_matrix(obs)
    ref = np.nanmedian(stars[clear], axis=0) if clear.sum() >= 3 else np.nanmedian(stars, axis=0)
    with np.errstate(invalid="ignore"):
        delta = stars - ref                                 # positive: fainter than on the clear frames
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        common = np.nanmedian(delta, axis=1)                # the loss all stars share, frame by frame
    rate_loss = -2.5 * np.log10(np.where(good, rates, np.nan) / median)
    common = np.where(np.isfinite(common), common, rate_loss)
    jd = np.array([o.jd for o in obs])
    sky = np.array([o.sky / o.exptime if o.exptime > 0 and math.isfinite(o.sky) else np.nan for o in obs])
    cad = float(np.median(np.diff(jd))) if n > 1 else 0.0

    # Group the lost frames: a stretch ends at 5 clear frames in a row or a gap of 30 minutes.
    idx = np.where(lossy)[0]
    groups, cur = [], [int(idx[0])]
    for a, b in zip(idx[:-1], idx[1:]):
        if (b - a) > 5 or jd[b] - jd[a] > 30.0 / 1440.0:
            groups.append(cur)
            cur = []
        cur.append(int(b))
    groups.append(cur)

    # Clear-sky yardsticks: frame-to-frame noise of the common loss, of each star against it, and of the sky.
    def diff_noise(v, sel):
        v = v[sel]
        v = v[np.isfinite(v)]
        return _robust_std(np.diff(v)) / math.sqrt(2.0) if v.size >= 6 else float("nan")

    noise_common = diff_noise(common, clear)
    resid = delta - common[:, None]
    n_stars = stars.shape[1]
    star_noise_clear = [diff_noise(resid[:, j], clear) for j in range(n_stars)]
    sky_clear = float(np.nanmedian(sky[clear])) if np.isfinite(sky[clear]).any() else float("nan")
    sky_noise_clear = diff_noise(sky, clear)

    episodes = []
    for g in groups:
        span = list(range(g[0], g[-1] + 1))   # clear frames inside the stretch count too: patchy cloud flickers
        sel = np.zeros(n, dtype=bool)
        sel[span] = True
        reasons = []
        depth = float(np.nanmedian(common[g])) if np.isfinite(common[g]).any() else float("nan")
        max_depth = float(np.nanmax(common[g])) if np.isfinite(common[g]).any() else float("nan")
        grow = 10.0 ** (0.4 * max(0.0, depth if math.isfinite(depth) else 0.0))   # noise grows as the light drops
        kind = "transmission"
        if len(g) < min_frames:
            kind = "cloud"
            reasons.append(f"brief ({len(g)} frame{'s' if len(g) != 1 else ''})")
        # 1. Smooth: the shared loss follows a slow curve (running median over 7 frames) without jumps. Three clear
        # frames on each side are included, so a cloud that arrives (or leaves) in one frame counts as a jump even
        # when its depth is steady inside the stretch. Checked on the stars' shared loss and on the comp light rate
        # that set the flag (the lead's merge review: a steady-depth stretch was judged only from its inside).
        ext = np.zeros(n, dtype=bool)
        ext[max(0, g[0] - 3):min(n, g[-1] + 4)] = True
        for series, noise in ((common, noise_common), (rate_loss, diff_noise(rate_loss, clear))):
            c = series[ext]
            c = c[np.isfinite(c)]
            if c.size < 7:
                continue
            pad = np.pad(c, 3, mode="edge")
            run = np.array([np.median(pad[k:k + 7]) for k in range(c.size)])
            rough = _robust_std(c - run)
            jump = float(np.max(np.abs(np.diff(c))))
            base = noise if math.isfinite(noise) else 0.01
            if rough > max(0.02, 3.0 * base * grow) or jump > max(0.15, 8.0 * base * grow):
                kind = "cloud"
                reasons.append(f"the loss changes fast ({rough:.3f} mag frame-to-frame scatter, jumps up to "
                               f"{jump:.2f} mag)")
                break
        # 2. Even: every star loses the same amount (needs two or more stars).
        # 2.2.14 review: photon noise grows only as 10^(0.2 x depth), so a uniform cloud bank with 0.02-0.03 mag of
        # star-to-star patchiness passed the old 4 x 10^(0.4 x depth) flicker test; tightened, and the spread limit
        # no longer opens up with depth.
        excess = 0.0
        if n_stars >= 2:
            offsets = []
            uneven_noise = []
            excess_sq = []
            photon_grow = 10.0 ** (0.2 * max(0.0, depth if math.isfinite(depth) else 0.0))
            for j in range(n_stars):
                r = resid[sel, j]
                r = r[np.isfinite(r)]
                rc = resid[clear, j]
                rc = rc[np.isfinite(rc)]
                if r.size >= 3 and rc.size >= 3:
                    offsets.append(float(np.median(r) - np.median(rc)))
                    ns = star_noise_clear[j] if math.isfinite(star_noise_clear[j]) else 0.01
                    rs = _robust_std(r)
                    uneven_noise.append(rs / max(ns, 0.002))
                    excess_sq.append(rs ** 2 - (ns * photon_grow) ** 2)
            if excess_sq:
                # Each star's scatter about the shared loss beyond its photon noise; resid is measured against the
                # stars' median, which takes away about 1/n of it.
                excess = math.sqrt(max(0.0, float(np.median(excess_sq))) * n_stars / (n_stars - 1.0))
            if offsets:
                spread = max(offsets) - min(offsets)
                if spread > max(0.06, 0.05 * (depth if math.isfinite(depth) else 0.0)):
                    kind = "cloud"
                    reasons.append(f"the stars lose different amounts (up to {spread:.2f} mag apart)")
                elif uneven_noise and float(np.median(uneven_noise)) > 2.5 * photon_grow:
                    kind = "cloud"
                    reasons.append("the stars flicker against each other")
        else:
            reasons.append("one star only, so evenness across the field was not checked")
        # 3. Flat sky: no jumps and no brightening (cloud lit by the Moon or towns).
        s = sky[sel]
        s = s[np.isfinite(s)]
        if s.size >= 4 and math.isfinite(sky_clear) and sky_clear > 0:
            rise = float(np.median(s) / sky_clear - 1.0)
            jitter = _robust_std(np.diff(s)) / math.sqrt(2.0)
            ref_noise = sky_noise_clear if math.isfinite(sky_noise_clear) else 0.0
            # Jumps: frame-to-frame changes far beyond the clear-sky noise in more than one frame in ten (a robust
            # scatter alone would not see jumps in a quarter of the frames).
            jumps = float(np.mean(np.abs(np.diff(s)) > max(5.0 * ref_noise, 0.05 * sky_clear)))
            if rise > 0.25:
                kind = "cloud"
                reasons.append(f"the sky brightens by {rise * 100:.0f}%")
            elif jumps > 0.10 or jitter > 3.0 * ref_noise + 0.02 * sky_clear:
                kind = "cloud"
                reasons.append("the sky jumps")
        if kind == "transmission":
            reasons.insert(0, "all stars fade together, smoothly, with a flat sky")
        episodes.append({"kind": kind, "frames": list(g), "jd": (float(jd[g[0]]), float(jd[g[-1]])),
                         "depth": depth, "max_depth": max_depth, "reasons": reasons, "excess": float(excess),
                         "minutes": float((jd[g[-1]] - jd[g[0]]) * 1440.0 + cad * 1440.0)})
    return episodes


def _plain_cloud_episode(night_obs: list[Obs], limit: float, exc: Exception) -> list[dict]:
    """2.2.14 review: the pre-2.2.14 cut (comp light more than `limit` below the night's median) as one 'cloud'
    episode, used when light_loss_episodes fails."""
    obs = sorted(night_obs, key=lambda o: o.jd)
    rates = [o.flux_comp / o.exptime if o.flux_comp > 0 and o.exptime > 0 else float("nan") for o in obs]
    good = [r for r in rates if math.isfinite(r)]
    if len(good) < 5 or len({round(r, 6) for r in good}) < 2 or not limit > 0:
        return []
    median = float(np.median(good))
    frames = [k for k, r in enumerate(rates) if math.isfinite(r) and r < (1.0 - limit) * median]
    if not frames:
        return []
    return [{"kind": "cloud", "frames": frames, "jd": (obs[frames[0]].jd, obs[frames[-1]].jd),
             "depth": float("nan"), "max_depth": float("nan"), "excess": 0.0,
             "reasons": [f"check failed ({exc}); plain cut"], "minutes": 0.0, "failed": True, "error": str(exc)}]


def apply_cloud_flags(observations: list[Obs], limit: float = 0.20, keep_nights=None,
                      report: dict | None = None) -> int:
    """Flag frames whose comparison-star light is more than `limit` (a fraction) below that
    night's median. Dew, cloud, haze, and twilight dim every star; the bright target and the
    fainter comps do not dim identically, so those frames drift. Re-applying replaces old
    'cloud' flags. Returns how many frames are flagged.

    2.2.14 (item 18): a stretch where all measured stars fade together, smoothly, under a flat sky is transmission
    loss (dew/haze), flagged 'haze' instead of 'cloud' (light_loss_episodes). Nights in keep_nights keep those
    points unflagged: each frame's photon noise already comes from its own (reduced) fluxes, and scintillation is a
    fraction of the light that does arrive; on top of that (review) each kept point gets the star-to-star scatter
    measured in its stretch beyond photon noise (Obs.haze_err, added in quadrature by point_err), so the error bars
    stay honest even if a smooth cloud bank was taken for haze. report, when given, is filled with
    {night: episodes}. When the classification fails, the night falls back on the plain cut (all 'cloud') and the
    episode list says so (reason 'check failed: ...')."""
    flagged = 0
    keep = set(keep_nights or ())
    by_night: dict[str, list[Obs]] = {}
    for obs in observations:
        by_night.setdefault(obs.night, []).append(obs)
    for night, night_obs in by_night.items():
        for o in night_obs:
            o.flag = " ".join(w for w in o.flag.split() if w not in ("cloud", HAZE_FLAG, SMEAR_FLAG))
            o.haze_err = 0.0
        try:
            episodes = light_loss_episodes(night_obs, limit)
        except Exception as exc:
            # 2.2.14 review: never lose the cloud cut itself; fall back on the plain rate cut, all 'cloud'.
            episodes = _plain_cloud_episode(night_obs, limit, exc)
        if report is not None:
            report[night] = episodes
        if not episodes:
            continue
        ordered = sorted(night_obs, key=lambda o: o.jd)
        smeared = smeared_frames(night_obs)   # 2.4.0 nit (12 Dec, 2)
        for ep in episodes:
            if ep["kind"] == "transmission" and night in keep:
                for k in ep["frames"]:
                    ordered[k].haze_err = float(ep.get("excess") or 0.0) * math.sqrt(1.0 + 1.0 / max(1, ordered[k].n_comps or 1))  # target's share too
                continue
            word = HAZE_FLAG if ep["kind"] == "transmission" else "cloud"
            for k in ep["frames"]:
                o = ordered[k]
                o.flag = " ".join(o.flag.split() + [SMEAR_FLAG if (word == "cloud" and id(o) in smeared) else word])
                flagged += 1
    return flagged


# 2.4.0 step 8 (#89): Trim on the Variables Output page. A trimmed point carries the flag word "trim" and stays in the
# series; the spans the user trimmed are kept with their night (the night's setup, key "trims": [[JD from, JD to],
# ...]) and the flag is re-derived from them, so nothing that rewrites flags can lose a trim.
TRIM_FLAG = "trim"
TRIM_MIN_POINTS = 20   # a trim must leave this many usable points in its night (the Transit page's minimum)


def is_trimmed(obs) -> bool:
    """2.4.0 step 8 (#89): True for a point the user trimmed (left out whatever 'Leave flagged points out' says)."""
    return TRIM_FLAG in (obs.flag or "").split()


def clean_trim_spans(spans) -> list:
    """2.4.0 step 8 (#89): a night's stored trim spans as [(lo, hi), ...] in JD, lo <= hi; anything unreadable (a
    hand-edited file) is dropped, never raised."""
    out = []
    for sp in (spans if isinstance(spans, (list, tuple)) else []):
        try:
            lo, hi = float(sp[0]), float(sp[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(lo) and math.isfinite(hi) and lo <= hi:
            out.append((lo, hi))
    return out


def apply_trim_flags(observations: list[Obs], trims_by_night: dict | None) -> int:
    """2.4.0 step 8 (#89): set the flag word 'trim' on exactly the points inside their own night's trim spans
    ({night: [[lo, hi], ...]}, JD) and take it off every other point. A span never reaches another night's points.
    Other flag words are left alone. Returns how many points are trimmed."""
    spans = {night: clean_trim_spans(v) for night, v in (trims_by_night or {}).items()}
    n = 0
    for o in observations:
        words = [w for w in (o.flag or "").split() if w != TRIM_FLAG]
        mine = spans.get(o.night) or ()
        if mine and o.jd is not None and math.isfinite(o.jd) and any(lo <= o.jd <= hi for lo, hi in mine):
            words.append(TRIM_FLAG)
            n += 1
        text = " ".join(words)
        if text != (o.flag or ""):
            o.flag = text
    return n


TRANSIT_FLAG = "transit"   # 2.2.15 (item 1): a frame taken while a planet of the target transits (campaign rule)


def set_transit_flags(observations: list[Obs], windows, on: bool) -> int:
    """2.2.15 (item 1): flag (on=True) or unflag the frames whose time falls in any of the windows ([[lo, hi], ...],
    JD). Other flags are left alone; the flag is stored with the series like any other. Returns how many frames
    carry the flag afterwards (of those in a window)."""
    wins = [(float(a), float(b)) for a, b in (windows or [])]
    n = 0
    for o in observations:
        if not any(a <= o.jd <= b for a, b in wins):
            continue
        words = [w for w in o.flag.split() if w != TRANSIT_FLAG]
        if on:
            words.append(TRANSIT_FLAG)
            n += 1
        o.flag = " ".join(words)
    return n


CLOUD_EDGE_LABEL = "cloud edge"   # 2.2.14 (item 10): the 'cloudedge' flag in words (night table)
CLOUD_EDGE_FRAMES = 2       # 2.2.14 (item 10): how far (in frames) from a cloud-flagged frame a point can be flagged
CLOUD_EDGE_SIGMA = 5.0      # ... and how far off the local level it must be (robust sigmas of the night)
CLOUD_EDGE_MIN_MAG = 0.05   # ... but never less than this (a quiet night's 5 sigma can be a few millimag)


def apply_cloud_edge_flags(observations: list[Obs]) -> int:
    """2.2.14 (item 10): flag 'cloudedge' on outlying points at the edge of a cloud or haze run.

    Frames just before or after a cloud run often lose less light than the cloud limit (so they pass the cloud
    flag), but the cloud edge crosses the target and the comps at different moments and the point lands far off
    (13 Oct: two points at 5.75 / 6.0 on a 5.5 star next to a cloud run). The rule is kept narrow so good data stay:
    1. only points within CLOUD_EDGE_FRAMES frames of a 'cloud' (or left-out haze) frame (in time order, and not
       separated from it by a gap of more than three typical frame spacings) can be flagged; nothing else on the
       night is looked at;
    2. only if the point sits more than max(CLOUD_EDGE_SIGMA x the night's robust scatter, CLOUD_EDGE_MIN_MAG,
       3 x its own error) from the median of the 10 nearest clean points (no flags, not next to cloud);
    3. points that already carry another flag keep it and are not double-flagged.
    A real eclipse or flare starting right at a cloud run could be caught; that is why only the frames touching
    the run are looked at. Re-applying replaces old 'cloudedge' flags. Returns how many points are flagged."""
    for o in observations:
        if "cloudedge" in o.flag.split():
            o.flag = " ".join(w for w in o.flag.split() if w != "cloudedge")
    flagged = 0
    by_night: dict[str, list[Obs]] = {}
    for obs in observations:
        by_night.setdefault(obs.night, []).append(obs)
    for night_obs in by_night.values():
        pts = sorted(night_obs, key=lambda o: o.jd)
        # A left-out transmission-loss ("haze") stretch counts like cloud here (merge of items 10 and 18).
        cloud_idx = [k for k, o in enumerate(pts) if {"cloud", HAZE_FLAG, SMEAR_FLAG} & set(o.flag.split())]
        if not cloud_idx or len(pts) < 10:
            continue
        jd = np.array([o.jd for o in pts])
        step = float(np.median(np.diff(jd)))
        if not step > 0:
            continue
        near = set()
        for c in cloud_idx:
            for k in range(max(0, c - CLOUD_EDGE_FRAMES), min(len(pts), c + CLOUD_EDGE_FRAMES + 1)):
                if k != c and abs(jd[k] - jd[c]) <= 3.0 * step * abs(k - c):
                    near.add(k)
        clean = [k for k, o in enumerate(pts) if not o.flag and k not in near and math.isfinite(o.mag)]
        if len(clean) < 10:
            continue
        sigma = robust_sigma([pts[k].mag for k in clean])
        if not math.isfinite(sigma):
            continue
        clean_jd = jd[clean]
        clean_mag = np.array([pts[k].mag for k in clean])
        for k in sorted(near):
            o = pts[k]
            if o.flag or not math.isfinite(o.mag):
                continue
            local = float(np.median(clean_mag[np.argsort(np.abs(clean_jd - jd[k]))[:10]]))
            err = o.merr if o.merr is not None and math.isfinite(o.merr) else 0.0
            if abs(o.mag - local) > max(CLOUD_EDGE_SIGMA * sigma, CLOUD_EDGE_MIN_MAG, 3.0 * err):
                o.flag = "cloudedge"
                flagged += 1
    return flagged


# ---- Time axis ------------------------------------------------------------------------

def jd_to_datetime_utc(jd: float) -> datetime:
    """UTC datetime for a Julian Date (leap seconds ignored; fine for plotting)."""
    from datetime import timedelta

    return datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc) + timedelta(days=float(jd) - 2451545.0)


# ---- Color ----------------------------------------------------------------------------

def bv_temperature(bv: float) -> float:
    """Effective temperature from B-V (Ballesteros 2012, EPL 97, 34008). Approximate."""
    if not math.isfinite(bv) or bv < -0.4 or bv > 2.2:
        return float("nan")
    return 4600.0 * (1.0 / (0.92 * bv + 1.7) + 1.0 / (0.92 * bv + 0.62))


def bv_spectral_class(bv: float) -> str:
    """Rough main-sequence spectral class from B-V."""
    if not math.isfinite(bv):
        return "?"
    for limit, label in ((-0.3, "O"), (0.0, "B"), (0.30, "A"), (0.58, "F"), (0.81, "G"), (1.40, "K")):
        if bv < limit:
            return label
    return "M"


def ensemble_color(comps_cat: list[dict], first: str, second: str) -> float | None:
    """Mean catalog color (first - second) of the comps that have both bands, or None.
    2.2.14 (item 1): an entry may be a star record ("colors", "sources" or "mags"); its color then comes from one
    catalog (catalog_color). A plain {band: mag} dict is read as before."""
    value, _cats = ensemble_catalog_color(comps_cat, first, second)
    return value


def ensemble_catalog_color(comps_cat: list[dict], first: str, second: str) -> tuple[float | None, list[str]]:
    """2.2.14 (item 1): (mean catalog color of the comps that have one, the catalogs it came from, comp by comp)."""
    key = next((k for k, bands in COLOR_BANDS.items() if bands == (first, second)), None)
    vals, cats = [], []
    for c in comps_cat:
        if not c:
            continue
        if key is not None and any(k in c for k in ("colors", "sources", "mags")):
            value, cat = catalog_color(c, key)
        elif first in c and second in c:
            value, cat = float(c[first]) - float(c[second]), ""
        else:
            value, cat = None, ""
        if value is not None and math.isfinite(value):
            vals.append(float(value))
            cats.append(cat)
    return (float(np.mean(vals)) if vals else None), cats


def color_sources_text(cats: list[str]) -> str:
    """2.2.14 (item 1): 'APASS DR9' or 'APASS DR9 2, Gaia DR3 1' for the catalogs a set of colors came from."""
    counts: dict[str, int] = {}
    for c in cats:
        counts[c or "catalog"] = counts.get(c or "catalog", 0) + 1
    if len(counts) == 1:
        return next(iter(counts))
    return ", ".join(f"{c} {n}" for c, n in sorted(counts.items(), key=lambda kv: -kv[1]))


# ---- Field scan (discovery mode) -----------------------------------------------------

def measure_many(img: np.ndarray, xy: np.ndarray, radius: float, sky_inner: float, sky_outer: float,
                 noise: bool = False):
    """Aperture photometry of many stars at once (photutils). Returns (net flux, sky median); with noise=True
    (2.2.12) also the sky noise inside the aperture (sky standard deviation × sqrt(aperture area)), for a
    detection test."""
    xy = np.asarray(xy, dtype=float)
    bad = ~np.isfinite(img)
    if bad.any():   # 2.4.0 (Fable P1c-4): dead pixels inside an aperture are filled from neighbors, as measure_aperture
        img = np.array(img, dtype=np.float64 if img.dtype.kind != "f" else img.dtype, copy=True)
        for x_, y_ in xy.reshape(-1, 2):
            if math.isfinite(x_) and math.isfinite(y_):
                img, _n = fill_dead_in_aperture(img, float(x_), float(y_), radius, inplace=True)
        bad = ~np.isfinite(img)
    mask = bad if bad.any() else None
    apertures = CircularAperture(xy, r=radius)
    annuli = CircularAnnulus(xy, r_in=sky_inner, r_out=sky_outer)
    stats = ApertureStats(img, annuli, mask=mask, sigma_clip=SigmaClip(sigma=3.0, maxiters=10))
    sky = np.atleast_1d(np.asarray(stats.median, dtype=float))
    if _on_lattice(img):   # 2.4.0 (Fable P1c-2), as measure_aperture
        sky = _lattice_sky(img, annuli, sky)
    sums = np.asarray(aperture_photometry(img, apertures, mask=mask)["aperture_sum"], dtype=float)
    net = sums - sky * math.pi * radius ** 2
    if noise:
        sd = np.atleast_1d(np.asarray(stats.std, dtype=float))
        return net, sky, sd * math.sqrt(math.pi * radius ** 2)
    return net, sky


def detected_mags(flux, exptime: float, sky_noise=None, min_snr: float = 3.0) -> np.ndarray:
    """2.2.12: instrumental magnitudes, NaN where the star is not detected in this frame (net flux below min_snr ×
    the sky noise in the aperture). A non-detection measured as a magnitude read as a drop to 18-20 mag (S126)."""
    flux = np.asarray(flux, dtype=float)
    floor = 0.0
    if sky_noise is not None:
        floor = np.where(np.isfinite(sky_noise), min_snr * np.asarray(sky_noise, dtype=float), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where((flux > 0) & (flux > floor), -2.5 * np.log10(flux / exptime), np.nan)


def move_points(xy: np.ndarray, reg: dict | None, shape: tuple[int, int]) -> np.ndarray:
    """move_star for an array of (x, y) points."""
    xy = np.asarray(xy, dtype=float)
    if reg is None:
        return xy.copy()
    h, w = shape
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    x, y = xy[:, 0], xy[:, 1]
    if reg["flipped"]:
        x, y = w - 1 - x, h - 1 - y
    a = math.radians(reg.get("angle", 0.0))
    ca, sa = math.cos(a), math.sin(a)
    bx, by = x - cx, y - cy
    return np.column_stack((ca * bx - sa * by + cx + reg["dx"], sa * bx + ca * by + cy + reg["dy"]))


def pixel_to_sky(x: float, y: float, solution: dict) -> tuple[float, float]:
    """Inverse of place_stars: image pixel -> (RA deg, Dec deg), using a chart-match solution."""
    if _wcs_route(solution, None, solution.get("ra_deg"), solution.get("dec_deg")):
        dx, dy = solution.get("wcs_shift") or (0.0, 0.0)
        wx, wy = image_to_wcs(float(x) - dx, float(y) - dy, solution["wcs_factor"])
        ra, dec = wcs_pixel_to_sky(solution["wcs"], wx, wy)
        if np.isfinite(ra) and np.isfinite(dec):
            return float(ra) % 360.0, float(dec)
    tx, ty = solution["target_xy"]
    scale = solution["scale"] * solution.get("scale_factor", 1.0)
    theta = math.radians(solution["angle"])
    ct, st = math.cos(theta), math.sin(theta)
    dx, dy = x - tx, y - ty
    e = -dx * ct + dy * st
    n = -dx * st - dy * ct
    if solution.get("mirrored"):
        e = -e
    # 2.4.0 (Fable P1c-1): the inverse tangent-plane projection, matching place_stars
    ra, dec = std_to_sky(e * scale, n * scale, solution["ra_deg"], solution["dec_deg"])
    return float(ra), float(dec)


def sky_to_pixel(ra_deg: float, dec_deg: float, solution: dict) -> tuple[float, float]:
    """Sky position -> image pixel, using a chart-match solution (the same mapping as place_stars)."""
    x, y, _ = place_stars([{"ra": ra_deg, "dec": dec_deg}], solution, solution["target_xy"], solution["ra_deg"],
                          solution["dec_deg"], solution["scale"])[0]
    return x, y


def parse_coordinates(text: str):
    """'23 13 48.1 +57 07 34', '23:13:48.1 57:07:34', or '348.2004 57.1261' (degrees) -> (RA deg, Dec deg).
    Returns None when the text is not a coordinate pair."""
    import re

    t = str(text or "").strip()
    for m_ in _MINUS:   # 2.4.0 step 9a: a pasted minus sign
        t = t.replace(m_, "-")
    if re.fullmatch(r"[+-]?\d+,\d+\s+[+-]?\d+,\d+", t):
        t = t.replace(",", ".")   # 2.4.0 step 9a (re-review N2): two numbers with decimal commas
    t = t.replace(",", " ")
    if not t or re.search(r"[A-Za-z]", t.replace("h", "").replace("m", "").replace("s", "").replace("d", "")):
        return None
    t = re.sub(r"[hmsd:°'\"]", " ", t)
    parts = t.split()
    try:
        if len(parts) == 2:
            ra, dec = float(parts[0]), float(parts[1])
        elif len(parts) == 6:
            sign = -1.0 if parts[3].startswith("-") else 1.0
            ra = 15.0 * (float(parts[0]) + float(parts[1]) / 60.0 + float(parts[2]) / 3600.0)
            dec = sign * (abs(float(parts[3])) + float(parts[4]) / 60.0 + float(parts[5]) / 3600.0)
        elif len(parts) == 4:
            sign = -1.0 if parts[2].startswith("-") else 1.0
            ra = 15.0 * (float(parts[0]) + float(parts[1]) / 60.0)
            dec = sign * (abs(float(parts[2])) + float(parts[3]) / 60.0)
        else:
            return None
    except ValueError:
        return None
    if not (0.0 <= ra < 360.0 and -90.0 <= dec <= 90.0):
        return None
    return ra, dec


def drop_far_faint_nights(obs, mags, limit: float = 2.5):
    """2.4.0 step 9a: a watch star's points night by night (obs carry .night); a night whose median magnitude is more
    than `limit` fainter than the median of the star's OTHER nights' medians is left out (a wrong spot measured sky
    or a faint neighbor). Needs 3 nights or more. Returns (obs, mags, [(night, mag difference)])."""
    if not obs or limit is None or not limit > 0:
        return list(obs), list(mags), []
    by = {}
    for o, m in zip(obs, mags):
        if m is not None and math.isfinite(m):
            by.setdefault(getattr(o, "night", None), []).append(m)
    if len(by) < 3:
        return list(obs), list(mags), []
    med = {n: float(np.median(v)) for n, v in by.items()}
    gone = []
    for n, v in med.items():
        others = [m for k, m in med.items() if k != n]
        d = v - float(np.median(others))
        if d > limit:
            gone.append((n, d))
    if not gone:
        return list(obs), list(mags), []
    drop = {n for n, _d in gone}
    keep = [(o, m) for o, m in zip(obs, mags) if getattr(o, "night", None) not in drop]
    return [o for o, _m in keep], [m for _o, m in keep], gone


_MINUS = ("\u2212", "\u2013", "\u2012")   # a minus sign pasted from a web page or a PDF


def coordinates_in_degrees(text) -> bool:
    """2.4.0 step 9a (re-review M1): True when parse_coordinates reads this text as two plain numbers, i.e. RA and Dec
    in degrees (not hours-minutes-seconds written with colons or h/m/s marks)."""
    import re
    if parse_coordinates(text) is None:
        return False
    t = str(text or "").strip()
    for m_ in _MINUS:
        t = t.replace(m_, "-")
    if re.fullmatch(r"[+-]?\d+,\d+\s+[+-]?\d+,\d+", t):
        t = t.replace(",", ".")
    return len(re.sub(r"[hmsd:°'\"]", " ", t.replace(",", " ")).split()) == 2 and not re.search(r"[hmsd:°'\"]", t)


def _sexa_parts(text: str, hours: bool = False):
    """2.4.0 step 9a: '02 48 12.2', '02:48:12.2', '02h48m12.2s', '+50°52'55"', '50d52m55s' -> (sign, [numbers]),
    or None when the text is not 1-3 numbers. A decimal comma in a single number ('2,5') is a decimal point (Fable
    S8: it was read as 2 h 5 m). Only the last number may have decimals ('12.5 30' is refused), minutes and seconds
    are under 60, and an RA (hours=True) never carries degree marks ('12d30m' is refused)."""
    import re

    t = str(text or "").strip()
    for m in _MINUS:
        t = t.replace(m, "-")
    if not t:
        return None
    if re.fullmatch(r"[+-]?\d+,\d+", t):
        t = t.replace(",", ".")
    t = t.replace(",", " ")
    if hours and re.search(r"[d°]", t, flags=re.IGNORECASE):
        return None
    t = re.sub(r"[hmsd:°'\"′″]", " ", t, flags=re.IGNORECASE)
    parts = t.split()
    if not 1 <= len(parts) <= 3:
        return None
    sign = -1.0 if parts[0].startswith("-") else 1.0
    try:
        nums = [abs(float(parts[0]))] + [float(p) for p in parts[1:]]
    except ValueError:
        return None
    if any(not math.isfinite(n) or n < 0 for n in nums) or any(n >= 60 for n in nums[1:]):
        return None
    if any(n != int(n) for n in nums[:-1]) or any(p.startswith(("+", "-")) for p in parts[1:]):
        return None
    return sign, nums


def parse_ra_hours(text) -> float:
    """2.4.0 step 9a (John 1 Dec: '02 48 12.2' typed into RA gave a raw 'could not convert string to float'): the RA
    box in hours, as decimal hours (2.80339) or sexagesimal ('02 48 12.2', '02:48:12.2', '2h48m12.2s'). Raises
    ValueError with a plain sentence when it is neither, or outside 0-24 h."""
    got = _sexa_parts(text, hours=True)
    if got is None or got[0] < 0:
        raise ValueError(f"RA '{str(text).strip()}' is not a time in hours (type 2.80339 or 02 48 12.2)")
    nums = got[1]
    hours = nums[0] + (nums[1] / 60.0 if len(nums) > 1 else 0.0) + (nums[2] / 3600.0 if len(nums) > 2 else 0.0)
    if not 0.0 <= hours < 24.0:
        raise ValueError(f"RA '{str(text).strip()}' is outside 0-24 hours")
    return hours


def parse_dec_deg(text) -> float:
    """2.4.0 step 9a: the Dec box in degrees, decimal (+50.88194) or sexagesimal ('+50 52 55', '50:52:55',
    '-05d03m12s'). Raises ValueError with a plain sentence when it is neither, or outside -90..+90."""
    got = _sexa_parts(text)
    if got is None:
        raise ValueError(f"Dec '{str(text).strip()}' is not an angle in degrees (type 50.88194 or +50 52 55)")
    sign, nums = got
    deg = nums[0] + (nums[1] / 60.0 if len(nums) > 1 else 0.0) + (nums[2] / 3600.0 if len(nums) > 2 else 0.0)
    if deg > 90.0:
        raise ValueError(f"Dec '{str(text).strip()}' is outside -90..+90 degrees")
    return sign * deg


def j_name_coords(text):
    """2.2.14 (item 14), moved here in 2.4.0 step 9a: RA/Dec (degrees) from a J-designation such as "APASS
    J231144.7+570632" or "2MASS J23114470+5706321"; None when the name carries no coordinates (or minutes/seconds of
    60 or more, Fable 9a nit). Accurate to about a second of arc."""
    import re
    m = re.search(r"J(\d{2})(\d{2})(\d{2}\.?\d*)([+-])(\d{2})(\d{2})(\d{2}\.?\d*)(?![\d.])", str(text or ""))
    if not m:
        return None
    h, mi, s_, sign, d, dm, ds = m.groups()

    def secs(t):   # "44.7", or 2MASS's "4470" (= 44.70)
        t = t.replace(".", "")
        return float(t[:2] + "." + t[2:]) if len(t) > 2 else float(t)
    if int(mi) >= 60 or int(dm) >= 60 or secs(s_) >= 60.0 or secs(ds) >= 60.0:
        return None
    ra = 15.0 * (int(h) + int(mi) / 60.0 + secs(s_) / 3600.0)
    dec = (int(d) + int(dm) / 60.0 + secs(ds) / 3600.0) * (-1.0 if sign == "-" else 1.0)
    if not (0.0 <= ra < 360.0 and -90.0 <= dec <= 90.0):
        return None
    return ra, dec


def parse_position(text: str):
    """2.4.0 step 9a: a position typed where a star name could go: an RA/Dec pair (parse_coordinates: sexagesimal,
    or two plain numbers read as RA and Dec in DEGREES), else the position a J-designation carries. (RA deg, Dec deg,
    how) with how 'typed' or 'name'; None when the text is neither."""
    got = parse_coordinates(text)
    if got is not None:
        return got[0], got[1], "typed"
    got = j_name_coords(text)
    return (got[0], got[1], "name") if got is not None else None


# 2.4.0 step 9a (#69 day one, John 28 Nov): an archive that answers with something other than data (a web page while
# it is closed, "too many requests" on a busy release day) is said in plain words, not as a parse error.
def archive_answer_problem(body, status: int | None = None, service: str = "Gaia archive") -> str:
    """'' when body looks like data; else the plain sentence for what came back instead."""
    if status == 429:
        return f"{service} is busy (too many requests); try again in a few minutes"
    if status is not None and status >= 500:
        return f"{service} is not answering properly (HTTP {status}); try again later"
    head = body[:600] if isinstance(body, (bytes, bytearray)) else str(body or "")[:600].encode("utf-8", "ignore")
    low = bytes(head).lstrip().lower()
    if low.startswith(b"<!doctype html") or low.startswith(b"<html") or b"<html" in low[:200]:
        return f"{service} answered with a web page, not data (closed for maintenance, or busy)"
    return ""


# 2.4.0 step 7a (#91, John 21 Nov): a Discovery star is a Suspect at SUSPECT_FACTOR x the scatter of stars as bright
# (the scan's "Suspect at (x normal)" box) OR at SUSPECT_EXCESS_CHI2 x the chi2nu that stars as bright show against
# their own errors that night. Tuned on the 13-14 Nov GSC 03308-00462 scan: S033 (APASS J024812.2+505255, a delta Sct
# found by eye at 2.06x) has excess chi2nu 2.78; at 2.5 that night has 10 Suspects of 693 usable stars (2 by 3x).
# 2.4.0 fit-in F4 (#115): checked again on both nights with the error floor in; 2.5 stands (see SCAN_FLAT_FLOOR_MAG).
SUSPECT_FACTOR = 3.0
SUSPECT_EXCESS_CHI2 = 2.5

# 2.4.0 (#121, John 4 Dec): ONE meaning of a noisy comp, shared by Comp health ("SUSPECT: noisier than the others
# tonight") and the comp survey (a star that would earn that verdict is not suggested while steadier stars are
# there): its scatter is over COMP_NOISY_FLOOR and over COMP_NOISY_FACTOR x the other comps' typical scatter.
COMP_NOISY_FACTOR = 1.5
COMP_NOISY_FLOOR = 0.01


def comp_noisy(scatter: float, others: float, factor: float = COMP_NOISY_FACTOR,
               floor: float = COMP_NOISY_FLOOR) -> bool:
    """True when a comp scattering `scatter` (mag) is noisy beside comps whose typical scatter is `others`."""
    return (math.isfinite(scatter) and math.isfinite(others) and scatter > floor and scatter > factor * others)


# 2.4.0 (#168, John 31 Dec, TOI-2364 b): the noise floor comes from the night, not a fixed 10 mmag. A comp scattering
# 9.1 mmag beside others at 4 passed on a night whose transit is 8 mmag deep. The floor is COMP_FLOOR_FACTOR x the
# steadier quarter of the night's stars, never over the old 10 mmag (nights with noisy stars, e.g. #121's WASP-43 b,
# are judged as before) and never under 7 mmag (a faint comp at 6 mmag beside bright ones at 2 does no harm in a mean).
COMP_FLOOR_FACTOR = 2.0
COMP_FLOOR_MIN = 0.007


def steadier_quarter(values) -> float:
    """The lower quartile of the finite values (the median with fewer than 4); NaN with none. The single lowest of
    many is the luckiest, not the typical steady star (as comp_survey.spare_reference)."""
    v = [float(x) for x in values if x is not None and math.isfinite(float(x))]
    if not v:
        return float("nan")
    return float(np.percentile(v, 25)) if len(v) >= 4 else float(np.median(v))


def comp_noise_floor(scatters) -> float:
    """2.4.0 (#168): comp_noisy's floor (mag) for a night whose stars scatter `scatters`."""
    ref = steadier_quarter(scatters)
    if not math.isfinite(ref):
        return COMP_NOISY_FLOOR
    return float(min(max(COMP_FLOOR_FACTOR * ref, COMP_FLOOR_MIN), COMP_NOISY_FLOOR))


# 2.4.0 (#168): a comp that drifts steadily through the night. The scatter hardly shows it and the flip step is taken
# from the frames at the flip on purpose, so nothing tested it: TOI-2364 b's third comp drifted 20 mmag in 3.9 h.
# Tuned on 60 nights of John's series: most stars drift under 15 mmag in a night (flat and color residue, more
# on long nights), so only a star over COMP_DRIFT_FLOOR, over COMP_DRIFT_FACTOR x the steadier quarter's drift and over
# COMP_DRIFT_SIGMA x its own error is named.
COMP_DRIFT_FLOOR = 0.015
COMP_DRIFT_FACTOR = 2.0
COMP_DRIFT_SIGMA = 4.0
COMP_DRIFT_MIN_POINTS = 12
COMP_DRIFT_MIN_HOURS = 0.5
COMP_DRIFT_MIN_SIDE = 8   # on a flip night a side with fewer points says nothing about a slope (Fable)


def night_drift(jd, values, after_flip=None) -> tuple[float, float]:
    """2.4.0 (#168): (drift, error), in mag over the run: the slope of `values` (a star minus the others) against time
    x the time covered. The slope is the median slope of pairs of points on the SAME side of a meridian flip
    (Theil-Sen), so neither a step at the flip nor a few bad points make a drift. (NaN, NaN) with fewer than
    COMP_DRIFT_MIN_POINTS points or a run shorter than COMP_DRIFT_MIN_HOURS."""
    nan = float("nan")
    t, v = np.asarray(jd, dtype=float), np.asarray(values, dtype=float)
    side = np.zeros(t.size, dtype=bool) if after_flip is None else np.asarray(after_flip, dtype=bool)
    ok = np.isfinite(t) & np.isfinite(v)
    t, v, side = t[ok], v[ok], side[ok]
    if t.size < COMP_DRIFT_MIN_POINTS:
        return nan, nan
    order = np.argsort(t, kind="stable")
    t, v, side = t[order] - t[order][0], v[order], side[order]
    span = float(t[-1])
    if span * 24.0 < COMP_DRIFT_MIN_HOURS:
        return nan, nan
    slopes, binned = [], False
    sides = [s_ for s_ in (False, True) if int(np.sum(side == s_)) >= COMP_DRIFT_MIN_SIDE]
    for s_ in sides:
        ts, vs = t[side == s_], v[side == s_]
        if ts.size > 80:   # a long night in 40 time-ordered medians: the same slope, a fraction of the pairs
            ts = np.array([np.mean(x) for x in np.array_split(ts, 40)])
            vs = np.array([np.median(x) for x in np.array_split(vs, 40)])
            binned = True
        a, b = np.triu_indices(ts.size, 1)
        dt = ts[b] - ts[a]
        keep = dt > 0.1 * span
        if keep.any():
            slopes.append((vs[b] - vs[a])[keep] / dt[keep])
    if not slopes:
        return nan, nan
    slope = float(np.median(np.concatenate(slopes)))
    rest, sxx = [], 0.0
    for s_ in sides:
        on = side == s_
        r_ = v[on] - slope * t[on]
        rest.append(r_ - np.median(r_))
        sxx += float(np.sum((t[on] - np.mean(t[on])) ** 2))
    rest = np.concatenate(rest)
    if sxx <= 0:
        return nan, nan
    # the scatter left after a slope and one level per side (Fable: too small on few points without this)
    sigma = 1.4826 * float(np.median(np.abs(rest))) * math.sqrt(rest.size / (rest.size - 1.0 - len(sides)))
    # Theil-Sen's error against least squares': 1.06, and 1.25 on medians of many points
    return slope * span, (1.25 if binned else 1.06) * sigma / math.sqrt(sxx) * span


# The comp survey uses the same rule with a lower significance: it reads about 70 of a flip night's frames (24 on others),
# so the errors are 2-3 x larger, and leaving a star out costs little. TOI-2364 b's frames re-measured and drawn as the
# survey draws them (20 draws, r 18.4 and 22): the comp that spoiled the fit is left out in 19, the good fourth comp
# (it drifts 12 mmag, with the target) in 4. A lower floor is worse: at 10 mmag the good one went in 9, and the
# set without it gave a depth of 1.1 % for a 0.8 % transit.
SURVEY_DRIFT_SIGMA = 2.5


def comp_drifts(drift: float, err: float, others: float, sigma: float = COMP_DRIFT_SIGMA) -> bool:
    """2.4.0 (#168): True when a comp drifting `drift` (mag over the night, error `err`) is no steady comp beside
    stars whose steadier quarter drifts `others` (mag, absolute). The defaults are Comp health's."""
    d = abs(drift) if drift is not None else float("nan")
    return bool(math.isfinite(d) and math.isfinite(err) and math.isfinite(others) and d > COMP_DRIFT_FLOOR
                and d > COMP_DRIFT_FACTOR * others and d > sigma * err)


def survey_drifts(drift: float, err: float, others: float) -> bool:
    """2.4.0 (#168): comp_drifts as the comp survey asks it (SURVEY_DRIFT_SIGMA)."""
    return comp_drifts(drift, err, others, SURVEY_DRIFT_SIGMA)


CHI2_TERM_CAP = 25.0   # one point adds at most 5 sigma squared to chi2 (a cosmic ray or hot pixel stays one point)


def scan_mag_errors(flux, sky_noise, electrons) -> np.ndarray:
    """2.4.0 step 7a (#91): each star's predicted magnitude error on one frame: photon noise (flux / electrons per
    image unit) and the sky noise in the aperture (measure_many's noise), in quadrature. NaN where the flux is not
    positive or the inputs are missing. electrons: a number (the run's median electrons per unit); the scale cancels in
    the excess chi2nu (each star is compared with stars as bright), so a gain that is somewhat off does no harm."""
    flux = np.asarray(flux, dtype=float)
    noise = np.asarray(sky_noise, dtype=float) if sky_noise is not None else np.zeros_like(flux)
    try:
        k = float(electrons)
    except (TypeError, ValueError):
        k = float("nan")
    if not (math.isfinite(k) and k > 0):
        k = 1.0
    with np.errstate(divide="ignore", invalid="ignore"):
        # Fable N6: a point whose sky noise is unknown has no error (a photon-only error would be too small)
        var = noise ** 2 + np.clip(flux, 0.0, None) / k
        err = 1.0857362 * np.sqrt(var) / flux
    return np.where((flux > 0) & np.isfinite(err) & (err > 0), err, np.nan)


# 2.4.0 fit-in F4 (#115 finish, John 26 Nov; RESULTS-CHANGING for Discovery): the scan's per-point errors get a
# floor, so they no longer read low on the brightest stars (photon noise alone gave chi2nu 5-10 there, and the per-point
# 5 sigma cap then sat too tight on a bright low-amplitude variable). Two terms, in quadrature with the photon and sky
# noise: each frame's scintillation (the modified Young formula, scintillation_sigma: aperture, airmass, exposure,
# site height; every star twinkles on its own, and the zero point is a median over many stars, so the star's own
# scintillation is the whole term) and a flat-field floor, the same for every point.
# SCAN_FLAT_FLOOR_MAG is the tunable constant: 0.003 mag (0.3 %) is a usual flat-field / pixel-to-pixel residual for
# an amateur CMOS with sky or panel flats. The normalise-then-cap of step 7b still runs after the floor, so a floor
# that is too low only leaves more for that widening to do, and a floor that is too high flattens the bright stars'
# chi2nu towards the same typical value for all of them (the excess is a ratio to stars as bright, so it does not make
# Suspects by itself). 0 switches the flat-field term off.
# RETUNE on real nights (fit-in F4, 26 Nov 2026): the two 97-frame GSC 03308-00462 scans (13-14 and 14-15 Nov, 180 s,
# ASI2600MC TG, 356 mm; about 710 ordinary stars a night = usable, unsaturated, under 2x normal scatter, not in VSX).
# With and without the floor the ordinary stars' excess chi2nu is the same to 0.04 (99th percentile 2.11 / 2.08 with
# it, 2.13 / 2.12 without), and 0.006 instead of 0.003 changes no more than that, so the floor stays 0.003. The level
# stays 2.5 too: stars never near a frame edge have their 99.5th percentile at 2.06 / 2.02, and at 2.5 the own-errors
# test alone lists 7 and 3 ordinary stars (3 and 2 away from the edges; four of the 13 Nov ones drifted to the frame
# edge on a night that drifted 215 px). 3.0 would list 4 and 3, a small gain, and would put S033 at risk: it reads
# 4.27 and 5.85 on these scans, but 3.00 on 13 Nov without its four cloud frames and 2.66-2.78 in John's own saved
# scans of that night. The known short-period variables on the frame stay Suspects on both nights (GSC 03308-00462
# 3.4 / 12.4, the two BEST EW stars over 10).
SCAN_FLAT_FLOOR_MAG = 0.003


def scan_error_floor(airmass=None, exptime_s=None, aperture_m=None, altitude_m: float = 0.0,
                     flat_floor: float | None = None) -> float:
    """2.4.0 fit-in F4 (#115): the magnitude error added in quadrature to every star's error on one scan frame:
    scintillation (when the aperture, the airmass and the exposure are known; a stack passes its total exposure) and
    the flat-field floor (SCAN_FLAT_FLOOR_MAG unless given). Never NaN: a term that is not known counts 0."""
    ff = SCAN_FLAT_FLOOR_MAG if flat_floor is None else flat_floor
    try:
        ff = float(ff)
    except (TypeError, ValueError):
        ff = 0.0
    if not (math.isfinite(ff) and ff > 0):
        ff = 0.0
    sc = 1.0857362 * scintillation_sigma(aperture_m, airmass, exptime_s, altitude_m or 0.0)
    if not (math.isfinite(sc) and sc > 0):
        sc = 0.0
    return math.hypot(ff, sc)


def scan_frame_floor(header: dict, jd: float, exptime_s: float, setup: dict | None) -> float:
    """2.4.0 fit-in F4 (#115): scan_error_floor for one scan frame. setup (read on the window thread): aperture_m,
    altitude_m, lat, lon and the field's ra_hours / dec_deg (used when the header carries no pointing); any of them
    may be missing: the scintillation term is then 0 and the flat-field floor still counts. The airmass is worked
    out as a photometry run does (reduce_frame: the header's pointing, the site, the frame's time)."""
    setup = setup or {}
    am = None
    try:
        ra_h = _header_float(header or {}, "RA_HRS")
        if ra_h is None:
            ra_deg = _header_float(header or {}, "OBJCTRA_DEG", "RA")
            ra_h = ra_deg / 15.0 if ra_deg is not None else setup.get("ra_hours")
        dec = _header_float(header or {}, "DEC", "OBJDEC")
        if dec is None:
            dec = setup.get("dec_deg")
        lat, lon = setup.get("lat"), setup.get("lon")
        if None not in (ra_h, dec, lat, lon) and jd is not None and math.isfinite(float(jd)):
            am = airmass(float(ra_h), float(dec), float(lat), float(lon), float(jd))
    except Exception:
        am = None
    return scan_error_floor(am, exptime_s, setup.get("aperture_m"), setup.get("altitude_m") or 0.0,
                            setup.get("flat_floor"))


def scan_floor_text(floors, flat_floor: float | None = None) -> str:
    """One plain Log line on the floor a scan used: 'Scan errors: flat-field floor 0.003 mag and scintillation
    0.0021 mag (median of the frames) added to every point.'"""
    ff = SCAN_FLAT_FLOOR_MAG if flat_floor is None else float(flat_floor or 0.0)
    fl = np.asarray(list(floors) if floors is not None else [], dtype=float)
    fl = fl[np.isfinite(fl)]
    sc = np.sqrt(np.clip(fl ** 2 - ff ** 2, 0.0, None)) if fl.size else np.array([])
    known = sc[sc > 0]
    bits = ([f"flat-field floor {ff:.3f} mag"] if ff > 0 else [])
    if known.size:
        bits.append(f"scintillation {float(np.median(known)):.4f} mag (median of {known.size} frame"
                    f"{'' if known.size == 1 else 's'})")
    if not bits:
        return ""
    tail = "" if known.size else (" Scintillation not added: it needs the telescope aperture (Input page), the "
                                  "site and the field's position.")
    return "  Scan errors: " + " and ".join(bits) + " added to every point's photon and sky noise." + tail


def frame_zero_point_errors(inst: np.ndarray, ref, star_med: np.ndarray, zp: np.ndarray) -> np.ndarray:
    """2.4.0 step 7a (#91): the error of each frame's zero point (the median of the reference stars' offsets):
    1.2533 x their robust scatter about it / sqrt(how many). Without it every star looks too noisy against its own
    errors on a cloudy frame. 0 where a frame has fewer than 3 reference stars."""
    res = inst[:, ref] - star_med[ref][None, :] - zp[:, None]
    n = np.sum(np.isfinite(res), axis=1)
    with np.errstate(all="ignore"):
        centre = np.nanmedian(res, axis=1)
        mad = np.nanmedian(np.abs(res - centre[:, None]), axis=1)
        out = 1.2533 * 1.4826 * mad / np.sqrt(np.maximum(n, 1))
    return np.where((n >= 3) & np.isfinite(out), out, 0.0)


def chi2nu_against_errors(corrected: np.ndarray, med: np.ndarray, sigma: np.ndarray,
                          cap: float = CHI2_TERM_CAP) -> np.ndarray:
    """2.4.0 step 7a (#91): each star's reduced chi-square about its own median, against its own per-point errors
    (frames x stars), each point's term capped at `cap` so one bad point cannot make a star look variable. NaN for a
    star with fewer than 3 usable points."""
    with np.errstate(all="ignore"):
        z = (corrected - med[None, :]) / sigma
        terms = np.minimum(z ** 2, cap)
    terms = np.where(np.isfinite(terms), terms, np.nan)
    n = np.sum(np.isfinite(terms), axis=0)
    with np.errstate(all="ignore"):
        chi2 = np.nansum(terms, axis=0) / np.maximum(n - 1, 1)
    return np.where(n >= 3, chi2, np.nan)


CHI2_MEDIAN_1DOF = 0.4549364   # the median of a chi-square with one degree of freedom


def chi2_widening(corrected: np.ndarray, med: np.ndarray, sigma: np.ndarray, usable, exclude=None) -> np.ndarray:
    """2.4.0 step 7b (#115): per star, the factor its errors are widened by before the per-point cap: sqrt of the
    robust chi2nu that stars as bright show (median z^2 / 0.4549, the same running median over brightness as the
    scatter's), never below 1. 1 where it cannot be worked out."""
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # F4 edge rule: a star at the edge all night has no points
        z2 = ((corrected - med[None, :]) / sigma) ** 2
        robust = np.nanmedian(np.where(np.isfinite(z2), z2, np.nan), axis=0) / CHI2_MEDIAN_1DOF
    typical = typical_scatter(med, robust, usable, exclude=exclude)
    w = np.sqrt(np.clip(np.where(np.isfinite(typical), typical, 1.0), 1.0, None))
    return w


def chi2_level(chi2_limit: float, n_points) -> float:
    """2.4.0 step 7a (Fable M1): the excess chi2nu level for a star measured on n_points frames. chi2nu scatters by
    about sqrt(2 / (n - 1)) from noise alone, so on a short run (a scan of 10-30 stacks) the fixed level would list
    noise stars; the level is never under 1 + 5 x that spread (3.36 at 10 points, 2.89 at 15; from 24 points up
    2.5 stays). 0 (the test off) stays 0."""
    if not chi2_limit or chi2_limit <= 0:
        return 0.0
    try:
        n = float(n_points)
    except (TypeError, ValueError):
        return float(chi2_limit)
    if not math.isfinite(n) or n < 3:
        return float("inf")
    return max(float(chi2_limit), 1.0 + 5.0 * math.sqrt(2.0 / (n - 1.0)))


# 2.4.0 Fable review P4-1 (RESULTS-CHANGING for Discovery): the third Suspect test, a run. The scatter test is a MAD
# (blind to anything on under about a quarter of the frames) and the own-errors test caps each point at 5 sigma, so a
# deep eclipse caught on a few frames (an ingress at the end of the night) passed both. A star is a Suspect when
# RUN_MIN_POINTS or more consecutive points all sit beyond RUN_SIGMA x its own noise on the same side (fainter: an
# eclipse; brighter: a flare) and their mean offset is at least RUN_MIN_DEPTH mag. A cosmic ray or hot pixel is one
# point, so the cap's purpose is kept; three 3-sigma points in a row on one side happen by chance about 2.5e-9 per
# start, so pure noise never trips it.
RUN_SIGMA = 3.0
RUN_MIN_POINTS = 3
RUN_MIN_DEPTH = 0.01
RUN_FRAME_SHARE = 0.05   # independent review R3-1: a frame on which more of the usable stars than this are beyond
#                          RUN_SIGMA is a frame event (a pointing move, a cloud edge), left out of the run test


def run_test_frames(points: np.ndarray, med: np.ndarray, noise, usable) -> tuple:
    """Independent review R3-1: (points with frame-wide events set to NaN, their frame indices). On a frame where
    many stars are off at once (a short pointing move not lined up puts each star on other pixels for a few frames;
    correlated noise), each star gets its own offset, so a run there says nothing about the star."""
    points = np.asarray(points, dtype=float)
    use = np.asarray(usable, dtype=bool)
    if not use.any():
        return points, []
    noise = np.broadcast_to(np.asarray(noise, dtype=float), points.shape)
    with np.errstate(all="ignore"):
        z = np.abs(points - np.asarray(med, dtype=float)[None, :]) / noise
    off = np.sum((z > RUN_SIGMA) & use[None, :], axis=1)
    seen = np.sum(np.isfinite(z) & use[None, :], axis=1)
    bad = np.flatnonzero((seen >= 20) & (off > RUN_FRAME_SHARE * np.maximum(seen, 1)))
    if not bad.size:
        return points, []
    points = points.copy()
    points[bad, :] = np.nan
    return points, [int(k) for k in bad]


def longest_run(corrected: np.ndarray, med: np.ndarray, noise: np.ndarray, n_sigma: float = RUN_SIGMA,
                min_depth: float = RUN_MIN_DEPTH):
    """2.4.0 Fable review P4-1: per star, the longest run of consecutive measured points (NaN points are skipped, they
    do not break a run) that all lie beyond n_sigma x noise (frames x stars, or one number per star) on the same
    side of the star's median, and the run's mean offset in mag (+ = fainter, an eclipse; - = brighter). A run whose
    mean offset is under min_depth does not count. Returns (length, offset) arrays."""
    corrected = np.asarray(corrected, dtype=float)
    n_frames, n_stars = corrected.shape
    noise = np.broadcast_to(np.asarray(noise, dtype=float), corrected.shape)
    length = np.zeros(n_stars, dtype=int)
    depth = np.zeros(n_stars)
    with np.errstate(all="ignore"):
        dev = corrected - np.asarray(med, dtype=float)[None, :]
        z = dev / noise
    for j in range(n_stars):
        ok = np.isfinite(z[:, j])
        zj, dj = z[ok, j], dev[ok, j]
        best, best_d = 0, 0.0
        k = 0
        while k < zj.size:
            side = 1 if zj[k] > n_sigma else (-1 if zj[k] < -n_sigma else 0)
            if not side:
                k += 1
                continue
            e = k
            while e < zj.size and side * zj[e] > n_sigma:
                e += 1
            d = float(np.mean(dj[k:e]))
            if e - k > best and abs(d) >= min_depth:
                best, best_d = e - k, d
            k = e
        length[j], depth[j] = best, best_d
    return length, depth


def suspect_reason(excess: float, excess_chi2: float, factor_limit: float = SUSPECT_FACTOR,
                   chi2_limit: float = SUSPECT_EXCESS_CHI2, run: int = 0, scatter_ok: bool = True) -> str:
    """2.4.0 step 7a (#91): why a star is a Suspect: "scatter" (x normal at or over factor_limit), "own errors"
    (excess chi2nu at or over chi2_limit, which the caller sets per star with chi2_level), "both", or "" (not a
    Suspect). 2.4.0 Fable review P4-1: "run" when neither of those but `run` (longest_run) is RUN_MIN_POINTS or more.
    scatter_ok False (the star's scatter is under the 0.005 mag the first two tests need, P4-13) leaves only the run
    test."""
    by_scatter = scatter_ok and math.isfinite(excess) and excess >= factor_limit
    by_errors = scatter_ok and math.isfinite(excess_chi2) and chi2_limit > 0 and excess_chi2 >= chi2_limit
    if by_scatter and by_errors:
        return "both"
    if by_scatter or by_errors:
        return "scatter" if by_scatter else "own errors"
    return "run" if int(run or 0) >= RUN_MIN_POINTS else ""


def suspect_score(excess: float, excess_chi2: float, factor_limit: float = SUSPECT_FACTOR,
                  chi2_limit: float = SUSPECT_EXCESS_CHI2) -> float:
    """2.4.0 step 7a (#91): how far a star stands over the nearer of the two Suspect levels (1 = just at one of
    them), to list the Suspects and the near misses in one order."""
    a = excess / factor_limit if (math.isfinite(excess) and factor_limit > 0) else float("-inf")
    b = excess_chi2 / chi2_limit if (math.isfinite(excess_chi2) and chi2_limit > 0) else float("-inf")
    s = max(a, b)
    return s if math.isfinite(s) else float("-inf")


def suspect_by_text(result: dict, i: int) -> str:
    """2.4.0 Fable review P4-1: the Suspect by cell: the reason, and for a run what it was (dip = fainter)."""
    by = (result.get("suspect_by") or {}).get(i, "")
    run = (result.get("run") or {}).get(i)
    if by == "run" and run:
        n, d = run
        return f"run ({'dip' if d > 0 else 'brighter'}, {n} points)"
    return by


def suspect_score_run(score: float, run: int) -> float:
    """2.4.0 Fable review P4-1: a star listed by its run alone ranks as at least just at a level (1)."""
    return max(score, 1.0) if int(run or 0) >= RUN_MIN_POINTS else score


def scan_near_edge(pos, shape, sky_out: float) -> np.ndarray:
    """2.4.0 fit-in F4 (#115 edge rule, John 26 Nov): per star, True where its sky ring (out to sky_out px) runs past
    the frame edge on this frame. pos = (n, 2) x, y; shape = the frame's (rows, cols). 2.4.0 cleanup (#119): the ONE
    edge definition (sky_ring_past_edge is the same test for one star), for scan stars and comps alike."""
    p = np.asarray(pos, dtype=float).reshape(-1, 2)
    h, w = shape[:2]
    with np.errstate(invalid="ignore"):
        d = np.minimum(np.minimum(p[:, 0], p[:, 1]), np.minimum((w - 1) - p[:, 0], (h - 1) - p[:, 1]))
        return ~(d >= float(sky_out))   # NaN position counts as near the edge


def field_variability(inst: np.ndarray, min_fraction: float = 0.7, exclude=None, merr=None, floor=None,
                      near_edge=None) -> dict:
    """Variability statistics for every star in a field.

    inst: frames x stars instrumental magnitudes (NaN where unmeasured).
    Each frame's zero point is the median offset of the well-measured stars from their own
    medians, so clouds and airmass cancel. Scatter is the robust standard deviation
    (1.4826 x MAD). The expected scatter at each brightness is a running median of all stars;
    'excess' is scatter / expected, and real variables stand well above 1.
    2.4.0 step 7a (#91): merr (frames x stars predicted magnitude errors, scan_mag_errors) adds each star's chi2nu
    against its own errors (plus the frame zero-point error), the chi2nu stars as bright show that night (the same
    running median as the scatter's), and 'excess_chi2' = chi2nu / that. A night whose error model reads low lifts
    every star alike and cancels out.
    2.4.0 fit-in F4 (#115): floor (one magnitude error per frame, scan_error_floor, or one number for all frames) is
    added in quadrature to every star's error on that frame; None or 0 = no floor, as before.
    2.4.0 fit-in F4 (#115 edge rule, John 26 Nov): near_edge (frames x stars, True where the star's sky ring runs
    past the frame edge, scan_near_edge) keeps those points out of the own-errors test only: a star is not judged
    by its own errors on the frames where it sits at the edge (on 13 Nov 2026, 4 of the 7 ordinary stars the test
    listed were edge stars of a night that drifted 215 px). The scatter test and the light curve keep every point.
    'n_chi2' = the points the own-errors test used per star; 'edge_points' = the points it left out.
    """
    inst = np.asarray(inst, dtype=float)
    n_frames, n_stars = inst.shape
    star_med = np.nanmedian(inst, axis=0)
    good_count = np.sum(np.isfinite(inst), axis=0)
    usable = good_count >= max(5, min_fraction * n_frames)
    # Zero point per frame from usable stars, brightest half weighted by just using them.
    order = np.argsort(np.where(usable, star_med, np.inf))
    ref = order[: max(3, int(usable.sum() * 0.6))]
    zp = np.nanmedian(inst[:, ref] - star_med[ref][None, :], axis=1)
    zp = np.where(np.isfinite(zp), zp, 0.0)
    corrected = inst - zp[:, None]
    med = np.nanmedian(corrected, axis=0)
    mad = np.nanmedian(np.abs(corrected - med[None, :]), axis=0)
    scatter = 1.4826 * mad
    expected = typical_scatter(med, scatter, usable, exclude=exclude)
    excess = scatter / expected
    out = {
        "corrected": corrected,
        "median": med,
        "scatter": scatter,
        "expected": expected,
        "excess": excess,
        "usable": usable,
        "n_good": good_count,
        "zero_point": zp,
    }
    # 2.4.0 Fable review P4-1: the run test against the star's robust scatter (and, below, its own errors too)
    run_noise = np.where(np.isfinite(scatter) & (scatter > 0), scatter, np.nan)[None, :]
    run_points = corrected
    if near_edge is not None:
        _ne = np.asarray(near_edge, dtype=bool)
        if _ne.shape == inst.shape:
            run_points = np.where(_ne, np.nan, corrected)   # edge points prove nothing (F4 edge rule)
    if merr is not None:
        merr = np.asarray(merr, dtype=float)
        if merr.shape != inst.shape:
            raise ValueError("the error table does not match the magnitudes")
        zp_err = frame_zero_point_errors(inst, ref, star_med, zp)
        fl = np.zeros(n_frames)
        if floor is not None:
            fl = np.broadcast_to(np.asarray(floor, dtype=float), (n_frames,)).copy()
            fl = np.where(np.isfinite(fl) & (fl > 0), fl, 0.0)
        sigma = np.sqrt(merr ** 2 + zp_err[:, None] ** 2 + fl[:, None] ** 2)
        # 2.4.0 step 7b (#115, John 21 Nov: retune in 7b): normalise, then cap. The error model has no flat-field or
        # other floor, so on the brightest stars it reads low (typical chi2nu 5-10 there); capping each point at 5
        # sigma of THAT error compressed a bright low-amplitude variable under the level (Fable S1). Each star's
        # errors are first widened by the chi2nu stars as bright show that night (a robust first pass: the median
        # point's z^2 / 0.4549, the median of chi2 with one degree of freedom; never narrowed), so the cap is 5 sigma
        # of the field's real noise at that brightness. Retuned on the 13-14 Nov (97 frames) and quiet 8-9 Nov
        # GSC 03308-00462 nights: S033 2.89 -> 2.69 (still a Suspect at 2.5), 8 Nov unchanged (S033 0.91).
        judged, med_j = corrected, med
        edge_n = np.zeros(n_stars, dtype=int)
        if near_edge is not None:
            ne = np.asarray(near_edge, dtype=bool)
            if ne.shape != inst.shape:
                raise ValueError("the frame-edge table does not match the magnitudes")
            edge_n = np.sum(ne & np.isfinite(corrected), axis=0).astype(int)
            judged = np.where(ne, np.nan, corrected)
            # F4 review M1: the judged points are taken about their OWN median (the median of all points sits among
            # the edge values once a star spends half the night or more at the edge, which made it look variable);
            # and a star is not judged by its own errors on a handful of points (under 10, or under a third of its
            # points): its caution says to look at the curve instead
            n_all = np.sum(np.isfinite(corrected), axis=0)
            n_j = np.sum(np.isfinite(judged), axis=0)
            few = (n_j < 10) | (n_j * 3 < n_all)
            judged = np.where(few[None, :], np.nan, judged)
            with np.errstate(all="ignore"), warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                med_j = np.where(edge_n > 0, np.nanmedian(judged, axis=0), med)
        sigma = sigma * chi2_widening(judged, med_j, sigma, usable, exclude)[None, :]
        chi2 = chi2nu_against_errors(judged, med_j, sigma)
        chi2_expected = typical_scatter(med, chi2, usable, exclude=exclude)
        with np.errstate(all="ignore"):
            out["excess_chi2"] = chi2 / chi2_expected
        out.update({"chi2nu": chi2, "chi2_expected": chi2_expected, "zp_err": zp_err, "error_floor": fl,
                    "n_chi2": np.sum(np.isfinite(judged), axis=0).astype(int), "edge_points": edge_n})
        with np.errstate(all="ignore"):
            run_noise = np.fmax(run_noise, sigma)   # the larger of the two: a noisy star needs a deeper run
    run_points, out["run_frames_out"] = run_test_frames(run_points, med, run_noise, usable)   # review R3-1
    out["run"], out["run_depth"] = longest_run(run_points, med, run_noise)
    return out


def typical_scatter(mag, scatter, usable, half_width: float = 0.5, n_min: int = 5, clip: float = 2.5,
                    exclude=None):
    """2.2.12: the scatter a star of each brightness normally shows. A running median over the stars within
    ±half_width mag (at least n_min, at most an eighth of the field, nearest in magnitude first), so the bright end
    follows the bright stars instead of borrowing the fainter, noisier ones (on the HD 219134 field every star of
    8.7-10.5 mag sat below the old rank-window curve). Stars more than clip × the first curve (variables,
    artifacts) are left out of the second, final pass. exclude: stars (indices) evaluated but never used to build
    the curve (saturated stars)."""
    mag = np.asarray(mag, dtype=float)
    scatter = np.asarray(scatter, dtype=float)
    out = np.full(mag.size, np.nan)
    idx = np.where(np.asarray(usable, dtype=bool) & np.isfinite(scatter) & (scatter > 0) & np.isfinite(mag))[0]
    if not idx.size:
        return out
    if exclude is not None and len(exclude):
        pool0 = np.setdiff1d(idx, np.asarray(list(exclude), dtype=int))
        if pool0.size < n_min:
            pool0 = idx
    else:
        pool0 = idx
    k_max = max(n_min, pool0.size // 8)

    def curve(pool):
        res = np.full(mag.size, np.nan)
        pm = mag[pool]
        for s in idx:
            d = np.abs(pm - mag[s])
            take = min(max(int((d <= half_width).sum()), n_min), k_max, pool.size)
            nearest = np.argpartition(d, take - 1)[:take] if take < pool.size else np.arange(pool.size)
            res[s] = np.median(scatter[pool[nearest]])
        return res

    first = curve(pool0)
    keep = pool0[scatter[pool0] <= clip * first[pool0]]
    return curve(keep if keep.size >= n_min else pool0)


def scatter_curve_segments(mag, expected, max_gap: float = 0.75):
    """2.2.12: the typical-scatter curve as (mag, expected) segments, broken where no stars are for more than
    max_gap mag, so no line is drawn across an empty magnitude range (HD 219134 at 5.5 mag drew a flat line to
    8.7)."""
    mag = np.asarray(mag, dtype=float)
    expected = np.asarray(expected, dtype=float)
    ok = np.isfinite(mag) & np.isfinite(expected)
    m, e = mag[ok], expected[ok]
    order = np.argsort(m)
    m, e = m[order], e[order]
    if not m.size:
        return []
    cuts = np.where(np.diff(m) > max_gap)[0] + 1
    return [(a, b) for a, b in zip(np.split(m, cuts), np.split(e, cuts))]


def faint_limit(mag, expected, level: float = 0.25):
    """2.2.12: the default faintest magnitude: where the field's typical scatter reaches `level` mag for good
    (stars past it are too noisy to call variable). Found from the faint end, so a noisy group of bright stars can
    never set it. None when the faint end stays under the level, or no part of the field is under it."""
    mag = np.asarray(mag, dtype=float)
    expected = np.asarray(expected, dtype=float)
    ok = np.isfinite(mag) & np.isfinite(expected)
    if ok.sum() < 5:
        return None
    m, e = mag[ok], expected[ok]
    order = np.argsort(m)
    m, e = m[order], e[order]
    below = np.where(e < level)[0]
    if not below.size:
        return None
    k = int(below[-1])                 # the faintest star still under the level
    if k == m.size - 1:
        return None
    # Straight-line crossing between it and the next, fainter star (at or above the level).
    m0, m1, e0, e1 = m[k], m[k + 1], e[k], e[k + 1]
    return float(m0 + (level - e0) * (m1 - m0) / (e1 - e0)) if e1 > e0 else float(m1)


# 2.2.21 (#48): AAVSO's own VSX list API, asked when VizieR's copy of VSX does not answer. vsx.aavso.org answers
# scripts; www.aavso.org/vsx/ is behind a Cloudflare check (403), so it is only the second try.
VSX_API_HOSTS = ("https://vsx.aavso.org/index.php", "https://www.aavso.org/vsx/index.php")
VSX_CONE_TIMEOUT_S = 20.0   # 2.2.21 (nit c): per VizieR host for the variable check (CfA answers in a few seconds)


def parse_vsx_api_list(payload) -> list[dict]:
    """2.2.21 (#48): the VSX API's api.list answer ({"VSXObjects": {"VSXObject": [...]}}; {"VSXObjects": []} when
    nothing is there; one object may come as a dict) as fetch_vsx_cone's rows. Anything else raises ValueError."""
    if not isinstance(payload, dict) or "VSXObjects" not in payload:
        raise ValueError("VSX answered in an unexpected form")
    objs = payload.get("VSXObjects")
    if isinstance(objs, dict):
        objs = objs.get("VSXObject", [])
    if isinstance(objs, dict):
        objs = [objs]
    if not isinstance(objs, list):
        raise ValueError("VSX answered in an unexpected form")
    out = []
    for obj in objs:
        if not isinstance(obj, dict):
            continue
        try:
            ra = _angle(obj.get("RA2000", ""), hours=True)
            dec = _angle(obj.get("Declination2000", ""), hours=False)
        except (ValueError, IndexError, TypeError):
            continue
        out.append({"name": str(obj.get("Name") or ""), "type": str(obj.get("VariabilityType") or ""),
                    "period": _num(obj.get("Period")), "max": str(obj.get("MaxMag") or ""),
                    "min": str(obj.get("MinMag") or ""), "ra": ra, "dec": dec})
    return out


def fetch_vsx_api_cone(ra_deg: float, dec_deg: float, radius_deg: float, timeout: float = VSX_CONE_TIMEOUT_S):
    """2.2.21 (#48): known variables near a position from AAVSO's VSX API (not VizieR). Raises when no host answers
    with VSX's JSON (a Cloudflare check page is HTML, so it counts as no answer)."""
    import urllib.parse
    query = urllib.parse.urlencode({"view": "api.list", "ra": f"{ra_deg:.5f}", "dec": f"{dec_deg:.5f}",
                                    "radius": f"{radius_deg:.4f}", "format": "json"})
    errors = []
    for base in VSX_API_HOSTS:
        try:
            text = _http_get(f"{base}?{query}", timeout=timeout).decode("utf-8", errors="replace")
            return parse_vsx_api_list(json.loads(text))
        except Exception as exc:
            errors.append(f"{base}: {service_error_text(exc)}")
    raise ConnectionError("the VSX API did not answer (" + "; ".join(errors) + ")")


def fetch_vsx_cone(ra_deg: float, dec_deg: float, radius_deg: float) -> list[dict]:
    """Known variables near a position, from VizieR's copy of AAVSO VSX (B/vsx/vsx).
    2.2.21 (#48, #21): when VizieR does not answer, AAVSO's VSX API; then the last good answer for this spot from the
    lookup cache (the list then has .cache_note set). Raises ConnectionError("VSX not reached …") when all fail."""
    import lookup_cache
    key = lookup_cache.cone_key(ra_deg, dec_deg, radius_deg)
    try:
        rows = _vizier_query(
            "B/vsx/vsx", ra_deg, dec_deg, radius_deg,
            ["Name", "Type", "Period", "max", "n_max", "l_max", "min", "n_min", "l_min", "f_min", "RAJ2000",
             "DEJ2000"], "Name", 2000,
            timeout=VSX_CONE_TIMEOUT_S,
        )
        out = CatalogRows()
        for row in rows:
            try:
                ra = _angle(row.get("RAJ2000", ""), hours=True)
                dec = _angle(row.get("DEJ2000", ""), hours=False)
            except (ValueError, IndexError):
                continue
            # 2.4.0 #147: the magnitude with its band ("18.798 r"), as the VSX API gives it, for the magnitude check
            out.append({"name": row.get("Name", ""), "type": row.get("Type", ""), "period": _num(row.get("Period")),
                        "max": _vsx_mag_text(row.get("max", ""), row.get("n_max", ""), row.get("l_max", "")),
                        "min": _vsx_mag_text(row.get("min", ""), row.get("n_min", ""), row.get("l_min", ""),
                                             amplitude=str(row.get("f_min", "")).strip().upper() == "Y"),
                        "ra": ra, "dec": dec})   # Fable R1 M1: the amplitude flag and limits, as the API gives them
        if not getattr(rows, "incomplete", ""):
            lookup_cache.put("vsx_cone", key, list(out))
        return out
    except Exception as exc:
        first = exc
    try:
        out = CatalogRows(fetch_vsx_api_cone(ra_deg, dec_deg, radius_deg))
        out.via = "VSX API"
        lookup_cache.put("vsx_cone", key, list(out))
        return out
    except Exception as exc:
        second = exc
    cached, note = _from_cache("vsx_cone", key, first)
    if isinstance(cached, list):
        out = CatalogRows(v for v in cached if isinstance(v, dict) and "ra" in v and "dec" in v)
        out.cache_note = note
        return out
    raise ConnectionError(f"VSX not reached (VizieR: {service_error_text(first)}; VSX API: "
                          f"{str(second).splitlines()[0][:160]})")


def sky_separation_arcsec(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    d_ra = math.radians(((ra1 - ra2 + 180.0) % 360.0) - 180.0) * math.cos(math.radians((dec1 + dec2) / 2.0))
    d_dec = math.radians(dec1 - dec2)
    return math.degrees(math.hypot(d_ra, d_dec)) * 3600.0


# ---- 2.4.0 (#99): how far the frames point from the target, in plain words -------------------------------------
def great_circle_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """The angle between two sky positions in degrees, right at any distance (sky_separation_arcsec is for stars
    close together)."""
    r1, d1, r2, d2 = (math.radians(v) for v in (ra1, dec1, ra2, dec2))
    a = math.sin((d2 - d1) / 2.0) ** 2 + math.cos(d1) * math.cos(d2) * math.sin((r2 - r1) / 2.0) ** 2
    return math.degrees(2.0 * math.asin(min(1.0, math.sqrt(max(0.0, a)))))


def compass_from(ra1: float, dec1: float, ra2: float, dec2: float) -> str:
    """Which way position 2 lies from position 1 on the sky: north, north-east, east … (east = larger RA)."""
    r1, d1, r2, d2 = (math.radians(v) for v in (ra1, dec1, ra2, dec2))
    y = math.sin(r2 - r1) * math.cos(d2)
    x = math.cos(d1) * math.sin(d2) - math.sin(d1) * math.cos(d2) * math.cos(r2 - r1)
    bearing = math.degrees(math.atan2(y, x)) % 360.0   # 0 = north, 90 = east
    names = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")
    return names[int((bearing + 22.5) // 45.0) % 8]


def radec_colons(ra_deg: float, dec_deg: float) -> str:
    """'06:52:08 +18:12:51' (a true minus sign for southern declinations), to the nearest second."""
    total = int(round((ra_deg % 360.0) / 15.0 * 3600.0)) % 86400
    ra = f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"
    dsec = int(round(abs(dec_deg) * 3600.0))
    sign = "\u2212" if dec_deg < 0 and dsec else "+"
    return f"{ra} {sign}{dsec // 3600:02d}:{dsec % 3600 // 60:02d}:{dsec % 60:02d}"


def angle_words(deg: float) -> str:
    """An angle on the sky in the unit that reads best: 26.4°, 4′, 25″."""
    if deg >= 1.0:
        return f"{deg:.1f}°"
    if deg * 60.0 >= 1.0:
        arcmin = deg * 60.0
        return f"{arcmin:.0f}′" if arcmin >= 3.0 else f"{arcmin:.1f}′"
    return f"{max(deg * 3600.0, 1.0):.0f}″"


def target_vs_frame(ra_deg: float, dec_deg: float, shape: tuple, solution: dict) -> dict | None:
    """2.4.0 (#99): where the target lies relative to a solved frame. Returns None when the solution cannot say, else
    {"case": "on" | "near" | "far", "center": (RA deg, Dec deg) of the frame, "sep_deg": target to frame center,
    "field_deg": the frame's longer side, "beyond_deg": how far past the nearest edge (0 when on), "way": compass
    direction from the frame center to the target}. far = more than one field width beyond the edge."""
    try:
        h, w = int(shape[0]), int(shape[1])
        scale = float(solution["scale"]) * float(solution.get("scale_factor", 1.0))   # arcsec per pixel
        cra, cdec = pixel_to_sky((w - 1) / 2.0, (h - 1) / 2.0, solution)
        if not (scale > 0 and math.isfinite(scale) and math.isfinite(cra) and math.isfinite(cdec)):
            return None
        field = max(w, h) * scale / 3600.0
        sep = great_circle_deg(cra, cdec, ra_deg, dec_deg)
        out = {"center": (cra, cdec), "sep_deg": sep, "field_deg": field, "beyond_deg": 0.0, "case": "on",
               "way": compass_from(cra, cdec, ra_deg, dec_deg)}
        half_diag = 0.5 * math.hypot(w, h) * scale / 3600.0
        if sep > half_diag + field or sep > 20.0:
            # the flat-sky pixel mapping is not to be trusted this far out: the angle itself is the answer
            out.update(case="far", beyond_deg=max(0.0, sep - half_diag))
            return out
        x, y = sky_to_pixel(ra_deg, dec_deg, solution)
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        dx = max(0.0 - x, x - (w - 1), 0.0)
        dy = max(0.0 - y, y - (h - 1), 0.0)
        beyond = math.hypot(dx, dy) * scale / 3600.0
        if beyond > 0:
            out.update(case="far" if beyond > field else "near", beyond_deg=beyond)
        return out
    except Exception:
        return None


def format_radec(ra_deg: float, dec_deg: float) -> str:
    return _position_name("", ra_deg, dec_deg).strip().lstrip("J")


def channel_inst_mags(img: np.ndarray, stars: list["Star"], radius: float, sky_inner: float, sky_outer: float,
                      exptime: float, ring_rule_from: int = 0, aligned: bool = True) -> np.ndarray:
    """Instrumental magnitudes of a few stars in one debayered channel (NaN where it fails). 2.4.0 cleanup (#119):
    stars from index ring_rule_from on follow the one edge rule (the target, index 0 of a target + comps list, keeps
    the old aperture test: ring_rule_from=1). 2.4.0 (Fable P1c-5): on aligned frames a centering that moves a star
    more than recenter_jump_limit found another star, so the star is measured at its aligned position, as the
    comps are in reduce_frame (a spare or watch star walked onto a neighbor 9 px away, 1.3 mag bright)."""
    out = []
    jump_limit = recenter_jump_limit(radius) if aligned else float("inf")
    for i_star, star in enumerate(stars):
        try:
            x, y, moved = recenter(img, star.x, star.y, radius)
            if moved > jump_limit:
                x, y = star.x, star.y
            if (aperture_clip_reason(img.shape, x, y, radius, sky_inner, sky_outer)
                    or (i_star >= ring_rule_from and sky_ring_past_edge(img.shape, x, y, sky_outer))):
                # 2.3.0 (#50, #34): a spare or watch star off the edge (or clipped) is not measured in this frame (a
                # clipped value could later become a comp's through Use comps); it never stops the frame.
                # 2.4.0 cleanup (#119): the one edge rule, as for the comps (a spare may become one)
                out.append(float("nan"))
                continue
            m = measure_aperture(img, x, y, radius, sky_inner, sky_outer)
            out.append(inst_mag(m["flux"], exptime))
        except Exception:
            out.append(float("nan"))
    return np.array(out, dtype=float)


def differential_color(first: np.ndarray, second: np.ndarray) -> float:
    """(first - second) of the target (index 0) minus the mean of the comps (indices 1..)."""
    if len(first) < 2:
        return float("nan")
    comp = first[1:] - second[1:]
    comp = comp[np.isfinite(comp)]
    t = first[0] - second[0]
    if not comp.size or not math.isfinite(t):
        return float("nan")
    return float(t - comp.mean())


# ---- Color calibration from field stars ------------------------------------------------
#
# An OSC camera's green, red, and blue channels are not Johnson V, R, and B, so the raw
# channel color (blue - green) is not B-V. Field stars with catalog colors fix that: their
# catalog B-V plotted against their instrumental color lies on a straight line,
#     B-V = a + k * (instrumental color)
# and the slope k (the color term) belongs to the camera, filters, and optics, so it carries
# over from night to night. Each frame's instrumental colors are taken relative to the median
# star in that frame, so changing extinction and exposure cancel.

COLOR_CAL_FILE = os.path.join(os.path.expanduser("~"), ".shiloh_photometry_colorcal.json")
# key, catalog bands (first - second), channels (first - second)
COLOR_INDICES = (("bv", "B", "V", "blue", "green"), ("vr", "V", "R", "green", "red"))


def color_calibration_stars(placed: list, target_xy, radius: float, sky_outer: float, shape: tuple[int, int],
                            max_stars: int = 50) -> list:
    """Labeled chart stars that can anchor a color fit.

    Keeps stars with catalog B and V (R is used when present), inside the frame, away from the
    target, and with no catalog star brighter than 3 mag fainter inside 1.5 aperture radii
    (a blend would give a wrong color). Brightest first.
    """
    h, w = shape
    edge = sky_outer + 3
    out = []
    if not placed:
        return out
    # 2.2.14 (item 1): the crowding test for every star at once (a k-d tree), not every candidate against every
    # star in Python: with Gaia's thousands of stars merged in, the old O(n^2) loop stalled the window for seconds
    # when a run started with "Also measure R and B".
    xy = np.array([(float(x), float(y)) for x, y, _st in placed], dtype=float)
    vmag = np.array([_float_or_nan((st.get("mags") or {}).get("V", st.get("mag"))) for _x, _y, st in placed])
    crowded = crowded_flags(xy, vmag, 1.5 * radius, 3.0)
    for k, (x, y, star) in enumerate(placed):
        mags = star.get("mags") or {}
        if "V" not in mags or catalog_color(star, "bv")[0] is None:
            continue   # 2.2.14 (item 1): B and V from one catalog
        if star.get("variable"):
            continue
        if not (edge <= x < w - edge and edge <= y < h - edge):
            continue
        if target_xy is not None and math.hypot(x - target_xy[0], y - target_xy[1]) < 2 * radius:
            continue
        if not crowded[k]:
            out.append((x, y, star))
    out.sort(key=lambda item: item[2]["mags"]["V"])
    return out[:max_stars]


def crowded_flags(xy: np.ndarray, mags: np.ndarray, reach: float, dmag: float = 3.0) -> np.ndarray:
    """2.2.14 (item 1): crowded[i] is True when another star lies closer than `reach` px to star i and is not at least
    `dmag` fainter (or its magnitude is unknown). All pairs from one k-d tree query, so it is fast for thousands of
    stars (the same test the old per-star loops made)."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    mags = np.asarray(mags, dtype=float)
    out = np.zeros(len(xy), dtype=bool)
    if len(xy) < 2 or not (reach > 0):
        return out
    from scipy.spatial import cKDTree
    pairs = cKDTree(xy).query_pairs(float(np.nextafter(reach, 0.0)), output_type="ndarray")
    if pairs.size == 0:
        return out
    i, j = pairs[:, 0], pairs[:, 1]
    mi, mj = mags[i], mags[j]
    with np.errstate(invalid="ignore"):
        j_crowds_i = np.isnan(mj) | (mj < mi + dmag)
        i_crowds_j = np.isnan(mi) | (mi < mj + dmag)
    out[i[j_crowds_i]] = True
    out[j[i_crowds_j]] = True
    return out


def relative_colors(first: np.ndarray, second: np.ndarray) -> tuple[np.ndarray, float]:
    """Instrumental color (first - second) of every star in one frame, minus the frame's
    median star. Returns (relative colors, the median that was removed)."""
    color = np.asarray(first, dtype=float) - np.asarray(second, dtype=float)
    finite = color[np.isfinite(color)]
    if finite.size < 3:
        return np.full(color.shape, np.nan), float("nan")
    ref = float(np.median(finite))
    return color - ref, ref


COLOR_FIT_MAX_SCATTER = 0.15   # mag; a weighted fit looser than this is not used
COLOR_FIT_MAX_STAR_ERR = 0.08  # mag; stars whose own color is noisier than this are left out
COLOR_FIT_FLOOR = 0.03         # mag; catalog color errors and transformation mismatch


def robust_mean_err(values: np.ndarray, axis: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Median along an axis and its standard error (1.2533 x robust sigma / sqrt(n))."""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(values, axis=axis)
        mad = np.nanmedian(np.abs(values - np.expand_dims(med, axis)), axis=axis)
        n = np.sum(np.isfinite(values), axis=axis)
        err = 1.2533 * 1.4826 * mad / np.sqrt(np.maximum(n, 1))
    err = np.where(n >= 3, err, np.nan)
    return med, err


def fit_color_term(inst: np.ndarray, catalog: np.ndarray, min_stars: int = 5, clip: float = 3.0,
                   inst_err: np.ndarray | None = None, floor: float = COLOR_FIT_FLOOR,
                   max_scatter: float = COLOR_FIT_MAX_SCATTER) -> dict | None:
    """Weighted, outlier-resistant straight line catalog = a + k * inst.

    Each star is weighted by 1 / (its color error), where the error combines its own
    measured noise (inst_err, from frame-to-frame scatter) scaled by the slope, and a floor
    for catalog errors. Faint, noisy stars therefore count little, and stars noisier than
    COLOR_FIT_MAX_STAR_ERR are left out. Outliers (variables, blends, bad catalog colors)
    beyond clip x the normalized scatter are rejected. None if too few stars survive.

    Returns k, a, scatter (weighted rms about the line), k_err, n, n_rejected, range, and
    'problem' when the fit should not be trusted (narrow color range, slope far from 1, a
    poorly determined slope, or scatter above max_scatter).
    """
    # 2.2.16 (item 3): never raise. np.polyfit can fail ("SVD did not converge") on bad input; that killed the
    # photometry worker thread and lost the night. A failure comes back as {"failed": reason, "problem": reason}.
    try:
        return _fit_color_term(inst, catalog, min_stars, clip, inst_err, floor, max_scatter)
    except Exception as exc:   # LinAlgError, ValueError, ... : whatever it is, the run goes on
        return color_fit_failure(exc)


def color_fit_usable(fit) -> bool:
    """2.2.16 (item 3 review): a color fit whose k, a, scatter can be read and used (not None, failed or a problem)."""
    return (isinstance(fit, dict) and not fit.get("failed") and not fit.get("problem")
            and all(fit.get(k) is not None for k in ("k", "a", "scatter", "n")))


def color_fit_failure(exc) -> dict:
    """2.2.16 (item 3): a color fit that could not be done; 'problem' keeps every caller from using it."""
    reason = f"color fit failed: {type(exc).__name__}: {exc}" if isinstance(exc, BaseException) else f"color fit failed: {exc}"
    return {"failed": reason, "problem": reason, "n": 0, "n_rejected": 0, "n_noisy": 0}


def _fit_color_term(inst, catalog, min_stars, clip, inst_err, floor, max_scatter) -> dict | None:
    x = np.asarray(inst, dtype=float).ravel()
    y = np.asarray(catalog, dtype=float).ravel()
    if x.shape != y.shape:
        raise ValueError(f"{x.size} instrumental colors for {y.size} catalog colors")
    err = np.zeros_like(x) if inst_err is None else np.asarray(inst_err, dtype=float).ravel()
    if err.shape != x.shape:
        raise ValueError(f"{err.size} color errors for {x.size} stars")
    floor = float(floor) if np.isfinite(floor) and floor > 0 else COLOR_FIT_FLOOR   # 2.2.16 (item 3): weights > 0
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(err) & (err >= 0)
    n_noisy = 0
    if inst_err is not None:
        noisy = ok & (err > COLOR_FIT_MAX_STAR_ERR)
        n_noisy = int(noisy.sum())
        ok &= ~noisy
    if ok.sum() < min_stars:
        return None
    use = ok.copy()
    k, a = 1.0, 0.0
    sig = np.sqrt((k * err) ** 2 + floor ** 2)
    for _ in range(8):
        if use.sum() < min_stars:
            return None
        if float(np.ptp(x[use])) <= 0:   # 2.2.16 (item 3): all stars the same instrumental color: no line
            raise ValueError("all stars have the same instrumental color")
        k, a = np.polyfit(x[use], y[use], 1, w=1.0 / sig[use])
        if not (np.isfinite(k) and np.isfinite(a)):
            raise ValueError("the fit gave no finite line")
        sig = np.sqrt((k * err) ** 2 + floor ** 2)
        norm = (y - (a + k * x)) / sig
        spread = 1.4826 * float(np.median(np.abs(norm[use] - np.median(norm[use]))))
        new = ok & (np.abs(norm) < clip * max(spread, 1.0))
        if np.array_equal(new, use):
            break
        use = new
    if use.sum() < min_stars:
        return None
    if float(np.ptp(x[use])) <= 0:   # 2.2.16 (item 3)
        raise ValueError("all stars have the same instrumental color")
    k, a = np.polyfit(x[use], y[use], 1, w=1.0 / sig[use])
    if not (np.isfinite(k) and np.isfinite(a)):
        raise ValueError("the fit gave no finite line")
    res = y[use] - (a + k * x[use])
    wts = 1.0 / sig[use] ** 2
    n = int(use.sum())
    scatter = float(math.sqrt(np.sum(wts * res ** 2) / np.sum(wts) * n / max(n - 2, 1)))
    xm = float(np.sum(wts * x[use]) / np.sum(wts))
    sxx = float(np.sum(wts * (x[use] - xm) ** 2))
    chi2 = float(np.sum(wts * res ** 2)) / max(n - 2, 1)
    k_err = math.sqrt(max(chi2, 1.0) / sxx) if sxx > 0 else float("inf")
    lo, hi = float(np.min(y[use])), float(np.max(y[use]))
    problem = ""
    if hi - lo < 0.3:
        problem = f"the stars span only {hi - lo:.2f} mag in color"
    elif not (0.4 <= k <= 2.5):
        problem = f"the color term {k:.2f} is far from 1"
    elif k_err > 0.15:
        problem = f"the color term is poorly determined (±{k_err:.2f})"
    elif scatter > max_scatter:
        problem = f"the stars scatter {scatter:.2f} mag about the line (limit {max_scatter:.2f})"
    return {"k": float(k), "a": float(a), "scatter": scatter, "k_err": float(k_err), "n": n,
            "n_rejected": int(ok.sum() - n), "n_noisy": n_noisy, "range": [lo, hi], "problem": problem}


def color_fit_text(name: str, fit: dict | None) -> str:
    if not fit:
        return f"{name}: no fit"
    if fit.get("failed"):   # 2.2.16 (item 3)
        return f"{name}: {fit['failed']} — continuing without the color term"
    text = (f"{name} = {fit['a']:+.3f} + {fit['k']:.3f} x instrumental (±{fit['k_err']:.3f}), "
            f"{fit['n']} stars ({fit['n_rejected']} rejected, {fit.get('n_noisy', 0)} too noisy), "
            f"weighted scatter {fit['scatter']:.3f} mag, "
            f"catalog {fit['range'][0]:.2f} to {fit['range'][1]:.2f}")
    if fit.get("problem"):
        text += f"  NOT USED: {fit['problem']}"
    return text


def load_color_calibration(path: str | None = None) -> dict | None:
    path = path or COLOR_CAL_FILE   # beta review M1: read at call time (a beta has its own file)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and (data.get("bv") or data.get("vr")) else None
    except (OSError, ValueError):
        return None


def saved_color_for(saved: dict | None, camera: str = "", pattern: str = "", binning=None) -> tuple:
    """2.4.0 (#121, John 4 Dec): the saved color term only where it was made: (saved or None, why not). Never on
    frames that carry no color (a mono sensor: one channel, so every star has the same instrumental color and
    a slope times zero is just the comps' catalog color, not a measurement; WASP-43 b MOBS 6-7 Feb 2020 was
    "calibrated" with a term saved from John's ASI2600MC). Never from another camera (INSTRUME) or another Bayer
    pattern when the saved file names them; an older file that names neither is used as before on color frames.
    (Binning does not change a color term: not judged. `binning` is kept for the callers.)"""
    if not saved:
        return None, ""
    pat = str(pattern or "")
    if pat == MONO or _SENSOR.get("mono"):
        return None, "these frames are monochrome (one channel), so there is no color to calibrate"
    cam_s, cam = str(saved.get("camera") or ""), str(camera or "")
    if cam_s and cam and cam_s != cam:
        return None, f"it was made with {cam_s}, these frames are {cam}"
    pat_s = str(saved.get("pattern") or "")
    if pat_s and pat and pat_s != pat:
        return None, f"it was made with Bayer pattern {pat_s}, these frames use {pat}"
    return saved, ""


def save_color_calibration(cal: dict, path: str | None = None) -> None:
    path = path or COLOR_CAL_FILE
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cal, fh, indent=2)
    os.replace(tmp, path)


def apply_color_calibration(observations: list[Obs], fits: dict, comp_offsets: dict | None,
                            saved: dict | None, cat_colors: dict) -> dict:
    """Put each frame's target color on the catalog scale.

    fits: {"bv": fit or None, "vr": ...} from tonight's field stars.
    comp_offsets: {"bv": the comps' relative instrumental color, ...} measured with the fit.
    saved: an earlier calibration {"bv": fit, "vr": fit} (slope only is reused).
    cat_colors: {"bv": comps' catalog B-V or None, "vr": ...}.
    Returns {"bv": "field" | "saved" | "", "vr": ...}: which method each index used.
    """
    used = {}
    for key, *_ in COLOR_INDICES:
        fit = (fits or {}).get(key)
        offset = (comp_offsets or {}).get(key)
        old = (saved or {}).get(key)
        method = ""
        if color_fit_usable(fit) and offset is not None and math.isfinite(offset):
            method = "field"
        elif color_fit_usable(old) and cat_colors.get(key) is not None:
            method = "saved"
        for obs in observations:
            diff = obs.bv_diff if key == "bv" else obs.vr_diff
            if not math.isfinite(diff):
                continue
            if method == "field":
                value = fit["a"] + fit["k"] * (diff + offset)
            elif method == "saved":
                value = cat_colors[key] + old["k"] * diff
            else:
                continue
            setattr(obs, key, float(value))
        used[key] = method
    tag = ";".join(f"{key}={method}" for key, method in used.items() if method)
    for obs in observations:
        if math.isfinite(obs.bv) or math.isfinite(obs.vr):
            obs.color_cal = tag
    return used


def field_star_colors(first: np.ndarray, second: np.ndarray, catalog: np.ndarray,
                      frame_ok: np.ndarray | None = None) -> tuple[np.ndarray, dict | None, np.ndarray | None]:
    """Colors for every star in a field scan.

    first, second: frames x stars instrumental magnitudes in two channels (e.g. blue, green).
    catalog: each star's catalog color, NaN where unknown.
    frame_ok: frames to use (e.g. not clouded); all when None.
    Returns (relative instrumental color per star, fit, calibrated color per star or None).
    """
    first = np.atleast_2d(np.asarray(first, dtype=float))
    second = np.atleast_2d(np.asarray(second, dtype=float))
    if frame_ok is not None and np.sum(frame_ok) >= 5:
        first, second = first[frame_ok], second[frame_ok]
    rel = np.vstack([relative_colors(f, s)[0] for f, s in zip(first, second)])
    inst, inst_err = robust_mean_err(rel, axis=0)
    fit = fit_color_term(inst, catalog, inst_err=inst_err)
    calibrated = fit["a"] + fit["k"] * inst if color_fit_usable(fit) else None
    return inst, fit, calibrated


def color_method(obs: Obs, key: str) -> str:
    """'field', 'saved', or '' for one color index of one point (see apply_color_calibration)."""
    for part in (obs.color_cal or "").split(";"):
        name, _, method = part.partition("=")
        if name == key:
            return method
    return ""


def scan_cautions(result: dict, i: int) -> list[str]:
    """2.2.2: reasons to doubt a field-scan candidate (near saturation; biggest change at a flip or gap)."""
    out = []
    clipped = (result.get("clipped_some") or {}).get(i)   # 2.2.19 (#25): raw core clipped on a few frames
    if clipped:
        out.append(f"clipped on {clipped} frame{'s' if clipped != 1 else ''}: check linearity")
    elif i in set(result.get("near_sat") or []):
        out.append("near saturation: check linearity")
    if i in set(result.get("blended") or []):   # 2.2.19 (#26)
        out.append("blended neighbor: check")
    edge = (result.get("edge_points") or {}).get(i)   # 2.4.0 fit-in F4 (#115 edge rule)
    if edge:
        unit = "stack" if (result.get("suspects_where") or {}).get("points") == "stacks" else "frame"   # review nit
        out.append(f"at the frame edge on {edge} {unit}{'s' if edge != 1 else ''} (not judged by its own errors "
                   "there): check its light curve")
    # 2.4.0 Fable review P4-5: the "VSX period … outside the search" caution is retired here too (fit-in F4 widens
    # the search for a known variable and the plain line under the table says so)
    kind = (result.get("at_boundary") or {}).get(i)
    if kind == "flip":
        out.append("change begins at flip: check")
    elif kind == "recenter":   # 2.4.0 step 8 (#66)
        out.append("change begins at re-center: check")
    elif kind == "gap":
        out.append("change begins after a gap: check")
    noise = (result.get("noise_at_boundary") or {}).get(i)   # 2.2.7
    if noise == "flip" and kind != "flip":
        out.append("noise begins at flip: check")
    elif noise == "recenter" and kind != "recenter":   # 2.4.0 step 8 (#66)
        out.append("noise begins at re-center: check")
    elif noise == "gap" and kind != "gap":
        out.append("noise begins after a gap: check")
    return out


def scan_candidate_kind(result: dict, i: int) -> tuple[str, str]:
    """2.2.5: what a field-scan candidate is worth, and why: ("new", ""), ("known", "KNOWN (VSX): name type"),
    ("caution", "near saturation: check linearity"), or ("unchecked", "no sky positions: …"). A known star with a
    caution counts as known. The reason is shown when hovering over the mark."""
    vsx = result.get("vsx")
    hit = vsx[i] if vsx is not None and i < len(vsx) else None
    if hit:
        text = f"KNOWN ({hit.get('source', 'VSX')}): {hit.get('name', '')} {hit.get('type', '')}".strip()
        return "known", text
    cautions = scan_cautions(result, i)
    if cautions:
        return "caution", "Check first: " + "; ".join(cautions)
    if vsx is None:
        return "unchecked", "no sky positions, so not checked against VSX/SIMBAD (solve the field first)"
    text = not_in_sources_text(result.get("vsx_sources"))   # 2.2.21 (#48): "VSX not reached" when it was not
    gv = (result.get("gaia_var") or [])
    if i < len(gv) and gv[i]:
        # 2.4.0 Fable G-5 (John 6 Dec): what Gaia DR4 says, as a note; the mark stays "possible new" (new to VSX)
        text += f"; {gv[i]} (Outside data gives its period)"
    return "new", text


def gaia_scan_words(star: dict | None) -> str:
    """2.4.0 Fable G-5: "Gaia DR4: variable, short-timescale" for a field-scan star Gaia DR4 flags; "" otherwise."""
    gv = gaia_variability(star)
    if not gv:
        return ""
    flag = str(gv.get("flag") or "").upper()
    if flag not in ("VARIABLE", "POSSIBLE"):
        return ""
    cls = str(gv.get("cls") or "").strip().upper()
    words = ["variable" if flag == "VARIABLE" else "possibly variable"]
    if cls:
        words.append(GAIA_CLASS_WORDS.get(cls, cls.lower()))
    return "Gaia DR4: " + ", ".join(words)


def period_untestable(per: dict, span_days) -> bool:
    """#147/#148 build (c), John 17 Dec: a field-scan star's best period lies in the periodogram's gray zone ("longer
    than the data can test": over half the span of its data), so it is no period. span_days None: not judged."""
    try:
        p, span = float(per["period"]), float(span_days)
    except (KeyError, TypeError, ValueError):
        return False
    return math.isfinite(p) and math.isfinite(span) and span > 0 and p > span / 2.0


def scan_star_span(result: dict, i: int):
    """The span (days) of field-scan star i's measured points, as the periodogram's gray zone uses it; None when it
    cannot be read."""
    try:
        jd = np.asarray(result["jd"], dtype=float)
        lc = np.asarray(result["light_curves"], dtype=float)[:, i]
        ok = np.isfinite(lc) & np.isfinite(jd)
        return float(np.ptp(jd[ok])) if ok.sum() >= 2 else None
    except Exception:
        return None


def scan_period_value(per: dict, span_days=None):
    """2.2.19 (nit): a field-scan star's best period, or None when the best peak sits at the edge of the search (no
    period: a drift reads as the longest period searched, "20 d"), or (#147/#148 build c) longer than its data can
    test (period_untestable; span_days None: not judged)."""
    if not per or (per.get("ls") or {}).get("edge") or period_untestable(per, span_days):
        return None
    return per.get("period")


def write_scan_candidates(path: str, result: dict) -> None:
    """One row per Suspect (2.4.0 step 7a: the stars that stand out), ready to start a VSX new-variable submission.
    Step 7a (#91): with the excess chi2nu, why it is a Suspect, its Gaia DR3 ID and how many nights it was one."""
    by = result.get("suspect_by") or {}
    gaia = result.get("gaia") or []
    nights = result.get("suspect_nights") or {}
    ex2 = result.get("excess_chi2")
    with AsciiWriter(path) as fh:
        fh.write(created_line() + "\n")
        fh.write("rank,label,x,y,ra_deg,dec_deg,radec,mag,scatter,expected_scatter,excess,excess_chi2,suspect_by,"
                 "gaia_dr3,suspect_nights,best_period_days,period_power,b_minus_v,v_minus_r,color_method,vsx_name,"
                 "vsx_type,vsx_period,n_points,caution\n")
        for rank, i in enumerate(result["candidates"], 1):
            def num(v, fmt="{:.4f}"):
                return "" if v is None or not (isinstance(v, (int, float)) and math.isfinite(v)) else fmt.format(v)
            ra, dec = result["radec"][i] if result.get("radec") else (float("nan"), float("nan"))
            vsx = result["vsx"][i] if result.get("vsx") else None
            per = result["periods"].get(i, {})
            fh.write(",".join([
                str(rank), result["labels"][i], f"{result['xy'][i][0]:.1f}", f"{result['xy'][i][1]:.1f}",
                num(ra, "{:.6f}"), num(dec, "{:.6f}"),
                format_radec(ra, dec) if math.isfinite(ra) else "",
                num(result["mag"][i], "{:.3f}"), num(result["scatter"][i]), num(result["expected"][i]),
                num(result["excess"][i], "{:.2f}"),
                num(float(ex2[i]), "{:.2f}") if ex2 is not None and i < len(ex2) else "",
                by.get(i, ""), (gaia[i] if i < len(gaia) else "") or "", str(len(nights.get(i) or []) + 1) if i in by else "",
                num(scan_period_value(per, scan_star_span(result, i))), num(per.get("power"), "{:.3f}"),
                num(result["bv"][i], "{:.3f}") if result.get("bv") is not None else "",
                num(result["vr"][i], "{:.3f}") if result.get("vr") is not None else "",
                (result.get("color_method") or {}).get("bv", ""),
                (vsx or {}).get("name", "").replace(",", " "), (vsx or {}).get("type", "").replace(",", " "),
                num((vsx or {}).get("period")), str(int(result["n_good"][i])),
                "; ".join(scan_cautions(result, i)),
            ]) + "\n")


def write_scan_stars(path: str, result: dict) -> None:
    """2.2.9: every measured star of a field scan (what the scatter plot shows): position, magnitude, scatter, how
    much more it scatters than stars of its brightness, candidate kind, and any VSX/SIMBAD match."""
    cand_rank = {i: k for k, i in enumerate(result["candidates"], 1)}
    sat = set(result.get("saturated") or [])

    def num(v, fmt="{:.4f}"):
        return "" if v is None or not (isinstance(v, (int, float)) and math.isfinite(v)) else fmt.format(v)

    with AsciiWriter(path) as fh:
        fh.write(created_line() + "\n")
        # 2.4.0 step 7a (#91): excess_chi2; the Discovery stage is now called Suspect (suspect_rank, suspect_kind)
        fh.write("label,x,y,ra_deg,dec_deg,radec,mag,scatter,expected_scatter,excess,excess_chi2,suspect_rank,"
                 "suspect_kind,saturated,usable,best_period_days,vsx_name,vsx_type,n_points,caution\n")
        ex2 = result.get("excess_chi2")
        for i, label in enumerate(result["labels"]):
            ra, dec = result["radec"][i] if result.get("radec") else (float("nan"), float("nan"))
            vsx = result["vsx"][i] if result.get("vsx") else None
            per = (result.get("periods") or {}).get(i, {})
            kind = scan_candidate_kind(result, i)[0] if i in cand_rank else ""
            fh.write(",".join([
                str(label).replace(",", " "), f"{result['xy'][i][0]:.1f}", f"{result['xy'][i][1]:.1f}",
                num(ra, "{:.6f}"), num(dec, "{:.6f}"), format_radec(ra, dec) if math.isfinite(ra) else "",
                num(result["mag"][i], "{:.3f}"), num(result["scatter"][i]), num(result["expected"][i]),
                num(result["excess"][i], "{:.2f}"),
                num(float(ex2[i]), "{:.2f}") if ex2 is not None and i < len(ex2) else "",
                str(cand_rank.get(i, "")), kind,
                "yes" if i in sat else "", "yes" if result["usable"][i] else "no",
                num(scan_period_value(per, scan_star_span(result, i))),
                (vsx or {}).get("name", "").replace(",", " "), (vsx or {}).get("type", "").replace(",", " "),
                str(int(result["n_good"][i])), "; ".join(scan_cautions(result, i)).replace(",", ";"),
            ]) + "\n")


# ---- 2.4.0 step 7a (#92): the Suspect stage --------------------------------------------------------------------
# A Suspect lives only on its night's Discovery results (John, 15 Nov). Each night's Suspects are
# kept in <field>_<filter>_<date>_SHOBS-P_suspects.json in that night's Output folder, written when the scan ends and
# again when a star is added by hand; another night of the same field reads them to flag "Suspect again (N nights)".
SUSPECTS_SUFFIX = "_SHOBS-P_suspects.json"
SUSPECT_MATCH_ARCSEC = 3.0   # the same star on another night: within this, when no Gaia DR3 ID decides it
SUSPECTS_VERSION = 1


def suspect_entries(result: dict) -> list[dict]:
    """The night's Suspects as plain records for the suspects file: label, Gaia DR3 ID (the lasting ID, "" when the
    field was not solved with Gaia), position, magnitude, scatter, x normal, excess chi2nu, why ("scatter", "own
    errors", "both" or "by hand") and best period."""
    by = result.get("suspect_by") or {}
    gaia = result.get("gaia") or []
    radec = result.get("radec")
    ex2 = result.get("excess_chi2")
    out = []

    def num(v, nd):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return round(v, nd) if math.isfinite(v) else None

    for i in result.get("candidates") or []:
        ra, dec = radec[i] if radec else (None, None)
        per = (result.get("periods") or {}).get(i, {})
        out.append({
            "label": str(result["labels"][i]), "gaia_dr3": (gaia[i] if i < len(gaia) else "") or "",
            "ra_deg": num(ra, 6), "dec_deg": num(dec, 6),
            "x": num(result["xy"][i][0], 1), "y": num(result["xy"][i][1], 1),
            "mag": num(result["mag"][i], 3), "scatter": num(result["scatter"][i], 4),
            "excess": num(result["excess"][i], 2),
            "excess_chi2": num(ex2[i], 2) if ex2 is not None and i < len(ex2) else None,
            "suspect_by": by.get(i, "scatter"),
            "period_days": num(scan_period_value(per, scan_star_span(result, i)), 6),   # (c)
        })
        chk = (result.get("neighbor_checks") or {}).get(i)   # Check neighbors (Field scan page), saved
        if chk:
            out[-1]["neighbors"] = chk
    return out


def suspects_document(result: dict, field: str, night: str, filt: str, app_version: str) -> dict:
    """2.4.0 step 7a: the suspects file's content for one night's scan."""
    jd = [float(j) for j in np.ravel(np.asarray(result.get("jd") if result.get("jd") is not None else [], float))
          if math.isfinite(float(j))]
    return {
        "kind": "SHOBS-P Discovery suspects", "version": SUSPECTS_VERSION, "app": f"SHOBS-P {app_version}", "created": dtg(),
        "field": field, "night": night, "filter": filt,
        "jd_first": round(min(jd), 6) if jd else None, "jd_last": round(max(jd), 6) if jd else None,
        "levels": {"factor": result.get("excess_limit", SUSPECT_FACTOR),
                   "excess_chi2": result.get("chi2_limit", SUSPECT_EXCESS_CHI2)},
        "frames": int(result.get("frames") or 0), "stars": len(result.get("labels") or []),
        "suspects": suspect_entries(result),
    }


def read_suspects_file(path: str) -> dict | None:
    """A suspects file's content, or None when it cannot be read or is not one."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("kind") != "SHOBS-P Discovery suspects":
        return None
    if not isinstance(doc.get("suspects"), list):
        return None
    try:   # Fable S4: a later version's file is not read by this one
        if int(doc.get("version", 1)) > SUSPECTS_VERSION:
            return None
    except (TypeError, ValueError):
        return None
    doc["suspects"] = [e for e in doc["suspects"] if isinstance(e, dict)]
    for key in ("jd_first", "jd_last"):
        try:
            v = float(doc.get(key))
            doc[key] = v if math.isfinite(v) else None
        except (TypeError, ValueError):
            doc[key] = None
    doc["night"] = str(doc.get("night") or "")
    return doc


def suspects_field_name(out_folder: str, star_id: str = "") -> str:
    """2.4.0 step 7b (7a nit a, John 21 Nov): the name a night's suspects file carries: the FIELD FOLDER's name (the
    Output folder sits in the night folder, which sits in the field's folder: W:\\Variables\\<field>\\<night>\\Output),
    else the Star ID, else "field". A field folder at a drive's root level is not used (W:\\13Nov26\\Output)."""
    try:
        night_dir = os.path.dirname(os.path.abspath(out_folder)) if out_folder else ""
        field_dir = os.path.dirname(night_dir) if night_dir else ""
        if field_dir and field_dir != night_dir and os.path.dirname(field_dir) != field_dir:
            name = os.path.basename(field_dir.rstrip("\\/")).strip()
            if name and not name.endswith(":"):
                return name
    except (TypeError, ValueError):
        pass
    return str(star_id or "").strip() or "field"


def other_suspect_files(out_folder: str) -> list[str]:
    """The suspects files of the OTHER nights of the same field: the night's Output folder sits in the night folder,
    which sits in the field's folder (W:\\Variables\\<field>\\<night>\\Output), so the field's other night
    folders are searched one and two levels down (their Output, "SHOBS-P Output" or any results folder)."""
    import glob
    if not out_folder:
        return []
    here = os.path.normcase(os.path.abspath(out_folder))
    night_dir = os.path.dirname(os.path.abspath(out_folder))
    field_dir = os.path.dirname(night_dir)
    # Fable S6: never search a whole drive (an Output folder one level under the root: W:\\X\\Output)
    if not field_dir or field_dir == night_dir or os.path.dirname(field_dir) == field_dir:
        return []
    found = []
    base = glob.escape(field_dir)   # Fable S3: a field folder named "Field [A]" is not a character class
    for pattern in ("*" + SUSPECTS_SUFFIX, os.path.join("*", "*" + SUSPECTS_SUFFIX),
                    os.path.join("*", "*", "*" + SUSPECTS_SUFFIX)):
        for path in glob.glob(os.path.join(base, pattern)):
            if os.path.normcase(os.path.dirname(os.path.abspath(path))) != here:
                found.append(path)
    return sorted(set(found))


def same_suspect(a: dict, b: dict, tol_arcsec: float = SUSPECT_MATCH_ARCSEC) -> bool:
    """Whether two suspect records are the same star: the same Gaia DR3 ID when both have one, else within
    tol_arcsec on the sky. Records with neither are never matched (pixel positions move between nights)."""
    ga, gb = str(a.get("gaia_dr3") or "").strip(), str(b.get("gaia_dr3") or "").strip()
    if ga in GAIA_CATALOGS:   # Fable N8: a name with no source ID is no ID
        ga = ""
    if gb in GAIA_CATALOGS:
        gb = ""
    # 2.4.0 step 9b: IDs decide only within one release (a DR4 source_id is not a DR3 one); else the position
    if ga and gb and ga.rsplit(" ", 1)[0] == gb.rsplit(" ", 1)[0]:
        return ga == gb
    try:
        ra1, de1, ra2, de2 = (float(a["ra_deg"]), float(a["dec_deg"]), float(b["ra_deg"]), float(b["dec_deg"]))
    except (KeyError, TypeError, ValueError):
        return False
    if not all(math.isfinite(v) for v in (ra1, de1, ra2, de2)):
        return False
    return sky_separation_arcsec(ra1, de1, ra2, de2) <= tol_arcsec


def _same_night(doc: dict, night: str, jd_range) -> bool:
    """Fable S2: a document of TONIGHT (another filter's or a copy's Output folder in the same night folder): the
    same night label, or a JD range that overlaps tonight's."""
    if night and str(doc.get("night") or "") == night:
        return True
    try:
        a, b = float(doc.get("jd_first")), float(doc.get("jd_last"))
        lo, hi = float(jd_range[0]), float(jd_range[1])
    except (TypeError, ValueError, IndexError):
        return False
    return all(math.isfinite(v) for v in (a, b, lo, hi)) and a <= hi and lo <= b


def suspect_repeats(entries: list[dict], others: list[dict], night: str = "", jd_range=None) -> list[list[str]]:
    """2.4.0 step 7a: for each of tonight's suspect entries, the other nights (their "night" labels, oldest first by
    jd_first) where the same star was a Suspect too. others = the other nights' suspects documents; documents of
    tonight itself (night label, or jd_range overlapping) are left out (Fable S2)."""
    docs = [d for d in others if d and not _same_night(d, night, jd_range)]
    docs.sort(key=lambda d: (d.get("jd_first") is None, d.get("jd_first") or 0.0))
    out = []
    for e in entries:
        seen = []
        for d in docs:
            if any(same_suspect(e, s) for s in d.get("suspects") or []):
                label = str(d.get("night") or "another night")
                if label not in seen:
                    seen.append(label)
        out.append(seen)
    return out


def suspect_again_text(n_other_nights: int) -> str:
    """'Suspect again (N nights)' with N counting tonight, or '' for a first-time Suspect."""
    return f"Suspect again ({n_other_nights + 1} nights)" if n_other_nights > 0 else ""


def write_scan_lightcurves(path: str, result: dict) -> None:
    """Every star's zero-pointed light curve, long format (one row per star per frame)."""
    corrected = result["light_curves"]
    with AsciiWriter(path) as fh:
        fh.write(created_line() + "\n")
        fh.write("label,jd,mag\n")
        for i, label in enumerate(result["labels"]):
            for j, jd in enumerate(result["jd"]):
                v = corrected[j, i]
                if math.isfinite(v):
                    fh.write(f"{label},{jd:.6f},{v:.4f}\n")


# ---- Credits --------------------------------------------------------------------------
# Every library, catalog, service, and published method the app relies on. Acknowledgement
# sentences in quotes are the wording each source asks for, copied from its own pages.
# When a feature adds a new component, its credit is added here in the same build.

CREDITS = [
    ("Software", [
        ("Astropy", "FITS input, time and Julian Dates, coordinates and airmass, units, sigma clipping, Lomb-Scargle.",
         "\"This work made use of Astropy: a community-developed core Python package and an ecosystem of tools "
         "and resources for astronomy.\" Astropy Collaboration 2013, A&A 558, A33; 2018, AJ 156, 123; 2022, ApJ 935, 167.",
         "https://www.astropy.org"),
        ("photutils", "Aperture photometry, sky annuli, centroids, FWHM and elongation.",
         "Bradley, L. et al., photutils: an Astropy package for detection and photometry of astronomical sources. "
         "Zenodo, doi:10.5281/zenodo.596036.", "https://photutils.readthedocs.io"),
        ("ccdproc", "Bias, dark, and flat calibration.",
         "Craig, M. et al., ccdproc: CCD data reduction software. Zenodo, doi:10.5281/zenodo.1069648.",
         "https://ccdproc.readthedocs.io"),
        ("NumPy", "Array math throughout.", "Harris, C. R. et al. 2020, Nature 585, 357.", "https://numpy.org"),
        ("SciPy", "Star detection filters.", "Virtanen, P. et al. 2020, Nature Methods 17, 261.", "https://scipy.org"),
        ("Matplotlib", "All plots and image displays.", "Hunter, J. D. 2007, Computing in Science & Engineering 9, 90.",
         "https://matplotlib.org"),
        # 2.4.0 fit-in F2 (m133, John 24 Nov): the site's time zone from its latitude and longitude
        ("tzfpy", "The site's time zone from its latitude and longitude (frames from another site).",
         "ringsaturn, tzfpy (MIT License). Time zone boundaries from "
         "timezone-boundary-builder (Evan Siroky), built from OpenStreetMap data: (c) OpenStreetMap contributors, "
         "Open Database License (ODbL).",
         "https://github.com/ringsaturn/tzfpy"),
    ]),
    ("Catalogs and services", [
        ("Gaia DR4 and DR3 (ESA)", "Comparison stars, positions, proper motions, Johnson V/B/R synthetic photometry, "
         "field stars for color calibration (DR4 for new work from 2.4.0; DR3 for series made with it, and the deep "
         "part from VizieR).",
         "\"This work has made use of data from the European Space Agency (ESA) mission Gaia, processed by the Gaia "
         "Data Processing and Analysis Consortium (DPAC). Funding for the DPAC has been provided by national "
         "institutions, in particular the institutions participating in the Gaia Multilateral Agreement.\" "
         "Gaia Collaboration, Prusti et al. 2016, A&A 595, A1; Gaia Collaboration, Vallenari et al. 2023, A&A 674, A1; "
         "Gaia Collaboration, Montegriffo et al. 2023, A&A 674, A33 (synthetic photometry). Gaia Data Release 4 "
         "(2 December 2026): cite the Gaia DR4 papers as listed on ESA's Gaia DR4 page "
         "(https://www.cosmos.esa.int/web/gaia/data-release-4).",
         "https://www.cosmos.esa.int/gaia"),
        ("APASS (AAVSO)", "Comparison stars, Johnson B and V and Sloan g', r', i' (2.2.17), field stars for B-V calibration.",
         "\"This research was made possible through the use of the AAVSO Photometric All-Sky Survey (APASS), funded "
         "by the Robert Martin Ayers Sciences Fund and NSF AST-1412587.\" Henden, A. A. et al. 2016, VizieR II/336.",
         "https://www.aavso.org/apass"),
        ("Tycho-2", "Bright comparison stars.", "Høg, E. et al. 2000, A&A 355, L27.", "https://cdsarc.cds.unistra.fr/viz-bin/cat/I/259"),
        ("AAVSO VSX", "Target lookup, catalog periods, and the known-variable check of comparison stars, spares, watch "
         "stars, and field scans.",
         "Watson, C. L., Henden, A. A. & Price, A. 2006, Society for Astronomical Sciences Annual Symposium 25, 47.",
         "https://vsx.aavso.org"),
        ("AAVSO Variable Star Plotter", "AAVSO comparison-star sequences and chart IDs.",
         "American Association of Variable Star Observers.", "https://app.aavso.org/vsp/"),
        ("SIMBAD (CDS)", "Target coordinates and proper motion; known and suspected variables (object types) used to vet "
         "comparison stars, spares, and field scans (TAP service); name lookup for Add a star (watch stars).",
         "\"This research has made use of the SIMBAD database, CDS, Strasbourg Astronomical Observatory, France.\" "
         "Wenger, M. et al. 2000, A&AS 143, 9.", "https://simbad.cds.unistra.fr"),
        ("NASA Exoplanet Archive", "Planet lookup in Transits mode: period, T0, duration, depth, Rp/R*, a/R*, impact "
         "parameter, host star (Planetary Systems Composite table, TAP service); the planet's TESS TOI status "
         "(TOI table, TFOPWG disposition; 2.2.21).",
         "\"This research has made use of the NASA Exoplanet Archive, which is operated by the California Institute of "
         "Technology, under contract with the National Aeronautics and Space Administration under the Exoplanet "
         "Exploration Program.\" Akeson, R. L. et al. 2013, PASP 125, 989.",
         "https://exoplanetarchive.ipac.caltech.edu"),
        ("ExoFOP (TESS)", "Lookup of TESS Objects of Interest not yet in the Exoplanet Archive; the ExoFOP package "
         "is laid out for its time-series uploads.",
         "\"This research has made use of the Exoplanet Follow-up Observation Program (ExoFOP; DOI: 10.26134/ExoFOP5) "
         "website, which is operated by the California Institute of Technology, under contract with the National "
         "Aeronautics and Space Administration under the Exoplanet Exploration Program.\"",
         "https://exofop.ipac.caltech.edu/tess/"),
        # 2.2.21 (item 14): ExoClock's planet list (priority, recent observations, smallest telescope).
        ("ExoClock", "The planet's ExoClock priority and recent observations at planet lookup (planet list, read "
         "once a day); the Save for ExoClock file is laid out for its upload form.",
         "Kokori, A. et al. 2023, ApJS 265, 4 (ExoClock Project III); Kokori, A. et al. 2022, ApJS 258, 40 (II); "
         "Kokori, A. et al. 2022, Experimental Astronomy 53, 547 (I).", "https://www.exoclock.space"),
        # 2.4.0 Fable review P4-17: the three surveys Outside data… asks (Field scan page)
        ("ZTF light curves (IRSA)", "Outside data…: ZTF light curves at a field-scan star's position, from the NASA/IPAC "
         "Infrared Science Archive (IRSA). Covers the sky north of about Dec -30.",
         "Bellm, E. C. et al. 2019, PASP 131, 018002; Masci, F. J. et al. 2019, PASP 131, 018003. Acknowledgement "
         "wording for ZTF and IRSA: see the link.", "https://irsa.ipac.caltech.edu/Missions/ztf.html"),
        ("TESS Quick-Look Pipeline (MAST)", "Outside data…: the TIC star at the position, the TESS sectors that covered "
         "it (TESScut) and the QLP light curves (MAST high-level science product).",
         "Huang, C. X. et al. 2020, RNAAS 4, 204; Huang, C. X. et al. 2020, RNAAS 4, 206; Kunimoto, M. et al. 2021, "
         "RNAAS 5, 234. Acknowledgement wording for TESS and MAST: see the link.",
         "https://archive.stsci.edu/hlsp/qlp"),
        ("ATLAS variable stars", "Outside data…: the ATLAS variable-star catalog's periods and class at the position "
         "(through VizieR, J/AJ/156/241). Covers the sky north of about Dec -30.",
         "Heinze, A. N. et al. 2018, AJ 156, 241; Tonry, J. L. et al. 2018, PASP 130, 064505.",
         "https://vizier.cds.unistra.fr/viz-bin/VizieR?-source=J/AJ/156/241"),
        ("VizieR (CDS)", "Access to APASS, Tycho-2, Gaia DR3, and VSX.",
         "\"This research has made use of the VizieR catalogue access tool, CDS, Strasbourg Astronomical Observatory, "
         "France (DOI : 10.26093/cds/vizier).\" Ochsenbein, F. et al. 2000, A&AS 143, 23.",
         "https://vizier.cds.unistra.fr"),
    ]),
    ("Methods", [
        ("Lomb-Scargle periodogram", "Period search.",
         "Lomb, N. R. 1976, Ap&SS 39, 447; Scargle, J. D. 1982, ApJ 263, 835; VanderPlas, J. T. 2018, ApJS 236, 16.", ""),
        ("Gaia G, BP-RP to Johnson V", "V for Gaia stars when the ESA archive is unavailable.",
         "Riello, M. et al. 2021, A&A 649, A3.", ""),
        # 2.2.17 (item 1): Sloan filters.
        ("Gaia G, BP-RP to SDSS g, r, i, z", "Sloan magnitudes for Gaia stars without synthetic SDSS photometry "
         "(no value outside each relation's color range).",
         "Gaia DR3 documentation, section 5.5.1 (Carrasco, J. M. & Bellazzini, M.), Tables 5.8 and 5.10; Riello, M. et "
         "al. 2021, A&A 649, A3.",
         "https://gea.esac.esa.int/archive/documentation/GDR3/Data_processing/chap_cu5pho/cu5pho_sec_photSystem/cu5pho_ssec_photRelations.html"),
        ("Gaia DR3 synthetic SDSS photometry", "Sloan magnitudes of Gaia stars (Gaia Synthetic Photometry Catalogue).",
         "Gaia Collaboration, Montegriffo, P. et al. 2023, A&A 674, A33.", ""),
        ("SDSS to primed Sloan system", "Puts SDSS-system magnitudes on the primed g', r', i', z' system of APASS "
         "and AAVSO sequences.", "Tucker, D. L. et al. 2006, Astron. Nachr. 327, 821.", ""),
        ("Sloan limb darkening", "Quadratic limb-darkening coefficients for transit fits in Sloan filters.",
         "Claret, A. 2004, A&A 428, 1001 (VizieR J/A+A/428/1001, table 4).", ""),
        ("Tycho BT, VT to Johnson B, V", "Johnson magnitudes for Tycho-2 stars.",
         "ESA 1997, The Hipparcos and Tycho Catalogues, ESA SP-1200.", ""),
        ("HJD and BJD_TDB", "Heliocentric and barycentric times in exports (computed with Astropy).",
         "Eastman, J., Siverd, R. & Gaudi, B. S. 2010, PASP 122, 935.", ""),
        ("B-V to temperature", "Approximate temperature from color.", "Ballesteros, F. J. 2012, EPL 97, 34008.", ""),
        ("Color transformation", "Color terms that put the OSC channel colors on the Johnson B-V and V-R scales, "
         "fitted to field stars with catalog colors.",
         "Henden, A. A. & Kaitchuck, R. H. 1982, Astronomical Photometry (Van Nostrand Reinhold).", ""),
        ("Luminance weights", "Clear (CV) channel from an OSC frame.", "ITU-R Recommendation BT.601.", ""),
        ("Transit light curve", "Transit model: the exact formula for a planet crossing a star with quadratic limb "
         "darkening (any geometry, grazing included), written for SHOBS-P; its elliptic integrals by Bulirsch's "
         "method.",
         "Mandel, K. & Agol, E. 2002, ApJ 580, L171; Bulirsch, R. 1969, Numer. Math. 13, 305; Seager, S. & "
         "Mallen-Ornelas, G. 2003, ApJ 585, 1038 (durations).", ""),
        ("Limb-darkening parametrization", "q1, q2 sampling that keeps the stellar profile physical; broad priors near "
         "V-band values for the star's temperature.",
         "Kipping, D. M. 2013, MNRAS 435, 2152; Claret, A. 2000, A&A 363, 1081.", ""),
        ("MCMC sampler", "Affine-invariant ensemble sampler (stretch move), written for SHOBS-P, for every transit fit.",
         "Goodman, J. & Weare, J. 2010, Comm. App. Math. Comp. Sci. 5, 65; Foreman-Mackey, D. et al. 2013, PASP 125, 306.", ""),
        ("Red noise (time-averaging beta)", "Transit error bars scaled for correlated noise.",
         "Pont, F., Zucker, S. & Queloz, D. 2006, MNRAS 373, 231; Winn, J. N. et al. 2008, ApJ 683, 1076.", ""),
        # 2.3.0 (#52): the Swarthmore Transit Finder link and the Moon went with Tonight's transits and the planner;
        # the low-precision Sun stays for the approximate BJD of a report with no site.
        ("Sun position", "Approximate BJD_TDB of a report's times when the report has no site (low-precision "
         "formulae).",
         "U.S. Naval Observatory & HM Nautical Almanac Office, The Astronomical Almanac (low-precision formulae).", ""),
        ("EXOTIC and Exoplanet Watch", "SHOBS-P reads EXOTIC's AAVSO exoplanet reports to compare fits, and writes "
         "the same report format (and uses its filter names, e.g. SI for Sloan i'). No EXOTIC code is used.",
         "Zellem, R. T. et al. 2020, PASP 132, 054401. EXOTIC is developed by Exoplanet Watch, a citizen science project "
         "managed by NASA's Jet Propulsion Laboratory.", "https://exoplanets.nasa.gov/exoplanet-watch/"),
        ("FITS World Coordinate System", "Plate solutions written in the FITS header (TAN projection), used to "
         "place catalog stars without a target.",
         "Greisen, E. W. & Calabretta, M. R. 2002, A&A 395, 1061; Calabretta, M. R. & Greisen, E. W. 2002, A&A 395, 1077.",
         "https://fits.gsfc.nasa.gov/fits_wcs.html"),
        ("SIP distortion convention", "Optical distortion terms in header plate solutions.",
         "Shupe, D. L. et al. 2005, ASP Conf. Ser. 347, 491.", ""),
        ("Scintillation noise", "The atmospheric twinkling term added to each point's error bar (2.2.2), from "
         "the telescope aperture, airmass, exposure time and site elevation.",
         "Young, A. T. 1967, AJ 72, 747; Osborn, J. et al. 2015, MNRAS 452, 1707 (modified Young approximation).", ""),
        # 2.2.17 (item 8): photon noise in electrons.
        ("CCD equation", "Each point's photon and sky noise in electrons (camera gain EGAIN, binning, debayer and "
         "flat accounted for), including the sky-level error term.",
         "Merline, W. J. & Howell, S. B. 1995, Experimental Astronomy 6, 163.", ""),
        # 2.4.0 (#104): the gain measured from the night's sky.
        ("Gain from the night's sky", "The camera gain when the headers give none (and a check of EGAIN): a smooth "
         "background model and a source mask on each sampled frame, the difference of neighboring frames, and "
         "the read noise from the darks first (idea by Mike Fitzgerald, EXOTIC, 2026); a photon-transfer line over "
         "the night as the cross-check.",
         "Janesick, J. R. 2007, Photon Transfer, SPIE Press (doi:10.1117/3.725073); background and segmentation "
         "from photutils (Bradley, L. et al.).", ""),
        # 2.2.17 (item 10): honest period significance.
        ("False-alarm probability", "Periodogram FAP; for long periods a night-counting check (permutation test on "
         "the nightly means) so a few nights cannot look significant.",
         "Baluev, R. V. 2008, MNRAS 385, 1279.", ""),
        ("Bootstrap resampling", "Uncertainties and the 'clear winner' test in the aperture test (frames resampled "
         "with replacement, the same frames for every aperture).",
         "Efron, B. 1979, Annals of Statistics 7, 1.", ""),
        # 2.2.14 (item 13): times of maximum / minimum.
        ("Kwee-van Woerden method", "Times of maximum and minimum (Variables Output, Time of max/min…): the "
         "branches folded about trial times, with its error estimate; checked against a local polynomial with "
         "bootstrap errors and a Fourier series at the catalog period, and O−C against VSX elements.",
         "Kwee, K. K. & van Woerden, H. 1956, Bull. Astron. Inst. Netherlands 12, 327.", ""),
        # 2.2.15 (item 13): display stretch.
        ("Asinh stretch", "Display stretch on the Blink and Photometry images (asinh option; display only).",
         "Lupton, R. H., Gunn, J. E. & Szalay, A. S. 1999, AJ 118, 1406.", ""),
        ("Median absolute deviation", "Robust scatter of light curves in the aperture test, comp health, and field scans.",
         "Hampel, F. R. 1974, JASA 69, 383; Rousseeuw, P. J. & Croux, C. 1993, JASA 88, 1273.", ""),
        ("AAVSO Extended File Format", "Variable-star report files.", "American Association of Variable Star Observers.",
         "https://www.aavso.org/aavso-extended-file-format"),
    ]),
    # Fable review X-19: the sister SHOBS apps whose files SHOBS-P 2.4.0 reads (each only a convenience: SHOBS-P works
    # fully without them), in the citation form all four use
    ("SHOBS apps", [
        ("SHOBS-FLUX", "The camera profile's linear limit, saturation and bench gain (the gain used when the headers "
         "give no EGAIN and the night's sky cannot measure it), read through the shared shobs_profile.py; SHOBS-P also "
         "writes the on-sky logs SHOBS-FLUX reads.",
         "Armbrust, J. W., and Shiloh Hill Observatory, SHOBS-FLUX: Shiloh Hill Observatory Optical System "
         "Characterization, Zenodo, doi:10.5281/zenodo.24115980 (all versions).",
         "https://github.com/SHOBS-S/SHOBS-FLUX"),
        ("SHOBS-DATA", "The library folder the file pickers open in, and the night's quality check shown on the Input "
         "page, read through the shared shobs_data_link.py.",
         "Armbrust, J. W., and Shiloh Hill Observatory, SHOBS-DATA: Shiloh Hill Observatory Data Ingest and "
         "Library, Zenodo, doi:10.5281/zenodo.24841136 (all versions).", "https://github.com/SHOBS-S/SHOBS-DATA"),
    ]),
]


def credits_text() -> str:
    lines = []
    for section, items in CREDITS:
        lines.append(section.upper())
        lines.append("")
        for name, use, cite, url in items:
            lines.append(f"{name}")
            lines.append(f"  Used for: {use}")
            lines.append(f"  {cite}")
            if url:
                lines.append(f"  {url}")
            lines.append("")
    return "\n".join(lines)


# ---- Calibration frames mixed in with the lights --------------------------------------

_CAL_TYPES = ("bias", "zero", "dark", "flat", "master", "offset")


def is_calibration_frame(path: str, header: dict | None = None) -> str:
    """Return a short reason if this file is a bias/dark/flat or a master, else ''."""
    name = os.path.basename(path).lower()
    for word in ("master", "bias", "dark", "flat"):
        if name.startswith(word) or f"_{word}" in name.split("light")[0]:
            return f"file name says {word}"
    if header is None:
        try:
            header = read_header(path)
        except Exception:
            header = {}
    kind = str((header or {}).get("IMAGETYP", "") or (header or {}).get("FRAMETYP", "")).strip().lower()
    if kind and any(word in kind for word in _CAL_TYPES) and "light" not in kind:
        return f"IMAGETYP = {kind}"
    return ""


def split_lights(paths: list[str], verdict=None) -> tuple[list[str], list[tuple[str, str]], str]:
    """(lights to use, [(skipped path, reason)], note for the log).

    Master frames are always skipped. Individual bias/dark/flat files mixed in with lights are
    skipped too. But when most of the folder is labeled bias/dark/flat, the night's lights were
    almost certainly saved with the wrong image type by the capture software, so they are all
    kept and the note says so. 2.2.17 (round 2): `verdict` (path -> reason) lets a caller cache the header reads.
    """
    keep, skipped, labelled = [], [], []
    for path in paths:
        reason = (verdict or is_calibration_frame)(path)
        if not reason:
            keep.append(path)
        elif "master" in reason or os.path.basename(path).lower().startswith("master"):
            skipped.append((path, reason))
        else:
            labelled.append((path, reason))
    note = ""
    candidates = len(keep) + len(labelled)
    sure = False
    if labelled and len(labelled) > 0.5 * candidates:
        try:   # 2.4.0 (#158): an observatory's own frame type is right even when most of the folder is calibration
            sure = lco_header.is_lco(read_header(labelled[0][0]))
        except Exception:
            sure = False
    if labelled and len(labelled) > 0.5 * candidates and not sure:
        keep = sorted(keep + [p for p, _ in labelled])
        note = (f"{len(labelled)} of {candidates} files in the Lights folder are labeled as calibration frames "
                f"({labelled[0][1]}). That is most of the folder, so they are treated as lights; the capture "
                "software probably saved this night with the wrong image type.")
    else:
        skipped.extend(labelled)
    return keep, skipped, note


# ---- Binning --------------------------------------------------------------------------

def bin_points(observations: list[Obs], values: list[float], interval_minutes: float | None,
               scint: dict | None = None) -> list[dict]:
    """Average points by night (interval None) or by time bins of `interval_minutes` within a night.

    Each bin: jd (mean), value (mean), err (standard error from the scatter, never smaller than
    the typical point error over sqrt(n)), n, night. Bins with fewer than 3 points are dropped.
    """
    groups: dict[tuple, list[int]] = {}
    for i, (obs, v) in enumerate(zip(observations, values)):
        if not math.isfinite(v):
            continue
        if interval_minutes:
            key = (obs.night, math.floor(obs.jd * 1440.0 / interval_minutes))
        else:
            key = (obs.night,)
        groups.setdefault(key, []).append(i)
    bins = []
    for key, idx in groups.items():
        if len(idx) < 3:
            continue
        vals = np.array([values[i] for i in idx], dtype=float)
        errs = np.array([point_err(observations[i], scint) for i in idx], dtype=float)
        n = len(idx)
        sem = float(np.std(vals, ddof=1) / math.sqrt(n))
        floor = float(np.nanmedian(errs) / math.sqrt(n)) if np.isfinite(errs).any() else 0.0
        bins.append({
            "jd": float(np.mean([observations[i].jd for i in idx])),
            "value": float(np.mean(vals)),
            "err": max(sem, floor),
            "n": n,
            "night": key[0],
        })
    bins.sort(key=lambda b: b["jd"])
    return bins


# ---- Time systems ---------------------------------------------------------------------

TIME_SYSTEMS = ("JD_UTC", "HJD_UTC", "BJD_TDB")


# Fable P3-15: the site height used when none is given. It moves HJD/BJD by about 10 microseconds per 3 km, far
# below anything SHOBS-P reports, so it is immaterial; callers that know the Elevation box pass it (height_m).
DEFAULT_SITE_HEIGHT_M = 300.0


def convert_times(jd_utc: np.ndarray, system: str, ra_deg: float | None, dec_deg: float | None,
                  lat: float | None, lon: float | None, height_m: float | None = None) -> np.ndarray:
    """Geocentric JD (UTC) to HJD (UTC) or BJD (TDB), using Astropy's light-travel-time model.

    BJD_TDB is the standard for exoplanet and timing work (Eastman et al. 2010).
    Needs the target RA/Dec and the site; raises ValueError if they are missing.
    """
    jd_utc = np.asarray(jd_utc, dtype=float)
    if system == "JD_UTC":
        return jd_utc
    if None in (ra_deg, dec_deg, lat, lon):
        raise ValueError("HJD and BJD need the target RA/Dec and the site latitude/longitude on the Input page")
    try:
        h = float(height_m) if height_m is not None else DEFAULT_SITE_HEIGHT_M
        h = h if math.isfinite(h) else DEFAULT_SITE_HEIGHT_M
    except (TypeError, ValueError):
        h = DEFAULT_SITE_HEIGHT_M
    site = EarthLocation(lat=lat * u.deg, lon=lon * u.deg, height=h * u.m)
    times = Time(jd_utc, format="jd", scale="utc", location=site)
    target = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg)
    if system == "HJD_UTC":
        return (times.utc + times.light_travel_time(target, kind="heliocentric")).jd
    if system == "BJD_TDB":
        return (times.tdb + times.light_travel_time(target, kind="barycentric")).jd
    raise ValueError(f"Unknown time system {system}")


# ---- Times of maximum / minimum and O-C (2.2.14 item 13) --------------------------------
# 2.2.14 (item 13): the time of a light-curve extremum from one night, three ways (Kwee & van Woerden 1956; a local
# polynomial with bootstrap errors; a Fourier series at a known period as a cross-check), its O-C against catalog
# (VSX) or typed elements, and a CSV of times that grows night by night into an O-C diagram. Works on the light
# curve alone (any camera, solved or not); HJD/BJD need RA/Dec (typed, looked up, or from the solve).

EXTREMUM_COLUMNS = ("star", "type", "hjd", "bjd_tdb", "jd_utc", "error_d", "error_min", "method", "cycle", "o_c_d",
                    "o_c_min", "period_d", "epoch", "elements", "night", "n_points", "window_min", "kvw_jd",
                    "kvw_err", "poly_jd", "poly_err", "fourier_jd", "fourier_err", "time_note", "note",
                    # 2.4.0 step 8 (#90): the period the error's noise model used, and where it came from ('series',
                    # 'times CSV', 'VSX', 'Period box', or 'none' = timed without one: the error may be low). Added at
                    # the end, so the older columns keep their places; rows saved before 2.4.0 have them blank.
                    "noise_period_d", "noise_period_source",
                    # review N3: the period the noise model was really fitted at (noise_period_d tuned to the night;
                    # the same as noise_period_d when it was not tuned). Blank in rows saved before it.
                    "noise_period_used_d")

ECLIPSING_TYPES = ("EA", "EB", "EW", "E", "ELL")


def extremum_kind_for(var_type: str) -> str:
    """'min' for eclipsing binaries (their elements count minima), 'max' for pulsators and the rest."""
    head = _re.split(r"[^A-Za-z]", str(var_type or "").strip().upper())[0]
    return "min" if head in ECLIPSING_TYPES else "max"


def extremum_half_cycles(kind, var_type=None) -> bool:
    """Fable P3-13: whether a minimum may sit at a half cycle (a secondary eclipse). Only for an eclipsing star, or
    when the star's type is not known (it may be one). A pulsator's minimum timed against the elements of its maxima
    (the only elements VSX has for it) keeps whole cycles; its O-C then reads the minimum's phase offset plainly."""
    if str(kind or "").strip().lower() != "min":
        return False
    vt = str(var_type or "").strip()
    return not vt or extremum_kind_for(vt) == "min"


def extremum_cycle_args(kind, var_type=None) -> dict:
    """o_minus_c's cycle rule for a time of maximum or minimum: half cycles for a minimum of an eclipsing star (or a
    star of unknown type); for a pulsator's minimum, the cycle of the maximum before it (independent review R2-1)."""
    half = extremum_half_cycles(kind, var_type)
    return {"half_cycles": half, "after_max": str(kind or "").strip().lower() == "min" and not half}


def _running_median(t: np.ndarray, m: np.ndarray, width: float) -> np.ndarray:
    lo = np.searchsorted(t, t - width / 2.0, side="left")
    hi = np.searchsorted(t, t + width / 2.0, side="right")
    return np.array([np.median(m[a:b]) for a, b in zip(lo, hi)])


def _clean_sorted(t, m):
    t = np.asarray(t, dtype=float)
    m = np.asarray(m, dtype=float)
    ok = np.isfinite(t) & np.isfinite(m)
    t, m = t[ok], m[ok]
    order = np.argsort(t)
    return t[order], m[order]


def extremum_window(t, m, kind: str = "max", t_guess: float | None = None, period: float | None = None,
                    depart: float = 0.35) -> dict:
    """Locate one extremum roughly and choose a window around it.

    The curve is smoothed with a running median; the extremum is the brightest (kind 'max', smallest magnitude) or
    faintest point of the smoothed curve (near t_guess when given: within a quarter period, or a quarter of the
    night). The half-width is where the smoothed curve has moved `depart` x the night's amplitude from the extreme,
    taking the nearer side so the window is symmetric (Kwee-van Woerden needs both branches).
    Returns {"t0", "half_width", "amplitude", "short_side": '' | 'before' | 'after', "n_before", "n_after"}."""
    t, m = _clean_sorted(t, m)
    if t.size < 12:
        raise ValueError("too few points to find an extremum (need 12 or more)")
    dt = float(np.median(np.diff(t))) if t.size > 1 else 0.0
    span = float(t[-1] - t[0])
    width = max(7.0 * dt, 0.03 * period if period else 0.02 * span)
    sm = _running_median(t, m, width)
    sign = -1.0 if kind == "max" else 1.0     # brighter = smaller magnitude
    if t_guess is not None and math.isfinite(t_guess):
        reach = 0.25 * period if period else 0.25 * span
        near = np.abs(t - t_guess) <= reach
        if not near.any():
            raise ValueError("no points near the expected time")
        idx = np.where(near)[0]
        i0 = int(idx[np.argmax(sign * sm[idx])])
    else:
        i0 = int(np.argmax(sign * sm))
    amp = float(np.max(sm) - np.min(sm))
    if not amp > 0:
        raise ValueError("the light curve is flat; no extremum to time")
    level = depart * amp

    def reach_side(step):
        k = i0
        while 0 <= k + step < t.size:
            k += step
            if abs(sm[k] - sm[i0]) >= level:
                return abs(t[k] - t[i0]), True
        return abs(t[k] - t[i0]), False

    d_before, ok_before = reach_side(-1)
    d_after, ok_after = reach_side(+1)
    short = "" if ok_before and ok_after else ("before" if not ok_before else "after")
    hw = min(d_before, d_after)
    t0 = float(t[i0])
    n_before = int(np.sum((t >= t0 - hw) & (t < t0)))
    n_after = int(np.sum((t > t0) & (t <= t0 + hw)))
    return {"t0": t0, "half_width": float(hw), "amplitude": amp, "short_side": short,
            "n_before": n_before, "n_after": n_after, "cadence": dt}


def kwee_van_woerden(t, m, t_guess: float, half_width: float, n_trial: int = 201) -> dict:
    """Time of a symmetric extremum by Kwee & van Woerden (1956, BAN 12, 327).

    For trial times T the curve is folded about T and S(T) = mean of (m(T + tau) - m(T - tau))^2 over pairs tau =
    cadence, 2 x cadence ... half_width (linear interpolation between the measured points). S is smallest where the
    two branches match; a parabola S = aT^2 + bT + c through the trials around the smallest S gives
    T0 = -b / 2a and sigma^2 = (4ac - b^2) / (4a^2 (Z - 1)) with Z = N / 4 (N measured points within half_width),
    as in the paper. Returns {"t", "err", "n", "s_min"}; raises ValueError when the window is not covered."""
    t, m = _clean_sorted(t, m)
    hw = float(half_width)
    dt = float(np.median(np.diff(t))) if t.size > 2 else 0.0
    if not (hw > 0 and dt > 0):
        raise ValueError("Kwee-van Woerden: no window")
    shift = 0.5 * hw
    lo_t, hi_t = max(t_guess - shift, t[0] + hw), min(t_guess + shift, t[-1] - hw)
    if hi_t <= lo_t:
        raise ValueError("Kwee-van Woerden: the extremum is not covered on both sides")
    taus = np.arange(1, int(hw / dt) + 1) * dt
    if taus.size < 3:
        raise ValueError("Kwee-van Woerden: too few points in the window")
    trials = np.linspace(lo_t, hi_t, n_trial)
    s = np.array([np.mean((np.interp(T + taus, t, m) - np.interp(T - taus, t, m)) ** 2) for T in trials])
    k = int(np.argmin(s))
    half = max(3, n_trial // 10)
    a_, b_ = max(0, k - half), min(n_trial, k + half + 1)
    if b_ - a_ < 5:
        raise ValueError("Kwee-van Woerden: the minimum of S is at the edge of the search")
    x = trials[a_:b_] - trials[k]
    a, b, c = np.polyfit(x, s[a_:b_], 2)
    if not a > 0:
        raise ValueError("Kwee-van Woerden: S has no minimum here")
    t0 = float(trials[k] - b / (2.0 * a))
    n = int(np.sum(np.abs(t - t0) <= hw))
    z = n / 4.0
    var = (4.0 * a * c - b * b) / (4.0 * a * a * (z - 1.0)) if z > 1 else float("nan")
    return {"t": t0, "err": float(math.sqrt(var)) if var > 0 else float("nan"), "n": n,
            "s_min": float(c - b * b / (4.0 * a))}


def _poly_extreme(x, y, degree: int, kind: str, limit: float = 0.85):
    coef = np.polyfit(x, y, degree)
    roots = np.roots(np.polyder(coef))
    cand = [float(r.real) for r in roots if abs(r.imag) < 1e-9 and abs(r.real) <= limit]
    if not cand:
        return None, coef
    vals = np.polyval(coef, cand)
    pick = int(np.argmin(vals)) if kind == "max" else int(np.argmax(vals))
    # Must be a true extremum of the right kind (second derivative sign).
    second = np.polyval(np.polyder(coef, 2), cand[pick])
    if (kind == "max" and second <= 0) or (kind == "min" and second >= 0):
        return None, coef
    return cand[pick], coef


def poly_extremum(t, m, t_guess: float, half_width: float, kind: str = "max", degree: int | None = None,
                  n_boot: int = 500, seed: int = 1, block_minutes: float = 5.0, noise=None) -> dict:
    """Time of an extremum from a polynomial fitted to the points within half_width of t_guess.

    The degree (2-5) is chosen by the Bayesian information criterion unless given; the error is the scatter of the
    extremum over n_boot bootstrap resamples of the points (Efron 1979), with half the change when the degree goes
    up by one added in quadrature (the model's own uncertainty on an asymmetric peak).
    2.2.14 review: the bootstrap treats the points as independent, so with red noise (seeing, guiding, thin cloud) it
    was ~4x too small; it is multiplied by the residuals' time-averaging beta (Pont et al. 2006; Winn et al. 2008).
    Returns {"t", "err", "boot_err", "model_err", "beta", "degree", "n"}."""
    t, m = _clean_sorted(t, m)
    hw = float(half_width)
    sel = np.abs(t - t_guess) <= hw
    x, y = (t[sel] - t_guess) / hw, m[sel]
    n = int(x.size)
    if n < 8:
        raise ValueError("polynomial: too few points in the window")
    free_degree = degree is None
    if free_degree:
        degree = _bic_degree(x, y)
    x0, _ = _poly_extreme(x, y, degree, kind)
    if x0 is None:
        raise ValueError("polynomial: no extremum inside the window")
    model_err = 0.0
    if n >= degree + 7:
        x1, _ = _poly_extreme(x, y, degree + 1, kind)
        if x1 is not None:
            model_err = 0.5 * abs(x1 - x0) * hw
    rng = np.random.default_rng(seed)
    boots = []
    # 2.2.14 review: a moving-block bootstrap of the residuals (blocks of ~block_minutes added back onto the fitted
    # curve at the same times), so noise correlated over minutes (seeing, guiding, thin cloud) is resampled together
    # and widens the spread as it should; with white noise it is the ordinary residual bootstrap.
    cad = float(np.median(np.diff(t[sel]))) if n > 1 else 0.0
    blk = int(max(1, min(n // 4, round(block_minutes / 1440.0 / cad)))) if cad > 0 else 1
    fit = np.polyval(np.polyfit(x, y, degree), x)
    res = y - fit
    # The window's own residuals hide red noise (the polynomial bends into it); the whole night's residuals about a
    # Fourier series at the period (noise=) show it, so their blocks are used when given.
    pool = np.asarray(noise, dtype=float) if noise is not None else res
    pool = pool[np.isfinite(pool)]
    prayer_bead = False
    if pool is not res and pool.size >= 2 * n:
        # Whole-night residuals: each draw is one stretch of real noise as long as the window ("prayer bead" style,
        # cf. Desert et al. 2009 for transit times), so correlations of any length up to the window survive.
        blk = n
        prayer_bead = True
    if pool.size < blk + 1:
        pool = res
        prayer_bead = False
    for _ in range(int(n_boot)):
        starts = rng.integers(0, pool.size - blk + 1, int(math.ceil(n / blk)))
        idx = (starts[:, None] + np.arange(blk)[None, :]).ravel()[:n]
        yb = fit + pool[idx]
        # Review: the degree is chosen again on every resample, so a degree that flips with the noise (3, 4 or 5 on
        # a HADS maximum) widens the spread as it widens the real scatter.
        xb, _ = _poly_extreme(x, yb, _bic_degree(x, yb) if free_degree else degree, kind)
        if xb is not None:
            boots.append(xb)
    boots = np.asarray(boots)
    if boots.size < max(20, n_boot // 4):
        raise ValueError("polynomial: the bootstrap could not find the extremum often enough")
    # What the residuals still hide (a fit bends into minutes-long noise): their time-averaging beta, taken at the
    # worst bin length up to half the window (whole-night residuals when given, else the window's own).
    # Fable P3-2: only for the window's own (or short-block) residuals. A prayer-bead draw of whole-night stretches
    # already carries the correlated noise into the spread, so multiplying by beta as well counted red noise twice
    # (quoted errors ~3x the real scatter on nights of two cycles or more in the house simulation).
    beta = 1.0 if prayer_bead else _red_beta_max(pool, max(2, n), min_bins=4)
    boot_err = float(np.std(boots, ddof=1)) * hw * beta
    return {"t": float(t_guess + x0 * hw), "err": float(math.hypot(boot_err, model_err)), "boot_err": boot_err,
            "model_err": float(model_err), "beta": float(beta), "degree": int(degree), "n": n}


def _bic_degree(x, y) -> int:
    """Polynomial degree 2-5 with the smallest Bayesian information criterion (2 when too few points)."""
    n = len(x)
    best = None
    for d in range(2, 6):
        if n < d + 6:
            break
        coef = np.polyfit(x, y, d)
        rss = float(np.sum((np.polyval(coef, x) - y) ** 2))
        bic = n * math.log(max(rss, 1e-30) / n) + (d + 1) * math.log(n)
        if best is None or bic < best[0]:
            best = (bic, d)
    return best[1] if best else 2


def _red_beta_max(resid, max_bin: int, min_bins: int = 6) -> float:
    """2.2.14 review: time-averaging beta (Pont et al. 2006; Winn et al. 2008) of evenly spaced residuals, the
    largest over bin lengths 2 .. max_bin points with at least min_bins bins; 1 for white noise (never below 1)."""
    r = np.asarray(resid, dtype=float)
    r = r[np.isfinite(r)]
    s1 = float(np.std(r)) if r.size else 0.0
    best = 1.0
    if r.size < 20 or s1 <= 0:
        return best
    for nb in range(2, int(max_bin) + 1):
        m = r.size // nb
        if m < min_bins:
            break
        means = r[: m * nb].reshape(m, nb).mean(axis=1)
        best = max(best, float(np.std(means)) / (s1 / math.sqrt(nb) * math.sqrt(m / (m - 1.0))))
    return best


def _red_beta(t, resid, span_days: float) -> float:
    """2.2.14 review: transit_core.red_noise_beta on fit residuals, averaging over up to half the window (<= 30 min)."""
    import transit_core as _tc
    t = np.asarray(t, dtype=float)
    if t.size < 20:
        return 1.0
    cad = float(np.median(np.diff(t)))
    try:
        return float(_tc.red_noise_beta(t, resid, cad, max_minutes=min(30.0, max(2.0, span_days * 1440.0))))
    except Exception:
        return 1.0


def _fourier_design(t, period, n_harm, t_ref):
    ph = 2.0 * math.pi * (np.asarray(t) - t_ref) / period
    cols = [np.ones_like(ph)]
    for k in range(1, n_harm + 1):
        cols += [np.cos(k * ph), np.sin(k * ph)]
    return np.vstack(cols).T


def fourier_extremum(t, m, period: float, t_guess: float, kind: str = "max", n_harm: int | None = None,
                     n_boot: int = 200, seed: int = 2) -> dict:
    """Cross-check: a Fourier series at a known period (harmonics chosen by BIC, up to 8) fitted to the whole night,
    and the time of its extremum within a quarter period of t_guess. Error from refits with the residuals
    resampled. Returns {"t", "err", "n_harm", "rms", "n"}."""
    t, m = _clean_sorted(t, m)
    if not (period and period > 0):
        raise ValueError("Fourier: needs a period")
    n = t.size
    t_ref = float(t_guess)
    if n_harm is None:
        best = None
        for h in range(1, 9):
            if n < 2 * h + 8:
                break
            a = _fourier_design(t, period, h, t_ref)
            coef, *_ = np.linalg.lstsq(a, m, rcond=None)
            rss = float(np.sum((a @ coef - m) ** 2))
            bic = n * math.log(max(rss, 1e-30) / n) + (2 * h + 1) * math.log(n)
            if best is None or bic < best[0]:
                best = (bic, h)
        if best is None:
            raise ValueError("Fourier: too few points")
        n_harm = best[1]
    a = _fourier_design(t, period, n_harm, t_ref)
    coef, *_ = np.linalg.lstsq(a, m, rcond=None)
    model = a @ coef
    resid = m - model
    grid = t_ref + np.linspace(-0.25, 0.25, 2001) * period
    g = _fourier_design(grid, period, n_harm, t_ref)

    def extreme(c):
        v = g @ c
        return float(grid[int(np.argmin(v)) if kind == "max" else int(np.argmax(v))])

    t0 = extreme(coef)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(int(n_boot)):
        cb, *_ = np.linalg.lstsq(a, model + rng.choice(resid, n, replace=True), rcond=None)
        boots.append(extreme(cb))
    beta = _red_beta(t, resid, 0.25 * period)   # 2.2.14 review: red noise, as for the polynomial
    err = float(np.std(boots, ddof=1)) * beta if len(boots) > 1 else float("nan")
    return {"t": t0, "err": err, "beta": float(beta), "n_harm": int(n_harm),
            "resid": resid,
            "rms": float(np.sqrt(np.mean(resid ** 2))), "n": int(n)}


def _five_minute_means(t, m):
    edges = np.arange(t[0], t[-1] + 5.0 / 1440.0, 5.0 / 1440.0)
    which = np.digitize(t, edges)
    keys = np.unique(which)
    return (np.array([t[which == k].mean() for k in keys]), np.array([m[which == k].mean() for k in keys]))


TUNE_MIN_CYCLES = 2.0   # review S1: the noise period is tuned only on a night of at least this many cycles


def tune_noise_period(t, m, period: float, reach: float = 0.20, n_harm: int = 3) -> float:
    """2.4.0 step 8 (#90): the period near `period` (within +-reach) whose Fourier series fits this night best, for
    the Time of max/min noise model. The error should need only an approximate period, but a Fourier series held at
    a period that is a little off cannot follow a night of more than one cycle: the star's own variation is left in
    the residuals and counted as noise (simulated HADS nights of 6-8 h: a period 2% off doubled the error, 5% off
    made it 4-5 times too large, a one-day alias 10 times). So the period is tuned on the night's 5-minute means
    (n_harm harmonics; steps of 1% of a cycle's slip across the night) wherever the night covers at least two cycles
    (review S1: with less than two, a free period lets the series follow the night's slow noise too, and the error
    comes out too small); a shorter night uses the given period as it is. Returns the tuned period, or `period`
    itself when the night is too short or too sparse to tune it."""
    t, m = _clean_sorted(t, m)
    if not (period and period > 0) or t.size < 12:
        return period
    span = float(t[-1] - t[0])
    if span < TUNE_MIN_CYCLES * period:
        return period
    tb, mb = _five_minute_means(t, m)
    if tb.size < 2 * n_harm + 8:
        return period
    step = 0.01 * period / span
    n = int(reach / step)
    best = None
    for k in range(-n, n + 1):
        p = period * (1.0 + k * step)
        if span < 1.05 * p:
            continue
        a = _fourier_design(tb, p, n_harm, tb[0])
        coef, *_ = np.linalg.lstsq(a, mb, rcond=None)
        rss = float(np.sum((a @ coef - mb) ** 2))
        if best is None or rss < best[0]:
            best = (rss, p)
    return float(best[1]) if best else period


EXTREMUM_MIN_SIDE = 5            # points needed on each side of an extremum inside the half-window


def _extremum_side_counts(t, t0: float, hw: float):
    """#148: the points before / after t0 within hw (the half-window used, typed or automatic)."""
    t = np.asarray(t, dtype=float)
    return int(np.sum((t >= t0 - hw) & (t < t0))), int(np.sum((t > t0) & (t <= t0 + hw)))


def measure_extremum(t, m, kind: str = "max", period: float | None = None, t_guess: float | None = None,
                     half_width: float | None = None, n_boot: int = 500, seed: int = 1,
                     window_period="same", tune_period: bool = False, period_source: str = "") -> dict:
    """One night's time of maximum or minimum (JD of the input times): the local polynomial with its bootstrap error
    is adopted; Kwee-van Woerden and (with a period) a Fourier series are measured alongside as checks.
    2.4.0 step 8 (#90): `period` is the period of the error's noise model and of the Fourier check (approximate is
    enough with tune_period=True, see tune_noise_period and extremum_noise_period); `window_period` is the elements'
    period, which only sets where the extremum is looked for around t_guess (default: the same as `period`, as before
    2.4.0). The two are separate so the error has its period whether or not elements were given, and so a noise
    period cannot move the window.
    #148: EXTREMUM_MIN_SIDE points are needed on each side of the extremum within the half-window USED (typed, or
    automatic). A flat-topped maximum is timed best with a typed half-window of about a quarter period (ch 14); an
    automatic rule for it is a study of its own (John 16 Dec: every rule tried hurt another kind of star).
    Returns {"t", "err", "method", "kind", "half_width", "n_before", "n_after" (within
    half_width), "window", "kvw",
    "poly", "fourier", "warnings", "notes", "noise_period" (the period asked for, None when the noise model was not
    fitted), "noise_period_tuned" (the period the model was fitted at)}; raises ValueError when the extremum cannot
    be timed."""
    t, m = _clean_sorted(t, m)
    period = float(period) if period and math.isfinite(float(period)) and float(period) > 0 else None
    if isinstance(window_period, str):
        window_period = period
    win = extremum_window(t, m, kind, t_guess, window_period or None)
    asked = period
    if period and tune_period:
        period = tune_noise_period(t, m, period)
    word = "maximum" if kind == "max" else "minimum"
    warnings = []
    notes = []
    if win["short_side"]:
        warnings.append(f"the night {'starts' if win['short_side'] == 'before' else 'ends'} close to the "
                        f"{word}: one branch is short")
    typed = bool(half_width)
    if win["short_side"] and win["half_width"] <= 0 and not typed:
        raise ValueError(f"the {word} is at the "
                         f"{'start' if win['short_side'] == 'before' else 'end'} of the night: not covered on both sides")
    hw = float(half_width) if typed else float(win["half_width"])
    # 2.4.0 #148 (John 16 Dec, S033's flat-topped maximum): the coverage test counted the points inside the AUTOMATIC
    # window even when a Half-window was typed, so the box could never get past it. The points are now counted inside
    # the half-window actually used.
    n_before, n_after = _extremum_side_counts(t, win["t0"], hw)
    if n_before < EXTREMUM_MIN_SIDE or n_after < EXTREMUM_MIN_SIDE:
        counts = f"{n_before} point{'' if n_before == 1 else 's'} before, {n_after} after"
        # the whole night has too few points on the short side: a wider Half-window cannot help (Fable R1 m8)
        edge_before = n_before < EXTREMUM_MIN_SIDE and int(np.sum(t < win["t0"])) < EXTREMUM_MIN_SIDE
        edge_after = n_after < EXTREMUM_MIN_SIDE and int(np.sum(t > win["t0"])) < EXTREMUM_MIN_SIDE
        if edge_before or edge_after:
            gap = (win["t0"] - float(t[0])) if edge_before else (float(t[-1]) - win["t0"])
            # Fable R2 m2: the count given is the WHOLE night's on the short side (a half-window's counts read here
            # as if they were the night's)
            n_side = int(np.sum(t < win["t0"])) if edge_before else int(np.sum(t > win["t0"]))
            side = "before" if edge_before else "after"
            raise ValueError(f"the {word} is not covered on both sides (the whole night has {n_side} "
                             f"point{'' if n_side == 1 else 's'} {side} it; {EXTREMUM_MIN_SIDE} needed on each "
                             f"side): the night {'starts' if edge_before else 'ends'} only {gap * 1440:.0f} min "
                             f"{side} it")
        if typed:
            raise ValueError(f"the {word} is not covered on both sides ({counts} within the typed Half-window of "
                             f"{hw * 1440:.0f} min; {EXTREMUM_MIN_SIDE} needed on each side): type a wider "
                             "Half-window (min) and press Measure again")
        raise ValueError(f"the {word} is not covered on both sides ({counts} within the automatic half-window of "
                         f"{hw * 1440:.0f} min; {EXTREMUM_MIN_SIDE} needed on each side): type a wider Half-window "
                         "(min) and press Measure again")
    noise = None
    if period:
        # 2.2.14 review: the whole night's residuals about a Fourier series carry the red noise for the bootstrap.
        # The number of harmonics is chosen on 5-minute means, so the series cannot bend into minutes-long noise
        # (chosen on every frame, BIC took 7-8 harmonics and hid half of it).
        try:
            n_harm = None
            tb, mb = _five_minute_means(t, m)
            if tb.size >= 12:
                n_harm = fourier_extremum(tb, mb, period, win["t0"], kind, n_boot=0)["n_harm"]
            noise = fourier_extremum(t, m, period, win["t0"], kind, n_harm=n_harm, n_boot=0)["resid"]
        except (ValueError, np.linalg.LinAlgError):
            noise = None
    poly = poly_extremum(t, m, win["t0"], hw, kind, n_boot=max(50, n_boot // 5), seed=seed, noise=noise)
    # Second pass centered on the first answer, so the window is symmetric about the extremum itself.
    poly = poly_extremum(t, m, poly["t"], hw, kind, n_boot=n_boot, seed=seed, noise=noise)
    try:
        kvw = kwee_van_woerden(t, m, poly["t"], hw)
    except ValueError as exc:
        kvw = None
        warnings.append(str(exc))
    fourier = None
    if period:
        try:
            fourier = fourier_extremum(t, m, period, poly["t"], kind, seed=seed + 1)
        except ValueError as exc:
            warnings.append(str(exc))
    # 2.2.14 review: the adopted error is never below half the disagreement with the Fourier series (and, for a
    # minimum, which is usually symmetric, with Kwee-van Woerden; on an asymmetric maximum KvW's bias is known).
    # 2.4.0 step 9a (John 1 Dec, GSC 03308-00462: 0.85 min quoted while KvW, the polynomial and the Fourier series
    # spread over ~3.7 min): the floor is half the FULL spread of every method measured, KvW included on a maximum
    # too (its asymmetry bias is part of how well the time is known, not a reason to leave it out).
    err = poly["err"]
    times_ = [poly["t"]] + [x["t"] for x in (kvw, fourier) if x and math.isfinite(x.get("t", float("nan")))]
    floor = 0.5 * (max(times_) - min(times_)) if len(times_) > 1 else 0.0
    if floor > err:
        notes.append(f"error raised from {err * 1440:.2f} to {floor * 1440:.2f} min: half the spread of the methods "
                     f"({', '.join(n for n, x in (('Kwee-van Woerden', kvw), ('Fourier', fourier)) if x)} and the "
                     "polynomial)")
        err = floor
    if poly.get("beta", 1.0) > 1.2:
        notes.append(f"red noise: the bootstrap error was multiplied by beta {poly['beta']:.1f}")
    if kvw and math.isfinite(kvw.get("err", float("nan"))):
        diff = kvw["t"] - poly["t"]
        if abs(diff) > 3.0 * math.hypot(err, kvw["err"]):
            # Synthetic HADS maxima (fast rise, slow fall) put KvW ~1 min late: it assumes mirror-image branches.
            notes.append(f"Kwee-van Woerden reads {abs(diff) * 1440:.1f} min {'later' if diff > 0 else 'earlier'}: "
                         "the extremum is asymmetric (KvW assumes mirror-image branches), so the polynomial is used")
    if fourier and math.isfinite(fourier.get("err", float("nan"))):
        diff = fourier["t"] - poly["t"]
        if abs(diff) > 3.0 * math.hypot(poly["err"], fourier["err"]) and abs(diff) > 2.0 * err:
            # review N5: the period and where it came from are named, so "the wrong period" can be checked
            where = f" ({period_source})" if period_source else ""
            warnings.append(f"the Fourier series at P {period:.5f} d{where} reads {abs(diff) * 1440:.1f} min "
                            f"{'later' if diff > 0 else 'earlier'} (more than 3 sigma): a second period, a short "
                            "branch, or the wrong period")
    # 2.2.14 review 2: without a period the bootstrap only sees the window's own residuals, which hide noise lasting
    # minutes (tests: error low by about 2-3x on red noise). 2.4.0 step 8 (#90): the "no period given" note that said
    # so is gone from here; the caller finds a period for every measurement (extremum_noise_period) and, when there is
    # none anywhere, says so itself next to the result ("noise_period" None tells it).
    return {"t": poly["t"], "err": err, "method": f"polynomial deg {poly['degree']} + bootstrap",
            "kind": kind, "half_width": hw, "n_before": n_before, "n_after": n_after,
            "window": win, "kvw": kvw, "poly": poly, "fourier": fourier,
            "warnings": warnings, "notes": notes, "noise_period": asked if noise is not None else None,
            "noise_period_tuned": period if noise is not None else None}


EXTREMUM_NOISE_SOURCES = ("series", "times CSV", "VSX", "Period box")


NOISE_DOUBLE_TOLERANCE = 0.03   # review S2: "twice the series period" = within 3%


def extremum_noise_choice(series=None, csv_rows=None, vsx=None, typed=None) -> dict:
    """2.4.0 step 8 (#90): the period the Time of max/min error uses for its noise model, the best SHOBS-P has, in
    this order: the series' own period (the Output page's period search, when it is a reliable one), the period last
    used in the star's times CSV (the latest saved time that has one, of either type), VSX's, and last a period typed
    in the window's Period box. No epoch is needed.
    Review S2: a period search finds an eclipsing star at half its period (two like minima per cycle). So when the
    times CSV's, VSX's or the Period box's period is twice the series period (within NOISE_DOUBLE_TOLERANCE), that
    longer period is used and "half" holds the series period it doubles.
    Returns {"period", "source" (one of EXTREMUM_NOISE_SOURCES, or 'none' with period None), "half" (None or the
    series period that is half of the period used)}."""
    def good(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) and v > 0 else None

    def when(r):
        for k in ("hjd", "jd_utc", "bjd_tdb"):
            v = r.get(k)
            if isinstance(v, float) and math.isfinite(v):
                return v
        return float("-inf")
    from_csv = None
    for r in sorted(csv_rows or [], key=when):
        if isinstance(r.get("period_d"), float) and good(r.get("period_d")):
            from_csv = r["period_d"]
    found = [(good(value), source) for value, source in zip((series, from_csv, vsx, typed), EXTREMUM_NOISE_SOURCES)]
    mine = found[0][0]
    if mine:
        for value, source in found[1:]:
            if value and abs(value / (2.0 * mine) - 1.0) <= NOISE_DOUBLE_TOLERANCE:
                return {"period": value, "source": source, "half": mine}
    for value, source in found:
        if value:
            return {"period": value, "source": source, "half": None}
    return {"period": None, "source": "none", "half": None}


def extremum_noise_period(series=None, csv_rows=None, vsx=None, typed=None) -> tuple:
    """(period, source) of extremum_noise_choice; (None, 'none') when there is no period anywhere."""
    got = extremum_noise_choice(series=series, csv_rows=csv_rows, vsx=vsx, typed=typed)
    return got["period"], got["source"]


def extremum_row_no_period(row: dict) -> bool:
    """2.4.0 step 8 (#90): was this saved time measured without a period, so that its error may be 2-3 times too
    small? Rows saved from 2.4.0 say so (noise_period_source 'none'); an older row was timed without one exactly
    when it has no period_d (before 2.4.0 the error's period was the elements' period)."""
    def blank(k):
        v = row.get(k)
        return v is None or (isinstance(v, float) and not math.isfinite(v)) or not str(v).strip()
    source = "" if blank("noise_period_source") else str(row.get("noise_period_source")).strip().lower()
    if source:
        return source == "none"
    return blank("noise_period_d") and blank("period_d")


def predicted_extrema(t_start: float, t_end: float, period: float, epoch: float, margin: float = 0.0) -> list:
    """Times epoch + E x period that fall inside [t_start - margin, t_end + margin]."""
    if not (period and period > 0):
        return []
    e0 = math.ceil((t_start - margin - epoch) / period)
    e1 = math.floor((t_end + margin - epoch) / period)
    return [epoch + e * period for e in range(e0, e1 + 1)]


def parse_epoch(text):
    """2.4.0 fit-in F4 (nit, 11 Nov): a typed or pasted epoch as a float, or None. A label before the number is
    accepted and ignored ("JD 2461353.81255", "HJD=2461353.8", "BJD_TDB: 2461353.8", "E0 = …"), as are spaces and
    a decimal comma. The Time of max/min window's HJD/BJD box says which system it is."""
    t = str(text or "").strip()
    if not t:
        return None
    m = _re.fullmatch(r"(?:[A-Za-z_()]+(?:[0-9](?=\s*[:=]))?)?\s*[:=]?\s*([0-9][0-9 ]*(?:[.,][0-9]+)?)", t)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def o_minus_c(t_obs: float, period: float, epoch: float, half_cycles: bool = False, after_max: bool = False) -> dict:
    """Cycle count E (nearest whole cycle, or half cycle for a secondary minimum), calculated time epoch + E x P and
    O-C in days and minutes. t_obs and epoch must be in the same time system (VSX epochs are HJD).
    Independent review R2-1: after_max (a pulsator's minimum against the elements of its maxima): E is the cycle of
    the maximum BEFORE it, so the O-C is the minimum's phase offset (0 to P), continuous from night to night, never
    flipping between +P/2 and -P/2."""
    e = (float(t_obs) - float(epoch)) / float(period)
    if after_max:
        cycle = float(math.floor(e))
    else:
        cycle = round(e * 2.0) / 2.0 if half_cycles else float(round(e))
    calc = float(epoch) + cycle * float(period)
    oc = float(t_obs) - calc
    return {"cycle": cycle, "calc": calc, "oc_d": oc, "oc_min": oc * 1440.0}


def extremum_times(jd_utc: float, ra_deg, dec_deg, lat, lon) -> dict:
    """HJD (UTC) and BJD (TDB) of one geocentric JD (UTC). Without RA/Dec both are NaN; without a site, a point on the
    equator at longitude 0 stands in (the site changes the light time by at most ~0.02 s)."""
    out = {"jd_utc": float(jd_utc), "hjd": float("nan"), "bjd_tdb": float("nan"), "note": ""}
    if ra_deg is None or dec_deg is None:
        out["note"] = "no RA/Dec: HJD/BJD not computed (light-time correction up to 8.3 min missing)"
        return out
    site_note = ""
    if lat is None or lon is None:
        lat, lon, site_note = 0.0, 0.0, "site unknown: computed for 0° N 0° E (at most 0.02 s off)"
    for key, system in (("hjd", "HJD_UTC"), ("bjd_tdb", "BJD_TDB")):
        out[key] = float(convert_times(np.array([jd_utc]), system, ra_deg, dec_deg, lat, lon)[0])
    out["note"] = site_note
    return out


def extremum_csv_name(star: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_+." else "_" for ch in str(star or "target").strip()) or "target"
    return f"{safe}_times_of_extremum.csv"


_EXTREMUM_NUMBERS = ("hjd", "bjd_tdb", "jd_utc", "error_d", "error_min", "cycle", "o_c_d", "o_c_min", "period_d",
                     "epoch", "n_points", "window_min", "kvw_jd", "kvw_err", "poly_jd", "poly_err", "fourier_jd",
                     "fourier_err", "noise_period_d", "noise_period_used_d")


def same_star_text(a, b) -> bool:
    """2.2.14 review: star names in the times CSV match ignoring case and spacing ('SZ Lyn' = 'sz  lyn')."""
    def norm(x):
        return " ".join(str(x or "").split()).lower()
    return norm(a) == norm(b)


def read_extremum_csv(path: str) -> list[dict]:
    """Rows of a times-of-extremum CSV (comment lines skipped), our number columns as floats; text columns and any
    column SHOBS-P does not know (added by hand or by another program) stay text, so a rewrite keeps them."""
    rows = []
    if not path or not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        lines = [ln.rstrip("\r\n") for ln in fh if ln.strip() and not ln.startswith("#")]
    if not lines:
        return rows
    # 2.4.0 step 8 (regression, 23 Nov): read as real CSV, so a quoted field with commas in it (a note typed or
    # edited by hand, or written by another program) stays one field. A plain split cut such notes at the first
    # comma and shifted the columns after it, and the next save wrote the cut note back.
    parsed = list(csv.reader(lines))
    head = [h.strip() for h in parsed[0]]
    for parts in parsed[1:]:
        row = {}
        for k, v in zip(head, parts):
            v = v.strip()
            if k in _EXTREMUM_NUMBERS:
                try:
                    row[k] = float(v)
                except ValueError:
                    row[k] = float("nan") if not v else v
            else:
                row[k] = v
        if "type" in row:
            row["type"] = str(row["type"]).strip().lower()   # Fable P3-13: a hand-edited 'Min ' is a minimum
        rows.append(row)
    return rows


def extremum_csv_elements(rows: list[dict], kind: str = "max") -> dict | None:
    """2.3.3 (nit, 10 Nov): the elements the Time of max/min window starts from when the star's times CSV has rows
    (rows of one star, as read_extremum_csv gives them): the period last used (the latest time saved with one) and,
    as the epoch, the first saved time of this kind (HJD, or BJD_TDB when that row's elements were BJD). None when no
    row of this kind has a time. {'period', 'epoch', 'system', 'n'}."""
    def num(r, k):
        v = r.get(k)
        return float(v) if isinstance(v, float) and math.isfinite(v) else None

    def when(r):
        for k in ("hjd", "jd_utc", "bjd_tdb"):
            if num(r, k) is not None:
                return num(r, k)
        return None
    timed = sorted((r for r in rows if when(r) is not None), key=when)
    same = [r for r in timed if str(r.get("type") or "").strip().lower() == kind]
    if not same:
        return None
    first = same[0]
    system = "BJD" if str(first.get("elements") or "").strip().upper().endswith("BJD") else "HJD"
    epoch = num(first, "bjd_tdb" if system == "BJD" else "hjd")
    if epoch is None:
        return None
    with_p = [r for r in timed if num(r, "period_d") and num(r, "period_d") > 0]
    period = num(with_p[-1], "period_d") if with_p else None
    return {"period": period, "epoch": epoch, "system": system, "n": len(same)}


def extremum_element_sets(rows: list[dict]) -> list[tuple]:
    """2.4.0 step 9a (John 1 Dec: a GSC row saved on VSX elements, epoch 2452195.501, beside rows on typed elements,
    epoch 2461353.81255): the distinct element sets the star's saved rows hold, [(period, epoch, system)], in order of
    first use. Two sets are the same at the file's precision (same_elements)."""
    out = []
    for r in rows or []:
        p, e = r.get("period_d"), r.get("epoch")
        if not (isinstance(p, float) and isinstance(e, float) and math.isfinite(p) and math.isfinite(e) and p > 0):
            continue
        system = "BJD" if str(r.get("elements") or "").strip().upper().endswith("BJD") else "HJD"
        if not any(same_elements(p, e, q, f) for q, f, _s in out):
            out.append((p, e, system))
    return out


def same_elements(p1: float, e1: float, p2: float, e2: float) -> bool:
    """2.4.0 step 9a (Fable S6): two element sets are the same at the precision the times CSV keeps them (period to
    8 decimals, epoch to 5), so a period typed with more digits is not "other elements"."""
    try:
        return round(float(p1), 8) == round(float(p2), 8) and round(float(e1), 5) == round(float(e2), 5)
    except (TypeError, ValueError):
        return False


def extremum_row_oc(row: dict, period: float, epoch: float, system: str = "HJD", var_type=None) -> float | None:
    """2.4.0 (#65): a saved row's O−C in minutes against the given elements, as the Time of max/min window's O−C
    diagram works it out (BJD_TDB or HJD by the system, else the JD; half cycles for a minimum). None without a time."""
    def num(k):
        v = row.get(k)
        return float(v) if isinstance(v, float) and math.isfinite(v) else None
    t = num("bjd_tdb" if str(system).upper() == "BJD" else "hjd")
    if t is None:
        t = num("jd_utc")
    if t is None or not period or not epoch:
        return None
    return o_minus_c(t, period, epoch, **extremum_cycle_args(row.get("type"), var_type))["oc_min"]


def extremum_times_lines(rows: list[dict], limit: int = 8, elements=None, var_type=None) -> list[str]:
    """2.3.3 (nit, 10 Nov): one short line per saved time of one star (oldest first; the last `limit`):
    'max  HJD 2461353.81255 ± 20.8 min   O−C −6.8 min   night JD2461353'.
    2.4.0 (#65): elements = (period, epoch, system): the O−C is worked out against them (as the O−C diagram is), and
    a row whose stored O−C differs adds it with the elements it was saved against: '(saved +9.4 against VSX HJD)'.
    Without elements the stored O−C is shown, as before."""
    def num(r, k):
        v = r.get(k)
        return float(v) if isinstance(v, float) and math.isfinite(v) else None
    out = []
    for r in rows[-limit:] if limit else rows:
        t, sysw = num(r, "hjd"), "HJD"
        if t is None:
            t, sysw = num(r, "jd_utc"), "JD"
        if t is None:
            continue
        line = f"{str(r.get('type') or '?'):<3}  {sysw} {t:.5f}"
        if num(r, "error_min") is not None:
            line += f" ± {num(r, 'error_min'):.1f} min"
        stored = num(r, "o_c_min")
        now = extremum_row_oc(r, elements[0], elements[1], elements[2], var_type) if elements else None
        if now is not None:
            line += f"   O−C {now:+.1f} min"
            if stored is not None and abs(stored - now) >= 0.05:
                what = str(r.get("elements") or "").strip() or "other elements"
                line += f" (saved {stored:+.1f} against {what})"
        elif stored is not None:
            line += f"   O−C {stored:+.1f} min"
        if str(r.get("night") or "").strip():
            line += f"   night {str(r.get('night')).strip()}"
        if extremum_row_no_period(r):
            # 2.4.0 step 8 (#90): a time measured without a period can be spotted here and measured again.
            line += "   (timed without a period: ± may be 2-3× too small; measure again)"
        out.append(line)
    return out


def _extremum_header(path: str) -> list[str]:
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for ln in fh:
            if ln.strip() and not ln.startswith("#"):
                return [h.strip() for h in next(csv.reader([ln.rstrip("\r\n")]))]   # step 8 regression: quotes
    return []


def _write_extremum_rows(path: str, rows: list, capped_row=None) -> None:
    """Write a times CSV: the first '# Created' line kept, an '# Updated' line, every other '#' line kept, the
    columns SHOBS-P knows plus any the file already had. capped_row: the one new row whose text is shortened (160)."""
    created = None
    notes = []
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            heads = [ln.rstrip("\r\n").strip() for ln in fh if ln.startswith("#")]
        if heads and heads[0].startswith("# Created"):
            created = heads[0]
            heads = heads[1:]
        notes = [h for h in heads if not h.startswith("# Updated")]
    extra = [h for h in _extremum_header(path) if h and h not in EXTREMUM_COLUMNS]   # 2.2.14 review: keep them
    columns = list(EXTREMUM_COLUMNS) + extra

    def cell(k, v, cap=None):
        if isinstance(v, float):
            if not math.isfinite(v):
                return ""
            if k in ("hjd", "bjd_tdb", "jd_utc", "kvw_jd", "poly_jd", "fourier_jd", "epoch"):
                return f"{v:.5f}"
            if k in ("error_d", "o_c_d", "kvw_err", "poly_err", "fourier_err"):
                return f"{v:.5f}"
            if k in ("period_d", "noise_period_d", "noise_period_used_d"):
                return f"{v:.8f}"
            if k in ("cycle", "n_points"):
                # 2.4.0 fit-in F4 (nit, 15 and 17 Nov): a count stays a count. n_points was written "16" for the
                # new row and "16.00" for every row read back from the file.
                return f"{v:g}"
            return f"{v:.2f}"
        if isinstance(v, int):
            return str(v)
        text = str(v if v is not None else "").replace(",", ";").replace("\r", " ").replace("\n", " ").strip()
        return text[:cap] if cap else text

    with AsciiWriter(path) as fh:
        fh.write((created or created_line()) + "\n")
        if created:
            fh.write(f"# Updated {dtg()} by SHOBS-P" + (f" {BETA_STAMP}" if BETA_STAMP else "") + "\n")
        for ln in notes:
            fh.write(ln + "\n")
        fh.write(",".join(columns) + "\n")
        for r in rows:
            cap = 160 if r is capped_row else None   # step 8 regression: rows already saved keep their text in full
            fh.write(",".join(cell(k, r.get(k, ""), cap) for k in columns) + "\n")


def _extremum_key_t(r: dict) -> float:
    for k in ("hjd", "jd_utc"):
        v = r.get(k)
        if isinstance(v, float) and math.isfinite(v):
            return v
    return float("nan")


def beta_write_path(path: str) -> str:
    """Beta review S3: where a beta writes a running file (times CSV) it would otherwise update in place. A release
    file is never written by a beta: its copy X_BETA.csv beside it is (made from the release file the first time),
    so beta-measured rows never sit unmarked in the file the release reads. Outside a beta: path itself."""
    if not BETA_SERIES or not path:
        return path
    stem, ext = os.path.splitext(path)
    if stem.upper().endswith("_BETA"):
        return path
    beta = f"{stem}_BETA{ext}"
    if os.path.isfile(path) and not os.path.exists(beta):
        import shutil
        shutil.copy2(path, beta)
    return beta


def beta_read_path(path: str) -> str:
    """Re-review S5: in a beta, the file a running file is read from: its _BETA copy once that exists (the beta's
    own saved times are there), else the release file. Outside a beta: path itself."""
    if not BETA_SERIES or not path:
        return path
    stem, ext = os.path.splitext(path)
    if stem.upper().endswith("_BETA"):
        return path
    beta = f"{stem}_BETA{ext}"
    return beta if os.path.isfile(beta) else path


def save_extremum_row(path: str, row: dict) -> str:
    """Add one time of extremum to the CSV (created if missing). A row for the same star and type within 0.01 d is
    replaced (a re-measurement). The first '# Created' line is kept and an '# Updated' line follows.
    2.4.0 step 8 (regression, 23 Nov): every other '#' line (e.g. a '# Corrected …' note added by hand) is kept after
    the '# Updated' line, and the rows already in the file keep their text in full: only the new row's text is
    shortened (to 160 characters). Commas in text are still written as ';' (no quoting), so 2.3.x reads the file too.
    Returns 'added' or 'replaced'."""
    old = read_extremum_csv(path)
    key_t = _extremum_key_t
    new_t = key_t(row)
    kept = [r for r in old if not (same_star_text(r.get("star"), row.get("star")) and r.get("type") == row.get("type")
                                   and abs(key_t(r) - new_t) < 0.01)]
    status = "replaced" if len(kept) < len(old) else "added"
    rows = sorted(kept + [row], key=lambda r: (key_t(r) if math.isfinite(key_t(r)) else 0.0))
    _write_extremum_rows(path, rows, capped_row=row)
    return status


def rewrite_extremum_oc(path: str, star: str, period: float, epoch: float, system: str = "HJD",
                        source: str = "typed", var_type=None) -> dict:
    """2.4.0 fit-in F4 (nit, John 15 Nov): store the O−C of every saved time of `star` against one set of elements.
    The list and the O−C diagram already recompute against the elements in the boxes (#65); this writes the same
    numbers into the file (cycle, o_c_d, o_c_min, period_d, epoch, elements = '<source> <system>'), so the CSV read
    in a spreadsheet agrees with the window. The file as it was is kept first, as NAME_before_oc_YYYYMMDD_HHMMSS.csv
    beside it. Rows of other stars, the times, their errors and every other column are not touched.
    Returns {"rows": rows rewritten, "backup": the copy's path}; raises ValueError when there is nothing to do."""
    if not (period and epoch and math.isfinite(period) and math.isfinite(epoch) and period > 0):
        raise ValueError("a period and an epoch are needed")
    rows = read_extremum_csv(path)
    mine = [r for r in rows if same_star_text(r.get("star"), star)]
    if not mine:
        raise ValueError(f"no saved times of {star} in {os.path.basename(path)}")
    sysw = "BJD" if str(system).upper() == "BJD" else "HJD"
    changed = 0
    for r in mine:
        t = r.get("bjd_tdb" if sysw == "BJD" else "hjd")
        if not (isinstance(t, float) and math.isfinite(t)):
            t = r.get("jd_utc")
        if not (isinstance(t, float) and math.isfinite(t)):
            continue
        oc = o_minus_c(t, period, epoch, **extremum_cycle_args(r.get("type"), var_type))
        r.update(cycle=float(oc["cycle"]), o_c_d=float(oc["oc_d"]), o_c_min=float(oc["oc_min"]),
                 period_d=float(period), epoch=float(epoch), elements=f"{source} {sysw}")
        changed += 1
    if not changed:
        raise ValueError("none of the saved times has a time to work with")
    import shutil
    base, ext = os.path.splitext(path)
    backup = f"{base}_before_oc_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext or '.csv'}"
    shutil.copy2(path, backup)
    _write_extremum_rows(path, rows)
    return {"rows": changed, "backup": backup}


# ---- Comparison ensemble health -------------------------------------------------------

def comp_health(observations: list[Obs], names: list[str], check_name: str = "",
                spare_names: list[str] | None = None, aliases: dict | None = None,
                night_sign: dict | None = None, linear_limit: float | None = None,
                limit_word: str = "the linear limit") -> dict | None:
    """Measure each comp, spare comp, and the check star against the others, frame by frame.

    For every star, its instrumental magnitude minus the mean of the other stars in the same
    frame removes clouds and airmass. A steady star gives a flat line; a star that drifts
    from night to night, or scatters more than the rest, is the one to drop. The reference
    for each star uses only the stars present in most frames, so a spare that exists on a
    few nights cannot shift the others.

    2.2.14 (item 20): each star's flip step on every night with both sides ("flip_steps": {night: step}, after minus
    before, times night_sign[night] when given so every night reads the same pair of pier sides the same way), with
    "pier" / "pier_kind" from pier_verdicts: steady on both sides, or a stepper.
    2.2.19 (#16): with linear_limit (raw ADU), each row's "over_linear" = (frames with the star's raw peak at or above
    it, frames with a recorded raw peak); (0, 0) for series saved before 2.2.19 (no per-star peaks).
    2.4.0 (#168): each row's "drift" / "drift_err": its steady drift through a night (night_drift; the largest over the
    nights), judged on a single night (comp_drifts); the noise floor comes from the night (comp_noise_floor).
    """
    spare_names = list(spare_names or [])
    aliases = aliases or {}
    # 2.2.8: one star labeled from two catalogs (TYC on some nights, APASS or Gaia on others) is one row, measured
    # every night under whichever name it had (Use comps already counted it so; health saw "one night").
    taken: set = set()
    kept_spares = []
    for n in names:
        taken.add(n)
        taken.update(aliases.get(n, ()))
    for n in spare_names:
        if n in taken:
            continue
        kept_spares.append(n)
        taken.add(n)
        taken.update(aliases.get(n, ()))
    spare_names = kept_spares
    labels, kinds = [], []
    for n in names:
        labels.append(n)
        kinds.append("comp")
    for n in spare_names:
        labels.append(n)
        kinds.append("spare")
    has_check = bool(check_name) and any(o.kmag is not None and math.isfinite(o.kmag) for o in observations)
    if has_check:
        labels.append(f"{check_name} (check)")
        kinds.append("check")
    rows, nights, row_jd, row_seg = [], [], [], []
    for o in observations:
        if not o.comp_insts:
            continue
        row = [star_inst(o, n, names, aliases) for n in names] + [star_inst(o, n, names, aliases) for n in spare_names]
        if has_check:
            row.append(float(o.kmag) if o.kmag is not None and math.isfinite(o.kmag) else float("nan"))
        rows.append(row)
        nights.append(o.night)
        row_jd.append(float(o.jd))
        row_seg.append(o.segment or "")
    if not rows:
        return None
    data = np.array(rows, dtype=float)
    present = np.isfinite(data).mean(axis=0)
    width = int((present > 0).sum())
    if width < 2:
        return {"labels": labels, "too_few": True}
    night_list = sorted(set(nights))
    night_arr = np.array(nights)
    jd_arr = np.array(row_jd, dtype=float)

    import warnings
    # 2.3.4 (#75): each star on its own zero point before the reference is averaged. The reference was a mean of the
    # stars' MAGNITUDES, so a star missing from some frames (APASS J024610.5 on 48 % of the 10 Nov GSC frames) moved
    # its level by that star's offset from the rest: a fake 0.05-0.065 mag night offset. Offsets come from the frames
    # where each star and the others are both measured (two passes: the frame median, then the zero-pointed mean).
    # Review M2: iterated to convergence (a star's offset is measured against a frame reference that includes it, so
    # with spares on some nights only each pass removes only part of the error).
    zp = np.zeros(data.shape[1])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for _pass in range(200):
            shifted = data - zp
            frame_ref = np.nanmedian(shifted, axis=1) if _pass == 0 else np.nanmean(shifted, axis=1)
            step = np.zeros(data.shape[1])
            for c in range(data.shape[1]):
                d = shifted[:, c] - frame_ref
                d = d[np.isfinite(d)]
                if d.size:
                    step[c] = float(np.median(d))
            zp += step
            if _pass > 0 and float(np.max(np.abs(step))) < 1e-6:
                break
    zdata = data - zp
    # 2.3.4 (#75): the core set is chosen per night: a star in most of one night's frames is in that night's
    # reference, whatever it does on other nights.
    row_present = np.isfinite(data)
    night_core = np.zeros(data.shape, dtype=bool)
    for night in night_list:
        sel = night_arr == night
        night_core[sel, :] = row_present[sel].mean(axis=0) >= 0.8

    def others_drift(j, summary, core_set) -> float:
        """2.4.0 (#168): the steadier quarter of the OTHER stars' drifts, with this star's own echo taken off them: a
        star in the reference that drifts d makes each other star read -d / (stars in its reference). Without that, of
        three stars the one that drifts is only just twice the other two (Fable). Only with three stars in the reference:
        with four or more the echo is small, and of two pairs drifting apart nobody can say which one is steady."""
        out = []
        for k, x in enumerate(summary):
            if k == j or not math.isfinite(x["drift"]):
                continue
            echo = summary[j]["drift"] / 2.0 if int(np.sum(core_set)) == 3 and core_set[j] and core_set[k] else 0.0
            out.append(abs(x["drift"] + echo))
        return steadier_quarter(out)

    def evaluate(core_set):
        resid = np.full_like(data, np.nan)
        use = night_core & np.asarray(core_set, dtype=bool)[None, :]
        for j in range(data.shape[1]):
            others = np.ones(data.shape[1], dtype=bool)
            others[j] = False
            mask = use & others[None, :]
            # a frame with no core star besides this one falls back to every other star measured there
            empty = ~mask.any(axis=1)
            mask[empty] = others[None, :].repeat(int(empty.sum()), axis=0)
            vals = np.where(mask, zdata, np.nan)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                ref = np.nanmean(vals, axis=1)
            resid[:, j] = zdata[:, j] - ref
        nightly = {lab: {} for lab in labels}
        summary = []
        flip_rows = np.array([sg == "flip" for sg in row_seg])
        for j, lab in enumerate(labels):
            within = []
            steps = []
            night_steps = {}   # 2.2.14 (item 20)
            seg_scatter = []
            drifts = []   # 2.4.0 (#168)
            for night in night_list:
                sel = (night_arr == night) & np.isfinite(resid[:, j])
                if sel.sum() >= 3:
                    v = resid[sel, j]
                    nightly[lab][night] = float(np.median(v))
                    within.append(1.4826 * float(np.median(np.abs(v - np.median(v)))))
                    dr = night_drift(jd_arr[sel], v, flip_rows[sel])
                    if math.isfinite(dr[0]):
                        drifts.append(dr)
                    # 2.2.2: the step at a meridian flip inside this night, when both sides have 3+ points.
                    pre, post = sel & ~flip_rows, sel & flip_rows
                    if pre.sum() >= 3 and post.sum() >= 3:
                        m_pre, m_post = float(np.median(resid[pre, j])), float(np.median(resid[post, j]))
                        steps.append(m_post - m_pre)
                        night_steps[night] = (m_post - m_pre) * float((night_sign or {}).get(night, 1.0))
                        # Scatter with the step taken out, to judge whether the step is real.
                        flat = np.concatenate([resid[pre, j] - m_pre, resid[post, j] - m_post])
                        seg_scatter.append(1.4826 * float(np.median(np.abs(flat))))
            meds = np.array(list(nightly[lab].values()))
            spread = float(np.max(np.abs(meds - np.median(meds)))) if meds.size >= 2 else float("nan")
            most = max(drifts, key=lambda d_: abs(d_[0])) if drifts else (float("nan"), float("nan"))
            summary.append({"drift": most[0], "drift_err": most[1], "label": lab, "kind": kinds[j], "night_spread": spread,
                            "scatter": float(np.median(within)) if within else float("nan"),
                            "flip_step": max(steps, key=abs) if steps else float("nan"),
                            "seg_scatter": float(np.median(seg_scatter)) if seg_scatter else float("nan"),
                            "nights": len(meds), "flip_steps": night_steps})
        spreads = np.array([s["night_spread"] for j, s in enumerate(summary)
                            if math.isfinite(s["night_spread"]) and core_set[j]])
        typical = float(np.median(spreads)) if spreads.size else float("nan")
        noise_floor = comp_noise_floor([x["scatter"] for x in summary])   # 2.4.0 (#168)
        for j, s in enumerate(summary):
            sp = s["night_spread"]
            if not math.isfinite(sp):
                # 2.2.2: one night only. Judge the night itself: scatter against the others, and any jump at the flip.
                sc, st = s["scatter"], s["flip_step"]
                sc_seg = s["seg_scatter"] if math.isfinite(s["seg_scatter"]) else sc
                others = [x["scatter"] for k, x in enumerate(summary) if k != j and math.isfinite(x["scatter"])]
                other_steps = [abs(x["flip_step"]) for k, x in enumerate(summary)
                               if k != j and math.isfinite(x["flip_step"])]
                # One star jumping makes the others look as if they jump a little the other way: flag only the
                # star whose step clearly stands out from the rest.
                typical_step = float(np.median(other_steps)) if other_steps else 0.0
                if not math.isfinite(sc):
                    s["verdict"] = "too few points"
                elif width < 3:
                    s["verdict"] = ("one night; pair jumps at the flip, add a 3rd star to tell which"
                                    if math.isfinite(st) and abs(st) > 0.015 else "one night; steady pair")
                elif (math.isfinite(st) and abs(st) > 0.015 and abs(st) > 3.0 * sc_seg
                      and abs(st) > 2.0 * typical_step):
                    s["verdict"] = f"SUSPECT: jumps {st:+.3f} at the flip"
                elif comp_drifts(s["drift"], s["drift_err"], others_drift(j, summary, core_set)):   # 2.4.0 (#168)
                    s["verdict"] = f"SUSPECT: drifts {s['drift']:+.3f} through the night"
                elif others and comp_noisy(sc, float(np.median(others)), floor=noise_floor):
                    s["verdict"] = "SUSPECT: noisier than the others tonight"
                else:
                    s["verdict"] = "steady tonight (one night)"
            elif width < 3:
                s["verdict"] = "pair drifts; add a 3rd star to tell which" if sp > 0.01 else "steady"
            elif sp > 0.01 and sp > 1.5 * typical:
                s["verdict"] = "SUSPECT: drifts night to night"
            else:
                s["verdict"] = "steady"
        return nightly, summary, resid

    core_set = present > 0   # 2.3.4 (#75): who is in each night's reference is decided per night (night_core)
    nightly, summary, resid = evaluate(core_set)
    # A drifting star in the reference makes every other star look as if it drifts the opposite way.
    # Take the suspects out of the reference and measure again, so steady stars read as steady.
    excluded = []
    why_out = {}   # 2.4.0 (#168): star -> the verdict it was left out for
    for _ in range(3):
        suspects = [j for j, s in enumerate(summary) if s["verdict"].startswith("SUSPECT") and core_set[j]]
        if not suspects or int(core_set.sum()) - len(suspects) < 2:
            break
        for j in suspects:
            core_set[j] = False
            excluded.append(labels[j])
            why_out[j] = summary[j]["verdict"]
        nightly, summary, resid = evaluate(core_set)
    for j, why in why_out.items():
        # 2.4.0 (#168): taking several stars out moves the reference, so one of them can end a little under its limit: it
        # was left out, and is not called steady in the table above the line that says so (with today's number)
        row = summary[j]
        if row["verdict"] == "steady tonight (one night)":
            row["verdict"] = (f"SUSPECT: drifts {row['drift']:+.3f} through the night" if "through the night" in why
                              else f"SUSPECT: jumps {row['flip_step']:+.3f} at the flip" if "at the flip" in why
                              else why)
    pier_verdicts(summary)   # 2.2.14 (item 20)
    for row in summary:
        # 2.4.0 (#168): never "steady" beside a pier-side column (and text) that does not call it steady
        if row["verdict"] == "steady tonight (one night)" and row["flip_steps"] and row["pier_kind"] != "steady":
            row["verdict"] = f"steady on each side, but steps {row['flip_step']:+.3f} at the flip (one night)"
    if linear_limit is not None and math.isfinite(float(linear_limit)):
        for row in summary:   # 2.2.19 (#16)
            name = row["label"][:-len(" (check)")] if row.get("kind") == "check" else row["label"]
            keys = [name] + list(aliases.get(name, ()))
            n_with = n_over = 0
            for o in observations:
                v = next((o.raw_peaks.get(k) for k in keys if (o.raw_peaks or {}).get(k) is not None), None)
                if v is None or not math.isfinite(float(v)):
                    continue
                n_with += 1
                n_over += float(v) >= float(linear_limit)
            row["over_linear"] = (n_over, n_with)
            if n_over:
                # 2.4.0 fit-in F4 (m218; nit of 4 Nov): a star over the limit is not "steady", whatever its scatter:
                # its response bends there. Said first; a SUSPECT verdict keeps its own words after it.
                was = str(row.get("verdict") or "")
                lead = f"over {limit_word} in {n_over} of {n_with} frames"
                if row.get("kind") == "comp":
                    lead += " (left out of those nights)" if limit_word == "the linear limit" else ""
                row["verdict_before_linear"] = was
                row["verdict"] = lead + (f"; {was}" if was.startswith("SUSPECT") else "")
    return {"labels": labels, "kinds": kinds, "nights": night_list, "nightly": nightly, "summary": summary,
            "excluded": excluded, "too_few": False,
            # 2.2.2: frame-by-frame residuals for the within-night plot.
            "resid": {lab: resid[:, j] for j, lab in enumerate(labels)}, "jd": np.array(row_jd),
            "row_night": list(nights), "row_flip": [sg == "flip" for sg in row_seg]}


# ---- Configurable export ----------------------------------------------------------------

EXPORT_COLUMNS = ("err", "night", "segment", "flag", "airmass", "check", "comp", "fwhm", "color", "note")


def write_export(path: str, observations: list[Obs], values: list[float], setup: dict, meta: dict,
                 times: np.ndarray, notes: dict[str, str]) -> int:
    """Write a CSV in the user's chosen layout. Returns the number of data rows.

    setup: {"time": one of TIME_SYSTEMS, "values": "mag" or "flux", "binning": None | "night" | minutes,
            "columns": subset of EXPORT_COLUMNS}
    values: the magnitudes to export (already zero-pointed / lined up as the user chose).
    times: the converted times, one per observation.
    """
    cols = set(setup.get("columns") or [])
    as_flux = setup.get("values") == "flux"
    finite = np.array([v for v in values if math.isfinite(v)])
    ref = float(np.median(finite)) if finite.size else 0.0
    lines = [
        f"# {meta.get('software', 'Shiloh Hill Observatory - Photometry (SHOBS-P)')}",
        created_line(),
        f"# target: {meta.get('target', '')}   filter: {meta.get('filter', '')}   observer: {meta.get('observer', '')}",
        f"# comparison stars: {meta.get('comps', '')}   check: {meta.get('check', '')}",
        f"# time: {setup.get('time')} (mid-exposure)   values: "
        + ("relative flux, median = 1" if as_flux else "magnitude"),
        f"# processing: {meta.get('processing', '')}",
    ]
    for night in sorted(notes):
        if notes[night]:
            lines.append(f"# note {night}: {notes[night]}")
    lines.append("# credits: see the app's Credits and sources page")
    binning = setup.get("binning")
    rows = []
    if binning:
        interval = None if binning == "night" else float(binning)
        bins = bin_points(observations, values, interval, setup.get("scint"))
        # Fable P3-1: each bin gets its own light-time correction. The HJD/BJD - JD difference changes from night
        # to night (up to +/-8.3 min over a year), so one series-wide median put most bins minutes off. The
        # difference is smooth in time, so it is interpolated at each bin's own JD from the points' converted times.
        corr_jd = corr_delta = None
        if setup.get("time") != "JD_UTC" and observations:
            jd = np.array([o.jd for o in observations], dtype=float)
            delta = np.asarray(times, dtype=float) - jd
            ok = np.isfinite(jd) & np.isfinite(delta)
            if ok.any():
                order_ = np.argsort(jd[ok])
                corr_jd, corr_delta = jd[ok][order_], delta[ok][order_]
        header = ["time", "flux" if as_flux else "mag", "err", "n", "night"]
        for b in bins:
            v, e = b["value"], b["err"]
            if as_flux:
                f = 10 ** (-0.4 * (v - ref))
                v, e = f, e * f / 1.085736
            t = b["jd"] + (float(np.interp(b["jd"], corr_jd, corr_delta)) if corr_jd is not None else 0.0)
            rows.append([f"{t:.6f}", f"{v:.6f}" if as_flux else f"{v:.4f}", f"{e:.6f}" if as_flux else f"{e:.4f}",
                         str(b["n"]), b["night"]])
    else:
        header = ["time", "flux" if as_flux else "mag"]
        order = [c for c in EXPORT_COLUMNS if c in cols]
        names = {"err": "err", "night": "night", "segment": "segment", "flag": "flag", "airmass": "airmass",
                 "check": "check_mag", "comp": "comp_inst_mag", "fwhm": "fwhm_px", "color": "b_minus_v",
                 "note": "night_note"}
        header += [names[c] for c in order]
        seg_words = segment_words(observations)
        for o, v, t, sw in zip(observations, values, times, seg_words):
            if not math.isfinite(v):
                continue
            e = point_err(o, setup.get("scint"))
            if as_flux:
                f = 10 ** (-0.4 * (v - ref))
                v_text, e_text = f"{f:.6f}", f"{e * f / 1.085736:.6f}"
            else:
                v_text, e_text = f"{v:.4f}", f"{e:.4f}"
            row = [f"{t:.6f}", v_text]
            for c in order:
                row.append({
                    "err": e_text, "night": o.night, "segment": sw, "flag": o.flag.replace(",", " "),
                    "airmass": "" if o.airmass is None or not math.isfinite(o.airmass) else f"{o.airmass:.4f}",
                    "check": "" if o.check_std is None or not math.isfinite(o.check_std) else f"{o.check_std:.4f}",
                    "comp": f"{o.cmag:.4f}" if math.isfinite(o.cmag) else "",
                    "fwhm": f"{o.fwhm:.2f}" if math.isfinite(o.fwhm) else "",
                    "color": f"{o.bv:.3f}" if math.isfinite(o.bv) else "",
                    "note": (notes.get(o.night, "") or "").replace(",", ";"),
                }[c])
            rows.append(row)
    with open(path, "w", encoding="ascii", errors="replace") as fh:
        fh.write(ascii_safe("\n".join(lines)) + "\n")
        fh.write(",".join(header) + "\n")
        for row in rows:
            fh.write(ascii_safe(",".join(row)) + "\n")
    return len(rows)


# ---- 2.2: plate solutions in the FITS header, calibration sanity, names, comps ----------------

# 2.4.0 (card 1 rerun, 29 Nov): headers read once per file. Scan folders / Calibrate read every light's and flat's
# header on the window's thread (6.6 s frozen on a W: night of 255 lights); a worker now reads them first
# (prefetch_headers) and the checks on the window's thread find them here. One entry per path, with the file's size
# and modified time (a changed file is read again); a file modified in the last few seconds is not kept (a same-size
# rewrite inside a coarse clock tick, FAT / network drives), and SHOBS-P's own writes forget theirs (forget_header).
# Commentary cards (COMMENT / HISTORY) are kept as text, so an entry never holds the astropy Header alive. Oldest
# entries go first past HEADER_CACHE_MAX. Any thread (the lock guards the dict; the reads happen outside it).
_HEADER_CACHE: "collections.OrderedDict" = None
_HEADER_CACHE_LOCK = threading.Lock()
HEADER_CACHE_MAX = 4000
HEADER_FRESH_S = 3.0
_header_cache_need = 0   # re-review N1: prefetch_headers' last list, so a night of more frames does not thrash


def _header_cache():
    global _HEADER_CACHE
    if _HEADER_CACHE is None:
        import collections
        _HEADER_CACHE = collections.OrderedDict()
    return _HEADER_CACHE


def _header_path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _header_stamp(path: str):
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns


def forget_header(path: str) -> None:
    """SHOBS-P wrote this file: its header is read again next time."""
    with _HEADER_CACHE_LOCK:
        _header_cache().pop(_header_path_key(path), None)


SITE_LON_KEYS = ("SITELONG", "LONG-OBS", "OBSLON", "LONGITUD", "LONGITUDE", "OBSGEO-L")


def _plain_header(header: dict) -> dict:
    out = {}
    for key, value in header.items():
        if type(value).__name__ == "_HeaderCommentaryCards":
            value = str(value)
        out[key] = value
    # Fable review P1b (seen in passing): a longitude card's comment can say west-positive; kept for header_site_raw
    comments = getattr(header, "comments", None)
    if comments is not None:
        for key in SITE_LON_KEYS:
            try:
                if key in header and comments[key]:
                    out["_LONCOMMENT_" + key] = str(comments[key])
            except Exception:
                pass
    return out


def read_header(path: str) -> dict:
    """Just the header of a FITS (or XISF) file (fast: the pixels are not read). A copy of the cached header when
    this file (same size and modified time) was read before. COMMENT / HISTORY come as text."""
    key = _header_path_key(path)
    try:
        stamp = _header_stamp(path)
    except OSError:
        stamp = None
    if stamp is not None:
        with _HEADER_CACHE_LOCK:
            cache = _header_cache()
            got = cache.get(key)
            if got is not None and got[0] == stamp:
                cache.move_to_end(key)
                return dict(got[1])
    header = _plain_header(_read_header_file(path))
    # re-review N3: a modified time in the future (a drive's clock ahead of this computer's) also counts as fresh
    if stamp is not None and _hdr_time.time() - stamp[1] / 1e9 > HEADER_FRESH_S:
        with _HEADER_CACHE_LOCK:
            cache = _header_cache()
            cache[key] = (stamp, header)
            cache.move_to_end(key)
            while len(cache) > max(HEADER_CACHE_MAX, _header_cache_need):
                cache.popitem(last=False)
    return dict(header)


def _read_header_file(path: str) -> dict:
    if path.lower().endswith(".xisf"):
        return read_xisf(path, header_only=True)[1]
    if fits is None:
        raise need_astropy("reading frames")
    with fits.open(path, memmap=True) as hdul:
        hdu = hdul[0]
        if hdu.header.get("NAXIS", 0) == 0 and len(hdul) > 1:
            hdu = hdul[1]
        return lco_header.trim_header(lco_header.translate(dict(hdu.header)))   # 2.4.0 (#158)


def headers_cached(paths) -> bool:
    """True when every file's header is already in the cache (nothing left for prefetch_headers to read)."""
    for path in paths:
        try:
            stamp = _header_stamp(path)
        except OSError:
            continue
        with _HEADER_CACHE_LOCK:
            got = _header_cache().get(_header_path_key(path))
        if got is None or got[0] != stamp:
            return False
    return True


def warm_file(path: str, cancel=None, chunk: int = 4 << 20) -> None:
    """Read a file's bytes once and drop them (a worker thread), so the full read on the window's thread right after
    comes from the system's file cache (a network drive answers slowly the first time)."""
    try:
        with open(path, "rb") as fh:
            while fh.read(chunk):
                if cancel is not None and cancel.is_set():
                    return
    except OSError:
        pass


def prefetch_headers(paths, progress=None, cancel=None) -> int:
    """Read the headers of these files into the cache (a worker thread, before checks on the window's thread).
    progress(done, total) after each file; cancel: a threading.Event. A file that cannot be read is passed over (the
    check that reads it later says so). Returns the number read."""
    global _header_cache_need
    paths = list(paths)
    # re-review N1: room for this whole list; check 5: never less than an earlier list's (a small box pick read while a
    # night's read runs must not shrink the room); bounded by the largest list read in this session
    _header_cache_need = max(_header_cache_need, len(paths) + 100)
    done = 0
    for i, path in enumerate(paths):
        if cancel is not None and cancel.is_set():
            break
        try:
            read_header(path)
            done += 1
        except Exception:
            pass
        if progress is not None:
            progress(i + 1, len(paths))
    return done


def _sip_terms(header: dict, prefix: str) -> list[tuple[int, int, float]]:
    try:
        order = int(header.get(f"{prefix}_ORDER", 0) or 0)
    except (TypeError, ValueError):
        return []
    terms = []
    for p in range(order + 1):
        for q in range(order + 1 - p):
            v = header.get(f"{prefix}_{p}_{q}")
            if v is None:
                continue
            try:
                c = float(v)
            except (TypeError, ValueError):
                continue
            if c != 0.0:
                terms.append((p, q, c))
    return terms


def header_wcs(header: dict) -> dict | None:
    """A celestial plate solution (TAN, with SIP distortion when present) written into the FITS header by the
    capture or plate-solving software, or None. Pixel coordinates are 0-based on the frame as saved."""
    if not header:
        return None
    t1, t2 = str(header.get("CTYPE1", "")).upper(), str(header.get("CTYPE2", "")).upper()
    if not (t1.startswith("RA---TAN") and t2.startswith("DEC--TAN")):
        return None
    try:
        crval = (float(header["CRVAL1"]), float(header["CRVAL2"]))
        crpix = (float(header["CRPIX1"]) - 1.0, float(header["CRPIX2"]) - 1.0)
        if header.get("CD1_1") is not None:
            cd = np.array([[float(header.get("CD1_1", 0.0)), float(header.get("CD1_2", 0.0))],
                           [float(header.get("CD2_1", 0.0)), float(header.get("CD2_2", 0.0))]])
        else:
            cdelt1, cdelt2 = float(header["CDELT1"]), float(header["CDELT2"])
            pc = np.array([[float(header.get("PC1_1", 1.0)), float(header.get("PC1_2", 0.0))],
                           [float(header.get("PC2_1", 0.0)), float(header.get("PC2_2", 1.0))]])
            if header.get("PC1_1") is None and header.get("CROTA2") is not None:
                # FITS convention: CD1_2 = -CDELT2 sin(rho), CD2_1 = CDELT1 sin(rho).
                rot = math.radians(float(header["CROTA2"]))
                pc = np.array([[math.cos(rot), -math.sin(rot) * cdelt2 / cdelt1],
                               [math.sin(rot) * cdelt1 / cdelt2, math.cos(rot)]])
            cd = np.diag([cdelt1, cdelt2]) @ pc
    except (KeyError, TypeError, ValueError):
        return None
    det = float(np.linalg.det(cd))
    if not np.all(np.isfinite(cd)) or abs(det) < 1e-20 or not (-90 <= crval[1] <= 90):
        return None
    sip = "SIP" in t1 and "SIP" in t2
    return {"crval": crval, "crpix": crpix, "cd": cd, "cd_inv": np.linalg.inv(cd),
            "a": _sip_terms(header, "A") if sip else [], "b": _sip_terms(header, "B") if sip else [],
            "ap": _sip_terms(header, "AP") if sip else [], "bp": _sip_terms(header, "BP") if sip else [],
            "scale_arcsec": math.sqrt(abs(det)) * 3600.0}


def _poly(terms, u, v):
    out = np.zeros_like(np.asarray(u, dtype=float))
    for p, q, c in terms:
        out = out + c * np.power(u, p) * np.power(v, q)
    return out


def wcs_pixel_to_sky(wcs: dict, x, y):
    """0-based pixel(s) on the frame as saved -> RA, Dec in degrees."""
    u = np.asarray(x, dtype=float) - wcs["crpix"][0]
    v = np.asarray(y, dtype=float) - wcs["crpix"][1]
    if wcs["a"] or wcs["b"]:
        u, v = u + _poly(wcs["a"], u, v), v + _poly(wcs["b"], u, v)
    cd = wcs["cd"]
    xi = np.radians(cd[0, 0] * u + cd[0, 1] * v)
    eta = np.radians(cd[1, 0] * u + cd[1, 1] * v)
    a0, d0 = math.radians(wcs["crval"][0]), math.radians(wcs["crval"][1])
    rho = np.hypot(xi, eta)
    c = np.arctan(rho)
    safe = np.where(rho > 0, rho, 1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        ra = a0 + np.arctan2(xi * np.sin(c), rho * math.cos(d0) * np.cos(c) - eta * math.sin(d0) * np.sin(c))
        dec = np.arcsin(np.clip(np.cos(c) * math.sin(d0) + eta * np.sin(c) * math.cos(d0) / safe, -1.0, 1.0))
    dec = np.where(rho > 0, dec, d0)
    return np.degrees(ra) % 360.0, np.degrees(dec)


def wcs_sky_to_pixel(wcs: dict, ra, dec):
    """RA, Dec in degrees -> 0-based pixel(s) on the frame as saved (NaN for points behind the tangent plane)."""
    a = np.radians(np.asarray(ra, dtype=float))
    d = np.radians(np.asarray(dec, dtype=float))
    a0, d0 = math.radians(wcs["crval"][0]), math.radians(wcs["crval"][1])
    cosc = math.sin(d0) * np.sin(d) + math.cos(d0) * np.cos(d) * np.cos(a - a0)
    with np.errstate(invalid="ignore", divide="ignore"):
        xi = np.degrees(np.cos(d) * np.sin(a - a0) / cosc)
        eta = np.degrees((math.cos(d0) * np.sin(d) - math.sin(d0) * np.cos(d) * np.cos(a - a0)) / cosc)
    inv = wcs["cd_inv"]
    U = inv[0, 0] * xi + inv[0, 1] * eta
    V = inv[1, 0] * xi + inv[1, 1] * eta
    if wcs["ap"] or wcs["bp"]:
        u, v = U + _poly(wcs["ap"], U, V), V + _poly(wcs["bp"], U, V)
    elif wcs["a"] or wcs["b"]:
        u, v = U.copy(), V.copy()
        for _ in range(8):           # invert the forward distortion by fixed-point iteration
            u, v = U - _poly(wcs["a"], u, v), V - _poly(wcs["b"], u, v)
    else:
        u, v = U, V
    x = u + wcs["crpix"][0]
    y = v + wcs["crpix"][1]
    bad = ~(cosc > 0)
    return np.where(bad, np.nan, x), np.where(bad, np.nan, y)


def wcs_to_image(x, y, factor: float):
    """Pixels on the frame as saved -> pixels on the binned, debayered image (factor = app binning x 2 for a color
    camera's superpixel debayer, x 1 for a monochrome camera)."""
    return (np.asarray(x, dtype=float) + 0.5) / factor - 0.5, (np.asarray(y, dtype=float) + 0.5) / factor - 0.5


def image_to_wcs(x, y, factor: float):
    return (np.asarray(x, dtype=float) + 0.5) * factor - 0.5, (np.asarray(y, dtype=float) + 0.5) * factor - 0.5


def wcs_center(wcs: dict, shape_saved: tuple[int, int]) -> tuple[float, float]:
    """RA, Dec (degrees) at the center of a frame of shape (rows, cols) as saved."""
    h, w = shape_saved
    ra, dec = wcs_pixel_to_sky(wcs, (w - 1) / 2.0, (h - 1) / 2.0)
    return float(ra), float(dec)


def wcs_solve(wcs: dict, factor: float, sources: list, stars: list[dict], ra_deg: float, dec_deg: float,
              scale_arcsec: float, shape: tuple[int, int], tolerance_px: float = 3.0) -> dict | None:
    """Use the header's plate solution: put the catalog stars on the image through it, check them against the
    stars actually found, and express the result in place_stars's convention (shift, rotation, mirror, scale
    about (ra_deg, dec_deg)) so the rest of the app uses it like a matched chart. None when it does not fit."""
    cat = [s for s in stars if s.get("ra") is not None and s.get("dec") is not None]
    if len(cat) < 4 or len(sources) < 4:
        return None
    ra = np.array([s["ra"] for s in cat], dtype=float)
    dec = np.array([s["dec"] for s in cat], dtype=float)
    sx, sy = wcs_sky_to_pixel(wcs, ra, dec)
    px, py = wcs_to_image(sx, sy, factor)
    h, w = shape
    inside = np.isfinite(px) & np.isfinite(py) & (px > -20) & (px < w + 20) & (py > -20) & (py < h + 20)
    if inside.sum() < 4:
        return None
    e, n = std_coords(ra, dec, ra_deg, dec_deg)   # P1c-1: the same tangent plane the header's TAN solution uses
    e, n = e / scale_arcsec, n / scale_arcsec
    best = None
    for mirrored in (False, True):
        par, rms = _fit_placement(e[inside], n[inside], px[inside], py[inside], mirrored)
        if best is None or rms < best[1]:
            best = (par, rms)
    par = best[0]
    src = np.asarray(sources, dtype=float)
    # How many catalog stars land on a detected star (brightest catalog stars first, as in the other solvers).
    order = np.argsort([s.get("bright", s.get("mag", 99)) if s.get("bright", s.get("mag")) is not None else 99
                        for s in cat])
    use = [i for i in order if inside[i]][:60]
    dist = np.hypot(px[use, None] - src[None, :, 0], py[use, None] - src[None, :, 1])
    j = dist.argmin(axis=1)
    hit = dist.min(axis=1) < tolerance_px
    if hit.sum() < 4:
        return None
    # Refine the linear placement on the matched stars (absorbs a small shift between header and frame).
    hit_idx = np.array(use)[hit]
    mirrored = par["mirrored"]
    par, _rms = _fit_placement(e[hit_idx], n[hit_idx], src[j[hit], 0], src[j[hit], 1], mirrored)
    placed = [(float(src[j[k], 0]), float(src[j[k], 1]), cat[use[k]]) for k in range(len(use)) if hit[k]]
    # 2.4.0 (Fable P1c-1): keep the header's own plate solution (TAN, plus SIP distortion when it has one) so the
    # catalog stars are placed through it directly; the small shift between header and frame is the matched
    # stars' median offset.
    shift = (float(np.median(src[j[hit], 0] - px[hit_idx])), float(np.median(src[j[hit], 1] - py[hit_idx])))
    return {"hits": int(hit.sum()), "angle": par["angle"], "mirrored": mirrored, "scale_factor": par["scale_factor"],
            "placed": placed, "target_xy": (par["tx"], par["ty"]), "score": (int(hit.sum()), 0.0),
            "match_count": len(use), "from_header": True,
            "wcs": wcs, "wcs_factor": float(factor), "wcs_shift": shift, "wcs_ref": (float(ra_deg), float(dec_deg))}


def header_rotator(header: dict) -> float | None:
    """Camera rotator angle in degrees (ROTATOR, ROTATANG, ROTANG, ROTPA), or None."""
    for key in ("ROTATOR", "ROTATANG", "ROTANG", "ROTPA", "ROT_ANG"):
        v = header.get(key)
        if v is None:
            continue
        try:
            return float(v) % 360.0
        except (TypeError, ValueError):
            continue
    return None


def rotator_excursion_start(angles: list) -> int | None:
    """2.2.7: index of the first frame after a rotator excursion, else None. angles: each light's rotator reading in
    time order (rejected frames included, None when a header has none). A mount flip done with the camera turned
    back to its first angle leaves the images unflipped (ROTATOR 360 → 180 during the flip → 360/0 again), so the
    alignment sees no flip, but the light path through the telescope has changed: treat the frames after the
    excursion as a new segment, as a flip."""
    ref = next((a for a in angles if a is not None), None)
    if ref is None:
        return None
    seen_excursion = False
    for i, a in enumerate(angles):
        if a is None:
            continue
        far = angle_difference(a, ref) > 90.0
        if far:
            seen_excursion = True
        elif seen_excursion:
            return i
    return None


def angle_difference(a: float, b: float) -> float:
    """Smallest difference between two angles in degrees (360 and 0 are the same)."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


def rotator_difference(a: float, b: float) -> float:
    """Difference between two rotator readings that ignores a meridian flip: on a German mount the readings on the
    two sides of the pier differ by 180° for the same camera position on the telescope (30° and 210° are the same
    position), so the angles are compared modulo 180°."""
    d = angle_difference(a, b)
    return min(d, 180.0 - d)


# ---- 2.2.18 (item 8): alt-az mounts and derotators ----------------------------------------
# SHOBS-P grew up on a German equatorial mount (GEM): meridian flips, pier sides, a rotator that turns 180° at the
# flip. An alt-az mount has none of these. With a derotator (a Nasmyth PlaneWave PW1000 run by NINA) ROTATOR is the
# sky position angle the derotator holds (it drifts smoothly by 0.04-0.3° over a night), and NINA writes PIERSIDE
# 'East' all night; without a derotator the field turns on the sensor through the night. The mount comes from the
# headers when they say it unambiguously, else from the Mount choice in the Optics box.

MOUNT_GEM = "gem"
MOUNT_ALTAZ = "altaz"
MOUNT_LABELS = {MOUNT_GEM: "German equatorial", MOUNT_ALTAZ: "Alt-az"}
ROTATOR_DRIFT_MIN = 0.01      # degrees: a derotator's smooth drift over the night is at least this ...
ROTATOR_DRIFT_MAX = 0.5       # ... and at most this (PW1000: 0.04-0.34°); John's ASIAIR solved PA creeps 1-2° on a GEM
_ROTATOR_DEVICE_KEYS = ("ROTNAME", "ROTSTPSZ")   # a rotator device named in the header (NINA)
ROTATOR_TURN_RMS = 0.05       # 2.4.0 (#154): a drift that turns back lies on a smooth curve to this share of its range
ROTATOR_TURN_MIN_FRAMES = 12  # ... judged on at least this many readings
ROTATOR_STEP_MAX = 2.0        # degrees: larger steps between frames are camera moves or flips, not drift
ALTAZ_FLAT_PA_TOL = 5.0       # degrees: flats and lights at sky position angles further apart = camera turned
_ALTAZ_NAME = _re.compile(
    r"planewave interface|\bpwi ?[34]\b|\bl-?(?:350|500|600)\b|\bpw ?1000\b|\bcdk ?(?:700|1000)\b|nasmyth|derotator"
    r"|\balt[- /]?az|unistellar|evscope|seestar|vespera|stellina|\bdwarf ?(?:ii|2|3|lab)\b", _re.I)
_MOUNT_KEYS = ("MOUNTTYP", "MOUNTTYPE", "MNTTYPE", "MOUNT", "TELMOUNT")


def mount_label(mount: str | None) -> str:
    return MOUNT_LABELS.get(mount or "", MOUNT_LABELS[MOUNT_GEM])


def _header_time_key(header: dict):
    return str(header.get("DATE-OBS") or header.get("DATE-BEG") or "")


def rotator_drift(angles: list) -> dict | None:
    """2.2.18 (item 8): does a night's rotator reading drift smoothly (a derotator holding the sky's position angle)?
    angles in time order (None skipped). Smooth: no step over ROTATOR_STEP_MAX, a total change of at least
    ROTATOR_DRIFT_MIN, the reading changing on most steps and mostly in one direction (a static GEM rotator reads the
    same value all night; jitter goes both ways). 2.4.0 (#154): or in one direction and then, past one turning point, in
    the other: a derotator near the meridian slows, stops and turns back (Moeller, 20 Dec 2026: 109.9939 -> 109.9884 ->
    110.0143). Returns {"first", "last", "span" (lowest to highest reading), "turn" (the reading it turned at, or None)}, or
    None."""
    vals = [float(a) for a in angles if a is not None and math.isfinite(float(a))]
    if len(vals) < 4:
        return None
    steps = [((b - a + 180.0) % 360.0) - 180.0 for a, b in zip(vals, vals[1:])]
    if any(abs(d) > ROTATOR_STEP_MAX for d in steps):
        return None
    total = sum(steps)
    moving = [d for d in steps if abs(d) > 1e-6]
    if len(moving) < 0.6 * len(steps):
        return None

    def one_way(leg) -> bool:
        """Most of the leg's moving steps go the way the whole leg does."""
        mv, net = [d for d in leg if abs(d) > 1e-6], sum(leg)
        return bool(mv) and sum(1 for d in mv if d * net > 0) >= 0.8 * len(mv)

    if abs(total) >= ROTATOR_DRIFT_MIN and one_way(steps):
        return {"first": vals[0], "last": vals[-1], "span": abs(total), "turn": None}
    # 2.4.0 (#154): one turn-around. Around the turning point the steps are as small as the encoder's own noise, so the
    # share of steps in one direction says nothing there: the readings must lie on a smooth curve (a cubic in frame
    # number, to ROTATOR_TURN_RMS of the range) that turns once at most. Jitter and random walks do not.
    path = np.concatenate([[0.0], np.cumsum(steps)])
    reach = float(np.ptp(path))
    if len(vals) < ROTATOR_TURN_MIN_FRAMES or reach < ROTATOR_DRIFT_MIN:
        return None
    x = np.linspace(-1.0, 1.0, len(path))
    curve = np.polynomial.polynomial.polyval(x, np.polynomial.polynomial.polyfit(x, path, 3))
    if float(np.std(path - curve)) > ROTATOR_TURN_RMS * reach:
        return None
    way = np.sign(np.diff(curve))
    way = way[way != 0]
    if int((np.diff(way) != 0).sum()) > 1:
        return None
    k = int(np.argmin(path) if way.size and way[0] < 0 else np.argmax(path))   # the extreme the curve turns at
    turned = 0 < k < len(path) - 1 and bool((np.diff(way) != 0).any())
    return {"first": vals[0], "last": vals[-1], "span": reach, "turn": vals[k] if turned else None}


def _lco_class(header: dict) -> str:
    """'0m4', '1m0' or '2m0' for a Las Cumbres Observatory frame, else ''."""
    if not lco_header.is_lco(header):
        return ""
    m = _re.search(r"\b(0m4|1m0|2m0)", f"{header.get('TELID') or ''} {header.get('TELESCOP') or ''}".lower())
    return m.group(1) if m else ""


def detect_mount(headers: list[dict]) -> dict:
    """2.2.18 (item 8): the mount type from a night's light headers (any order; sorted by DATE-OBS when present).
    Returns {"mount": MOUNT_GEM / MOUNT_ALTAZ / None, "sure": bool, "derotator": True / False / None,
    "why": words, "max_alt": highest CENTALT/OBJCTALT or None}. Sure GEM: PIERSIDE takes both sides in the night, or the
    rotator turns by 180° (a meridian flip). Sure alt-az: a mount-type keyword says so, a Unistellar eVscope, or a
    derotator: the rotator drifts smoothly by ROTATOR_DRIFT_MIN to ROTATOR_DRIFT_MAX while PIERSIDE never changes,
    a rotator device is named (ROTNAME / ROTSTPSZ) AND the telescope is a usual alt-az system. Drift alone is never
    enough (review): an ASIAIR on a German mount writes ROTATOR as each frame's solved angle, which creeps 1-2° on a
    night without a flip. Only a hint (sure False): the telescope or rotator name is a usual alt-az system (PlaneWave
    PWI4, PW1000, CDK700, L-series, which can also sit on a wedge). mount None: the headers cannot tell; the Mount
    choice decides."""
    hs = [h for h in (headers or []) if isinstance(h, dict)]
    out = {"mount": None, "sure": False, "derotator": None, "why": "", "max_alt": None}
    if not hs:
        return out
    if all(_header_time_key(h) for h in hs):
        hs = sorted(hs, key=_header_time_key)
    size = _lco_class(hs[0])
    if size:
        # 2.4.0 (24 Dec): LCO's own telescopes, whatever the Mount box was left at for the last frames
        gem = size in ("0m4", "1m0")
        words = "0.4 m and 1 m telescopes are equatorial" if gem else "2 m telescopes are alt-az, with a derotator"
        out.update(mount=MOUNT_GEM if gem else MOUNT_ALTAZ, sure=True, network=True, why=f"LCO's {words}",
                   derotator=None if gem else True)
    alts = [_header_float(h, "CENTALT", "OBJCTALT") for h in hs]
    alts = [a for a in alts if a is not None and -5.0 <= a <= 90.0]
    out["max_alt"] = max(alts) if alts else None
    if size:
        return out
    sides = {("east" if "east" in str(h.get("PIERSIDE")).lower() else "west")
             for h in hs if any(w in str(h.get("PIERSIDE") or "").lower() for w in ("east", "west"))}
    rots = [header_rotator(h) for h in hs]
    known = [r for r in rots if r is not None]
    flip = any(abs(angle_difference(a, b) - 180.0) <= ROTATOR_STEP_MAX for a, b in zip(known, known[1:]))
    if len(sides) == 2:
        out.update(mount=MOUNT_GEM, sure=True, why="PIERSIDE changes sides during the night (a meridian flip)")
        return out
    if flip:
        out.update(mount=MOUNT_GEM, sure=True, why="the rotator reading turns by 180° (a meridian flip)")
        return out
    for h in hs[:1]:
        for key in _MOUNT_KEYS:
            text = str(h.get(key) or "").lower()
            if not text:
                continue
            if _re.search(r"\balt[- /]?az|azimuth", text):
                out.update(mount=MOUNT_ALTAZ, sure=True, why=f"{key} = '{h.get(key)}'")
                return out
            if _re.search(r"equatorial|\bgem\b|german", text):
                out.update(mount=MOUNT_GEM, sure=True, why=f"{key} = '{h.get(key)}'")
                return out
    names = " / ".join(str(hs[0].get(k) or "") for k in ("TELESCOP", "ROTNAME", "INSTRUME") + _MOUNT_KEYS
                       if hs[0].get(k))
    m = _ALTAZ_NAME.search(names)
    drift = rotator_drift(rots)
    device = any(hs[0].get(k) not in (None, "") for k in _ROTATOR_DEVICE_KEYS)
    if drift is not None and m and device and drift["span"] <= ROTATOR_DRIFT_MAX:
        out.update(mount=MOUNT_ALTAZ, sure=True, derotator=True,
                   why=(f"the rotator drifts smoothly ({drift['first']:.3f}° to "
                        + (f"{drift['turn']:.3f}° and back to " if drift.get("turn") is not None else "")
                        + f"{drift['last']:.3f}°, a derotator holding the sky's angle)" + (f" and PIERSIDE stays '{hs[0].get('PIERSIDE')}'"
                                                      if sides else "")))
        return out
    if is_unistellar(hs[0]):
        out.update(mount=MOUNT_ALTAZ, sure=True, derotator=False, why="a Unistellar eVscope (alt-az, no derotator)")
        return out
    if m:
        out.update(mount=MOUNT_ALTAZ, sure=False, why=f"the headers name '{m.group(0)}', usually an alt-az system")
    return out


def mount_words(detected: dict) -> str:
    """The detected mount in words; an LCO telescope's is equatorial, but not a German one."""
    if detected.get("network") and detected.get("mount") == MOUNT_GEM:
        return "equatorial"
    return mount_label(detected.get("mount"))


def resolve_mount(detected: dict | None, choice: str | None) -> tuple[str, str]:
    """2.2.18 (item 8): (mount used, note). The headers win only when they are sure; otherwise the Mount choice
    (German equatorial when none was made). The note says what was used and why ('' for a plain GEM default)."""
    choice = choice if choice in MOUNT_LABELS else MOUNT_GEM
    d = detected or {}
    if d.get("sure") and d.get("mount") in MOUNT_LABELS:
        if d["mount"] == choice:
            return choice, ("" if choice == MOUNT_GEM else
                            f"Mount: {mount_label(choice)} (the headers agree: {d.get('why')}).")
        return d["mount"], (f"Mount: {mount_words(d)} from the headers ({d.get('why')}); the Mount box "
                            f"says {mount_label(choice)} and is kept for other lights."
                            + ("" if d.get("network") else
                               f" If this is your own telescope, set Mount to {mount_label(d['mount'])}."))
    if d.get("mount") and d["mount"] != choice:
        return choice, (f"Mount: {mount_label(choice)} as chosen in the Optics box, but {d.get('why')}. If this "
                        f"is an {mount_label(d['mount']).lower()} mount, set Mount to {mount_label(d['mount'])}.")
    return choice, ("" if choice == MOUNT_GEM else f"Mount: {mount_label(choice)} as chosen in the Optics box.")


def flat_angle_difference(flat_rot: float, light_rot: float, mount: str | None = None) -> float:
    """2.2.18 (item 8): how far the camera turned between the flats and the lights, from their rotator readings.
    German mount (and unknown): flip-aware (modulo 180°, rotator_difference), as before: after a meridian flip the
    reading changes by 180° but the camera keeps its place on the telescope.
    Alt-az: there is no flip, so a reading 180° away is a real turn: plain difference (modulo 360°). That is the
    rule for an alt-az mount WITHOUT a derotator, where the reading is a mechanical camera angle (a fixed rotator):
    the caller asks above ALTAZ_FLAT_PA_TOL.
    With a derotator (review) the reading is the sky angle it holds, and the camera turns against the optics all
    night anyway (it follows the field rotation). Flats then correct dust on the filter, window and sensor fully, and
    dust/vignetting in front of the derotator only in its symmetric part, whatever the flats' angle; so a derotated
    night gets one log caution, never a question (DEROTATOR_FLAT_NOTE)."""
    if mount == MOUNT_ALTAZ:
        return angle_difference(flat_rot, light_rot)
    return rotator_difference(flat_rot, light_rot)


DEROTATOR_FLAT_NOTE = (
    "on a derotator the camera turns against the optics during the night anyway; flats correct dust on the "
    "filter/window/sensor fully, and dust/vignetting in front of the derotator only in its symmetric part, whatever "
    "the flats' angle")


def flat_angle_tolerance(mount: str | None = None) -> float:
    """2.2.18 (item 8): degrees between flats and lights before the flats-angle caution. German mount: PIER_ANGLE_TOL
    (10°; 7d nit, John 23 Nov 2026, was 2°): the plate-solve/ASIAIR reading wobbles by several degrees with the camera
    not turned (HD 219134 6-7 Nov: 37-38° vs 30°; GSC 03308-00462 13 Nov: flats 209° = 29°, lights 35°), the same
    wobble that set the pier-side tolerance in 2.3.2."""
    return ALTAZ_FLAT_PA_TOL if mount == MOUNT_ALTAZ else PIER_ANGLE_TOL


# ---- Pier side across a campaign (2.2.14 item 20) ---------------------------------------
# 2.2.14 (item 20): HD 219134, 25 Sep–14 Oct: the 210° (after-meridian) side read 0.02–0.06 brighter than the 30°
# side on 3 of 5 nights, the check star moving the same way. Each night records which side (camera angle) each of its
# segments was on, so a campaign can be normalized side by side and comps that step at the flip can be found.

FLIP_STEP_MARK = 0.02   # a night's flip step above this is marked in the night table
# 2.2.15 (item 10): camera angles within this many degrees are one pier side. 2.3.2 (item 8): 10, was 5 (HD 219134
# 6-7 Nov: the solve/ASIAIR said 37-38 deg with the camera not turned, and the night table listed it apart from 30).
PIER_ANGLE_TOL = 10.0


def side_label(angle) -> str:
    """'30°' for a rotator reading (to the nearest degree, 360 = 0)."""
    return f"{int(round(float(angle))) % 360}°"


def night_pier_info(rot_before=None, rot_after=None, pier_before=None, pier_after=None,
                    has_flip: bool = False) -> dict:
    """A night's pier sides: {"source", "before", "after", "note"}. before/after label the segment before the
    meridian flip and the one after it ('' when the night has no such segment).

    ROTATOR (or ROTATANG ...) readings name the side by camera angle ('30°' / '210°'). Without them, the header's
    PIERSIDE ('East' / 'West'). Without either, a night with a flip seen in the image orientation gets 'before flip' /
    'after flip'; a night without one gets no side at all (it cannot be placed)."""
    def num(v):
        try:
            v = float(v)
            return v if math.isfinite(v) else None
        except (TypeError, ValueError):
            return None

    rb, ra = num(rot_before), num(rot_after)
    out = {"source": "", "before": "", "after": "", "note": ""}
    if rb is not None or ra is not None:
        out["source"] = "ROTATOR"
        out["before"] = side_label(rb) if rb is not None else ""
        if has_flip and ra is not None:
            out["after"] = side_label(ra)
            if rb is not None and angle_difference(ra, rb) <= PIER_ANGLE_TOL:
                # The camera was turned back to its first angle after the flip: same angle, other pier side.
                out["after"] = side_label(ra) + " flipped"
        elif has_flip and rb is not None:
            out["after"] = side_label(rb + 180.0)
        return out
    pb = str(pier_before or "").strip().lower()
    pa = str(pier_after or "").strip().lower()
    if pb or pa:
        def word(p):
            return "East" if "east" in p else "West" if "west" in p else (p.title() if p else "")
        out["source"] = "PIERSIDE"
        out["before"] = word(pb)
        out["after"] = word(pa) if has_flip else ""
        return out
    if has_flip:
        out["source"] = "flip"
        out["before"], out["after"] = "before flip", "after flip"
        out["note"] = "no ROTATOR or PIERSIDE in the headers: sides from the image orientation (the flip)"
        return out
    out["note"] = "no ROTATOR or PIERSIDE and no flip: pier side unknown"
    return out


def pier_side_groups(angles, tol: float = PIER_ANGLE_TOL) -> dict:
    """2.2.15 (item 10): camera angles grouped into pier sides. An angle joins a side when it is within ±tol of any
    angle already on it (29° and 30°; 358° and 2° across 360), but never more than 2·tol from the side's most
    frequent angle, so a chain cannot walk toward the other side. The 180° partners of a side are the other side of
    the same pair (210°). Each side is named by its most frequent angle (ties: the smaller). The result does not
    depend on the order of the readings. angles: readings in degrees (one per night and segment, repeats count);
    None / NaN are skipped. Returns {whole-degree angle: representative whole-degree angle}."""
    counts: dict[int, int] = {}
    for a in angles:
        try:
            a = float(a)
        except (TypeError, ValueError):
            continue
        if math.isfinite(a):
            k = int(round(a)) % 360
            counts[k] = counts.get(k, 0) + 1
    out: dict[int, int] = {}
    remaining = set(counts)
    reach = min(2.0 * tol, 45.0)
    while remaining:
        # The most frequent angle left anchors a pair of sides; its family grows by links within tol (mod 180).
        axis = min(remaining, key=lambda x: (-counts[x], x))
        family, frontier = {axis}, [axis]
        while frontier:
            x = frontier.pop()
            for y in sorted(remaining - family):
                if rotator_difference(x, y) <= tol and rotator_difference(y, axis) <= reach:
                    family.add(y)
                    frontier.append(y)
        remaining -= family
        near = [x for x in family if angle_difference(x, axis) <= 90.0]
        far = [x for x in family if angle_difference(x, axis) > 90.0]
        for side in (near, far):
            if side:
                rep = min(side, key=lambda x: (-counts[x], x))
                for x in side:
                    out[x] = rep
    return out


_SIDE_ANGLE = _re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*°(.*)$")


def group_pier_sides(pier_by_night: dict, tol: float = PIER_ANGLE_TOL) -> dict:
    """2.2.15 (item 10): {night: pier info} with every angle side label ('29°', '209° flipped') renamed to its
    group's representative ('30°', '210° flipped'), so nights a degree apart count as one side. Works on the labels
    alone, so series saved by 2.2.14 (per-night angles) group without re-reduction. The infos are copied, never
    changed in place; a renamed one keeps its own readings in "read" ({"before": '29°', "after": '209°'})."""
    def parse(label):
        m = _SIDE_ANGLE.match(str(label or ""))
        return (float(m.group(1)), m.group(2)) if m else None

    readings = []
    for info in pier_by_night.values():
        for key in ("before", "after"):
            got = parse((info or {}).get(key))
            if got is not None:
                readings.append(got[0])
    groups = pier_side_groups(readings, tol)
    out = {}
    for night, info in pier_by_night.items():
        if not isinstance(info, dict):
            out[night] = info
            continue
        new = dict(info)
        for key in ("before", "after"):
            got = parse(info.get(key))
            if got is not None:
                rep = groups.get(int(round(got[0])) % 360)
                if rep is not None:
                    new[key] = f"{rep}°{got[1]}"
        if (new.get("before"), new.get("after")) != (info.get("before"), info.get("after")):
            new["read"] = {"before": info.get("before") or "", "after": info.get("after") or ""}
        out[night] = new
    return out


def camera_angles(labels) -> dict:
    """2.4.0 (26 Dec 2026): {side label: camera angle label}: which pier sides belong to one camera angle. '30°' and
    '210°' (180° apart) are one angle, named by its shorter label; '91° flipped' is 91° on the other pier side, the camera
    turned back; labels without an angle (East, before flip) are all one angle, ''. The labels are group_pier_sides'."""
    axes: list = []
    out = {}
    for label in sorted({str(x or "") for x in labels}, key=lambda x: (len(x), x)):
        m = _SIDE_ANGLE.match(label)
        if not m:
            out[label] = ""
            continue
        a = float(m.group(1)) % 180.0
        near = next((x for x in axes if rotator_difference(a, x[0]) <= PIER_ANGLE_TOL), None)
        if near is None:
            near = (a, side_label(m.group(1)))
            axes.append(near)
        out[label] = near[1]
    return out


def side_text(info: dict | None) -> str:
    """Night table text for a night's sides: '30°', '30°/210°', 'before/after flip', or '—'."""
    if not info:
        return "—"
    b, a = info.get("before") or "", info.get("after") or ""
    if info.get("source") == "flip":
        return "before/after flip"
    if b and a:
        return f"{b}/{a}"
    return b or a or "—"


def point_sides(observations: list[Obs], pier_by_night: dict) -> list[str]:
    """Each point's side label from its night's pier info and its segment ('' when unknown)."""
    out = []
    for o in observations:
        info = pier_by_night.get(o.night) or {}
        out.append((info.get("after") if o.segment == "flip" else info.get("before")) or "")
    return out


def side_offsets(observations: list[Obs], values, sides: list[str], use=None, min_points: int = 5) -> dict:
    """2.2.14 (item 20): how much each pier side reads brighter or fainter than the reference side (the side with
    the most points). Nights with both sides give the cleanest answer (the star cannot change much within a night):
    the median over those nights of (side median - reference side median). A side never seen together with the
    reference side on one night falls back on the whole-series medians (less safe for a variable star).
    Returns {"ref", "offsets": {side: mag}, "how": {side: words}, "counts": {side: points}, "nights": {side: n}}."""
    vals = np.asarray(values, dtype=float)
    ok = np.isfinite(vals) & np.array([bool(s) for s in sides], dtype=bool)
    if use is not None:
        ok &= np.asarray(use, dtype=bool)
    counts: dict[str, int] = {}
    nights_of: dict[str, set] = {}
    for o, s, good in zip(observations, sides, ok):
        if good:
            counts[s] = counts.get(s, 0) + 1
            nights_of.setdefault(s, set()).add(o.night)
    out = {"ref": "", "offsets": {}, "how": {}, "counts": counts, "nights": {s: len(n) for s, n in nights_of.items()}}
    if not counts:
        return out
    ref = max(counts, key=lambda s: (counts[s], s))
    out["ref"] = ref
    out["offsets"][ref] = 0.0
    out["how"][ref] = "reference"
    by = {}
    for o, s, v, good in zip(observations, sides, vals, ok):
        if good:
            by.setdefault((o.night, s), []).append(v)
    for side in counts:
        if side == ref:
            continue
        steps = []
        for night in sorted(nights_of[side] & nights_of[ref]):
            a, b = by.get((night, side), []), by.get((night, ref), [])
            if len(a) >= min_points and len(b) >= min_points:
                steps.append(float(np.median(a) - np.median(b)))
        if steps:
            out["offsets"][side] = float(np.median(steps))
            out["how"][side] = f"median step on {len(steps)} night{'s' if len(steps) != 1 else ''} with both sides"
        else:
            sv = vals[ok & np.array([s == side for s in sides])]
            rv = vals[ok & np.array([s == ref for s in sides])]
            out["offsets"][side] = float(np.median(sv) - np.median(rv))
            out["how"][side] = "series medians (no night has both sides)"
    return out


def apply_side_offsets(sides: list[str], values, offsets: dict) -> list[float]:
    """Each point moved onto the reference side's level ('pier side as segments')."""
    return [float(v) - offsets.get(s, 0.0) if s else float(v) for s, v in zip(sides, values)]


def pier_verdicts(summary: list[dict], steady: float = 0.01, stepper: float = 0.02) -> list[dict]:
    """2.2.14 (item 20): from comp_health's per-star flip steps (one per night with both sides), which stars read
    the same on both pier sides and which step. Adds "pier" (words) and "pier_kind" ('steady' / 'steps' / '') to
    each summary row and returns the rows."""
    for row in summary:
        steps = [v for v in (row.get("flip_steps") or {}).values() if math.isfinite(v)]
        if not steps:
            row["pier"], row["pier_kind"] = "—", ""
            continue
        med = float(np.median(steps))
        worst = max(steps, key=abs)
        n = len(steps)
        if abs(med) > stepper or (n >= 2 and sum(1 for s in steps if abs(s) > stepper) > n / 2):
            row["pier"], row["pier_kind"] = f"STEPS {med:+.3f} ({n} night{'s' if n != 1 else ''})", "steps"
        elif abs(med) <= steady and abs(worst) <= stepper:
            row["pier"], row["pier_kind"] = f"steady {med:+.3f} ({n} night{'s' if n != 1 else ''})", "steady"
        else:
            row["pier"], row["pier_kind"] = f"{med:+.3f}, worst {worst:+.3f} ({n})", ""
    return summary


def edge_problems(observations: list, shape: tuple, comp_names: list[str], check_name: str, margin: float,
                  flat: np.ndarray | None = None, flat_scale: float = 1.0, weak_flat: float = 0.85) -> list[str]:
    """2.2.3: comparison, spare and check stars that sit near the frame edge (or where the flat is weak) in a night:
    one sentence per star with a problem. 2.4.0 fit-in F3 (m471): the facts are edge_records' (the app builds its
    one end-of-run line per star from those); this sentence no longer ends "Consider leaving it out"."""
    return [f"{r['label']} {r['words']}: the flat corrects edges and corners least well, so it can read wrong all "
            "night." for r in edge_records(observations, shape, comp_names, check_name, margin, flat, flat_scale,
                                           weak_flat)]


def edge_records(observations: list, shape: tuple, comp_names: list[str], check_name: str, margin: float,
                 flat: np.ndarray | None = None, flat_scale: float = 1.0, weak_flat: float = 0.85) -> list[dict]:
    """2.4.0 fit-in F3 (area F, m471): the stars of a night that came near the frame edge or sit where the flat is
    weak, as records: {"label" ("comp NAME" / "check NAME" / "spare NAME"), "kind", "name", "closest" (px from the
    nearest edge), "near" (closer than margin), "flat_pct" (the flat there, % of the center, when under weak_flat,
    else None), "words" ("comes within 12 px of the frame edge (stars at least 39 px in are safe)")}.

    observations: one night's points; their .pos holds each star's position per frame ("c": comps in order,
    "k": check, "s": {spare name: [x, y]}). shape: (height, width) of the measured image. margin: the closest a
    star may come to an edge, in pixels. flat: optional normalized master flat (pixels of the calibrated mosaic,
    flat_scale times the measured image's)."""
    h, w = shape[0], shape[1]
    # The flat as the measured image sees it: on a color camera one value per 2x2 superpixel (the mean of its
    # four colors, so a red or blue pixel's lower level is not mistaken for vignetting), relative to the center.
    flat_img = None
    if flat is not None:
        f = np.asarray(flat, dtype=float)
        k = max(1, int(round(flat_scale)))
        if k > 1:
            hh, ww = (f.shape[0] // k) * k, (f.shape[1] // k) * k
            f = f[:hh, :ww].reshape(hh // k, k, ww // k, k)
            with np.errstate(all="ignore"):
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    f = np.nanmean(f, axis=(1, 3))
        ch, cw = f.shape[0] // 2, f.shape[1] // 2
        dh, dw = max(1, f.shape[0] // 10), max(1, f.shape[1] // 10)
        center = float(np.nanmedian(f[ch - dh:ch + dh + 1, cw - dw:cw + dw + 1]))
        if math.isfinite(center) and center > 0:
            flat_img = f / center
    tracks: dict[str, list] = {}
    for o in observations:
        pos = getattr(o, "pos", None) or {}
        for k, xy in enumerate(pos.get("c") or []):
            if xy is not None and k < len(comp_names):
                tracks.setdefault(f"comp {comp_names[k]}", []).append(xy)
        if pos.get("k") is not None and check_name:
            tracks.setdefault(f"check {check_name}", []).append(pos["k"])
        for name, xy in (pos.get("s") or {}).items():
            if xy is not None:
                tracks.setdefault(f"spare {name}", []).append(xy)
    out = []
    for label, pts in tracks.items():
        xy = np.array(pts, dtype=float)
        if xy.size == 0:
            continue
        dist = np.minimum.reduce([xy[:, 0], xy[:, 1], (w - 1) - xy[:, 0], (h - 1) - xy[:, 1]])
        closest = float(np.nanmin(dist))
        problem = []
        flat_pct = None
        if closest < margin:
            # 2.2.19 (nit): say how far in a star has to be, so the user knows where to pick instead
            # step 6c (item e): "within 0 px" read oddly: a star that reaches the edge says so
            near = ("reaches the frame edge" if round(closest) <= 0
                    else f"comes within {closest:.0f} px of the frame edge")
            problem.append(f"{near} (stars at least {margin:.0f} px in are safe)")
        if flat_img is not None:
            fx = np.clip(np.round(xy[:, 0]).astype(int), 0, flat_img.shape[1] - 1)
            fy = np.clip(np.round(xy[:, 1]).astype(int), 0, flat_img.shape[0] - 1)
            vals = flat_img[fy, fx]
            vals = vals[np.isfinite(vals)]
            if vals.size and float(np.min(vals)) < weak_flat:
                flat_pct = float(np.min(vals)) * 100.0
                problem.append(f"sits where the flat is only {flat_pct:.0f}% of the center (heavy vignetting)")
        if problem:
            kind, _sep, name = label.partition(" ")
            out.append({"label": label, "kind": kind, "name": name, "closest": closest, "near": closest < margin,
                        "flat_pct": flat_pct, "words": " and ".join(problem)})
    return out


def check_edge_alternative(observations: list, shape: tuple, margin: float, check_name: str,
                           max_dmag: float = 1.5) -> dict | None:
    """2.3.1 (nit): a check star near (or off) the frame edge: the spare that would have made a better check: measured
    in at least 95 % of the night's frames, never closer than `margin` px to an edge, closest to the check in
    instrumental brightness (within max_dmag). Returns {"name", "closest_px", "dmag" (spare - check)} or None."""
    h, w = shape[0], shape[1]
    obs = list(observations or [])
    if not obs or not check_name:
        return None
    k_inst = [o.kmag for o in obs if getattr(o, "kmag", None) is not None and math.isfinite(o.kmag)]
    if not k_inst:
        return None
    k_med = float(np.median(k_inst))
    tracks: dict = {}
    for o in obs:
        pos = getattr(o, "pos", None) or {}
        for name, xy in (pos.get("s") or {}).items():
            v = (getattr(o, "spare_insts", None) or {}).get(name)
            if xy is not None and v is not None and math.isfinite(v):
                tracks.setdefault(name, ([], []))
                tracks[name][0].append(xy)
                tracks[name][1].append(v)
    best = None
    for name, (pts, vals) in tracks.items():
        if name == check_name or len(vals) < 0.95 * len(obs):
            continue
        xy = np.array(pts, dtype=float)
        closest = float(np.nanmin(np.minimum.reduce([xy[:, 0], xy[:, 1], (w - 1) - xy[:, 0], (h - 1) - xy[:, 1]])))
        if not closest >= margin:
            continue
        dmag = float(np.median(vals)) - k_med
        if abs(dmag) > max_dmag:
            continue
        if best is None or abs(dmag) < abs(best["dmag"]):
            best = {"name": name, "closest_px": closest, "dmag": dmag}
    return best


def check_missing_frames(observations: list) -> list[int]:
    """2.3.1 (nit): indices (in time order) of a night's frames where the check star's aperture or sky ring fell off
    the frame (2.3.0 #50 keeps those frames without a check value; Obs.check_lost says why). A check too faint in a
    frame ("no flux above sky") is not an edge problem and is not counted."""
    obs = sorted(observations or [], key=lambda o: o.jd)
    return [k for k, o in enumerate(obs)
            if getattr(o, "check_lost", "") and "no flux above sky" not in str(o.check_lost)]


def night_setup_differences(new: dict, others: dict) -> list[str]:
    """2.2.3: how a night's reduction settings differ from the other nights of a series.

    new: {"binning", "radius", "sky_in", "sky_out", "comps", "check"} for the night being added.
    others: {night: the same kind of dict} (series saved before 2.2.3 hold only "binning"; missing keys are skipped).
    Returns one plain sentence per difference."""
    out = []

    def collect(key):
        vals = {}
        for night, info in sorted(others.items()):
            if isinstance(info, dict) and info.get(key) not in (None, "", []):
                vals.setdefault(_setup_text(key, info[key]), []).append(night)
        return vals

    for key, label in (("binning", "binning"), ("radius", "aperture radius"), ("sky_in", "inner sky radius"),
                       ("sky_out", "outer sky radius"), ("comps", "comparison star(s)"), ("check", "check star"),
                       ("instrument", "telescope / camera"), ("observer", "observer"),
                       ("photon_noise", "photon noise"),   # 2.2.17 (item 8, review)
                       ("rgb_channel", "channel of the color images")):   # 2.2.18 (review S4)
        mine = new.get(key)
        if mine in (None, "", []):
            continue
        theirs = collect(key)
        mine_t = _setup_text(key, mine)
        different = {t: n for t, n in theirs.items() if t != mine_t}
        if different:
            parts = "; ".join(f"{t} on {', '.join(n[:3])}{' …' if len(n) > 3 else ''}" for t, n in different.items())
            out.append(f"{label}: {mine_t} on this night, {parts}")
    # 2.2.17 (item 8, review): nights reduced before 2.2.17 have no photon_noise entry: say so when this one has it.
    if isinstance(new.get("photon_noise"), dict):
        older = sorted(n for n, info in others.items() if isinstance(info, dict) and not info.get("photon_noise"))
        if older:
            out.append(f"photon noise: {_setup_text('photon_noise', new['photon_noise'])} on this night; the "
                       f"pre-2.2.17 model (image units as electrons + 0.005 mag, larger error bars) on "
                       f"{', '.join(older[:3])}{' …' if len(older) > 3 else ''}")
    return out


def _setup_text(key: str, value) -> str:
    if key == "comps":
        return " + ".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
    if key in ("radius", "sky_in", "sky_out"):
        try:
            return f"{float(value):g} px"
        except (TypeError, ValueError):
            return str(value)
    if key == "binning":
        return f"Bin {value}"
    if key == "rgb_channel":   # 2.2.18 (review S4)
        return RGB_CHANNEL_WORDS.get(value, str(value))
    if key == "photon_noise" and isinstance(value, dict):   # 2.2.17 (item 8)
        if value.get("source") == "EGAIN" and value.get("e_per_adu"):
            return f"electrons via EGAIN {float(value['e_per_adu']):.3g} e-/ADU"
        if value.get("source") == "FLUX" and value.get("e_per_adu"):   # Fable review D12
            return f"electrons via the SHOBS-FLUX camera profile's gain {float(value['e_per_adu']):.3g} e-/ADU"
        return {"sky": "electrons from the sky's noise", "assumed": "1 e-/ADU assumed",
                "old": "pre-2.2.17 model"}.get(value.get("source"), str(value.get("source")))
    return str(value)


def typical_rotator(angles: list[float], mount: str | None = None) -> float | None:
    """2.2.3: the most common camera position among rotator readings (180° apart counts as the same position),
    returned as one of the readings. None for an empty list. 2.2.18 (item 8): mount=MOUNT_ALTAZ compares without
    the flip, within ALTAZ_FLAT_PA_TOL (flat_angle_difference)."""
    if not angles:
        return None
    best, best_n = None, -1
    tol = flat_angle_tolerance(mount)
    for a in angles:
        n = sum(1 for b in angles if flat_angle_difference(a, b, mount) <= tol)
        if n > best_n:
            best, best_n = a, n
    return best


def rotator_spread(angles: list[float], mount: str | None = None) -> float | None:
    """2.2.3: the largest camera-position difference among rotator readings (flip-aware), or None.
    2.2.18 (item 8): mount as in typical_rotator."""
    if len(angles) < 2:
        return None if not angles else 0.0
    ref = typical_rotator(angles, mount)
    return max(flat_angle_difference(ref, a, mount) for a in angles)


def rotator_summary(angles: list[float], mount: str | None = None) -> str:
    """2.2.3: e.g. '30° (40 files), 2° (10 files)', grouping flip-equivalent readings. 2.2.18 (item 8): mount as in
    typical_rotator."""
    groups: list[list[float]] = []
    tol = flat_angle_tolerance(mount)
    for a in angles:
        for g in groups:
            if flat_angle_difference(g[0], a, mount) <= tol:
                g.append(a)
                break
        else:
            groups.append([a])
    groups.sort(key=len, reverse=True)
    return ", ".join(f"{g[0]:g}° ({len(g)} file{'s' if len(g) != 1 else ''})" for g in groups)


FLAT_ANGLE_MIN = 3   # a master flat from fewer flats than this at the lights' angle is too noisy to build by itself


def flats_at_angle(rots: list, light_rot: float, mount: str | None = None) -> list[int]:
    """2.4.0 fit-in F4 (m167): which flats (by index into rots, each flat's rotator reading or None) were taken at
    the lights' camera angle (within flat_angle_tolerance; flip-aware on a German mount, flat_angle_difference).
    A flat with no reading is never counted in."""
    tol = flat_angle_tolerance(mount)
    out = []
    for k, r in enumerate(rots):
        try:
            if r is not None and flat_angle_difference(float(r), float(light_rot), mount) <= tol:
                out.append(k)
        except (TypeError, ValueError):
            continue
    return out


def dark_scale_problem(dark_exp: float | None, light_exp: float | None, limit: float = 3.0) -> str | None:
    """A warning when the master dark must be stretched (or shrunk) a long way to match the lights."""
    if not dark_exp or not light_exp or dark_exp <= 0 or light_exp <= 0:
        return None
    factor = light_exp / dark_exp
    if 1.0 / limit <= factor <= limit:
        return None
    return (f"The darks are {dark_exp:g} s and the lights {light_exp:g} s, so the master dark is scaled x{factor:.3g} "
            "to match. Scaling up multiplies the dark's own noise and fixed pattern (and any bias mismatch) by the same "
            "amount, and stamps it on every light.")


_NAME_PREFIXES = ("HD", "HIP", "SAO", "TYC", "GSC", "TIC", "NSV", "HR", "GJ", "BD", "CD", "UCAC4", "2MASS", "ASAS",
                  "ASASSN-V", "ZTF", "WISE", "GAIA DR4", "GAIA DR3", "KIC", "EPIC", "LHS", "LP", "ROSS", "WOLF")
_CONSTELLATIONS = (
    "And Ant Aps Aqr Aql Ara Ari Aur Boo Cae Cam Cnc CVn CMa CMi Cap Car Cas Cen Cep Cet Cha Cir Col Com CrA CrB Crv "
    "Crt Cru Cyg Del Dor Dra Equ Eri For Gem Gru Her Hor Hya Hyi Ind Lac Leo LMi Lep Lib Lup Lyn Lyr Men Mic Mon Mus "
    "Nor Oct Oph Ori Pav Peg Per Phe Pic Psc PsA Pup Pyx Ret Sge Sgr Sco Scl Sct Ser Sex Tau Tel Tri TrA Tuc UMa UMi "
    "Vel Vir Vol Vul").split()


def suggest_star_name(name: str) -> str | None:
    """How AAVSO and SIMBAD usually spell a star name, when the typed one differs only in spacing or capitals:
    'hd219134' -> 'HD 219134', 'rr lyr' -> 'RR Lyr', 'v1234cyg' -> 'V1234 Cyg'. None when it looks fine."""
    text = " ".join(str(name or "").split())
    if not text:
        return None
    low = text.lower()
    cons = {c.lower(): c for c in _CONSTELLATIONS}
    # Variable-star (GCVS) names: one or two letters or V + number, then the constellation.
    m = _re.match(r"^(v\d+|[a-z]{1,2})\s*([a-z]{3})$", low)
    # mu, nu, xi, pi are Greek letters (mu Cep), not the variable-star names MU Cep etc.: too ambiguous to suggest.
    if m and m.group(1) in ("mu", "nu", "xi", "pi"):
        return None
    if m and m.group(2) in cons and not (len(m.group(1)) == 2 and m.group(1)[0] > m.group(1)[1] and m.group(1)[0] != "v"):
        star = m.group(1).upper()
        good = f"{star} {cons[m.group(2)]}"
        return good if good != text else None
    for prefix in sorted(_NAME_PREFIXES, key=len, reverse=True):
        p = prefix.lower()
        if low.startswith(p):
            rest = text[len(prefix):].lstrip(" -_")
            if not rest or not (rest[0].isdigit() or rest[0] in "+-J"):
                continue
            if prefix in ("BD", "CD") and rest[0] not in "+-":
                continue
            shown = {"GAIA DR3": "Gaia DR3", "GAIA DR4": "Gaia DR4", "ROSS": "Ross", "WOLF": "Wolf"}.get(prefix, prefix)
            good = f"{shown}{rest}" if prefix in ("BD", "CD") else f"{shown} {rest}"
            return good if good != text else None
    return None


def sexagesimal_ra(ra_hours: float) -> str:
    total = (ra_hours % 24.0) * 3600.0
    h = int(total // 3600)
    m = int((total - h * 3600) // 60)
    s = total - h * 3600 - m * 60
    if s >= 59.95:
        s, m = 0.0, m + 1
    if m >= 60:
        m, h = 0, (h + 1) % 24
    return f"{h:02d}h {m:02d}m {s:04.1f}s"


def sexagesimal_dec(dec_deg: float) -> str:
    sign = "-" if dec_deg < 0 else "+"
    total = abs(dec_deg) * 3600.0
    d = int(total // 3600)
    m = int((total - d * 3600) // 60)
    s = total - d * 3600 - m * 60
    if s >= 59.5:
        s, m = 0.0, m + 1
    if m >= 60:
        m, d = 0, d + 1
    return f"{sign}{d:02d}° {m:02d}′ {s:02.0f}″"


def catalog_zero_point(inst_mag: np.ndarray, catalog_mag: np.ndarray, use: np.ndarray, clip: float = 3.0,
                       min_stars: int = 3) -> dict | None:
    """Ensemble zero point: median of (catalog - instrumental) over the usable catalog stars, sigma-clipped.
    Returns {'offset', 'n', 'scatter', 'err'} or None when too few stars agree."""
    diff = np.asarray(catalog_mag, dtype=float) - np.asarray(inst_mag, dtype=float)
    ok = np.asarray(use, dtype=bool) & np.isfinite(diff)
    if ok.sum() < min_stars:
        return None
    d = diff[ok]
    for _ in range(5):
        med = float(np.median(d))
        sig = robust_sigma(d)
        keep = np.abs(d - med) <= max(clip * sig, 0.02)
        if keep.all() or keep.sum() < min_stars:
            break
        d = d[keep]
    if len(d) < min_stars:
        return None
    sig = robust_sigma(d)
    return {"offset": float(np.median(d)), "n": int(len(d)), "scatter": float(sig),
            "err": float(1.2533 * sig / math.sqrt(len(d)))}


def suggest_comps_near(target_inst: float, candidates: list, max_dmag: float = 1.0, count: int = 4,
                       target_bv: float | None = None, max_dbv: float = 0.6, aim: float = 0.0,
                       window: tuple[float, float] | None = None, color_weight: float = 1.0,
                       no_color: float = 0.25) -> list[tuple[str, float]]:
    """Comparison candidates near the target in brightness and, when catalog colors are known, in color.
    candidates: (name, instrumental mag, x, y[, B-V]) measured on the same image as target_inst. Ranked by
    |delta mag - aim| + |delta B-V| (a star without a color counts 0.25 for it). Returns [(name, comp - target mag)].
    2.2.8: aim and window (comp - target, mag) let a faint target get brighter comps (aim -1, window -2..+0.3):
    a comp as faint as a faint target adds as much noise as the target itself (CoRoT-1 MicroObservatory run).
    2.3.4: color_weight multiplies the color term (|delta B-V|, or no_color for a star or target without a color), so
    the color can count more than the brightness."""
    if target_inst is None or not math.isfinite(target_inst):
        return []
    lo, hi = window if window is not None else (-max_dmag, max_dmag)
    rows = []
    for cand in candidates:
        name, m = cand[0], cand[1]
        bv = cand[4] if len(cand) > 4 else None
        if m is None or not math.isfinite(m) or not (lo <= m - target_inst <= hi):
            continue
        if target_bv is not None and bv is not None:
            dbv = abs(bv - target_bv)
            if dbv > max_dbv:
                continue
        else:
            dbv = no_color
        rows.append((abs(m - target_inst - aim) + color_weight * dbv, name, m - target_inst))
    rows.sort()
    return [(name, dm) for _a, name, dm in rows[:count]]


def comp_noise_warning(obs: list) -> str | None:
    """2.2.8: say so when the comparison stars, not the target, set the noise. Point-to-point scatter of
    target - comps, target - check and check - comps (instrumental). If the target is much steadier against the check
    than against the comps, and the check is as noisy as the target against the comps, the comps are the noise source
    (CoRoT-1 MicroObservatory run: 6.4% against a faint comp, 1.8% against the check)."""
    rows = [(o.target_inst if math.isfinite(getattr(o, "target_inst", float("nan"))) else o.mag + 0.0, o.cmag, o.kmag)
            for o in obs if o.kmag is not None and math.isfinite(o.kmag) and math.isfinite(o.cmag)]
    if len(rows) < 15:
        return None
    t = np.array([r[0] for r in rows], dtype=float)
    c = np.array([r[1] for r in rows], dtype=float)
    k = np.array([r[2] for r in rows], dtype=float)
    if not np.all(np.isfinite(t)):
        return None

    def ptp(a):
        d = np.diff(a)
        d = d[np.isfinite(d)]
        return float(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2)) if d.size >= 10 else float("nan")

    s_tc, s_tk, s_kc = ptp(t - c), ptp(t - k), ptp(k - c)
    if not all(math.isfinite(v) for v in (s_tc, s_tk, s_kc)) or s_tc <= 0:
        return None
    if s_tk < 0.6 * s_tc and s_kc > 0.6 * s_tc:
        pct = lambda m: 100 * (10 ** (0.4 * m) - 1)
        # 2.4.0 fit-in F3 (m802): one wording of "the comps limit the noise" (transit_ui.COMP_CAUTION_PREFIXES
        # keys the Comp health link on its first words)
        return (f"Comps limit the noise (the target scatters {pct(s_tc):.1f} % per point against the comps, "
                f"{pct(s_tk):.1f} % against the check star; the check {pct(s_kc):.1f} % against the comps). Pick "
                "brighter, steadier comps (the check star can be one), then run photometry again.")
    return None


def align_segments(inst: np.ndarray, seg: np.ndarray, min_frames: int = 5) -> np.ndarray:
    """Line up each star's light curve (columns of inst, frames in rows) across segments (a meridian flip, a rotator
    move): every later segment with at least min_frames measurements is shifted to the first segment's median, star
    by star. A real variable keeps its changes inside each segment."""
    out = np.array(inst, dtype=float, copy=True)
    seg = np.asarray(seg)
    first = seg == seg.min()
    # 2.4.0 cleanup (F4 card 3, F): a star with no measurement in a segment is NaN there, quietly (np.errstate does
    # not reach nanmedian's "All-NaN slice encountered" RuntimeWarning, which printed in the console)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        base = np.nanmedian(out[first], axis=0)
        for g in np.unique(seg):
            rows = seg == g
            if g == seg.min() or rows.sum() < min_frames:
                continue
            shift = base - np.nanmedian(out[rows], axis=0)
            ok = np.isfinite(shift)
            out[np.ix_(rows, ok)] += shift[ok]
    return out


# ---- 2.2.2: field-scan cautions, scintillation -------------------------------------------------

def peak_values(img: np.ndarray, pos: np.ndarray, radius: float) -> np.ndarray:
    """Highest pixel inside a box of half-width radius around each position (NaN when off the frame)."""
    h, w = img.shape[:2]
    r = int(math.ceil(radius))
    out = np.full(len(pos), np.nan)
    for k, (x, y) in enumerate(np.asarray(pos, dtype=float)):
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        x0, y0 = int(round(x)), int(round(y))
        box = img[max(0, y0 - r):min(h, y0 + r + 1), max(0, x0 - r):min(w, x0 + r + 1)]
        if box.size:
            with np.errstate(all="ignore"):
                out[k] = float(np.nanmax(box))
    return out


def scan_boundaries(seg, jd, recenters=()) -> list[tuple[int, str]]:
    """Frames that start something new: a meridian flip or rotator move (a new segment), or the first frame
    after a long gap in time (more than 5x the usual cadence and at least 15 minutes).
    2.4.0 step 8 (#66): recenters = the frames (indexes) that start a segment because the mount re-centered; they
    are called "recenter" instead of "flip"."""
    seg = np.asarray(seg)
    recenters = set(int(k) for k in recenters)
    jd = np.asarray(jd, dtype=float)
    out = []
    dt = np.diff(jd) if len(jd) > 1 else np.array([])
    usual = float(np.median(dt)) if dt.size else 0.0
    gap = max(5.0 * usual, 15.0 / 1440.0)
    for k in range(1, len(jd)):
        if seg[k] != seg[k - 1]:
            out.append((k, "recenter" if k in recenters else "flip"))
        elif jd[k] - jd[k - 1] > gap:
            out.append((k, "gap"))
    return out


def noise_at_boundary(lc, boundaries: list[tuple[int, str]], ratio: float = 3.0, min_side: int = 6) -> str | None:
    """2.2.7: does the light curve go from quiet to noisy (or the reverse) at a flip, rotator move or gap? Robust
    scatter (of frame-to-frame differences, so a slow trend does not count) on each side of each boundary; returns
    that boundary's kind when one side scatters at least `ratio` times the other. Catches a star that lands on a bad
    spot after a flip, which a change-in-level test misses."""
    lc = np.asarray(lc, dtype=float)
    best = None
    for k, kind in boundaries:
        a, b = lc[:k], lc[k:]
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        if a.size < min_side or b.size < min_side:
            continue
        sa = 1.4826 * float(np.median(np.abs(np.diff(a) - np.median(np.diff(a))))) / math.sqrt(2)
        sb = 1.4826 * float(np.median(np.abs(np.diff(b) - np.median(np.diff(b))))) / math.sqrt(2)
        lo, hi = min(sa, sb), max(sa, sb)
        if lo <= 0 and hi > 0:
            r = float("inf")
        elif lo <= 0:
            continue
        else:
            r = hi / lo
        if r >= ratio and (best is None or r > best[0]):
            best = (r, kind)
    return best[1] if best else None


def change_at_boundary(lc, boundaries: list[tuple[int, str]], before: int = 2, ratio: float = 1.5) -> str | None:
    """Does this light curve's biggest change start just at a flip, rotator move or gap? Returns that boundary's
    kind ("flip" or "gap") or None. The curve is smoothed with a 3-point running median; the biggest departure from
    the median is followed back to where it starts (the frames on either side still at least half as far out). That
    start must fall from `before` frames ahead of a boundary to ~10% of the frames after it, and the departure must
    be at least `ratio` times the largest one anywhere else, so a star that varies all night is not flagged."""
    lc = np.asarray(lc, dtype=float)
    n = len(lc)
    if n < 8 or not boundaries:
        return None
    padded = np.concatenate([lc[:1], lc, lc[-1:]])
    with np.errstate(all="ignore"):
        smooth = np.nanmedian(np.vstack([padded[:-2], padded[1:-1], padded[2:]]), axis=0)
        signed = smooth - np.nanmedian(lc)
    dev = np.abs(signed)
    if not np.isfinite(dev).any():
        return None
    k = int(np.nanargmax(dev))
    half = 0.5 * dev[k]
    same = lambda j: np.isfinite(dev[j]) and dev[j] >= half and np.sign(signed[j]) == np.sign(signed[k])
    lo = k
    while lo > 0 and same(lo - 1):
        lo -= 1
    hi = k
    while hi < n - 1 and same(hi + 1):
        hi += 1
    after = max(3, int(round(0.1 * n)))
    rest = np.concatenate([dev[:lo], dev[hi + 1:]])
    rest = rest[np.isfinite(rest)]
    if rest.size and dev[k] < ratio * float(rest.max()):
        return None
    for b, kind in boundaries:
        # The departure starts at the boundary, or (a short stretch before it) ends there.
        if b - before <= lo < b + after or b - after <= hi + 1 <= b + before:
            return kind
    return None


def scintillation_sigma(aperture_m: float, airmass: float, exptime_s: float, altitude_m: float = 0.0) -> float:
    """Scintillation noise (relative flux, 1 sigma) for one exposure: the modified Young approximation of Osborn et
    al. (2015, MNRAS 452, 1707, eq. 7; after Young 1967), sigma^2 = 1e-5 C_Y^2 D^(-4/3) t^-1 X^3 exp(-2h/H), with
    C_Y = 1.5 (their typical-site value) and scale height H = 8000 m. D in metres, h in metres, t in seconds.
    NaN when an input is missing."""
    try:
        d, x, t, h = float(aperture_m), float(airmass), float(exptime_s), float(altitude_m or 0.0)
    except (TypeError, ValueError):
        return float("nan")
    if not (d > 0 and x >= 1.0 and t > 0 and math.isfinite(d * x * t * h)):
        return float("nan")
    return math.sqrt(1e-5) * 1.5 * d ** (-2.0 / 3.0) * x ** 1.5 * math.exp(-h / 8000.0) / math.sqrt(t)


_ASCII_MAP = {
    "–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-", "±": "+/-", "×": "x",
    "°": " deg", "′": "'", "″": '"', "‘": "'", "’": "'", "“": '"', "”": '"',
    "…": "...", "²": "2", "³": "3", "χ": "chi", "σ": "sigma", "Δ": "d", "δ": "d",
    "µ": "u", "μ": "u", "≈": "~", "≤": "<=", "≥": ">=", "→": "->", "⚠": "!", "✖": "X",
    "•": "*", "·": "-",   # 9b regression (John 2 Dec): "HD 219134 · night of" in settings files, not "?"
    " ": " ", " ": " ", " ": " ", "▶": ">", "◀": "<",
    # 2.4.0 (step 3 regression, 18 Nov): letters with no accent to drop (NFKD leaves them as they are), so author
    # names keep their letters: Yalçınkaya -> Yalcinkaya, not "Yalc?nkaya"
    "ı": "i", "İ": "I", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D",
    "ħ": "h", "Ħ": "H", "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "þ": "th", "Þ": "Th",
}


def ascii_safe(text: str) -> str:
    """2.2.2: plain ASCII for files other programs open (Excel reads a .csv in the old Windows character set, so a
    UTF-8 en dash shows as junk). Common symbols become ASCII look-alikes; accents are dropped; anything else is '?'."""
    import unicodedata
    out = []
    for ch in str(text):
        if ord(ch) < 128:
            out.append(ch)
            continue
        if ch in _ASCII_MAP:
            out.append(_ASCII_MAP[ch])
            continue
        plain = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode("ascii")
        out.append(plain if plain else "?")
    return "".join(out)


class AsciiWriter:
    """2.2.2: a text file that writes everything through ascii_safe (for CSVs and reports)."""

    def __init__(self, path: str, newline: str | None = None):
        self._fh = open(path, "w", encoding="ascii", errors="replace", newline=newline)

    def write(self, text: str) -> int:
        return self._fh.write(ascii_safe(text))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._fh.close()
        return False


def aperture_mm_from_settings(settings: dict) -> str:
    """2.2.3: the telescope aperture in millimetres from the saved settings. 2.2.2 saved it in centimetres
    ("aperture_cm"); a value under 100 there was centimetres and is converted, a larger one was almost certainly
    typed in millimetres already (356 for a 14-inch) and is kept as it is."""
    mm = str(settings.get("aperture_mm", "") or "").strip()
    if mm:
        return mm
    cm = str(settings.get("aperture_cm", "") or "").strip()
    if not cm:
        return ""
    try:
        v = float(cm)
    except ValueError:
        return ""
    if not v > 0:
        return ""
    return f"{v * 10:g}" if v < 100 else f"{v:g}"


def aperture_mm_hint(text: str) -> str:
    """2.2.3: a warning when the aperture typed in millimetres looks like a slip (centimetres, inches or metres)."""
    try:
        v = float(str(text).strip())
    except ValueError:
        return "" if not str(text).strip() else "Aperture: type a number in millimetres (356 for a 14-inch)."
    if not v > 0:
        return "Aperture: type a number in millimetres (356 for a 14-inch)."
    if v < 40:
        return (f"{v:g} mm is tiny for a telescope. Centimetres or inches by mistake? (A 14-inch is 356 mm, "
                f"35.6 cm.)")
    if v > 2000:
        return f"{v:g} mm is a {v / 1000:g} m telescope. Did you mean {v / 10:g} mm?"
    return ""


# 2.2.16 (item 5): TELESCOP values that name the MOUNT, not the telescope (ASIAIR writes 'EQMod Mount'; NINA/ASCOM
# write the mount driver). Conservative: driver/brand words and mount model numbers (EQ6, HEQ5, CEM40, GEM45, AM5,
# AZ-GTi, CGEM, CGX, AVX…), case-insensitive. "Mount" only counts when not the first word (Mount Wilson 60-inch).
_MOUNT_WORDS = _re.compile(
    r"eqmod|eqascom|\bascom\b|simulator|ioptron|\bonstep\b|paramount|10\s?micron|\bgs\s?server\b|green\s?swamp"
    r"|\bcpwi\b|star\s?adventurer|skyguider|\bindi\b|\blosmandy\b|\bwarpastron\b|\bnyx[-\s]?\d|\basiair\b"
    r"|\b(?:eq|heq|neq|cem|gem|am|cgem|cgx|avx|zeq|rst|azeq|eqm|gm|sxp|sxd|sx)[-\s]?\d"
    r"|\bcgem\b|\bcgx\b|\bavx\b|\baz[-\s]?(?:gti|eq|\d)|\bmount\b"
    # 2.2.16 (review): Astro-Physics GTO mounts (1100GTO, Mach1/Mach2GTO), Avalon, Losmandy Gemini controller,
    # 10Micron GM1000/GM2000, Mesu, Fornax, Vixen SXP/SXD, AstroTrac, Benro Polaris
    r"|\d{3,4}\s?gto\b|\bmach\s?[12]\b|\bmach[12]\s?gto|\bavalon\b|\bgemini[-\s]?\d|\bmesu\b|\bfornax\b"
    r"|\bvixen\s+sx|\bastrotrac\b|\bbenro\b|\bap\s?\d{3,4}\b(?!\s?gtx)",
    _re.IGNORECASE)
# 2.2.16 (review): words and sizes that name a telescope (OTA): when present the value is a telescope, even with a
# driver tag ("LX200 (INDI)") or a mount after "on" ("C11 on CGEM").
_OTA_WORDS = _re.compile(
    r"\blx\s?\d{2,3}|\bc\s?(?:5|6|8|9\.25|11|14)\b|edge\s?hd|\brc\s?\d*\b|\bcdk\s?\d*|\bridk\b|newton|refractor|\bapo\b"
    r"|\bsct\b|\bacf\b|dobson|\bdob\b|maksutov|\bmak\s?\d|ritchey|cassegrain|astrograph|\brasa\b|hyperstar|\bed\s?\d"
    r"|\d+\s?ed\b|\d+(?:\.\d+)?\s?(?:mm|cm|in|inch|\")(?![a-z])|\bf/\s?\d|fsq|esprit|stellarvue|askar|takahashi"
    r"|william optics|evscope|seestar|\bcpc\b|nexstar|planewave|officina|lunt|apertura|explore scientific|\bgtx\b"
    r"|\d+\s?gtx|\b\d{2,4}/\d{3,5}\b|\b\d(?:\.\d+)?\s?m\b",
    _re.IGNORECASE)
_GENERIC_TELESCOPE = {"telescope", "main", "mount", "scope", "ota", "default", "none", "unknown", "n/a", "na"}


def clean_telescope_name(text) -> str:
    """2.2.16 (item 5; review): the telescope a TELESCOP value names, or '' when it names a mount, a driver or
    nothing in particular. A driver tag "(INDI)" / "(ASCOM)", a "Telescope:" prefix and an "on <mount>" tail are
    dropped ("Telescope: C11 on CGEM" -> "C11")."""
    t = str(text or "").strip()
    if not t:
        return ""
    t = _re.sub(r"^\s*telescope\s*:\s*", "", t, flags=_re.IGNORECASE)
    t = _re.sub(r"\s*\((?:indi|ascom|alpaca)\)\s*$", "", t, flags=_re.IGNORECASE)
    head = _re.split(r"\s+on\s+", t, maxsplit=1, flags=_re.IGNORECASE)[0].strip()
    if not head or head.lower() in _GENERIC_TELESCOPE:
        return ""
    if _OTA_WORDS.search(head):
        return head
    for m in _MOUNT_WORDS.finditer(head):
        if m.group(0).lower() == "mount" and m.start() == 0:
            continue   # "Mount Wilson 60-inch": a place, not a mount
        return ""
    return head


def is_mount_name(text) -> bool:
    """2.2.16 (item 5): True when a TELESCOP value names a mount, a mount driver or nothing in particular, not a
    telescope ("EQMod Mount", "ZWO AM5", "Telescope Simulator"); False for "LX200 (INDI)", "C11 on CGEM"."""
    return bool(str(text or "").strip()) and not clean_telescope_name(text)


def telescope_text(name: str = "", telescop: str = "", aperture_mm=None, focal_mm=None) -> str:
    """2.2.16 (item 5): the telescope as written in the ExoFOP file and the night setup. The Optics box's Telescope
    field wins (as typed); else the header's TELESCOP unless it names the mount, with the aperture and focal length
    ("0.36 m RC14, f 2900 mm"); else just "0.36 m, f 2900 mm". '' when nothing is known."""
    name = str(name or "").strip()
    if name:
        return name

    def num(v):
        try:
            f = float(v)
            return f if math.isfinite(f) and f > 0 else None
        except (TypeError, ValueError):
            return None
    tel = clean_telescope_name(telescop)   # 2.2.16 (review): mount/driver parts left out
    ap, focal = num(aperture_mm), num(focal_mm)
    scope = " ".join(p for p in (f"{ap / 1000.0:.2f} m" if ap else "", tel) if p)
    if focal:
        scope = (scope + ", " if scope else "") + f"f {focal:.0f} mm"
    return scope


def instrument_without_mount(text: str) -> str:
    """2.2.16 (item 5): a stored '<TELESCOP> / <INSTRUME>' with a mount-like TELESCOP part left out."""
    parts = [p.strip() for p in str(text or "").split(" / ")]
    if len(parts) >= 2:   # '<TELESCOP> / <INSTRUME>': only the telescope part is judged
        tel = clean_telescope_name(parts[0])
        return " / ".join(p for p in [tel] + parts[1:] if p)
    return " / ".join(p for p in parts if p and not is_mount_name(p))


def scint_mag(obs, setup: dict | None) -> float:
    """2.2.2: scintillation for one point, in magnitudes, target plus the comp ensemble (each star twinkles on its
    own, so the comps add sigma^2 / n_comps). NaN when switched off or the airmass or exposure is unknown."""
    if not setup:
        return float("nan")
    am = getattr(obs, "airmass", None)
    if am is None or not math.isfinite(am):
        return float("nan")
    sig = scintillation_sigma(setup.get("aperture_m"), am, getattr(obs, "exptime", float("nan")),
                              setup.get("altitude_m") or 0.0)
    if not math.isfinite(sig):
        return float("nan")
    # 2.2.3: the comps actually averaged for this point when recorded; otherwise the series' count.
    n = int(getattr(obs, "n_comps", 0) or 0) or max(1, int(setup.get("n_comps") or 1))
    return 1.0857362 * sig * math.sqrt(1.0 + 1.0 / n)


def point_err(obs, setup: dict | None) -> float:
    """2.2.2: a point's magnitude error, with scintillation added in quadrature when it is switched on and known."""
    e = obs.merr
    extra = getattr(obs, "haze_err", 0.0) or 0.0   # 2.2.14 (item 18): kept transmission-loss points
    if extra > 0 and math.isfinite(e):
        e = math.hypot(e, extra)
    s = scint_mag(obs, setup)
    if math.isfinite(s):
        return math.hypot(e, s) if math.isfinite(e) else s
    return e


# 2.2.16 (item 2): the network fetchers as shipped; the catalog cache is used only while these are in place.
_REAL_FETCHERS = {name: globals()[name] for name in (
    "fetch_comparison_stars", "_http_get", "_vizier_query", "fetch_gaia_dr3", "fetch_gaia_dr3_vizier", "_gaia_esa",
    "fetch_apass9", "fetch_tycho2", "fetch_aavso_chart")}
