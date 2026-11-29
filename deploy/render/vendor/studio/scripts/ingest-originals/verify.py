"""Prove each packaged source/page matches the correct original PPTX and verify field fidelity."""
import argparse, collections, gzip, hashlib, json, re, zipfile
from pathlib import Path
from extract import Ooxml, file_hash, sha256, xpath
from pack import safe

def original_picture_placements(container, part):
    """Return source-specific media plus the rectangle that was actually shown in PowerPoint."""
    relations = container.rels(part)
    root = container.xml(part)
    original = set()
    for shape in xpath(root, './/p:pic|.//p:sp[p:spPr/a:blipFill]|./p:cSld/p:bg//a:blipFill'):
        clipped = xpath(shape, './p:blipFill/a:srcRect|./p:spPr/a:blipFill/a:srcRect|./a:srcRect')
        crop = []
        if clipped:
            for side in ('l', 't', 'r', 'b'):
                raw = clipped[0].get(side, '0')
                crop.append(round(float(raw[:-1]) * 1000) if raw.endswith('%') else int(raw))
        signed = tuple(crop) if any(crop) else ()
        embed = xpath(shape, './/a:blip/@r:embed|.//*[local-name()="svgBlip"]/@r:embed')
        for rid in embed:
            if rid in relations:
                original.add((relations[rid][1], signed))
    return original

def main():
    """Check every source and slide coordinate against its original, then exercise notes and chart regressions."""
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', required=True, type=Path)
    ap.add_argument('--catalog', required=True, type=Path)
    ap.add_argument('--originals', required=True, type=Path)
    options = ap.parse_args()
    pkg = json.load(gzip.open(options.bundle, 'rt'))
    manifest = json.loads(options.catalog.read_text())['sources']
    assert pkg['version'] == 1 and pkg['sources'] == [s['id'] for s in manifest]
    groups = collections.defaultdict(list)
    for p in pkg['pages']:
        groups[p['s']].append(p)
        assert all((k in p for k in ('p', 's', 'hash', 'part', 'title', 'text', 'notes', 'tables', 'charts', 'visuals', 'flags')))
    native_charts = 0
    semantic_figures = 0
    image_ref_count = 0
    page_count = 0
    for i, s in enumerate(manifest):
        src = options.originals / (s['id'] + '.pptx')
        assert file_hash(src) == s['expectedSha256']
        with zipfile.ZipFile(src) as archive:
            o = Ooxml(archive)
            picture_hashes = {}
            positions = o.pages()
            rows = groups[i]
            assert len(positions) == s['slideCount'] == len(rows)
            for page_no, (p, part) in enumerate(zip(rows, positions), 1):
                assert p['p'] == page_no
                assert p['part'] == part and p['hash'] == sha256(archive.read(part))
                refs = p.get('imageRefs', [])
                assert len(refs) <= 4
                if p['visuals'] or refs:
                    placements = original_picture_placements(o, part)
                    original_parts = {name for name, crop in placements}
                    for im in [*p['visuals'], *refs]:
                        name = im['imagePart']
                        assert name in original_parts
                        if name not in picture_hashes:
                            picture_hashes[name] = sha256(archive.read(name))
                        assert im['sha256'] == picture_hashes[name]
                    for ref in refs:
                        crop = tuple(round(edge * 100000) for edge in ref.get('crop', []))
                        assert (ref['imagePart'], crop) in placements
                    image_ref_count += len(refs)
                if p['charts']:
                    native_charts += 1
                if any(v.get('evidenceUse') == 'reviewed-facts' for v in p['visuals']):
                    semantic_figures += 1
                page_count += 1
    lookup = {s['id']: {p['p']: p for p in groups[i]} for i, s in enumerate(manifest)}
    gh = next((v for k, v in lookup.items() if 'importance-of-guidelines-ghana' in k))[4]
    assert 'July 2016' in gh['notes'] and '40 studies' in gh['text']
    eth = next((v for k, v in lookup.items() if 'use-in-smallholder-livestock-systems-in-3b653332' in k))[11]
    assert any(('Antibiotic: Highland crop-livestock: 24.21875' in t and 'Low/midland Pastoral: 89.16666' in t for t in eth['charts']))
    ita = next((v for k, v in lookup.items() if 'reduction-in-the-italian-poultry-sector' in k))[7]
    assert ita['text'] or ita['title'] or ita['notes']
    assert safe('pigs at 44.8 mg/kg') == 'pigs at 44.8 mg/kg'
    assert not safe('person [at] example [dot] org')
    if semantic_figures:
        uk = next(v for k, v in lookup.items() if 'uk-varss-2025' in k)[6]
        pig = next(v for v in uk['visuals'] if v['kind'] == 'reviewed-table')
        assert 'pigs at 44.8 mg/kg' in pig['summary']
        assert ['Pigs', '44.8', '−5.3', 'mg/kg'] in pig['cells']
    assert page_count == 4697 and len(lookup) == 183
    print(json.dumps({'sources': len(lookup), 'distinctSources': len(set((s['expectedSha256'] for s in manifest))), 'pages': page_count, 'verifiedNativeChartPages': native_charts, 'verifiedReviewedVisualPages': semantic_figures, 'verifiedImageRefs':image_ref_count, 'sha256': file_hash(options.bundle), 'bytes': options.bundle.stat().st_size}))
if __name__ == '__main__':
    main()
