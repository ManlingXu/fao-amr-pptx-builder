"""Offline OCR for embedded presentation pictures. A word label is a search cue."""
from __future__ import annotations

import csv
import ctypes
import ctypes.util
import hashlib
import io
import os
import re
import subprocess
import tempfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image, ImageFile, ImageOps, ImageStat


RASTER = {"png", "jpeg", "jpg", "jfif", "tiff", "tif", "gif", "bmp", "webp", "tmp"}
VECTOR = {"svg", "emf", "wmf"}
PROCEDURAL_TEXT = re.compile(
    r"\b(inoculum|inoculat(?:e|ion)|broth dilution|dis[ck] diffusion|plasmid extraction|"
    r"electroporat\w*|transfect\w*|primer sequences?|agar plates?|petri dishes?|"
    r"incubat(?:e|ion)|culture media|selective media|transformation protocol|"
    r"cloning protocol|plasmid conjugation|thermocycl\w*|MIC determination|"
    r"susceptibility testing protocol)\b", re.I
)
CONTACT_TEXT = re.compile(
    r"\S+@\S+|\b(telephone|contact information|personal email|fax|mobile phone|"
    r"patient name|name of patient|clinical details|medical record number|"
    r"date of birth|patient identifier|telefonnummer|e.mail address)\b", re.I
)
BRAND_ONLY = re.compile(r"^(?:(?:official )?(?:logo|emblem|trademark)|(?:copyright )?all rights reserved)[\W]*$", re.I)
STOPWORDS = set("the and or of for to en et on as is are at de in by an with from du el der des la le del not copyright rights reserved page slide https http www report".split())
WORD = re.compile(r"[^\W\d_]+(?:[’'-][^\W\d_]+)*")
TSV_FIELDS = "level page_num block_num par_num line_num word_num left top width height conf text".split()


@dataclass(frozen=True)
class Picture:
    sha256: str
    presentation: str
    part: str
    extension: str
    maximum_area: float
    primary: bool
    references: int
    logo_only: bool


def positive_crop(raw):
    """Return pixel-removing margins. Negative source margins only add display padding."""
    return tuple(max(0, int(value)) for value in raw) if raw else (0, 0, 0, 0)


def crop_token(crop):
    return ",".join(map(str, crop))


def visible_region(image, crop):
    if not any(crop):
        return image
    left, top, right, bottom = crop
    return image.crop((
        round(image.width * left / 100000),
        round(image.height * top / 100000),
        round(image.width * (100000 - right) / 100000),
        round(image.height * (100000 - bottom) / 100000),
    ))


class LocalOcr:
    def __init__(self, language):
        library = ctypes.util.find_library("tesseract")
        if not library:
            raise RuntimeError("The Tesseract 5 shared library is required.")
        self.lib = ctypes.CDLL(library)
        pointer, integer, string = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        signatures = {
            "TessBaseAPICreate": (pointer, []),
            "TessBaseAPIInit3": (integer, [pointer, string, string]),
            "TessBaseAPISetVariable": (integer, [pointer, string, string]),
            "TessBaseAPISetPageSegMode": (None, [pointer, integer]),
            "TessBaseAPISetImage": (None, [pointer, string, integer, integer, integer, integer]),
            "TessBaseAPISetSourceResolution": (None, [pointer, integer]),
            "TessBaseAPIGetTsvText": (pointer, [pointer, integer]),
            "TessDeleteText": (None, [pointer]),
            "TessBaseAPIClear": (None, [pointer]),
            "TessBaseAPIDelete": (None, [pointer]),
        }
        for name, (result_type, argument_types) in signatures.items():
            fn = getattr(self.lib, name)
            fn.restype = result_type
            fn.argtypes = argument_types
        self.handle = self.lib.TessBaseAPICreate()
        if self.lib.TessBaseAPIInit3(self.handle, None, language.encode()) != 0:
            raise RuntimeError(f"Tesseract could not initialize OCR language {language}")
        self.lib.TessBaseAPISetVariable(self.handle, b"debug_file", os.fsencode(os.devnull))
        self.lib.TessBaseAPISetPageSegMode(self.handle, 11)

    def close(self):
        if self.handle:
            self.lib.TessBaseAPIDelete(self.handle)
            self.handle = None

    def lines(self, image):
        # The C API borrows the grayscale pixels until it has produced the text.
        pixels = image.tobytes()
        self.lib.TessBaseAPISetImage(self.handle, pixels, image.width, image.height, 1, image.width)
        self.lib.TessBaseAPISetSourceResolution(self.handle, 225)
        ptr = self.lib.TessBaseAPIGetTsvText(self.handle, 0)
        try:
            tsv = ctypes.string_at(ptr).decode("utf-8", "replace") if ptr else ""
        finally:
            if ptr:
                self.lib.TessDeleteText(ptr)
            self.lib.TessBaseAPIClear(self.handle)
        lines = {}
        for row in csv.DictReader(io.StringIO(tsv), fieldnames=TSV_FIELDS, delimiter="\t", quoting=csv.QUOTE_NONE):
            if row["level"] != "5" or not row["text"]:
                continue
            key = (row["block_num"], row["par_num"], row["line_num"])
            lines.setdefault(key, []).append((row["text"].strip(), float(row["conf"])))
        return list(lines.values())


def read_labels(lines):
    plain = " ".join(word for line in lines for word, confidence in line if confidence >= 45)
    if PROCEDURAL_TEXT.search(plain):
        return {"status": "withheld-procedure"}
    if CONTACT_TEXT.search(plain):
        return {"status": "contact-image"}
    if not lines:
        return {"status": "no-legible-text"}
    labels, confidences = [], []
    seen = set()
    for line in lines:
        tokens = []
        for word, confidence in line:
            if confidence < 65 or re.search(r"\d", word) or "http" in word.lower() or "@" in word:
                continue
            accepted = [token for token in WORD.findall(word) if 2 <= len(token) <= 30]
            if any(token.isascii() and len(token) > 6 and not re.search("[aeiouyà-ÿ]", token.lower()) for token in accepted):
                continue
            tokens.extend(accepted)
            confidences.extend([confidence] * len(accepted))
        if not any(len(word) > 2 and word.lower() not in STOPWORDS for word in tokens):
            continue
        label = " ".join(tokens)
        if label.lower() not in seen:
            seen.add(label.lower())
            labels.append(label)
    words = " ".join(labels).split()
    meaningful = sum(len(word) > 2 and word.lower() not in STOPWORDS for word in words)
    if not confidences or meaningful < 3:
        return {"status": "insufficient-confidence"}
    mean = sum(confidences) / len(confidences)
    if mean < 82:
        return {"status": "insufficient-confidence"}
    kept, remaining = [], 36
    for label in labels:
        if remaining == 0:
            break
        part = label.split()[:remaining]
        kept.append(" ".join(part))
        remaining -= len(part)
    return {"status": "labels", "labels": kept, "meanWordConfidence": round(mean, 1)}


def self_contained_svg(data):
    if re.search(br"<!\s*(DOCTYPE|ENTITY)|<\?xml-stylesheet|\bxml:base\s*=|@import", data, re.I):
        return False
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return False
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag in {"script", "foreignobject"}:
            return False
        for key, value in node.attrib.items():
            if key.rsplit("}", 1)[-1].lower() in {"href", "src"} and not (
                value.startswith("#") or re.match(r"data:image/(png|jpeg|gif|webp);base64,", value, re.I)
            ):
                return False
            if any(not url.strip(" '\"").startswith("#") for url in re.findall(r"url\(\s*([^)]*?)\s*\)", value, re.I)):
                return False
        if tag == "style" and node.text and re.search(r"url\((?!\s*#)|@import", node.text, re.I):
            return False
    return True


def vector_bitmap(data, extension, working_directory):
    if extension == "svg" and not self_contained_svg(data):
        return None
    if len(data) > 40_000_000:
        return None
    with tempfile.TemporaryDirectory(dir=working_directory) as tmp:
        folder = Path(tmp)
        original, output = folder / f"picture.{extension}", folder / "picture.png"
        original.write_bytes(data)
        command = ["inkscape", str(original), "--export-type=png", "--export-width=980",
                   "--export-background=white", "--export-background-opacity=1", f"--export-filename={output}"]
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=20, check=False,
                                env={**os.environ, "INKSCAPE_PROFILE_DIR": str(folder / "profile"),
                                     "XDG_CACHE_HOME": str(folder / "cache")})
        if result.returncode != 0 or not output.is_file():
            return None
        return output.read_bytes()


class Worker:
    def __init__(self, language, working_directory):
        self.engine = LocalOcr(language)
        self.working_directory = working_directory
        self.archives = OrderedDict()

    def bytes_for(self, picture):
        path = picture.presentation
        if path not in self.archives:
            if len(self.archives) >= 5:
                self.archives.popitem(last=False)[1].close()
            self.archives[path] = ZipFile(path)
        self.archives.move_to_end(path)
        data = self.archives[path].read(picture.part)
        if hashlib.sha256(data).hexdigest() != picture.sha256:
            raise ValueError("Embedded picture SHA-256 disagrees with the verified native extraction.")
        return data

    def scan_bitmap(self, data, crop, primary, raster=True):
        with Image.open(io.BytesIO(data)) as original:
            if original.width * original.height > 70_000_000:
                return {"status": "too-large"}
            image = visible_region(original, crop)
            if min(image.size) < 32 or (not primary and max(image.size) < 115):
                return {"status": "small-or-decorative"}
            image.thumbnail((1040, 900 if raster else 920), Image.Resampling.LANCZOS)
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                alpha = rgba.getchannel("A")
                if alpha.getextrema()[1] == 0:
                    return {"status": "transparent"}
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=alpha)
                image = background
            gray = image.convert("L")
            if ImageStat.Stat(gray).stddev[0] < 4:
                return {"status": "flat-image"}
            if raster and max(gray.size) < 600 and min(gray.size) > 55:
                scale = min(1.6, 620 / max(gray.size))
                gray = gray.resize(tuple(round(side * scale) for side in gray.size), Image.Resampling.LANCZOS)
            lo, hi = gray.getextrema()
            if raster and 35 < hi - lo < 185:
                gray = ImageOps.autocontrast(gray, cutoff=.15)
            return read_labels(self.engine.lines(gray))

    def scan(self, picture, crop):
        if crop[0] + crop[2] >= 100000 or crop[1] + crop[3] >= 100000:
            return {"status": "empty-visible-area"}
        if picture.logo_only or (not picture.primary and (
            picture.maximum_area < .008 or (picture.references >= 8 and picture.maximum_area < .04)
        )):
            return {"status": "small-or-decorative"}
        extension = picture.extension
        if extension not in RASTER | VECTOR:
            return {"status": "unsupported-format"}
        data = self.bytes_for(picture)
        if len(data) > 65_000_000:
            return {"status": "too-large"}
        if extension == "tmp" and data[40:44] == b" EMF":
            extension = "emf"
        if extension in VECTOR:
            try:
                data = vector_bitmap(data, extension, self.working_directory)
            except (OSError, subprocess.TimeoutExpired):
                return {"status": "unsupported-vector"}
            if data is None:
                return {"status": "unsupported-vector"}
        try:
            return self.scan_bitmap(data, crop, picture.primary, extension not in VECTOR)
        except OSError as error:
            if "truncated" not in str(error).lower():
                return {"status": "decode-error"}
            previous = ImageFile.LOAD_TRUNCATED_IMAGES
            try:
                ImageFile.LOAD_TRUNCATED_IMAGES = True
                result = self.scan_bitmap(data, crop, picture.primary, extension not in VECTOR)
                result["readablePartOfTruncatedImage"] = True
                return result
            except (OSError, ValueError):
                return {"status": "decode-error"}
            finally:
                ImageFile.LOAD_TRUNCATED_IMAGES = previous
        except ValueError:
            return {"status": "decode-error"}


def start_worker(language, working_directory):
    global worker
    worker = Worker(language, working_directory)


def scan_work(item):
    key, picture, crop = item
    return key, worker.scan(picture, crop)
