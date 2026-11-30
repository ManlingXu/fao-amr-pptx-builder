"""Convert an immutable session PowerPoint to PDF and rasterize requested pages."""
from pathlib import Path
import subprocess
import sys
import tempfile


def convert_to_pdf(source, destination):
    with tempfile.TemporaryDirectory(dir=destination.parent) as working:
        folder = Path(working).resolve()
        profile = (folder / "profile").as_uri()
        subprocess.run(["soffice", "--headless", "--norestore", f"-env:UserInstallation={profile}",
                        "--convert-to", "pdf", "--outdir", working, str(source.resolve())],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=85)
        (folder / (source.stem + ".pdf")).replace(destination)


def render_page(pdf, number, destination):
    # Poppler can create a partial PNG before returning an error. Publish only
    # a completed page; another request can retry after a transient failure.
    with tempfile.TemporaryDirectory(dir=destination.parent) as working:
        output = Path(working) / "page"
        subprocess.run(["pdftoppm", "-f", str(number), "-l", str(number), "-singlefile",
                        "-scale-to", "1200", "-png", str(pdf), str(output)],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=35)
        output.with_suffix(".png").replace(destination)


def render(source, output):
    from pptx import Presentation
    with tempfile.TemporaryDirectory(dir=output.parent) as working:
        pdf = Path(working) / "preview.pdf"
        convert_to_pdf(source, pdf)
        for number in range(1, min(20, len(Presentation(source).slides)) + 1):
            render_page(pdf, number, output / f"{number}.png")


if __name__ == "__main__":
    render(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
