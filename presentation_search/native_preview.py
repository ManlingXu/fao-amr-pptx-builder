"""Render authorized presentation snapshots for a session-local Teams preview."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Lock


_render_lock = Lock()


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


def rendered_page(source, cache, number, command):
    if not command or not 1 <= number <= 20:
        raise ValueError("Rendered page unavailable.")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    cache.mkdir(exist_ok=True)
    folder = cache / digest
    with _render_lock:
        if folder.exists():
            file = folder / f"{number}.png"
            if not file.is_file():
                raise ValueError("Page unavailable.")
            return file
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            images = Path(tmp) / "pages"
            images.mkdir()
            subprocess.run([*command, str(source.resolve()), str(images.resolve())], timeout=100,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True)
            if not (images / "1.png").is_file():
                raise ValueError("The configured renderer could not produce preview images.")
            images.rename(folder)
    file = folder / f"{number}.png"
    if not file.is_file():
        raise ValueError("Page unavailable.")
    return file
