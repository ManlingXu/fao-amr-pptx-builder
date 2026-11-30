"""Shared validation for publisher locators carried in evidence records."""
import re
from datetime import date
from urllib.parse import urlsplit


def publication_year(value):
    """Read the source's year without adding precision to a partial date."""
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{3}(?:-[0-9]{2}){0,2}", value):
        raise ValueError("Issued must be a year or ISO date")
    try:
        year, month, day = (value.split("-") + ["01", "01"])[:3]
        return date(int(year), int(month), int(day)).year
    except ValueError as exc:
        raise ValueError("Issued must be a valid calendar date") from exc


def validate_source_uri(uri: str) -> str:
    """Preserve a public HTTP(S) locator and reject credential-bearing variants."""
    if not isinstance(uri, str) or len(uri) > 4096 or any(ch.isspace() or ord(ch) < 32 for ch in uri):
        raise ValueError("Invalid publisher URI")
    link = urlsplit(uri)
    rcgp_book = (
        link.scheme == "https" and link.netloc == "elearning.rcgp.org.uk"
        and link.path == "/mod/book/tool/print/index.php"
        and re.fullmatch(r"id=[0-9]{1,12}", link.query)
    )
    if (link.scheme not in ("http", "https") or not link.hostname
            or link.username is not None or link.password is not None or link.fragment
            or (link.query and not rcgp_book) or "\\" in uri):
        raise ValueError("Provide a credential-free public HTTP(S) publisher URI")
    return uri
