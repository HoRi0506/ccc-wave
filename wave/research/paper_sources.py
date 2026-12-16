# source conversion
"""Pure conversion of decoded Crossref JSON records into source dicts."""

import re
from datetime import date

_DOI_RE = re.compile(r"10[.][0-9]{4,9}/[A-Za-z0-9_().;-]{1,180}", re.ASCII)
_MAX_TEXT = 600
_LIMIT = 3


def _valid_doi(value):
    if not isinstance(value, str) or _DOI_RE.fullmatch(value) is None:
        return None
    suffix = value.split("/", 1)[1]
    if suffix in (".", ".."):
        return None
    return value


def _clean_text(value):
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or len(text) > _MAX_TEXT or not text.isprintable():
        return None
    return text


def _title(record):
    titles = record.get("title")
    if not isinstance(titles, list) or not titles:
        return None
    return _clean_text(titles[0])


def _is_int(value):
    return type(value) is int


def _published(record, checked_date):
    """Return (year, iso_or_None) or None when invalid."""
    published = record.get("published")
    if not isinstance(published, dict):
        return None
    parts_list = published.get("date-parts")
    if not isinstance(parts_list, list) or not parts_list:
        return None
    parts = parts_list[0]
    if not isinstance(parts, list) or not 1 <= len(parts) <= 3:
        return None
    if not all(_is_int(p) for p in parts):
        return None
    year = parts[0]
    month = parts[1] if len(parts) > 1 else 1
    day = parts[2] if len(parts) > 2 else 1
    try:
        filled = date(year, month, day)
    except (ValueError, OverflowError):
        return None
    if filled > checked_date:
        return None
    iso = filled.isoformat() if len(parts) == 3 else None
    return year, iso


def _convert(record, checked, checked_date):
    if not isinstance(record, dict):
        return None
    doi = _valid_doi(record.get("DOI"))
    if doi is None:
        return None
    title = _title(record)
    if title is None:
        return None
    publisher = _clean_text(record.get("publisher"))
    if publisher is None:
        return None
    pub = _published(record, checked_date)
    if pub is None:
        return None
    year, iso = pub
    return doi, {
        "url": "https://doi.org/" + doi,
        "locator": "Crossref metadata",
        "checked": checked,
        "published": iso,
        "excerpt": "Title: %s | Publisher: %s | Year: %d" % (title, publisher, year),
    }


def papers(items, checked):
    """Return up to 3 distinct valid Crossref records, preserving order."""
    if not isinstance(items, list):
        return []
    checked_date = date.fromisoformat(checked)
    seen = set()
    result = []
    for record in items:
        converted = _convert(record, checked, checked_date)
        if converted is None:
            continue
        doi, entry = converted
        key = doi.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(entry)
        if len(result) >= _LIMIT:
            break
    return result
