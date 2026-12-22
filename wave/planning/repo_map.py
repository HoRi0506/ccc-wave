"""Bounded, local lexical map. No model, language server or project execution."""
from collections import defaultdict
import hashlib
from pathlib import Path
import re

from map_budget import rank
from plan import require
from python_edges import imports
from session_scope import active, allowed
from symbol_preview import snapshot

DECL = re.compile(r'\b(?:class|struct|interface|enum|fn|def|trait|type|function)\s+(\w+)')
C_FUNC = re.compile(r'^\s*(?:[\w:*&<>]+\s+)+(\w+)\s*\([^;{}]*\)\s*[{;]', re.M)


# Keep preprocessor header names but avoid treating ordinary strings or
# comments as file references. This is a hint, not a full language parser.
NON_CODE = re.compile(
    r'(?P<header>^[ \t]*#[ \t]*include[ \t]*["<](?P<name>[^">\n]+)[">])'
    r'|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\\n])*"', re.M)


def analyze(name, source):
    path = Path(name)
    headers = set()
    if path.suffix in ('.c', '.h', '.cpp', '.hpp', '.cc', '.hxx', '.cxx', '.java', '.rs'):
        def strip_token(match):
            if match.group('header'):
                headers.add(Path(match.group('name')).name)
            return ' '
        source = NON_CODE.sub(strip_token, source)
    symbols = DECL.findall(source)
    if path.suffix in ('.c', '.h', '.cpp', '.hpp', '.cc', '.java'):
        symbols += C_FUNC.findall(source)
    if path.suffix == '.py':
        deps = imports(source, qualified=True)
        if deps is None:
            return symbols, set(), True
        return symbols, set(deps), False
    words = set(re.findall(r'\b\w+\b', source))
    words.update(headers)
    # JNI can bind via name mangling or runtime registration. A lexical
    # match cannot establish that every native implementation is present.
    native = (path.suffix == '.java' and bool(
        re.search(r'\bnative\s+[\w.$<>[\]]+\s+\w+\s*\(|\bSystem\s*\.\s*load(?:Library)?\s*\(', source)))
    return symbols, words, native


def command(args):
    impact = bool(args and args[0] == '--impact')
    splitting = bool(args and args[0] == '--split')
    if impact or splitting:
        args = args[1:]
    require('--' in args and 3 <= args.index('--') and len(args) <= 131,
            'expected ROOT BYTES FILE... -- CANDIDATE...')
    root, budget = Path(args[0]), int(args[1])
    require(root.is_absolute() and root.resolve() == root and root.is_dir()
            and root not in (Path.home(), root.parent) and 0 <= budget <= 2097152,
            'invalid project directory or byte budget')
    allowed(root, active())
    cut = args.index('--')
    roots, names = args[2:cut], args[2:cut]+args[cut+1:]
    require(len(set(names)) == len(names), 'duplicate path')
    if impact:
        require(1 <= len(names) <= 12, 'impact preview requires 1..12 files')
    if splitting:
        require(1 <= len(roots) <= 8 and 1 <= len(names) <= 12,
                'split preview requires 1..8 targets and 1..12 files')
    hashes = snapshot(root, names)
    owners = defaultdict(set)
    refs, sizes, symbols, uncertain = {}, {}, {}, []
    for name in names:
        with (root/name).open('rb') as stream:
            data = stream.read(81921)
        require(hashlib.sha256(data).hexdigest() == hashes[name], 'source changed')
        sizes[name] = len(data)
        found, refs[name], unknown = analyze(name, data.decode('utf-8-sig'))
        if unknown:
            uncertain.append(name)
        symbols[name] = list(dict.fromkeys(found))[:12]
        if name.endswith('.py'):
            parts = Path(name).with_suffix('').parts
            if parts[-1] == '__init__':
                parts = parts[:-1]
            if parts:
                owners['.'.join(parts)].add(name)
        for key in [Path(name).name, Path(name).stem, *found]:
            owners[key].add(name)
    graph = {}
    for name, keys in refs.items():
        hits = {p for key in keys for p in owners.get(key, ())}
        graph[name] = [p for p in names if p != name and p in hits]
    selected = rank(graph, roots, sizes, budget)
    result = dict(state='advisory', model_calls=0, method='lexical', source_sha256=hashes,
                  required=roots, selected=selected, selected_bytes=sum(sizes[p] for p in selected),
                  budget_bytes=budget, uncertain=uncertain,
                  review_before_omitting=[p for p in names if p not in selected],
                  edges=graph, symbols=symbols)
    if splitting:
        from parallel_preview import split
        return split(result)
    if not impact:
        return result
    from impact_preview import preview
    compact = {key: result[key] for key in (
        'state', 'model_calls', 'method', 'source_sha256', 'required',
        'uncertain', 'selected', 'review_before_omitting')}
    compact['dispatchable'] = False
    compact.update(preview(graph, roots))
    return compact
