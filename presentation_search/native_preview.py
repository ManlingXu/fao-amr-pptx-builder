"""Render authorized presentation snapshots for a session-local Teams preview."""
import gc
import hashlib
import io
import os
from pathlib import Path
import posixpath
import shutil
import subprocess
import sys
import tempfile
from threading import Lock
from urllib.parse import quote, unquote
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from PIL import Image, ImageCms, ImageOps

from .assembly import CT, _Source, _parse, _resolve, _xml


_render_lock = Lock()
MAX_TIFF_PIXELS = 32_000_000
MAX_TIFF_DECK_PIXELS = 80_000_000


def _tiff_appearance(image):
    oriented = ImageOps.exif_transpose(image)
    if oriented.mode in {"1", "L", "LA", "P", "RGB", "RGBA", "I;16"}:
        return oriented
    if oriented.mode in {"I;16L", "I;16B", "I;16N"}:
        return oriented.convert("I;16")
    if oriented.mode == "CMYK":
        profile = oriented.info.get("icc_profile")
        if profile:
            try:
                return ImageCms.profileToProfile(oriented, io.BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB")
            except ImageCms.PyCMSError as exc:
                raise ValueError("The TIFF color profile could not be interpreted by the preview renderer.") from exc
        return oriented.convert("RGB")
    raise ValueError(f"TIFF mode {oriented.mode!r} requires a native renderer.")


def tiff_preview_source(source, destination):
    """Make a disposable rendering copy when the rasterizer needs PNG surrogates."""
    with ZipFile(source) as incoming:
        deck = _Source(incoming)
        tiffs = [name for name in incoming.namelist()
                 if name.startswith("ppt/media/") and not name.endswith("/")
                 and deck.mime(name).casefold() in {"image/tiff", "image/tif", "image/x-tiff"}]
        if not tiffs:
            return source
        replacements = {}
        taken = {name.casefold() for name in deck.names}
        total_pixels = 0
        for original in tiffs:
            name = posixpath.splitext(original)[0] + "-preview.png"
            while name.casefold() in taken:
                name = name[:-4] + "-preview.png"
            taken.add(name.casefold())
            replacements[original] = name
        with ZipFile(destination, "w", compression=ZIP_DEFLATED) as out:
            for name in incoming.namelist():
                if name in replacements:
                    with incoming.open(name) as part, Image.open(part) as pic:
                        pixels = pic.width * pic.height
                        total_pixels += pixels
                        if pic.format != "TIFF" or pixels > MAX_TIFF_PIXELS or total_pixels > MAX_TIFF_DECK_PIXELS:
                            raise ValueError("Unsupported TIFF format or preview image dimensions.")
                        with out.open(replacements[name], "w") as png:
                            _tiff_appearance(pic).save(png, format="PNG")
                    continue
                if name != "[Content_Types].xml" and not name.endswith(".rels"):
                    with incoming.open(name) as original, out.open(name, "w") as copied:
                        shutil.copyfileobj(original, copied, length=1024 * 1024)
                    continue
                data = incoming.read(name)
                root = _parse(data)
                if name == "[Content_Types].xml":
                    for child in list(root):
                        old = unquote(child.get("PartName", "")).lstrip("/")
                        if child.tag == CT+"Override" and old in replacements:
                            root.remove(child)
                    for new in replacements.values():
                        ET.SubElement(root, CT+"Override", PartName="/"+quote(new, safe="/"), ContentType="image/png")
                    data = _xml(root)
                else:
                    owner = posixpath.join(posixpath.dirname(posixpath.dirname(name)), posixpath.basename(name)[:-5])
                    changed = False
                    for rel in root:
                        if rel.get("TargetMode") == "External":
                            continue
                        old = _resolve(owner, rel.get("Target"), deck.names)
                        if old in replacements:
                            relative = posixpath.relpath(replacements[old], posixpath.dirname(owner))
                            rel.set("Target", quote(relative, safe="/"))
                            changed = True
                    if changed:
                        data = _xml(root)
                out.writestr(name, data)
    return destination


def renderer():
    module = os.getenv("PPT_STUDIO_PREVIEW_ARTIFACT_MODULE")
    if module:
        node = os.getenv("PPT_STUDIO_PREVIEW_NODE") or shutil.which("node")
        if not node or not Path(module).is_file():
            raise ValueError("The configured preview renderer is unavailable.")
        script = Path(__file__).resolve().parents[1] / "scripts" / "render_native_preview.mjs"
        return (node, str(script), str(Path(module).resolve()))
    if os.getenv("PPT_STUDIO_PREVIEW_RENDERER") == "libreoffice":
        if not shutil.which("soffice") or not shutil.which("pdftoppm"):
            raise ValueError("LibreOffice Impress and Poppler are required for native previews.")
        return (sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "render_impress_preview.py"))
    return None


def _release_render_memory():
    # Export leaves unreachable slide/relationship cycles. Reclaim them before
    # Impress or Poppler shares the host's memory limit with the Python process.
    gc.collect()
    if sys.platform == "linux":
        import ctypes
        trim = getattr(ctypes.CDLL(None), "malloc_trim", None)
        if trim is not None:
            trim.argtypes = [ctypes.c_size_t]
            trim.restype = ctypes.c_int
            trim(0)


def rendered_page(source, cache, number, command):
    if not command or not 1 <= number <= 20:
        raise ValueError("Rendered page unavailable.")
    fingerprint = hashlib.sha256(b"native-preview-v2\0")
    for arg in command:
        fingerprint.update(os.fsencode(arg) + b"\0")
    with source.open("rb") as package:
        for chunk in iter(lambda: package.read(1024 * 1024), b""):
            fingerprint.update(chunk)
    digest = fingerprint.hexdigest()
    cache.mkdir(exist_ok=True)
    folder = cache / digest
    with _render_lock:
        if len(command) > 1 and Path(command[1]).name == "render_impress_preview.py":
            from scripts.render_impress_preview import convert_to_pdf, render_page
            folder.mkdir(exist_ok=True)
            pdf = folder / "preview.pdf"
            image = folder / f"{number}.png"
            if image.is_file():
                return image
            _release_render_memory()
            if not pdf.exists():
                convert_to_pdf(source, pdf)
            render_page(pdf, number, image)
            return image
        if folder.exists():
            file = folder / f"{number}.png"
            if not file.is_file():
                raise ValueError("Page unavailable.")
            return file
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            images = Path(tmp) / "pages"
            images.mkdir()
            render_source = tiff_preview_source(source, Path(tmp) / "appearance-preview.pptx")
            _release_render_memory()
            subprocess.run([*command, str(render_source.resolve()), str(images.resolve())], timeout=100,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True)
            if not (images / "1.png").is_file():
                raise ValueError("The configured renderer could not produce preview images.")
            images.rename(folder)
    file = folder / f"{number}.png"
    if not file.is_file():
        raise ValueError("Page unavailable.")
    return file
