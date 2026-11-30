#!/usr/bin/env python3
"""Create a static, source-linked AMR slide library from the approved public catalog."""
import argparse
import json
import re
import shutil
from collections import defaultdict
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

HERE = Path(__file__).resolve().parent


def h(value):
    return escape(str(value or ""), quote=True)


def external(value):
    parsed = urlsplit(value or "")
    return h(value) if parsed.scheme in ("http", "https") and parsed.netloc else ""


def source_path(s):
    return "/sources/" + quote(s["id"], safe="-_.") + "/"


def number(value):
    return format(int(value or 0), ",")


def tags(value):
    return ", ".join(value) if isinstance(value, list) else value or ""


def checked(p):
    return bool(p.get("evidenceId") and p.get("summary"))


def page_path(source, page):
    return source_path(source) + "#slide-" + str(page["page"])


def lang(code):
    return {"en": "English", "zh": "Chinese", "de": "German", "fr": "French", "it": "Italian", "es": "Spanish", "pt": "Portuguese", "lv":"Latvian","sv":"Swedish","da":"Danish","nl":"Dutch","pl":"Polish","ro":"Romanian","hu":"Hungarian","el":"Greek","sk":"Slovak","fi":"Finnish","cs":"Czech","sl":"Slovenian","et":"Estonian","lt":"Lithuanian","bg":"Bulgarian","hr":"Croatian","ru":"Russian","ar":"Arabic","ja":"Japanese"}.get(code,code or "")


def shell(title, description, body, path, origin, studio_origin, active="", script=False, noindex=False):
    if path == "/": path = "/library/"
    nav = [("Checked summaries", "/evidence/", "evidence"), ("Export checked slides", "/build/", "build"), ("Coverage", "/coverage/", "coverage"), ("Open PPT Builder", studio_origin + "/", "studio")]
    links = "".join(f'<a href="{h(url)}"' + (' aria-current="page"' if name==active else '') + f'>{text}</a>' for text,url,name in nav)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#fbfaf6"><meta name="description" content="{h(description)}">{'<meta name="robots" content="noindex">' if noindex else ''}<link rel="canonical" href="{h(origin+path)}"><meta property="og:title" content="{h(title)}"><meta property="og:description" content="{h(description)}"><meta property="og:type" content="website"><title>{h(title)} · AMR Slide Library</title><link rel="stylesheet" href="/assets/library.css">{'<script src="/assets/library.js" defer></script>' if script else ''}</head><body><a class="skip" href="#main">Skip to content</a><header class="site-head"><div class="limit"><a class="brand" href="/"><span aria-hidden="true" class="logo"></span>AMR Slide Library</a><nav aria-label="Main" class="main-nav">{links}</nav></div></header><main class="limit" id="main">{body}</main><footer class="footer"><div class="limit"><p>AMR Slide Library · Public source catalogue</p><nav aria-label="More resources"><a href="/coverage/">Coverage and sources</a><a href="/openapi.json">API specification</a><a href="/sitemap.xml">Sitemap</a></nav></div></footer></body></html>'''


def crumb(last):
    return f'<nav aria-label="Breadcrumb" class="crumb"><a href="/">PPT Builder</a><span class="crumb-sep" aria-hidden="true">/</span><span>{h(last)}</span></nav>'


def stat(value,label):
    return f'<div class="stat"><strong>{number(value)}</strong><small>{h(label)}</small></div>'


def intro(label,title,subtitle):
    return f'<div class="intro"><span class="eyebrow">{h(label)}</span><h1>{h(title)}</h1><p>{h(subtitle)}</p></div>'


def filters(sources):
    options = sorted({s["topic"].strip() for s in sources if isinstance(s.get("topic"),str) and s["topic"].strip()},key=str.casefold)
    return '<form id="browse-filters" class="filters" hidden><label>Search catalogue<input name="q" type="search" placeholder="Search titles, subjects, countries…" autocomplete="off"></label><label>Topic<select name="topic"><option value="">All topics</option>'+"".join(f'<option value="{h(x)}">{h(x)}</option>' for x in options)+'</select></label><label>Coverage<select name="coverage"><option value="">All records</option><option value="evidence">With checked evidence</option><option value="index">Original pages indexed</option><option value="excluded">Excluded from index</option></select></label><button type="button" data-clear>Clear filters</button></form>'


def index_page(sources, by_page, counts, feature_source, feature_page):
    feature=""
    if feature_page:
        feature=f'''<article class="feature"><div class="feature-top"><span class="small-label">Featured evidence</span><span class="page-tab">Original slide {feature_page["page"]}</span></div><h2>{h(feature_page["title"])}</h2><p>{h(feature_page["summary"])}</p><a href="{page_path(feature_source,feature_page)}">Read source record →</a></article>'''
    stats=stat(counts["verifiedSources"],"verified PPTs")+stat(counts.get("describedPages"),"original pages described")+stat(counts["checkedEvidencePages"],"previously checked summaries")
    rows=[]
    for s in sources:
        count=sum(checked(p) for p in by_page[s["id"]])
        coverage="excluded" if s["status"]=="excluded" else "evidence" if count else "index"
        evidence=(f'<span class="evidence-tag">{count} checked '+("summary" if count==1 else "summaries")+'</span>') if count else ('Excluded from index' if coverage=="excluded" else 'Slide descriptions available' if s.get('overview') else 'Original pages indexed')
        if s.get("overview"):
            page_count = len(by_page[s["id"]])
            evidence = f'{page_count} slides described' + (f'<small>{count} separately checked</small>' if count else '')
        summary=" · ".join(x for x in [s.get("publisher"),s.get("country"),lang(s.get("language")),s.get("issued")] if x)
        overview = f'<p class="catalogue-overview">{h(s["overview"])}</p>' if s.get("overview") else ''
        rows.append(f'''<article class="source-row" data-source-id="{h(s["id"])}" data-topic="{h(s.get("topic","").strip())}" data-coverage="{coverage}"><div class="source-main"><h3><a href="{source_path(s)}">{h(s["title"])}</a></h3><p class="sub">{h(summary)}</p>{overview}</div><div class="info-cell topic">{h(s.get("topic"))}</div><div class="info-cell">{evidence}</div></article>''')
    return f'''<div class="hero"><div><span class="eyebrow">Antimicrobial resistance</span><h1>AMR slide library</h1><p class="lead">Explore teaching and research presentations on antimicrobial resistance. Live GPT searches across the verified PPTs. Read a presentation overview, find the original slide you need and follow its publisher link.</p><div class="stats-strip">{stats}</div></div>{feature}</div><section aria-labelledby="catalogue-title" class="directory" id="catalogue"><div class="directory-head"><h2 id="catalogue-title">Source catalogue</h2><p class="count" id="result-count" aria-live="polite">{number(len(sources))} sources</p></div>{filters(sources)}<div class="results">{"".join(rows)}</div><p id="no-results" hidden class="empty">No sources match these filters. Try a broader term or clear the filters.</p></section>'''


def evidence_record(s,p,in_index=False):
    link=page_path(s,p)
    title=f'<a href="{link}">{h(p["title"])}</a>' if in_index else h(p["title"])
    short=" · ".join(x for x in [s.get("publisher"),s.get("issued"),"original slide "+str(p["page"])] if x)
    zh=("")
    if not in_index and p.get("summaryZh"):
        zh=f'<details><summary>中文摘要 · Chinese summary</summary><p lang="zh">{h(p.get("titleZh"))} · {h(p["summaryZh"])}</p></details>'
    ident='' if in_index else ' id="slide-'+str(p["page"])+'"'
    citation=(f'<a href="{link}">{h(s["title"])}</a> · {h(short)}' if in_index else
              (f'<a href="{external(s["url"])}" rel="external">Publisher record ↗</a> · ' if external(s.get("url")) else '')+h(short))
    return f'<article class="evidence-record"{ident}><span class="small-label">Original slide {p["page"]}</span><h3>{title}</h3><p>{h(p["summary"])}</p><div class="citation">{citation}</div>{zh}</article>'


PAGE_ROLES = {
    "visual": "See original figure", "section": "Section or agenda", "cover": "Opening",
    "closing": "Closing or credits", "references": "References", "activity": "Learning activity",
}


def slide_row(p):
    page = p["page"]
    note = p.get("readingNote") or {}
    heading = translation = label = ""
    if checked(p):
        label = "Checked summary"
        heading = f'<strong>{h(p["title"])}</strong>'
        description = p["summary"]
        if p.get("summaryZh"):
            translation = (f'<details><summary>中文摘要 · Chinese summary</summary>'
                           f'<p lang="zh">{h(p["summaryZh"])}</p></details>')
    elif note:
        label = PAGE_ROLES.get(note["kind"], "")
        description = note["text"]
    else:
        label = "Original page"
        description = p.get("title") if p.get("titleKind") != "locator" else "See this page in the original PPT."
    role = f'<small class="slide-role">{h(label)}</small>' if label else ""
    figure = p.get("publisherFigure")
    artwork = (f'<p><a href="{h(figure["path"])}">View original {h(figure["kind"])}</a>'
               f' · {h(figure["credit"])} · <a href="{h(figure["licenseUrl"])}">Reuse terms</a></p>') if figure else ""
    return (f'<li class="reading-slide" id="slide-{page}">'
            f'<a class="page-number" href="#slide-{page}" aria-label="Original slide {page}">p. {page}</a>'
            f'<div>{role}{heading}<p>{h(description)}</p>{artwork}{translation}</div></li>')


def source_page(s,pages):
    status=s.get("status")
    notes=s.get("availabilityNote")
    read_url=external(s.get("url")); doc_url=external(s.get("downloadUrl"))
    actions=(f'<a class="primary-link" rel="external" href="{read_url}">Publisher record ↗</a>' if read_url else '')
    if doc_url and doc_url!=read_url and status!="excluded":
        actions+=f'<a class="soft-link" rel="external" href="{doc_url}">Original file ↗</a>'
    pairs=[("Publisher",s.get("publisher")),("Date issued",s.get("issued")),("Country or area",s.get("country")),("Language",lang(s.get("language"))),("Sector",s.get("sector")),("Topic",s.get("topic")),("Original slide count",str(s["slideCount"]) if status=="verified" and s.get("slideCount") else ''),("Reuse terms",s.get("license"))]
    meta=''.join(f'<dt>{h(k)}</dt><dd>{h(v)}</dd>' for k,v in pairs if v)
    overview = s.get("overview")
    deck_section = ""
    if overview:
        deck_section = f'<section><h2>Presentation overview</h2><p class="deck-overview">{h(overview)}</p></section>'
    elif status == "excluded":
        deck_section = '<p>This source has no verified original presentation available for a summary.</p>'
    index_section = ""
    if pages:
        entries = "".join(slide_row(p) for p in pages)
        index_section = (f'<section><h2>Slide by slide</h2>'
                         f'<p class="note">Pages follow the original PPT. AI-assisted descriptions help you choose material. '
                         f'Previously checked summaries are marked. Open the original to inspect figures.</p>'
                         f'<ol class="reading-list">{entries}</ol></section>')
    meta_note=f'<p>{h(notes)}</p>' if notes else ""
    return f'''{crumb("Source record")}<header class="article-header"><span class="eyebrow">Source record</span><h1>{h(s["title"])}</h1><p class="lead">{h(" · ".join([x for x in [s.get("publisher"),s.get("issued")] if x]))}</p></header><div class="record-grid"><div class="content">{deck_section}{index_section}</div><aside class="side-block"><h2>Source details</h2><dl>{meta}</dl>{actions}{meta_note}</aside></div>'''


def coverage_page(counts,verified,sources):
    labels=[("Catalogue records","catalogSources"),("Verified presentations","verifiedSources"),("Verified original slides","verifiedSlides"),("Presentation overviews","presentationOverviews"),("Original pages with a reading note or slide description","describedPages"),("Original pages indexed for Live GPT","liveIndexedOriginalPages"),("Pages with substantive evidence at import","substantiveOriginalPages"),("Original charts and tables available in PPT exports","reusablePublisherFigures"),("Presentations with reusable original artwork","publisherFigureSources"),("Previously checked summaries","checkedEvidencePages"),("Excluded source records","excludedSources")]
    rows="".join(f'<tr><th scope="row">{h(label)}</th><td>{number(counts.get(key))}</td></tr>' for label,key in labels)
    excluded=[s for s in sources if s.get("status")=="excluded"]
    ex='<ul>'+''.join(f'<li><a href="{source_path(s)}">{h(s["title"])}</a></li>' for s in excluded)+'</ul>' if excluded else '<p>No excluded source records.</p>'
    return f'''{crumb("Coverage")}{intro("Collection notes","Coverage and attribution","Use the presentation overview to find a suitable deck and its slide descriptions to choose specific pages.")}<div class="record-grid"><div class="content"><section><h2>Collection coverage</h2><table class="coverage-table"><thead><tr><th scope="col">Measure</th><th scope="col">Count</th></tr></thead><tbody>{rows}</tbody></table></section><section><h2>Excluded records</h2>{ex}</section></div><aside class="side-block"><h2>Reading the catalogue</h2><p>Verified presentations have an available source record and a verified slide count. AI-assisted descriptions identify the content or purpose of a slide. A checked summary has a separate source review.</p><p>Publisher links lead to the original materials. Reuse is governed by each source’s terms.</p>{('<p>Verification record: '+h(verified)+'</p>') if verified else ''}<a class="detail-link" href="/api/v1/coverage">Machine-readable coverage →</a></aside></div>'''


def build_page(evidence,origin,translations):
    options=[]; ids=sorted(p["evidenceId"] for s,p in evidence)
    for s,p in evidence:
        options.append(f'<label class="pick"><input type="checkbox" value="{h(p["evidenceId"])}"><span><strong>{h(p["title"])}</strong><small>{h(s["title"])} · original slide {p["page"]}</small></span></label>')
    card_map=[{"id":p["evidenceId"],"title":p["title"],"summary":p["summary"],"titleZh":p.get("titleZh",""),"summaryZh":p.get("summaryZh",""),"sourceTitle":s["title"],"url":s.get("url") or s.get("downloadUrl"),"page":p["page"],"recordUrl":origin+page_path(s,p),"translations":translations.get(p["evidenceId"],{})} for s,p in evidence]
    lang_options="".join(f'<option value="{code}">{h(label)}</option>' for code,label in [('fr','Français'),('es','Español'),('ar','العربية')] if card_map and all(c['translations'].get(code,{}).get('summary') and c['translations'].get(code,{}).get('title') for c in card_map))
    inline_cards=json.dumps(card_map,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    search_panel='''<details open class="question-panel" id="question-panel" hidden><summary>Find slides for my question</summary><p>Search the checked evidence in your own words. Matches include the full source summary and original slide number.</p><form id="question-form"><label class="compact-label">Your question<textarea id="source-question" maxlength="500" rows="2" placeholder="Which channels reached farmers in Zambia?" required></textarea></label><div class="question-tools"><label>Evidence language<select id="question-language"><option value="auto">Match my question</option><option value="en">English</option><option value="zh">中文</option><option value="fr">Français</option><option value="es">Español</option><option value="ar">العربية</option></select></label><button type="button" class="soft-link" id="sample-question">Example question</button><button class="primary-link" type="submit">Find source slides</button></div></form><p id="question-status" role="status"></p><div id="question-results"></div></details>'''
    samples=[]
    for n in (2,4):
        if len(ids)>=n:
            url='/api/v1/deck.pptx?'+urlencode({'ids':','.join(ids[:n]),'theme':'teal','locale':'en'})
            samples.append(f'<a class="soft-link" href="{h(url)}">Download {n}-slide example</a>')
    return f'''{crumb("Build a deck")}{intro("Public PowerPoint export","Build a presentation","Select up to 20 checked summaries, arrange the slides, and download an editable PowerPoint with original slide citations.")}{search_panel}<div class="record-grid"><section class="content"><h2>Choose evidence</h2><div id="picker" hidden><label class="compact-label">Search evidence<input id="pick-search" type="search" placeholder="Search slide titles or sources"></label><div class="picklist">{"".join(options)}</div></div><noscript><p>Enable JavaScript to select slides, or download an example.</p></noscript></section><aside class="side-block deck-settings"><h2>Your presentation</h2><div id="deck-controls" hidden><p id="selection-count" aria-live="polite">0 slides selected</p><ol id="selected-evidence" aria-label="Slide order"></ol><div class="deck-fields"><label>Theme<select id="deck-theme"><option value="teal">Teal</option><option value="slate">Slate</option><option value="sand">Sand</option></select></label><label>Language<select id="deck-locale"><option value="en">English</option><option value="zh">中文</option>{lang_options}<option value="source">Source evidence</option><option value="custom">Other language…</option></select></label></div><div id="translation-panel" hidden><label class="compact-label">Language or BCP 47 code<input id="target-locale" list="locale-options" placeholder="e.g. French or fr-CA"></label><datalist id="locale-options"><option>French</option><option>Spanish</option><option>Arabic</option><option>Portuguese</option><option>Russian</option><option>Italian</option><option>Swahili</option></datalist><p>Provide a translated title and summary for every selected slide. Source references stay attached.</p><div id="translation-fields"></div><label class="toggle"><input type="checkbox" id="translations-reviewed">Mark these translations as reviewed (optional).</label></div><details class="template-settings"><summary>Use my PowerPoint template</summary><p>Choose a three-slide .pptx with a cover, content exemplar and closing. The file stays in this browser tab.</p><label class="compact-label">Template file (.pptx)<input type="file" id="custom-template" accept=".pptx"></label><button id="clear-template" class="soft-link" type="button" hidden>Remove template</button><div id="template-options" hidden><label class="toggle"><input type="checkbox" id="include-cover" checked>Include cover</label><label class="compact-label">Presentation title<input id="custom-title" placeholder="Use first selected title" maxlength="140"></label><label class="toggle"><input type="checkbox" id="include-closing" checked>Include closing</label><label class="compact-label">Closing text<input id="closing-title" placeholder="Thank you" maxlength="80"></label></div></details><button class="primary-link" id="create-deck" disabled>Prepare PowerPoint</button><div id="export-result" aria-live="polite"></div></div><div class="examples"><h3>Example decks</h3>{"".join(samples)}</div></aside></div><script type="application/json" id="public-evidence">{inline_cards}</script><script src="/assets/build.js" defer></script><script src="/assets/question.js" defer></script>'''


def generate(data_path,out,origin,studio_origin):
    data=json.loads(data_path.read_text(encoding='utf-8-sig'))
    if data.get('schemaVersion')!=1: raise ValueError("Expected public-corpus schema version 1")
    if urlsplit(origin).scheme not in ('http','https') or not urlsplit(origin).netloc:raise ValueError("Supply an absolute origin")
    origin=origin.rstrip('/')
    sources=sorted(data['sources'],key=lambda s:s['title'].casefold())
    ids={s['id'] for s in sources}
    if len(ids)!=len(sources) or not all(re.fullmatch(r'[A-Za-z0-9_.-]+',i) and i not in ('.','..') for i in ids):
        raise ValueError("Unsafe or duplicate source ID")
    by_page=defaultdict(list);by_id={s['id']:s for s in sources};seen=set()
    for p in data['pages']:
        key=(p['sourceId'],p['page'])
        if key in seen or key[0] not in ids or type(key[1]) is not int or key[1]<1:raise ValueError('Invalid source page '+str(key))
        seen.add(key);by_page[key[0]].append(p)
    for group in by_page.values():group.sort(key=lambda p:p['page'])
    evidence=[(s,p) for s in sources for p in by_page[s['id']] if checked(p)]
    # Feature one readable, specific evidence record from the collection.
    featured=next(((s,p) for s,p in evidence if 'zambia' in str(s.get('country','')).lower() and 'outreach' in (p['title']+' '+p['summary']).lower()),evidence[0] if evidence else (None,None))
    counts=data['coverage'];urls=[]
    def save(path,html):
        relative=path.strip('/')
        dst=out/relative/'index.html' if path.endswith('/') else out/relative
        dst.parent.mkdir(parents=True,exist_ok=True);dst.write_text(html,encoding='utf-8')
    def page(path,title,desc,body,active='',script=False,noindex=False):
        save(path,shell(title,desc,body,path,origin,studio_origin,active,script,noindex))
        if not noindex:urls.append("/library/" if path=="/" else path)
    page('/','Public AMR teaching and research presentations','Browse AMR presentation overviews, original slide descriptions and publisher sources.',index_page(sources,by_page,counts,*featured),'sources',True)
    page('/evidence/','Checked slide evidence','Read source-attributed summaries linked to the original slides in the public AMR catalogue.',crumb('Checked evidence')+intro('Slide-level evidence','Checked summaries',f'{number(len(evidence))} evidence summaries linked to their presentations and original slide numbers.')+'<div class="evidence-grid">'+''.join(evidence_record(s,p,True) for s,p in evidence)+'</div>','evidence')
    page('/coverage/','Coverage and attribution','Source verification, catalogue coverage and the scope of page-level evidence.',coverage_page(counts,data.get('verifiedAt'),sources),'coverage')
    page('/build/','Build a cited PowerPoint','Select checked public summaries, choose an order and theme, and download an editable PowerPoint.',build_page(evidence,origin,data.get("translations",{})),'build')
    for s in sources:
        desc=s.get('overview') or ('Source record for '+s['title']+'.')
        page(source_path(s),s['title'],desc,source_page(s,by_page[s['id']]),'sources')
    page('/404.html','Page unavailable','Return to the source catalogue.',intro('Page unavailable','Page not found','Use the source catalogue to find the material you need.')+'<p><a class="primary-link" href="/">Browse the library</a></p><br>',noindex=True)
    assets=out/'assets';assets.mkdir(exist_ok=True)
    for file in ('library.css','library.js','build.js','template-export.js','question.js'):shutil.copyfile(HERE/file,assets/file)
    for filename in ('jszip.min.js','JSZip-LICENSE.txt'):shutil.copyfile(HERE/'vendor'/filename,assets/filename)
    search=[{'id':s['id'],'text':' '.join(filter(None,[s['title'],s.get('overview'),s.get('topic'),s.get('country'),s.get('publisher'),s.get('sector'),s.get('issued'),s.get('language'),lang(s.get('language')),*[p.get('summary') or p.get('readingNote',{}).get('text','') for p in by_page[s['id']]]]))} for s in sources]
    (assets/'search.json').write_text(json.dumps(search,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    save('/sitemap.xml','<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join('<url><loc>'+h(origin+u)+'</loc></url>' for u in urls)+'</urlset>\n')
    save('/robots.txt','User-agent: *\nAllow: /\nSitemap: '+origin+'/sitemap.xml\n')
    print(f'{len(urls)} indexable pages · {len(sources)} sources · {len(seen)} locators · {len(evidence)} checked summaries')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',type=Path,required=True);parser.add_argument('--out',type=Path,required=True);parser.add_argument('--origin',required=True)
    parser.add_argument('--studio-origin',required=True)
    a=parser.parse_args();generate(a.data,a.out,a.origin,a.studio_origin)
