"""Local display labels. Never derive a title from a path, prompt, or account.

Explicit list titles accept Hangul syllables, ASCII letters, digits and plain
spaces. String titles, including the CCC_PUBLIC_TITLES environment value, keep
the Hangul-only policy. The long ASCII run check only reduces accidental
exposure of token-like strings. It does not guarantee that secrets are detected.
"""
import os
import re
import unicodedata

SAFE = re.compile(r'[가-힣](?:[가-힣 ]{0,22}[가-힣])?')
LIST_SAFE = re.compile(r'[가-힣ぁ-ゖァ-ヺー一-鿿A-Za-z0-9 ]{1,24}')
HAS_LETTER = re.compile(r'[가-힣ぁ-ゖァ-ヺー一-鿿A-Za-z]')
LONG_TOKEN = re.compile(r'[A-Za-z0-9]{16,}')
SLOTS = 4


def _defaults(research):
    if research:
        return ['자료 조사', '근거 수집과 비교', '첫 번째 조사', '두 번째 조사']
    return ['개발 세션', '코드 변경과 검증', '첫 번째 작업', '두 번째 작업']


def _clean(raw):
    if not isinstance(raw, str):
        return None
    return unicodedata.normalize('NFC', raw).strip()


def _korean_ok(value):
    return SAFE.fullmatch(value) is not None


def _list_ok(value):
    return (LIST_SAFE.fullmatch(value) is not None
            and HAS_LETTER.search(value) is not None
            and LONG_TOKEN.search(value) is None)


def captions(titles, research=False, parallel=False):
    labels = _defaults(research)
    if isinstance(titles, str):
        entries, check = titles.split('|'), _korean_ok
    elif isinstance(titles, list):
        entries, check = titles, _list_ok
    else:
        entries, check = [], _korean_ok
    if len(entries) > SLOTS:
        entries = []
    for i, raw in enumerate(entries):
        value = _clean(raw)
        if value is not None and check(value):
            labels[i] = value
    if not parallel:
        labels[SLOTS - 1] = ''
    return labels


def valid_brief(value):
    return (isinstance(value, str) and value.strip() == value
            and re.fullmatch(r'[가-힣ぁ-ゖァ-ヺー一-鿿A-Za-z0-9 ]{1,48}', value) is not None
            and HAS_LETTER.search(value) is not None and LONG_TOKEN.search(value) is None)


def public_briefs(assignment):
    # Never infer display content from model instructions or provider responses.
    tasks = assignment.get('source', {}).get('tasks', [])
    return [t.get('brief') if valid_brief(t.get('brief')) else None for t in tasks]


def for_plan(plan):
    if 'titles' in plan:
        supplied = plan.get('titles')
    else:
        supplied = os.getenv('CCC_PUBLIC_TITLES')
    tasks = plan.get('tasks')
    count = len(tasks) if isinstance(tasks, (list, tuple)) else 0
    if 3 <= count <= 8:
        labels = ['개발 세션', '코드 변경과 검증'] + [f'작업 {i+1}' for i in range(count)]
        if isinstance(supplied, list) and len(supplied) == len(labels):
            for i, raw in enumerate(supplied):
                value = _clean(raw)
                if value and _list_ok(value):
                    labels[i] = value
        return labels
    return captions(supplied, plan.get('mode') == 'research', count == 2)
