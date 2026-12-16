"""Read public evidence from fixed catalogs without following model-supplied URLs."""
from datetime import date
from http.client import HTTPSConnection, HTTPException
import json
import re
from urllib.parse import urlencode

from research import require, unique_keys, validate_url

HOSTS = {'crossref': 'api.crossref.org',
         **{f'wiki-{lang}': f'{lang}.wikipedia.org' for lang in ('en', 'ko', 'ja')}}
MAX_BYTES = 256 * 1024


def validate_search(spec):
    if type(spec) is dict and spec.get('catalog') == 'github-docs':
        from github_docs import validate
        validate(spec)
    else:
        require(type(spec) is dict and set(spec) == {'catalog', 'queries'}
            and type(spec['catalog']) is str and spec['catalog'] in HOSTS,
            'unknown public catalog')
    queries = spec['queries']
    require(type(queries) is list and 1 <= len(queries) <= 4 and all(
        type(q) is str and re.fullmatch(r'[\w][\w .+-]{0,95}', q)
        and q == q.strip() and '..' not in q for q in queries)
        and len(set(queries)) == len(queries), 'expected distinct public search phrases')


def _read(host, path, *, plain=False):
    conn = HTTPSConnection(host, timeout=15)
    try:
        conn.request('GET', path, headers={
            'User-Agent': 'CCC-Wave/0.0.11 (https://github.com/HoRi0506/ccc-wave)',
            'Accept': 'text/plain' if plain else 'application/json', 'Accept-Encoding': 'identity'})
        with conn.getresponse() as response:
            require(response.status == 200, 'public catalog request failed')
            raw = response.read(MAX_BYTES + 1)
            require(len(raw) <= MAX_BYTES, 'catalog response too large')
            if plain:
                return raw.decode("utf-8")
            return json.loads(raw.decode('utf-8'), object_pairs_hook=unique_keys)
    except (HTTPException, OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError('public catalog unavailable or invalid response') from None
    finally:
        conn.close()


def _wiki(data, host, checked):
    pages = data.get('query', {}).get('pages', {})
    sources = []
    for page in pages.values():
        title, intro, rev = (page.get(k) for k in ('title', 'extract', 'lastrevid'))
        if not (type(title) is str and type(intro) is str and type(rev) is int
                and rev > 0 and page.get('ns') == 0):
            continue
        title = ' '.join(title.split())[:200]
        intro = ' '.join(intro.split())[:1800]
        if title and intro and title.isprintable() and intro.isprintable():
            sources.append(dict(url=f'https://{host}/w/index.php?oldid={rev}',
                                published=None, checked=checked, locator=title + ' / lead',
                                excerpt=intro))
        if len(sources) == 2:
            break
    return sources


def search(spec, decision):
    validate_search(spec)
    require(type(decision) is dict and set(decision) == {'choice'}
            and type(decision['choice']) is int
            and 1 <= decision['choice'] <= len(spec['queries']), 'invalid search choice')
    phrase = spec['queries'][decision['choice'] - 1]
    catalog = spec['catalog']
    if catalog == 'github-docs':
        from github_docs import documents
        return documents(spec, phrase, _read)
    host = HOSTS[catalog]
    if catalog == 'crossref':
        path = '/works?' + urlencode({'query.title': phrase, 'rows': 3,
                                      'select': 'DOI,title,published,publisher'})
    else:
        path = '/w/api.php?' + urlencode(dict(action='query', format='json', generator='search',
            gsrsearch=phrase, gsrlimit=2, prop='extracts|info', exintro=1, explaintext=1, exlimit=2))
    data = _read(host, path)
    checked = date.today().isoformat()
    require(type(data) is dict, 'invalid public catalog response')
    try:
        if catalog == 'crossref':
            from paper_sources import papers
            items = data['message']['items']
            require(type(items) is list, 'invalid Crossref response')
            sources = papers(items, checked)
        else:
            sources = _wiki(data, host, checked)
    except (AttributeError, KeyError, TypeError, OverflowError):
        raise ValueError('malformed public records') from None
    require(sources, 'no usable public evidence')
    for source in sources:
        validate_url(source['url'])
    return sources
