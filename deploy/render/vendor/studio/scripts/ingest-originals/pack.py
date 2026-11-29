"""Pack the source evidence for authorized server-side use only; send this code, never the plaintext corpus, to a public code host."""
from __future__ import annotations
import argparse, collections, gzip, hashlib, io, json, os, re, unicodedata
from pathlib import Path
from decimal import Decimal, InvalidOperation
from extract import clean
CONTACT_FIELD = re.compile('(?i)^(?:e[- ]?mail|telephone|t[ée]l[ée]phone|office phone|mobile(?: phone)?|fax|skype|whats\\s?app|p[.]?\\s?o[.]? box|postal address|mailing address|twitter|instagram|linked\\s?in)\\s*[:：]|(?:\\bmailto:|\\btel:|https?://(?:www\\.)?(?:linkedin\\.com/in|twitter\\.com|x\\.com|instagram\\.com)/)')
MAIL = re.compile(
    r"\b[\w.+-]+\s*(?:\[(?:at|@)\]|\((?:at|@)\)|\sat\s)\s*"
    r"[a-z0-9-]+(?:\s*(?:\[dot\]|\(dot\)|\.)\s*[a-z0-9-]+)*"
    r"\s*(?:\[dot\]|\(dot\)|\.)\s*[a-z]{2,24}\b",
    re.IGNORECASE,
)
NAMED_PERSON = re.compile('(?i)\\b(?:patient name|name of patient|nome del paziente|patient identifier|patient id|medical record number|date of birth)\\s*[:：].*', re.I)
SECRET = re.compile('\\b(?:sk-[a-zA-Z0-9_-]{18,}|gh[pousr]_[A-Za-z0-9_]{24,}|AIza[A-Za-z0-9_-]{30,})\\b')
BIO_METHODS = re.compile('(?i)\\b(?:serial(?:ly)?\\s+passag\\w*|stepwise selection|serial transfer|electroporat\\w*|transfect\\w*|plasmid transformation|plasmid construct|cloning protocol|selection pressure|mutagene\\w*|gene editing protocol|site.directed mutagenesis|plaque purification|propagat(?:e|ion|ing|ed)|amplify (?:the )?virus|viral culture protocol|assemb(?:le|ling) (?:the |a )?viral genome|protocol for infection|generate recombinant|serial subcult\\w*)\\b')
BIO_NARROW = re.compile('(?i)\\b(?:bacteri\\w*|pathogen\\w*|vir(?:us|al|ion)\\w*|microb\\w*|resistan\\w*|antibiotic\\w*|isolate\\w*|strain\\w*|salmonell\\w*|coli|staphylococc\\w*|toxin\\w*)\\b')
BIO_STEPS = re.compile('(?i)\\b(?:reagent\\w*|incubat\\w*|centrifug\\w*|broth|culture media|transformation|\\d+\\s*(?:µ[lg]|μ[lg]|u[lg]|ml\\b|rpm\\b|hours?\\b|minutes?\\b)|protocol steps?|overnight|inoculat\\w*|plate\\w*|multiplicity of infection|plasmid concentrations?)\\b')
BIO_EXPLICIT = re.compile('(?i)\\b(?:endow|engineer|introduce|select|induce|confer|acquire|develop)\\w* (?:\\w+ ){0,4}(?:antibiotic|antimicrobial|multidrug) resistance\\b')

def unsafe_method(s):
    """Withhold detailed operational pathogen experiments while retaining the original page locator."""
    return bool(BIO_NARROW.search(s) and BIO_STEPS.search(s) and (BIO_METHODS.search(s) or BIO_EXPLICIT.search(s)))

def safe(s):
    """Remove contact details, patient identifiers and secret-like strings from private model input."""
    s = clean(str(s or ''))
    if CONTACT_FIELD.search(s):
        return ''
    return SECRET.sub('', NAMED_PERSON.sub('', MAIL.sub('', s))).strip()

def jwrite(path, obj, private=False, gz=False):
    if gz:
        with path.open('wb') as raw:
            with gzip.GzipFile(fileobj=raw, mode='wb', compresslevel=9, mtime=0, filename='') as buf:
                buf.write(json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode())
    else:
        path.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    if private:
        os.chmod(path, 384)

def lines(values):
    return '\n'.join(dict.fromkeys((y for v in values if (y := safe(v)))))

def chart_value(value, fmt):
    """Render Excel percentage formatting only when the original source cell format uses percent scaling."""
    value = safe(value)
    if not value:
        return ''
    pat = re.sub('"[^"]+"|\\\\.', '', fmt.split(';')[0] if fmt else '')
    if '%' in pat:
        try:
            val = Decimal(value) * 100
            if val.is_finite():
                return format(val.normalize(), 'f') + '% (source cell ' + value + ')'
        except InvalidOperation:
            pass
    return value

def pointmap(seq):
    return {p[0]: safe(p[1]) for p in seq if len(p) == 2 and safe(p[1])}

def labelmap(dim):
    """Keep higher levels of multi-level chart categories when the original stores them."""
    if 'levels' in dim:
        levels = [pointmap(v) for v in dim['levels']]
        keys = sorted({k for l in levels for k in l})
        return {k: ' / '.join((v[k] for v in reversed(levels) if k in v)) for k in keys}
    return pointmap(dim.get('points', []))

def chart_string(c):
    """Link each original series to its categories and values; retain chart and axis units."""
    out = [safe(c.get('title')), lines(c.get('labels', []))]
    for axis in c.get('axes', []):
        axis_title = safe(axis.get('title'))
        unit = safe(axis.get('unit') or axis.get('scale'))
        if axis_title or unit:
            out.append(f"{axis['type']}: " + axis_title + (f' (display unit {unit})' if unit else ''))
    for group in c.get('groups', []):
        for s in group['series']:
            name = '/'.join(labelmap(s.get('tx', {})).values())
            labels = labelmap(s.get('cat', {}))
            x = labelmap(s.get('xVal', {}))
            xs = labelmap(s.get('yVal', s.get('val', {})))
            bubbles = labelmap(s.get('bubbleSize', {}))
            fmt = s.get('yVal', s.get('val', {})).get('format', '')
            inds = sorted(set(xs) | set(x) | set(bubbles) | set(labels))
            samples = []
            for j in inds:
                label = labels.get(j) or ('x=' + x[j] if j in x else f'point {j + 1}')
                v = chart_value(xs.get(j, ''), fmt)
                bv = bubbles.get(j, '')
                if v or bv:
                    samples.append(label + ': ' + v + (' (bubble size ' + bv + ')' if bv else ''))
                else:
                    samples.append(label)
            if name or samples:
                prefix = safe(name) if name else group['type']
                out.append(prefix + ': ' + '; '.join(samples))
    return '\n'.join((t for t in out if t))

def safe_visual(vis):
    """Separate manually checked image facts from OCR labels that are only suitable for search."""
    if not isinstance(vis, dict) or vis.get('kind') not in {'image-text', 'reviewed-table', 'reviewed-chart', 'reviewed-figure'}:
        return None
    out = {k: vis[k] for k in ('kind', 'imagePart', 'sha256', 'confidence', 'sourceLanguage', 'sourceKind', 'ocrLanguage', 'meanWordConfidence', 'evidenceUse', 'quantitiesVerified', 'reviewBasis') if k in vis}
    if vis['kind'] == 'image-text':
        out['evidenceUse'] = 'search-labels-only'
        out['quantitiesVerified'] = False
    if isinstance(vis.get('labels'), list):
        out['labels'] = [t for v in vis['labels'] if (t := safe(v))]
    if vis.get('summary'):
        out['summary'] = lines(str(vis['summary']).splitlines())
    if vis.get('cells'):
        out['cells'] = [[safe(cell) for cell in row] for row in vis['cells'] if isinstance(row, list)]
    return out if out.get('cells') or out.get('summary') else None

def image_refs(images, placements, repeated):
    """Select substantive on-slide pictures for private analysis without storing their pixels."""
    if placements is None:
        return []
    if len(images) != len(placements):
        raise ValueError('Picture placement count changed')
    usable = {'visually-verified', 'labels', 'insufficient-confidence', 'no-legible-text'}
    ranked = []
    for ordinal, (image, placement) in enumerate(zip(images, placements)):
        original_crop = image.get('crop') or []
        if (image['part'], image['sha256'], original_crop) != (
            placement['imagePart'], placement['sha256'], placement.get('crop') or []
        ):
            raise ValueError('Picture placement identity or crop changed')
        state = placement['status']
        if state not in usable or image.get('hidden'):
            continue
        reviewed = state == 'visually-verified'
        alt = ' '.join(image.get('alt', []))
        area = image.get('area')
        copies = repeated[image['sha256']]
        is_logo = re.search(r'\b(?:logo|logos|logotype|wordmark|emblem)\b', alt, re.I)
        if not reviewed:
            if is_logo or (copies >= 6 and image.get('background')):
                continue
            if area is not None and (area < .012 or (copies >= 4 and area < .12)):
                continue
            if copies >= 8 and state != 'labels':
                continue
        ref = {
            'imagePart': image['part'],
            'sha256': image['sha256'],
            'ext': image['ext'],
        }
        if area is not None:
            ref['area'] = area
        if original_crop:
            ref['crop'] = [edge / 100000 for edge in original_crop]
        for prop in ('rotation', 'flipH', 'flipV', 'shape'):
            if prop in image:
                ref[prop] = image[prop]
        display_area = .15 if area is None else area
        scale = 1.0 if copies < 4 else .5
        score = (2 if reviewed else 0) + display_area * scale + (.35 if state == 'labels' else 0)
        ranked.append((-score, ordinal, ref))
    unique = {}
    for score, ordinal, ref in sorted(ranked):
        key = (ref['sha256'], tuple(ref.get('crop', [])), ref.get('shape'), ref.get('rotation'), ref.get('flipH'), ref.get('flipV'))
        unique.setdefault(key, ref)
    return list(unique.values())[:4]

def main():
    """Join OCR by exact source, slide and image identity and write owner-private compressed evidence."""
    cli = argparse.ArgumentParser()
    cli.add_argument('--extracted', type=Path, required=True)
    cli.add_argument('--output', type=Path, required=True)
    cli.add_argument('--ocr-jsonl', type=Path)
    cfg = cli.parse_args()
    native = cfg.extracted / 'private'
    sources = json.loads((cfg.extracted / 'public' / 'acquisition.json').read_text())
    dest = cfg.output
    dest.mkdir(parents=True, exist_ok=True, mode=448)
    os.chmod(dest, 448)
    allvisuals = collections.defaultdict(list)
    visual_details = {}
    visual_placements = {}
    if cfg.ocr_jsonl and cfg.ocr_jsonl.exists():
        for line in cfg.ocr_jsonl.read_text().splitlines():
            if not line.strip():
                continue
            v = json.loads(line)
            k = (v['s'], v['p'])
            if k in visual_details:
                raise ValueError('Duplicate OCR page')
            allvisuals[k].extend(v['visuals'])
            visual_details[k] = (v.get('sourceId'), v.get('slidePartSha256'), v.get('visualStatuses') or {})
            if 'placements' in v:
                visual_placements[k] = v['placements']
    counts = collections.Counter()
    srcs = []
    classes = collections.Counter()
    mismatch = 0
    by_source = []
    rawpages = []
    for si, src in enumerate(sources):
        obj = json.load(gzip.open(native / (src['id'] + '.json.gz'), 'rt'))
        repeated = collections.Counter(
            digest for page in obj['pages'] for digest in {image['sha256'] for image in page['images']}
        )
        rows = []
        for page in obj['pages']:
            png_by_part = {img['part']: img for img in page['images']}
            vis_meta = visual_details.get((si, page['page']))
            if vis_meta and (vis_meta[0] != src['id'] or vis_meta[1] != page['hash']):
                raise ValueError('Stale OCR source or original slide')
            allcontent = [page['title'], *page['body'], *page['notes'], *[t for tbl in page['tables'] for row in tbl for t in row]]
            table_rows = ['\n'.join((' | '.join((safe(cell) for cell in row)) for row in tab)) for tab in page['tables']]
            charts = [s for ch in page['charts'] if (s := chart_string(ch))]
            diagrams = [lines(d['labels']) for d in page['diagrams']]
            figures = []
            for img in page['images']:
                if img.get('crop') or img.get('hidden'):
                    continue
                if img.get('svgText'):
                    figures.append({'kind': 'embedded-svg-text', 'evidenceUse': 'source-labels', 'quantitiesVerified': False, 'imagePart': img['part'], 'sha256': img['sha256'], 'summary': lines(img['svgText'])})
                if len(' '.join(img.get('alt', [])).split()) > 2 and img.get('area', 0) >= 0.015:
                    v = lines(img['alt'])
                    if v and (not re.search('automatically generated|description generated|graphical user interface|picture containing|computer-generated|description containing|ai.generated content may be incorrect|content may be inaccurate|drawing of a person|picture of a person', v, re.I)):
                        figures.append({'kind': 'publisher-alt-text', 'evidenceUse': 'publisher-description', 'quantitiesVerified': False, 'imagePart': img['part'], 'sha256': img['sha256'], 'summary': v})
            for visual in allvisuals.get((si, page['page']), []):
                part = visual.get('imagePart')
                if not part or part not in png_by_part or png_by_part[part]['sha256'] != visual.get('sha256'):
                    mismatch += 1
                    continue
                normalized = safe_visual(visual)
                if normalized:
                    figures.append(normalized)
            flags = ['hiddenSlide'] if page.get('hiddenSlide') else []
            if page['images']:
                flags.append('hasImages')
            if not page['title'] and (not page['body']) and (not table_rows) and (not charts) and (not any(diagrams)):
                flags.append('noNativeVisibleEvidence')
            if page['images'] and (not figures):
                flags.append('imagesWithoutTextExtraction')
            d = {'s': si, 'p': page['page'], 'hash': page['hash'], 'part': page['part'], 'title': safe(page['title']), 'text': lines(page['body']), 'notes': lines(page['notes']), 'tables': table_rows, 'charts': charts, 'visuals': figures, 'flags': flags}
            refs = image_refs(page['images'], visual_placements.get((si, page['page'])), repeated)
            if refs:
                d['imageRefs'] = refs
            if vis_meta and vis_meta[2]:
                d['visualStatuses'] = vis_meta[2]
            if any(diagrams):
                d['diagrams'] = [x for x in diagrams if x]
            if unsafe_method('\n'.join([*allcontent, *charts, *diagrams, *[v.get('summary', '') for v in figures]])):
                d.update(title='', text='', notes='', tables=[], charts=[], visuals=[], flags=flags + ['restrictedOperationalContent'])
                d.pop('diagrams', None)
                d.pop('imageRefs', None)
            if d.get('imageRefs'):
                counts['imageRefPages'] += 1
                counts['imageRefPlacements'] += len(d['imageRefs'])
                counts['croppedImageRefs'] += sum('crop' in ref for ref in d['imageRefs'])
                if 'imagesWithoutTextExtraction' in d['flags']:
                    counts['imageRefPagesWithoutTextExtraction'] += 1
            for fld in ['title', 'text', 'notes', 'tables', 'charts', 'visuals', 'diagrams']:
                if d.get(fld):
                    counts[fld] += 1
            for key in d['flags']:
                counts[key] += 1
            meaningful = bool(d['title'] or d['text'] or d['notes'] or d['tables'] or d['charts'] or d['visuals'] or d.get('diagrams'))
            if meaningful:
                counts['hasField'] += 1
            if d['title'] or d['text'] or d['notes'] or d['tables'] or d['charts'] or d.get('diagrams') or any((v.get('evidenceUse') != 'search-labels-only' for v in d['visuals'])):
                counts['nativeOrGroundedVisualOrTitle'] += 1
            if d['text'] or d['notes'] or d['tables'] or d['charts'] or d.get('diagrams') or any((v.get('evidenceUse') == 'reviewed-facts' for v in d['visuals'])):
                counts['bodyNotesStructuredOrReviewedVisual'] += 1
            if any(v.get('evidenceUse') == 'reviewed-facts' for v in d['visuals']):
                counts['hasReviewedVisuals'] += 1
            if any(v['kind'] in ('reviewed-table', 'reviewed-chart') for v in d['visuals']):
                counts['reviewedChartOrTablePages'] += 1
            if any((v['kind'] == 'image-text' for v in d['visuals'])):
                counts['hasOCR'] += 1
            for v in d['visuals']:
                classes[v['kind']] += 1
            rows.append(d)
        by_source.append({'s': si, 'n': len(rows), 'evidencePages': sum((bool(p['text'] or p['title'] or p['notes'] or p['tables'] or p['charts'] or p['visuals'] or p.get('diagrams')) for p in rows))})
        rawpages.extend(rows)
        jwrite(dest / ('%03d.json.gz' % si), rows, private=True, gz=True)
        srcs.append(src['id'])
    if mismatch:
        raise ValueError(f'Visual sidecar origin mismatch: {mismatch}')
    jwrite(dest / 'private-corpus.json.gz', {'version': 1, 'sources': srcs, 'pages': rawpages}, private=True, gz=True)
    jwrite(dest / 'pack-coverage.json', {'sources': len(srcs), 'pages': len(rawpages), 'fields': counts, 'visualTypes': classes, 'bySource': by_source}, private=True)
    print(json.dumps({'sources': len(srcs), 'pages': len(rawpages), 'bytes': (dest / 'private-corpus.json.gz').stat().st_size, 'fields': counts, 'visualTypes': classes}, ensure_ascii=False))
if __name__ == '__main__':
    main()
