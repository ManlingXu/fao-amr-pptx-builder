import hashlib
import io
from pathlib import Path
from zipfile import ZipFile

from PIL import Image
from pptx import Presentation
from pptx.util import Inches
import pytest

from presentation_search import native_preview


def tiff_slide(file):
    pixels=Image.new("RGBA",(36,25),(25,105,205,255))
    pixels.putpixel((7,13),(251,15,12,128))
    data=io.BytesIO()
    pixels.save(data,"TIFF",compression="tiff_deflate")
    deck=Presentation()
    slide=deck.slides.add_slide(deck.slide_layouts[6])
    shape=slide.shapes.add_picture(io.BytesIO(data.getvalue()),Inches(1),Inches(1),width=Inches(5))
    shape.crop_left=.125
    slide.shapes.add_picture(io.BytesIO(data.getvalue()),Inches(7),Inches(2),width=Inches(1))
    deck.save(file)
    return pixels,data.getvalue()


def test_preview_converts_shared_tiff_once_and_preserves_every_original_pixel_and_crop(tmp_path):
    original=tmp_path/"original.pptx"
    pixels,blob=tiff_slide(original)
    immutable=hashlib.sha256(original.read_bytes()).digest()
    derivative=native_preview.tiff_preview_source(original,tmp_path/"preview.pptx")
    assert derivative!=original
    actual=Presentation(derivative).slides[0]
    assert actual.shapes[0].crop_left==pytest.approx(.125)
    assert actual.shapes[0].width==Inches(5)
    for shape in actual.shapes:
        image=Image.open(io.BytesIO(shape.image.blob))
        assert image.format=="PNG" and image.size==pixels.size and image.convert("RGBA").tobytes()==pixels.tobytes()
    with ZipFile(derivative) as archive:
        assert len([p for p in archive.namelist() if p.startswith("ppt/media/")])==1
    assert Presentation(original).slides[0].shapes[0].image.blob==blob
    assert hashlib.sha256(original.read_bytes()).digest()==immutable


def test_preview_reuses_the_original_path_when_no_tiff_is_present(tmp_path):
    original=tmp_path/"original.pptx"
    Presentation().save(original)
    assert native_preview.tiff_preview_source(original,tmp_path/"preview.pptx")==original
    assert not (tmp_path/"preview.pptx").exists()


def test_existing_placeholder_cache_is_regenerated_and_reused(tmp_path,monkeypatch):
    source=tmp_path/"published.pptx"
    tiff_slide(source)
    cache=tmp_path/"cache"
    stale=cache/hashlib.sha256(source.read_bytes()).hexdigest()
    stale.mkdir(parents=True)
    (stale/"1.png").write_bytes(b"old placeholder")
    calls=[]
    def render(args,**kwargs):
        rendered=Path(args[-2])
        assert Presentation(rendered).slides[0].shapes[0].image.content_type=="image/png"
        (Path(args[-1])/"1.png").write_bytes(b"new preview")
        calls.append(rendered)
    monkeypatch.setattr(native_preview.subprocess,"run",render)
    for _ in range(2):
        assert native_preview.rendered_page(source,cache,1,("fixture-renderer",)).read_bytes()==b"new preview"
    assert len(calls)==1 and not calls[0].exists()


def test_preview_preserves_high_bit_depth_grayscale_values(tmp_path):
    source=tmp_path/"source.pptx"
    pixels=Image.new("I;16",(3,1))
    for i,value in enumerate((0,16000,60000)):
        pixels.putpixel((i,0),value)
    encoded=io.BytesIO()
    pixels.save(encoded,"TIFF")
    deck=Presentation()
    deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_picture(io.BytesIO(encoded.getvalue()),0,0)
    deck.save(source)
    preview=native_preview.tiff_preview_source(source,tmp_path/"preview.pptx")
    with Image.open(io.BytesIO(Presentation(preview).slides[0].shapes[0].image.blob)) as rendered:
        assert [rendered.getpixel((i,0)) for i in range(3)]==[0,16000,60000]


def test_impress_preview_caches_pdf_and_renders_only_requested_pages(tmp_path, monkeypatch):
    import gc
    import weakref
    from scripts import render_impress_preview
    source = tmp_path / "input.pptx"
    source.write_bytes(b"fixture")
    converted, pages, launches = [], [], []
    def release():
        launches.append("release")
        release_memory()
    release_memory = native_preview._release_render_memory
    monkeypatch.setattr(native_preview, "_release_render_memory", release)
    class ExportGraph:
        pass
    graph = ExportGraph()
    graph.relationship = graph
    ref = weakref.ref(graph)
    def convert(deck, pdf):
        launches.append("impress")
        assert ref() is None
        converted.append(deck)
        pdf.write_bytes(b"pdf")
    def raster(pdf, page, image):
        launches.append("poppler")
        assert pdf.read_bytes() == b"pdf"
        pages.append(page)
        image.write_bytes(str(page).encode())
    monkeypatch.setattr(render_impress_preview, "convert_to_pdf", convert)
    monkeypatch.setattr(render_impress_preview, "render_page", raster)
    automatic = gc.isenabled()
    gc.disable()
    try:
        del graph
        assert ref() is not None
        for page in [3, 1, 3]:
            result = native_preview.rendered_page(source, tmp_path / "cache", page, ("python", "render_impress_preview.py"))
            assert result.read_bytes() == str(page).encode()
    finally:
        if automatic:
            gc.enable()
    assert converted == [source] and pages == [3, 1]
    assert launches == ["release", "impress", "poppler", "release", "poppler"]
