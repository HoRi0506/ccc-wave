# Markdown source excerpts
"""Pure helpers that extract short line-based excerpts around a phrase."""

from typing import List, Tuple

MAX_RESULTS = 2
MAX_TEXT_LENGTH = 900


def _normalize(s: str) -> str:
    return ' '.join(s.split())


def excerpts(body: str, phrase: str) -> List[Tuple[int, int, str]]:
    """Return up to two nonoverlapping (first_line, last_line, text) excerpts.

    Lines are split only on LF and numbered from 1. Each line and the phrase
    are whitespace-normalized. A line matches when the casefolded phrase is a
    literal substring of the casefolded line. Each excerpt spans the matching
    line plus one neighbor on each side when available.
    """
    needle = _normalize(phrase).casefold()
    if not needle:
        return []
    lines = [_normalize(line) for line in body.split('\n')]
    last_index = len(lines) - 1
    results: List[Tuple[int, int, str]] = []
    prev_last = -1
    for index, line in enumerate(lines):
        if len(results) >= MAX_RESULTS:
            break
        if needle not in line.casefold():
            continue
        first = max(0, index - 1)
        last = min(last_index, index + 1)
        if first <= prev_last:
            continue
        text = ' '.join(part for part in lines[first:last + 1] if part)
        if not text.isprintable() or len(text) > MAX_TEXT_LENGTH:
            continue
        results.append((first + 1, last + 1, text))
        prev_last = last
    return results
