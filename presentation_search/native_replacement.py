"""Interpret a presenter's explicit single-page replacement, preserving the requested position."""
from dataclasses import dataclass
import re

from .brief_conversation import _number
from .evidence_search import _fold


_NUMBERS = {}
for words in (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(),
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split(),
    "الأولى الثانية الثالثة الرابعة الخامسة السادسة السابعة الثامنة التاسعة العاشرة".split(),
    "واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة عشرة".split(),
    ["الأولى عشرة", "الثانية عشرة", "الثالثة عشرة", "الرابعة عشرة", "الخامسة عشرة", "السادسة عشرة", "السابعة عشرة",
     "الثامنة عشرة", "التاسعة عشرة", "العشرون"],
):
    start = 11 if words[0] == "الأولى عشرة" else 1
    _NUMBERS.update((_fold(word), i) for i, word in enumerate(words, start))

_ENGLISH = re.compile(
    r"(?:(?:please|could you|can you)\s+)?(?:replace|swap|change)\s+(?:(?:only|just|the)\s+)*"
    r"(?:(?P<planned>planned)\s+|output\s+)?(?:(?:slide|page)\s+(?:number\s+)?(?P<number>[\w-]+)"
    r"|(?P<ordinal>[\w-]+)\s+(?:slide|page))\s+(?:with|for|to)\s+(?P<topic>.+)", re.I | re.S)
_CHINESE = re.compile(
    r"(?:请|請)?(?:只|仅|僅)?(?:把|将|將|替换|替換|更换|更換)?\s*(?P<planned>提纲|提綱)?(?:中的)?"
    r"\s*第\s*(?P<number>\d+|[零一二两兩三四五六七八九十]+)\s*(?:[页頁张張]|幅)(?:幻灯片|幻燈片|投影片)?"
    r"\s*[,，]?\s*(?:替换为|替換為|替换成|替換成|换成|換成|换为|換為|改成|改为|改為)\s*(?P<topic>.+)", re.S)
_ARABIC = re.compile(
    r"(?:من فضلك\s+)?(?:استبدل|استبدال|بدّل|بدل)\s+(?:فقط\s+)?(?:الشريحة|شريحة|الصفحة)\s+(?:رقم\s+)?"
    r"(?P<number>\d+|[^\W\d_]+(?:\s+عشرة)?)\s+ب(?P<topic>.+)", re.S)
_KEEP = re.compile(r"(?:[.,;:!?،，。；]\s*|\s+(?:and|و)\s*|\s+و)(?:please\s+)?"
                   r"(?:keep|retain|leave|preserve|do not change|其他|其余|其餘|其餘|保留其他|保持其他|"
                   r"أبق|ابق|اترك|احتفظ|حافظ)", re.I)
_SAME = re.compile(
    r"\b(?:(?:from|within|in|of|using)\s+(?:the\s+)?)?(?:same|current)\s+(?:reporting\s+)?"
    r"(?:edition|source|report|presentation|initiative|project|programme|program)\b|"
    r"(?:同一|相同)(?:(?:报告|報告)?版本|项目|項目|倡议|倡議)(?:中|内|內)?|"
    r"(?:من|في)\s+(?:(?:الإصدار|الاصدار|التقرير|المصدر|المشروع|البرنامج)\s+(?:نفسه|ذاته)|"
    r"المبادرة\s+(?:نفسها|ذاتها))", re.I)
_SCAFFOLD = re.compile(r"^\s*(?:(?:another|a different|an?|one)\s+)?(?:(?:original|source|editable)\s+)*"
                       r"(?:slides?|pages?|original)\b\s*(?:(?:on|about|covering|showing|illustrating)\s+)?|"
                       r"^\s*(?:有关|有關|关于|關於)|(?:的)?(?:另一[张張个個]|一[张張个個])?(?:原始|原版)?(?:幻灯片|幻燈片|投影片|[页頁])\s*$|"
                       r"^\s*شريحة\s+(?:(?:أصلية|اصلية|أخرى|اخرى|بديلة)\s+)*(?:(?:عن|حول)\s+)?", re.I)


@dataclass(frozen=True)
class PointReplacement:
    position: int
    planned: bool
    query: str
    same_edition: bool
    language: str


def parse_replacement(text):
    for language, pattern in (("en", _ENGLISH), ("zh", _CHINESE), ("ar", _ARABIC)):
        match = pattern.fullmatch(text.strip())
        if not match:
            continue
        parts = match.groupdict()
        token = parts.get("number") or parts.get("ordinal")
        numeral = re.fullmatch(r"(\d+)(?:st|nd|rd|th)?", token, re.I)
        if numeral:
            position = int(numeral[1])
        elif language == "zh":
            position = _number(token.replace("兩","两"))
        else:
            position = _NUMBERS.get(_fold(token))
        if position is None:
            return None
        query = _KEEP.split(parts["topic"], maxsplit=1)[0].strip(" .!。；,，")
        same = bool(_SAME.search(query))
        query = _SCAFFOLD.sub("", _SAME.sub("", query)).strip(" .!。；,，")
        return PointReplacement(position, bool(parts.get("planned")), query, same, language)
    return None
