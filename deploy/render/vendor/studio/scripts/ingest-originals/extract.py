"""Extract private slide evidence from SHA-pinned published PPTX; public index has no text."""
from __future__ import annotations
import argparse, collections, gzip, hashlib, io, json, math, os, posixpath, re, unicodedata, zipfile
from pathlib import Path
from lxml import etree as ET
NS = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main', 'p': 'http://schemas.openxmlformats.org/presentationml/2006/main', 'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'c': 'http://schemas.openxmlformats.org/drawingml/2006/chart', 'cx': 'http://schemas.microsoft.com/office/drawing/2014/chartex', 'dgm': 'http://schemas.openxmlformats.org/drawingml/2006/diagram'}
NORM_SPACE = re.compile('\\s+')
MAY_CONTACT = re.compile('(?i)\\b(?:mailto:)?[\\w.+-]+@[\\w.-]+\\.[a-z]{2,}\\b|(?<!\\d)(?:\\+\\d{1,3}[\\s().-]+)?(?:\\(\\d{2,4}\\)[\\s.-]*\\d{3,4}[\\s.-]+\\d{3,4}|\\d{2,4}[- ]\\d{3}[- ]\\d{4})(?!\\d)')
TOKEN = re.compile('[^\\W_]+(?:[.,]\\d+)?', re.UNICODE)

def jwrite(path, obj):
    tmp = path.with_suffix(path.suffix + '.part')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    tmp.replace(path)

def txt(x):
    return NORM_SPACE.sub(' ', x or '').strip()

def clean(s):
    """Remove email addresses and common phone-number forms from text that might later be served."""
    return txt(MAY_CONTACT.sub(' ', s or ''))

def tag(p, s):
    return '{' + NS[p] + '}' + s

def as_str(el):
    return clean(''.join(el.itertext())) if el is not None else ''

def xpath(el, x):
    return el.xpath(x, namespaces=NS)

def paragraphs(el, prefix='.//'):
    parts = xpath(el, prefix + 'a:p')
    return [v for p in parts if (v := clean(''.join((' ' if n.tag != tag('a', 't') else n.text or '' for n in p.iter() if n.tag in {tag('a', 't'), tag('a', 'br'), tag('a', 'tab')}))))]

def unique(xs):
    return list(dict.fromkeys((x for x in xs if x)))

def part_target(part, path):
    """Resolve an internal Office relationship without leaving the bound archive."""
    if not path or '://' in path or path.startswith('//'):
        return None
    p = posixpath.normpath(posixpath.join(posixpath.dirname(part), path)) if not path.startswith('/') else posixpath.normpath(path.lstrip('/'))
    return p if not p.startswith(('../', '/')) else None

def sha256(content):
    return hashlib.sha256(content).hexdigest()

def file_hash(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def score_rights(license):
    t = license.lower().replace('-', ' ')
    if 'cc by 4.0' in t:
        return 'cc-by-4.0'
    if 'open government licence' in t:
        return 'ogl-exceptions-apply'
    if 'figures and tables' in t:
        return 'figures-and-tables-attribution-only'
    if 'not recorded' in t:
        return 'no-reuse-terms-recorded'
    return 'publisher-specific-terms'

class Ooxml:
    """Resolve OOXML package relationships internally, including chart caches, slide notes and embedded image provenance."""

    def __init__(self, z):
        self.z = z
        self.names = set(z.namelist())
        self.rel_cache = {}
        self.image_cache = {}
        self.book_cache = {}
        self.diagram_cache = {}
        self.size = (9144000, 6858000)

    def xml(self, part):
        if part not in self.names:
            return None
        return ET.fromstring(self.z.read(part), ET.XMLParser(resolve_entities=False, no_network=True, recover=False))

    def rels(self, part):
        if part not in self.rel_cache:
            folder, name = posixpath.split(part)
            root = self.xml(posixpath.join(folder, '_rels', name + '.rels'))
            result = {}
            if root is not None:
                for rel in root:
                    if rel.get('TargetMode') == 'External':
                        continue
                    target = part_target(part, rel.get('Target', ''))
                    if target and target in self.names:
                        result[rel.get('Id')] = (rel.get('Type', '').rsplit('/', 1)[-1], target)
            self.rel_cache[part] = result
        return self.rel_cache[part]

    def book_series(self, part, formula):
        """Use a chart’s own embedded workbook only when the original series has no readable cache."""
        if not formula or '!' not in formula or '[' in formula or (']' in formula):
            return []
        xlsx = next((target for kind, target in self.rels(part).values() if kind == 'package' and target.lower().endswith('.xlsx')), None)
        if not xlsx:
            return []
        try:
            import openpyxl
            from openpyxl.utils.cell import range_boundaries
            sheet, rng = formula.rsplit('!', 1)
            sheet = sheet.strip("'").replace("''", "'")
            lo_col, lo_row, hi_col, hi_row = range_boundaries(rng.replace('$', ''))
            if min(lo_col, lo_row, hi_col, hi_row) < 1 or (hi_row - lo_row + 1) * (hi_col - lo_col + 1) > 8192:
                return []
            if xlsx not in self.book_cache:
                self.book_cache[xlsx] = openpyxl.load_workbook(io.BytesIO(self.z.read(xlsx)), read_only=True, data_only=True)
            ws = self.book_cache[xlsx][sheet]
            values = [x for row in ws.iter_rows(min_row=lo_row, max_row=hi_row, min_col=lo_col, max_col=hi_col, values_only=True) for x in row]
            return [[i, clean(str(x))] for i, x in enumerate(values) if x is not None]
        except (ImportError, OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
            return []

    def cvalues(self, el, part):
        """Keep original point indices so sparse series cannot change the category/value association."""
        if el is None:
            return {}
        fmt = xpath(el, './/c:formatCode/text()')

        def points(root):
            return [[int(pt.get('idx', i)), as_str(pt.find(tag('c', 'v')))] for i, pt in enumerate(xpath(root, './c:pt')) if as_str(pt.find(tag('c', 'v')))]
        levels = [p for level in xpath(el, './/c:multiLvlStrCache/c:lvl') if (p := points(level))]
        if levels:
            return {'levels': levels}
        data = [p for cache in xpath(el, './/c:numCache|.//c:strCache|./c:strLit|./c:numLit') for p in points(cache)]
        if not data:
            formula = next(iter(xpath(el, './/c:f/text()')), None)
            data = self.book_series(part, formula)
        if not data:
            data = [[i, clean(v)] for i, v in enumerate(xpath(el, './c:v/text()')) if clean(v)]
        if not data:
            return {}
        out = {'points': data}
        if fmt:
            out['format'] = clean(fmt[0])
        return out

    def chart(self, part):
        """Read chart titles, series, original cells and axes. Separate unrelated charts and series groups."""
        root = self.xml(part)
        if root is None:
            return None
        if ET.QName(root).namespace == NS['cx']:
            return {'part': part, 'type': 'extended', 'labels': unique((clean(x) for x in xpath(root, './/a:t/text()|.//cx:v/text()')))}
        chart = root.find(tag('c', 'chart'))
        plot = chart.find(tag('c', 'plotArea')) if chart is not None else None
        if plot is None:
            return None
        title_el = chart.find(tag('c', 'title'))
        title = clean(' '.join(xpath(title_el, './/a:t/text()|.//c:v/text()'))) if title_el is not None else ''
        out = {'part': part, 'title': title, 'groups': [], 'axes': []}
        for item in plot:
            if not isinstance(item.tag, str):
                continue
            shape = ET.QName(item).localname
            if shape in ('catAx', 'valAx', 'serAx', 'dateAx'):
                axname = clean(' '.join(xpath(item, './c:title//a:t/text()|./c:title//c:v/text()')))
                axis = {'type': shape, 'title': axname}
                for k, selector in [('format', './c:numFmt/@formatCode'), ('unit', './c:dispUnits/c:builtInUnit/@val'), ('scale', './c:dispUnits/c:custUnit/@val'), ('id', './c:axId/@val')]:
                    v = xpath(item, selector)
                    if v:
                        axis[k] = v[0]
                out['axes'].append(axis)
                continue
            if not shape.endswith('Chart'):
                continue
            group = {'type': shape, 'series': []}
            for ser in xpath(item, './c:ser'):
                series = {}
                for k in ['tx', 'cat', 'val', 'xVal', 'yVal', 'bubbleSize']:
                    d = self.cvalues(ser.find(tag('c', k)), part)
                    if d:
                        series[k] = d
                if series:
                    group['series'].append(series)
            out['groups'].append(group)
        return out

    def note(self, slidepart):
        """Read actual speaker-note paragraphs and ignore the slide thumbnail and master placeholders."""
        np = next((target for kind, target in self.rels(slidepart).values() if kind == 'notesSlide'), None)
        if not np:
            return ([], None)
        root = self.xml(np)
        content = []
        for sp in xpath(root, './/p:sp'):
            ph = sp.find('./' + tag('p', 'nvSpPr') + '/' + tag('p', 'nvPr') + '/' + tag('p', 'ph'))
            kind = ph.get('type') if ph is not None else None
            if kind not in ('body', None):
                continue
            for text in paragraphs(sp):
                if re.fullmatch('(?:\\d{1,3}|click to (?:add|edit)[^.]{0,30}|your notes go here[.]?)', text, re.I):
                    continue
                content.append(text)
        return (unique(content), np)

    def diagram(self, part):
        if part not in self.diagram_cache:
            root = self.xml(part)
            self.diagram_cache[part] = unique(paragraphs(root)) if root is not None else []
        return self.diagram_cache[part]

    def image(self, part, sp):
        """Identify a referenced publisher visual by part and digest without copying it into the corpus."""
        if part not in self.image_cache:
            raw = self.z.read(part)
            ext = posixpath.splitext(part)[1].lstrip('.').lower()
            meta = {'part': part, 'sha256': sha256(raw), 'ext': ext}
            if ext == 'svg':
                try:
                    root = ET.fromstring(raw, ET.XMLParser(resolve_entities=False, no_network=True))
                    meta['svgText'] = unique((as_str(n) for n in root.xpath('//*[local-name()="text"]')))
                except ET.XMLSyntaxError:
                    pass
            self.image_cache[part] = meta
        d = dict(self.image_cache[part])
        source_rect = xpath(sp, './p:blipFill/a:srcRect|./p:spPr/a:blipFill/a:srcRect|./a:srcRect')
        if source_rect:
            rect = source_rect[0]
            values = []
            for edge in ('l', 't', 'r', 'b'):
                raw = rect.get(edge, '0').strip()
                values.append(round(float(raw[:-1]) * 1000) if raw.endswith('%') else int(raw))
            if any(values):
                d['crop'] = values
        if xpath(sp, './p:nvPicPr/p:cNvPr[@hidden="true" or @hidden="1"]|./p:nvSpPr/p:cNvPr[@hidden="true" or @hidden="1"]'):
            d['hidden'] = True
        transform = xpath(sp, './p:spPr/a:xfrm')
        if transform:
            tx = transform[0]
            if tx.get('rot'):
                d['rotation'] = round(float(tx.get('rot')) / 60000 % 360, 4)
            for axis in ('flipH', 'flipV'):
                if tx.get(axis) in ('true', '1'):
                    d[axis] = True
        geometry = xpath(sp, './p:spPr/a:prstGeom/@prst')
        if geometry and geometry[0] != 'rect':
            d['shape'] = str(geometry[0])
        elif xpath(sp, './p:spPr/a:custGeom'):
            d['shape'] = 'custom'
        extent = xpath(sp, './p:spPr/a:xfrm/a:ext')
        if extent:
            w, h = self.size
            d['area'] = round(min(1, float(extent[0].get('cx', 0)) * float(extent[0].get('cy', 0)) / (w * h)), 4)
        return d

    def pages(self):
        """Resolve original presentation order from the presentation relationship list, not ZIP filenames."""
        pres = self.xml('ppt/presentation.xml')
        rs = self.rels('ppt/presentation.xml')
        sizing = pres.find(tag('p', 'sldSz'))
        if sizing is not None:
            self.size = (int(sizing.get('cx')), int(sizing.get('cy')))
        return [rs[x.get(tag('r', 'id'))][1] for x in xpath(pres, './p:sldIdLst/p:sldId')]

    def slide(self, part):
        """Collect visible text, notes and structured fields for a single slide; keep related parts traceable."""
        b = self.z.read(part)
        root = ET.fromstring(b, ET.XMLParser(resolve_entities=False, no_network=True))
        rs = self.rels(part)
        result = {'part': part, 'hash': sha256(b), 'title': '', 'body': [], 'notes': [], 'tables': [], 'charts': [], 'diagrams': [], 'images': []}
        result['hiddenSlide'] = root.get('show') in ('false', '0')
        for sp in xpath(root, './p:cSld/p:spTree//p:sp'):
            if xpath(sp, './p:nvSpPr/p:cNvPr[@hidden="1" or @hidden="true"]'):
                continue
            ph = xpath(sp, './p:nvSpPr/p:nvPr/p:ph')
            typ = ph[0].get('type', '') if ph else ''
            if typ in ('ftr', 'dt', 'sldNum', 'hdr'):
                continue
            for t in paragraphs(sp, './p:txBody/'):
                if typ in ('title', 'ctrTitle') and (not result['title']):
                    result['title'] = t
                else:
                    result['body'].append(t)
        for tbl in xpath(root, './/p:graphicFrame//a:tbl'):
            rows = []
            for tr in xpath(tbl, './a:tr'):
                rows.append([' '.join(paragraphs(tc)) for tc in xpath(tr, './a:tc')])
            if any((any(row) for row in rows)):
                result['tables'].append(rows)
        for cpart in unique((rs[rid][1] for rid in xpath(root, './/c:chart/@r:id|.//cx:chart/@r:id') if rid in rs)):
            d = self.chart(cpart)
            if d:
                result['charts'].append(d)
        for p in unique((rs[rid][1] for rid in xpath(root, './/dgm:relIds/@r:dm') if rid in rs)):
            if (labels := self.diagram(p)):
                result['diagrams'].append({'part': p, 'labels': labels})
        for sp in xpath(root, './/p:pic|.//p:sp[p:spPr/a:blipFill]'):
            titles = xpath(sp, './p:nvPicPr/p:cNvPr/@title|./p:nvPicPr/p:cNvPr/@descr')
            ids = xpath(sp, './/a:blip/@r:embed|.//*[local-name()="svgBlip"]/@r:embed')
            for rid in ids:
                if rid not in rs:
                    continue
                kind, target = rs[rid]
                img = self.image(target, sp)
                img['alt'] = unique((clean(t) for t in titles if 0 < len(clean(t)) < 550 and (not re.fullmatch('(?:Picture|Image|Immagine|Bild|Imagen|Afbeelding|Picture containing).{0,8}', t, re.I))))
                result['images'].append(img)
        for fill in xpath(root, './p:cSld/p:bg//a:blipFill'):
            for rid in xpath(fill, './a:blip/@r:embed'):
                if rid in rs:
                    img = self.image(rs[rid][1], fill)
                    img.update(area=1.0, background=True, alt=[])
                    result['images'].append(img)
        result['body'] = unique(result['body'])
        result['notes'], notespart = self.note(part)
        if notespart:
            result['notesPart'] = notespart
        return result

def norm_tokens(s):
    norm = ''.join((c for c in unicodedata.normalize('NFKD', s.lower()) if unicodedata.category(c) != 'Mn'))
    return [w for w in TOKEN.findall(norm) if 2 <= len(w) <= 28 and (not w.isdecimal())]

def chart_text(ch):
    result = [ch.get('title', ''), *ch.get('labels', []), *(axis.get('title', '') for axis in ch.get('axes', []))]
    for g in ch.get('groups', []):
        for ser in g.get('series', []):
            for k in ('tx', 'cat'):
                d = ser.get(k, {})
                for pts in [d.get('points', []), *d.get('levels', [])]:
                    result.extend((str(x[1]) for x in pts))
    return result

def main():
    """Hash every approved publisher file before extracting its private evidence and optional metadata inventory."""
    cli = argparse.ArgumentParser()
    cli.add_argument('--catalog', type=Path, required=True)
    cli.add_argument('--originals', type=Path, required=True)
    cli.add_argument('--output', type=Path, required=True)
    config = cli.parse_args()
    out = config.output
    private = out / 'private'
    private.mkdir(parents=True, exist_ok=True, mode=448)
    os.chmod(private, 448)
    safe = out / 'public'
    safe.mkdir(exist_ok=True)
    source_rows = json.loads(config.catalog.read_text())['sources']
    docfreq = collections.Counter()
    docrows = []
    flagrows = []
    image_map = {}
    report = collections.Counter()
    langs = collections.Counter()
    rights = collections.Counter()
    by_source = []
    acquisition = []
    for si, s in enumerate(source_rows):
        fp = config.originals / (s['id'] + '.pptx')
        sha = file_hash(fp)
        assert sha == s['expectedSha256'], s['id']
        with zipfile.ZipFile(fp) as z:
            o = Ooxml(z)
            parts = o.pages()
            assert len(parts) == s['slideCount'], (s['id'], len(parts))
            pages = []
            sf = collections.Counter()
            for i, part in enumerate(parts, 1):
                d = o.slide(part)
                ff = {'body': bool(d['body']), 'title': bool(d['title']), 'notes': bool(d['notes']), 'tables': bool(d['tables']), 'charts': bool(d['charts']), 'chartsWithData': any((c.get('labels') or any((g['series'] for g in c.get('groups', []))) for c in d['charts'])), 'diagrams': bool(d['diagrams']), 'images': bool(d['images'])}
                native = [d['title'], *d['body']]
                native += sum((row for tbl in d['tables'] for row in tbl), [])
                native += sum((chart_text(c) for c in d['charts']), [])
                native += sum((c['labels'] for c in d['diagrams']), [])
                all_body = ' '.join(native)
                speaker = ' '.join(d['notes'])
                ff['nativeWords'] = len(norm_tokens(all_body))
                ff['nativeVisible'] = bool(all_body.strip() or ff['chartsWithData'])
                ff['nativeOrNotes'] = ff['nativeVisible'] or ff['notes']
                ff['imageOnly'] = ff['images'] and (not ff['nativeVisible'])
                ff['noNativeEvidence'] = not ff['nativeOrNotes']
                ff['imageWithShortText'] = ff['images'] and ff['nativeWords'] <= 5
                d['page'] = i
                d['sourceIndex'] = si
                counts = collections.Counter(norm_tokens(all_body + ' ' + speaker))
                counts.update(norm_tokens(d['title'] + ' ' + d['title']))
                flagrows.append({'s': si, 'p': i, 'part': part, 'h': d['hash'], 'f': [k for k, v in ff.items() if isinstance(v, bool) and v]})
                docrows.append(counts)
                docfreq.update(counts.keys())
                for k, v in ff.items():
                    if v and isinstance(v, bool):
                        report[k] += 1
                        sf[k] += 1
                for im in d['images']:
                    sh = im['sha256']
                    record = image_map.setdefault(sh, {'s': si, 'img': im['part'], 'ext': im['ext'], 'refs': [], 'maxArea': 0})
                    record['refs'].append([si, i])
                    record['maxArea'] = max(record['maxArea'], im.get('area', 0))
                pages.append(d)
            path = private / (s['id'] + '.json.gz')
            with gzip.open(path, 'wt', encoding='utf-8', compresslevel=9) as f:
                json.dump({'id': s['id'], 'sha256': sha, 'pages': pages}, f, ensure_ascii=False, separators=(',', ':'))
            os.chmod(path, 384)
            by_source.append({'id': s['id'], 'pages': len(pages), 'fields': dict(sf), 'license': score_rights(s['license'])})
            acquisition.append({k: s[k] for k in ('id', 'title', 'url', 'downloadUrl', 'downloadKind', 'archiveMember', 'expectedSha256', 'slideCount', 'license', 'publisher', 'language')})
            langs[s['language']] += 1
            rights[score_rights(s['license'])] += 1
    jwrite(private / 'images.json', image_map)
    jwrite(safe / 'acquisition.json', acquisition)
    jwrite(safe / 'locators.json', flagrows)
    jwrite(safe / 'coverage.json', {'files': len(source_rows), 'pages': len(flagrows), 'pageFields': report, 'uniqueImages': len(image_map), 'rights': rights, 'languages': langs, 'bySource': by_source})

    def hashword(w):
        return hashlib.sha256(w.encode()).hexdigest()[:12]
    n = len(docrows)
    entries = []
    for row, flags in zip(docrows, flagrows):
        top = sorted(((math.log1p(tf) * math.log((n + 1) / (docfreq[w] + 1)), w) for w, tf in row.items() if 1 < docfreq[w] < 0.42 * n), reverse=True)[:48]
        entries.append([flags['s'], flags['p'], [hashword(w) for _, w in top]])
    jwrite(safe / 'hashed-terms.json', {'version': 1, 'hash': 'sha256/hex-prefix-12', 'pages': entries})
    print(json.dumps({'files': len(source_rows), 'pages': len(flagrows), 'coverage': report, 'rights': rights, 'uniqueImages': len(image_map)}, ensure_ascii=False))
if __name__ == '__main__':
    main()
