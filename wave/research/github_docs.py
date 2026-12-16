"""Search bounded public documents at the exact revision approved in the plan."""
from datetime import date
import re

from doc_excerpt import excerpts
from research import require

SHA = r'[0-9a-f]{40}'


def repository(name):
    require(type(name) is str and re.fullmatch(
        r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}', name)
        and '..' not in name and not name.lower().endswith(('.git', '.')), 'invalid public repository')
    return name


def resolve(name, read):
    data = read('api.github.com', f'/repos/{repository(name)}/commits?per_page=1')
    require(type(data) is list and len(data) == 1 and type(data[0]) is dict,
            'missing public commit')
    commit = data[0].get('sha')
    require(type(commit) is str and re.fullmatch(SHA, commit), 'invalid public commit')
    return dict(repo=name, commit=commit, model_calls=0)


def validate(spec):
    require(set(spec) == {'catalog', 'repo', 'commit', 'paths', 'queries'}, 'invalid document options')
    repository(spec['repo'])
    require(type(spec['commit']) is str and re.fullmatch(SHA, spec['commit']), 'expected full commit')
    paths = spec['paths']
    require(type(paths) is list and 1 <= len(paths) <= 2 and all(
        type(path) is str and len(path) <= 180 and '..' not in path
        and re.fullmatch(r'(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:md|mdx|rst)',
                         path, re.ASCII | re.I) for path in paths)
        and len(set(paths)) == len(paths), 'expected distinct documentation paths')


def documents(spec, phrase, read):
    repo, commit = spec['repo'], spec['commit']
    sources = []
    for path in spec['paths']:
        body = read('raw.githubusercontent.com', f'/{repo}/{commit}/{path}', plain=True)
        require('\x00' not in body, 'binary document')
        for first, last, text in excerpts(body, phrase):
            url = f'https://github.com/{repo}/blob/{commit}/{path}#L{first}-L{last}'
            sources.append(dict(url=url, published=None, checked=date.today().isoformat(),
                                locator=f'{path} lines {first}-{last}', excerpt=text))
    require(sources, 'no matching document excerpt')
    return sources
