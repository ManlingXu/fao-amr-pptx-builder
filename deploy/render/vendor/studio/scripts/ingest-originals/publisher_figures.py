"""Render reviewed page crops from a pinned publisher PPTX into the figure catalogue.

Usage: python publisher_figures.py SOURCE_ID original.pptx
First register the publisher's credit, licence URL, file SHA-256, and the selected
page numbers, kinds and crop rectangles (PDF points) in dist/figures/catalog.json.
Keep units, axes, legends, qualifications and source labels inside the crop.
A page without a crop uses its previously approved PNG. Requires LibreOffice,
python-pptx, PyMuPDF and Pillow. This command only changes local figure assets.
"""
import argparse
import hashlib
import io
import json
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

import fitz
from PIL import Image
from pptx import Presentation

from extract import Ooxml
from pack import chart_string

FIGURES = Path(__file__).resolve().parents[2] / "dist" / "figures"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def bind_panels(slide, extractor, panels):
    """Copy the reviewed chart-to-label mapping from the actual PowerPoint shapes."""
    shapes = {shape.name: shape for shape in slide.shapes}
    for panel in panels:
        chart = shapes[panel["chartShape"]].chart
        chart_part = str(chart.part.partname).lstrip("/")
        original = chart_string(extractor.chart(chart_part))
        first_value = next(line for line in original.splitlines() if ": " in line and any(c.isdigit() for c in line))
        panel["anchor"] = first_value.split(";")[0]
        panel["label"] = (shapes[panel["labelShape"]].text if "labelShape" in panel
                          else chart.series[0].name).strip()
        if "captionShape" in panel:
            panel["caption"] = " ".join(shapes[panel["captionShape"]].text.split())
        if not panel["label"]:
            raise ValueError("Chart panel has no source label.")
    if len({panel["anchor"] for panel in panels}) != len(panels):
        raise ValueError("Native series anchors must uniquely identify chart parts.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_id")
    parser.add_argument("pptx", type=Path)
    args = parser.parse_args()
    catalogue_path = FIGURES / "catalog.json"
    catalogue = json.loads(catalogue_path.read_text())
    source = catalogue[args.source_id]
    original = args.pptx.read_bytes()
    if sha(original) != source["sourceSha256"]:
        raise ValueError("Publisher file differs from the registered edition.")
    slides = Presentation(io.BytesIO(original)).slides
    folder = FIGURES / args.source_id
    with tempfile.TemporaryDirectory(dir=FIGURES, prefix=".render-") as temp, ZipFile(io.BytesIO(original)) as archive:
        stage = Path(temp)
        extractor = Ooxml(archive)
        pdf = None
        if any("crop" in page for page in source["pages"].values()):
            subprocess.run(["soffice", "-env:UserInstallation=" + (stage / "profile").as_uri(),
                            "--headless", "--convert-to", "pdf", "--outdir", temp,
                            str(args.pptx.resolve())], check=True, capture_output=True)
            pdf = fitz.open(stage / (args.pptx.stem + ".pdf"))
            if len(pdf) != len(slides):
                raise ValueError("PDF page count differs from original presentation.")
        for number, item in source["pages"].items():
            index = int(number)-1
            if index < 0 or index >= len(slides):
                raise ValueError("Unknown original page " + number)
            part = str(slides[index].part.partname).lstrip("/")
            item["slideXmlSha256"] = sha(archive.read(part))
            if "panels" in item:
                bind_panels(slides[index], extractor, item["panels"])
            filename = number + ".png"
            if "crop" in item:
                page = pdf[index]
                clip = fitz.Rect(item["crop"])
                if clip.is_empty or not page.rect.contains(clip):
                    raise ValueError("Crop lies outside original page " + number)
                pixels = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=False)
                Image.frombytes("RGB", [pixels.width, pixels.height], pixels.samples).save(stage / filename, optimize=True)
            asset = stage / filename if "crop" in item else folder / filename
            with Image.open(asset) as png:
                item["width"], item["height"] = png.size
            item["sha256"] = sha(asset.read_bytes())
        folder.mkdir(exist_ok=True)
        for png in stage.glob("*.png"):
            png.replace(folder / png.name)
    catalogue_path.write_text(json.dumps(catalogue, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
