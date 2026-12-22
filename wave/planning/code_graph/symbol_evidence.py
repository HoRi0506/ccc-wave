"""Position evidence for one symbol, built only from language-server hits."""
import re

from plan import require

MAX_HITS = 100
MAX_SYMBOL = 256
POSITION_BOUND = 2**31


def word_at(row, offset):
    """Return the full word covering a zero-based Python offset in row."""
    word = next((m.group() for m in re.finditer(r'\w+', row)
                 if m.start() <= offset < m.end()), None)
    require(word is not None, 'select a symbol')
    require(len(word) <= MAX_SYMBOL, 'symbol exceeds 256 characters')
    return word


def _start(hit):
    """Return (uri, line, character), or None when the hit is malformed."""
    if not isinstance(hit, dict):
        return None
    uri, span = hit.get('uri'), hit.get('range')
    start = span.get('start') if isinstance(span, dict) else None
    if not isinstance(uri, str) or not uri or not isinstance(start, dict):
        return None
    line, character = start.get('line'), start.get('character')
    # Exact type check: bool is an int subclass and must not pass as a position.
    if any(type(value) is not int or not 0 <= value < POSITION_BOUND
           for value in (line, character)):
        return None
    return uri, line, character


def references(hits, paths):
    """Return one-based UTF-16 references within paths and an incomplete flag."""
    rank = {path: index for index, path in enumerate(paths)}
    incomplete = len(hits) > MAX_HITS
    found = set()
    for hit in hits[:MAX_HITS]:
        # Validate before scoping so a malformed outside hit is still reported.
        start = _start(hit)
        if start is None:
            incomplete = True
        elif start[0] in rank:
            found.add(start)
    ordered = sorted(found, key=lambda item: (rank[item[0]], item[1], item[2]))
    return [dict(path=uri, line=line + 1, column=character + 1)
            for uri, line, character in ordered], incomplete


def build(symbol, origin, hits, paths, limited):
    """Return the additional fields of a graph preview; never dispatchable."""
    refs, incomplete = references(hits, paths)
    return dict(dispatchable=False, symbol=symbol, origin=origin, references=refs,
                evidence_limited=bool(limited or incomplete))
