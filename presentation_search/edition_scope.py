"""Resolve explicit source-use directives against exact, trusted catalogue titles."""
from collections import defaultdict
import re
import unicodedata

from .evidence_search import _fold


_USE = re.compile(
    r"\b(?:use|using|based on|(?:originals?|slides?|pages?|material|evidence) from)\b"
    r"|(?:使用|采用|採用|只用|仅用|僅用|选用|選用)"
    r"|\b(?:استخدم|باستخدام|اعتمد على|اقتصر على|الشرايح (?:الاصلية )?من)\b")
_NEGATION = re.compile(r"(?:\b(?:not|never|avoid|without|don't)|不|不要|避免|别|別|لا|تجنب)\s*"
                       r"(?:(?:use|using|the|only|original|تستخدم|الشرايح|الاصلية)\s+)*$")
_QUALIFIER = re.compile(
    r"^(?:only|solely|exclusively|the|original|slides?|pages?|from|presentation|deck|report|source|titled|named|called"
    r"|فقط|حصرا|الشرايح|الاصلية|من|العرض|التقرير|تقرير|بعنوان)\b[\s:：]*")
_EXPLICIT_SOURCE = re.compile(r"\b(?:only|solely|exclusively|originals?|slides?|presentation|deck|report|source"
                              r"|فقط|حصرا|تقرير|التقرير|الشرايح)\b|(?:只使用|仅使用|僅使用|只用|仅用|僅用)")
_BROADER = re.compile(
    r"\b(?:alongside|with|and|from|include|use|consult) (?:other|additional|multiple|various) "
    r"(?:public )?(?:sources|presentations|editions|decks)"
    r"|(?:使用|结合|結合|和|与|與)(?:其他|多个|多個)(?:公共)?(?:来源|來源|資料|资料|演示)"
    r"|(?:استخدم |مع |و)(?:مصادر|عروض) (?:اخرى|متعددة)")
_SEPARATOR = re.compile(r"^\s*(?:,?\s+and\s+|、|以及|和|与|與|\s+و\s*)")
_END = re.compile(r"^\s*(?:$|[.,;:!?。！？；،؛؟]|的|为|為|制作|製作|\b(?:only|for|to|as|فقط)\b|لل)")
_QUOTES = {'"':'"', "'":"'", "“":"”", "‘":"’", "«":"»", "《":"》"}
_DASHES = str.maketrans("‐‑‒–—", "-----")
# This cannot be a catalogue ID. An ambiguous explicit choice must yield an empty search.
_UNRESOLVED = "!unresolved-source-title"


_YEAR = r"(?:19|20)[0-9]{2}"
_VARSS = r"(?:UK[\s‐‑–—-]*)?VARSS"
_YEAR_QUOTES = "'’‘“”«»\""
_REPORT_YEAR = re.compile(
    rf"\b{_VARSS}[\s‐‑–—-]*(?:(?:report|edition)(?:\s+for)?|تقرير|لعام|عام)?\s*"
    rf"[{_YEAR_QUOTES}]?(?P<after>{_YEAR})\b|\b(?P<before>{_YEAR})\s+{_VARSS}\b", re.I)
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def varss_report_years(brief):
    """Yield each explicit edition year and its digit span in the original brief."""
    for match in _REPORT_YEAR.finditer(brief.translate(_AR_DIGITS)):
        yield match.group(match.lastgroup), match.span(match.lastgroup)


def _normalized(text):
    return " ".join(_fold(unicodedata.normalize("NFKC", text)).translate(_DASHES).split())


def title_key(text):
    return " ".join(re.findall(r"[^\W_]+", _fold(text), re.UNICODE))


def _read_title(text, titles):
    if text[:1] in _QUOTES:
        end = text.find(_QUOTES[text[0]], 1)
        if end > 0:
            title = text[1:end].strip()
            options = titles.get(title)
            if not options:
                # Preserve all words and edition numbers when a presenter uses
                # commas or dashes in place of the catalogue's punctuation.
                key = title_key(title)
                options = {sid for t, ids in titles.items() if key and title_key(t) == key for sid in ids}
            return options, text[end+1:]
        return None, text
    for title in titles:  # Longest first when editions share a title prefix.
        if text.startswith(title):
            rest = text[len(title):]
            if _END.match(rest) or _SEPARATOR.match(rest):
                return titles[title], rest
    return None, text


def explicit_title_scope(brief, sources):
    text = _normalized(brief)
    if not _USE.search(text) or any(not _NEGATION.search(text[:m.start()]) for m in _BROADER.finditer(text)):
        return set()
    editions = defaultdict(set)
    for sid, source in sources.items():
        title = _normalized(source.get("title") or "")
        if title:
            editions[title].add(sid)
    titles = dict(sorted(editions.items(), key=lambda row: -len(row[0])))
    scope = set()
    for cue in _USE.finditer(text):
        if _NEGATION.search(text[:cue.start()]):
            continue
        tail = text[cue.end():].lstrip()
        # A leading article or document label can also belong to the title.
        subject = tail
        options, rest = _read_title(subject, titles)
        while not options and (qualifier := _QUALIFIER.match(subject)):
            subject = subject[qualifier.end():].lstrip()
            options, rest = _read_title(subject, titles)
        if not options:
            clause = re.split(r"[.!?。！？؟]", text[:cue.end()])[-1]
            cue_words = clause + " " + tail[:len(tail) - len(subject)]
            if subject[:1] in _QUOTES and rest != subject and _EXPLICIT_SOURCE.search(cue_words):
                scope.add(_UNRESOLVED)
            continue
        found = set()
        while options:
            found.update(options if len(options) == 1 else {_UNRESOLVED})
            join = _SEPARATOR.match(rest)
            if not join:
                if _END.match(rest):
                    scope.update(found)
                break
            options, rest = _read_title(rest[join.end():].lstrip(), titles)
    return scope
