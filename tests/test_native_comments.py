import csv
import hashlib
import os
from pathlib import Path
from zipfile import ZipFile

import pytest
from lxml import etree as ET
from pptx import Presentation

from presentation_search.assembly import assemble_slides
from presentation_search.native_slides import fit_canvas, inventory, verify_native
from scripts.verify_native_recovery import compare_graph, page_part, relationships
from test_assembly import CT, P, R, REL, modify_zip, source_deck


def commented_deck(path, author):
    source_deck(path, author)
    def relationship(blob, kind, target):
        root = ET.fromstring(blob)
        ET.SubElement(root, f"{{{REL}}}Relationship", Id="rIdComments", Type=R+"/"+kind, Target=target)
        return ET.tostring(root)

    def types(data):
        root = ET.fromstring(data)
        for path, kind in (("comments/comment1.xml", "comments"), ("commentAuthors.xml", "commentAuthors")):
            ET.SubElement(root, f"{{{CT}}}Override", PartName="/ppt/"+path,
                          ContentType=f"application/vnd.openxmlformats-officedocument.presentationml.{kind}+xml")
        return ET.tostring(root)

    modify_zip(path, {
        "[Content_Types].xml": types,
        "ppt/slides/_rels/slide2.xml.rels": lambda b: relationship(b, "comments", "../comments/comment1.xml"),
        "ppt/_rels/presentation.xml.rels": lambda b: relationship(b, "commentAuthors", "commentAuthors.xml"),
        "ppt/comments/comment1.xml": (
            f'<p:cmLst xmlns:p="{P}"><p:cm authorId="0" idx="4" dt="2024-06-08T11:00:00">'
            f'<p:pos x="80" y="160"/><p:text>Edit {author}</p:text></p:cm></p:cmLst>').encode(),
        "ppt/commentAuthors.xml": (
            f'<p:cmAuthorLst xmlns:p="{P}"><p:cmAuthor id="0" name="{author}" initials="A" lastIdx="8" clrIdx="2"/>'
            '<p:cmAuthor id="2" name="Other" initials="O" lastIdx="9" clrIdx="1"/></p:cmAuthorLst>').encode(),
    })


def target(archive, owner, kind):
    [(part, external)] = [(t, ext) for k, t, ext in relationships(archive, owner).values() if k == R+"/"+kind]
    assert not external
    return part


def test_comments_merge_only_selected_authors_and_preserve_local_indices(tmp_path):
    first, second, out = [tmp_path / (name+".pptx") for name in ("first", "second", "draft")]
    commented_deck(first, "Alpha")
    commented_deck(second, "Beta")
    assemble_slides([(second, 2), (first, 2)], out)
    with ZipFile(out) as z:
        authors = ET.fromstring(z.read(target(z, "ppt/presentation.xml", "commentAuthors")))
        by_id = {a.get("id"): a for a in authors}
        assert len(authors) == len(by_id) == 2
        for page, name in [(1, "Beta"), (2, "Alpha")]:
            [comment] = ET.fromstring(z.read(target(z, page_part(z, page), "comments")))
            author = by_id[comment.attrib["authorId"]]
            assert (author.get("name"), author.get("initials"), author.get("clrIdx"), author.get("lastIdx")) == (name, "A", "2", "8")
            assert comment.get("idx") == "4" and comment.get("dt") == "2024-06-08T11:00:00"
            assert comment[0].attrib == {"x": "80", "y": "160"} and comment[1].text == "Edit "+name


def test_mixed_canvas_fits_comment_anchor_in_eighths_of_a_point(tmp_path):
    src, dest = tmp_path / "source.pptx", tmp_path / "wide.pptx"
    commented_deck(src, "Alpha")
    # 10 x 7.5 inches on a 12 x 6 canvas: 80% scale and a 2-inch left margin.
    fit_canvas(src, dest, (12*914400, 6*914400))
    with ZipFile(dest) as z:
        [comment] = ET.fromstring(z.read(target(z, page_part(z, 2), "comments")))
        assert comment[0].attrib == {"x": "1216", "y": "128"}


def test_studio_verifies_comment_author_text_and_position_after_centering(tmp_path):
    first, second, out = [tmp_path / (name+".pptx") for name in ("first", "second", "draft")]
    commented_deck(first, "Alpha")
    commented_deck(second, "Beta")
    original = inventory(second, 2)
    paths = [fit_canvas(p, tmp_path / ("wide-"+p.name), (12*914400, 6858000)) for p in (first, second)]
    assemble_slides([(p, 2) for p in paths], out)
    assert verify_native(original, out, 2)["verified"]
    with ZipFile(out) as z:
        comment_part = target(z, page_part(z, 2), "comments")
        author_part = target(z, "ppt/presentation.xml", "commentAuthors")
        comment = z.read(comment_part)
        authors = z.read(author_part)
    for edit in [
        {author_part: authors.replace(b'name="Beta"', b'name="Alpha"')},
        {comment_part: comment.replace(b"Edit Beta", b"Edit Alpha")},
        {comment_part: comment.replace(b'x="656"', b'x="80"')},
    ]:
        modify_zip(out, {comment_part: comment, author_part: authors, **edit})
        with pytest.raises(ValueError):
            verify_native(original, out, 2)


@pytest.mark.parametrize("change", ["author missing", "selected account", "foreign comment", "external part", "reply"])
def test_rejects_comments_outside_self_contained_class(tmp_path, change):
    src, out = tmp_path/"source.pptx", tmp_path/"draft.pptx"
    commented_deck(src, "Alpha")
    edits = {
        "author missing": ("ppt/comments/comment1.xml", lambda b: b.replace(b'authorId="0"', b'authorId="7"')),
        "selected account": ("ppt/commentAuthors.xml", lambda b: b.replace(b'clrIdx="2"/>', b'clrIdx="2"><p:extLst/></p:cmAuthor>')),
        "foreign comment": ("ppt/comments/comment1.xml", lambda b: b.replace(P.encode(), b"http://example.invalid/modern")),
        "external part": ("ppt/comments/_rels/comment1.xml.rels", f'<Relationships xmlns="{REL}"><Relationship Id="x" Type="{R}/hyperlink" TargetMode="External" Target="https://example.invalid"/></Relationships>'.encode()),
        "reply": ("ppt/comments/comment1.xml", lambda b: b.replace(b"</p:cm>", b"<p:extLst><p:ext uri=\"thread\"><p:parentCm/></p:ext></p:extLst></p:cm>")),
    }
    key, edit = edits[change]
    modify_zip(src, {key: edit})
    with pytest.raises(ValueError):
        assemble_slides([(src, 2)], out)
    assert not out.exists()


@pytest.mark.skipif(not os.environ.get("NATIVE_TEST_ORIGINALS"), reason="requires pinned publisher originals")
@pytest.mark.parametrize("edition,page,parts", [
    ("amr-antimicrobial-stewardship-everyone-has-a-role-0d3a6a36", 3, 9),
    ("royal-college-of-g-clinical-scenario-8-acute-rhinosinusitis-v5--63f29", 3, 10),
    ("royal-college-of-g-clinical-scenario-8-acute-rhinosinusitis-v5--63f29", 5, 10),
    ("royal-college-of-g-back-up-delayed-antibiotic-prescriptions-why-eb93c", 12, 0),
    ("royal-college-of-g-urinary-tract-infections-applying-diagnostic-782e0", 30, 0),
])
def test_five_original_comment_holds(tmp_path, edition, page, parts):
    source = Path(os.environ["NATIVE_TEST_ORIGINALS"]) / (edition + ".pptx")
    catalog = Path(__file__).resolve().parents[1] / "examples/public_corpus/amr/catalog.csv"
    with catalog.open(encoding="utf-8-sig", newline="") as stream:
        expected = next(row["sha256"] for row in csv.DictReader(stream) if row["id"] == edition)
    with source.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == expected
    out = tmp_path / "selected.pptx"
    if not parts:
        with pytest.raises(ValueError, match="comment"):
            assemble_slides([(source, page)], out, native_reuse=True)
        return
    assemble_slides([(source, page)], out, native_reuse=True)
    with ZipFile(source) as original, ZipFile(out) as selected:
        graph = compare_graph(original, page, selected)
        assert graph["matchedParts"] == parts and graph["excludedOriginalPageLinks"] == 0
        comments = ET.fromstring(selected.read(target(selected, page_part(selected, 1), "comments")))
        retained = {c.attrib["authorId"] for c in comments}
        before = ET.fromstring(original.read(target(original, "ppt/presentation.xml", "commentAuthors")))
        after = ET.fromstring(selected.read(target(selected, "ppt/presentation.xml", "commentAuthors")))
        assert [dict(a.attrib) for a in after] == [dict(a.attrib) for a in before if a.get("id") in retained]
    # Studio appends source notes and saves through python-pptx after assembly.
    deck = Presentation(out)
    deck.slides[0].notes_slide.notes_text_frame.add_paragraph().text = "Source record"
    deck.save(out)
    assert verify_native(inventory(source, page), out, 1)["verified"]
