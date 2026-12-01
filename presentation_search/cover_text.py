"""Fit editable cover text before rendering; PowerPoint still performs native word wrapping."""
import math
import re
import unicodedata


def _advance(char):
    if unicodedata.combining(char):
        return 0
    if unicodedata.east_asian_width(char) in {"W", "F"}:
        return 1.05
    if char.isspace() or char in "ijlI.,:;'|!":
        return .34
    if char in "MWmw@%":
        return .94
    if unicodedata.bidirectional(char) in {"AL","R"}:
        return .8
    return .72 if char.isupper() else .60


def cover_font_size(text, width, height, preferred):
    """Use conservative em widths and line heights across Office font substitutions."""
    lines = []
    for paragraph in text.split("\n"):
        words = []
        for word in re.findall(r"\S+", paragraph):
            # CJK can wrap at character boundaries in a run containing no spaces.
            if all(unicodedata.east_asian_width(c) in {"W","F"} for c in word):
                words.extend((_advance(c),0) for c in word)
            else:
                words.append((sum(map(_advance,word)),.34))
        lines.append(words)
    usable_width = max(1, width/12700-15)
    usable_height = max(1, height/12700-8)
    largest = max(1, min(round(preferred), int(usable_height / 1.35), 4000))
    for size in range(largest, 0, -1):
        capacity = usable_width / size
        rows = 0
        for words in lines:
            used = 0.
            rows += 1
            for length, space in words:
                if used and used+space+length > capacity:
                    rows += 1
                    used = 0.
                if length > capacity:
                    wrapped = math.ceil(length/capacity)
                    rows += wrapped-1
                    used = length-(wrapped-1)*capacity
                else:
                    used += length + (space if used else 0)
        if rows*size*1.35 <= usable_height:
            return size
    return 1
