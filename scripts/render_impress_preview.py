"""Render a composed, session-local PPTX into numbered PNGs using open-source tools."""
from pathlib import Path
import subprocess
import sys
import tempfile


def render(source, output):
    with tempfile.TemporaryDirectory(dir=output.parent) as working:
        folder = Path(working)
        profile = (folder / "profile").as_uri()
        subprocess.run(["soffice", "--headless", "--norestore", f"-env:UserInstallation={profile}",
                        "--convert-to", "pdf", "--outdir", working, str(source)], check=True, timeout=60)
        pdf = folder / (source.stem + ".pdf")
        subprocess.run(["pdftoppm", "-f", "1", "-l", "20", "-scale-to", "1200", "-png",
                        str(pdf), str(folder / "page")], check=True, timeout=30)
        for page in folder.glob("page-*.png"):
            number = int(page.stem.split("-")[-1])
            page.rename(output / f"{number}.png")


if __name__ == "__main__":
    render(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
