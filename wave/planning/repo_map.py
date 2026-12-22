"""Bounded, local lexical map. No model, language server or project execution.

The ordinary command (neither --impact nor --split) returns a superset of the
file selection: besides ``selected`` it includes the advisory fields (such as
``state``, ``method`` and ``review_before_omitting``), ``edges``,
``source_sha256``, ``uncertain`` and ``symbols``.
"""
from collections import defaultdict
import hashlib
from itertools import islice
from pathlib import Path

from analysis_cache import analyze_cached
# The patterns are re-exported for existing users of this module.
from graph_lex import C_FUNC, DECL, NON_CODE, analyze  # noqa: F401
from map_budget import rank
from plan import require
from session_scope import active, allowed, session
from symbol_preview import snapshot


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
    cache_session = session() if not (impact or splitting) and len(names) > 12 else None
    owners = defaultdict(list)
    refs, sizes, symbols, uncertain = {}, {}, {}, []
    for name in names:
        with (root/name).open('rb') as stream:
            data = stream.read(81921)
        require(hashlib.sha256(data).hexdigest() == hashes[name], 'source changed')
        sizes[name] = len(data)
        text = data.decode('utf-8-sig')
        del data  # the raw bytes are not needed during analysis
        found, refs[name], unknown = analyze_cached(
            cache_session, root, name, hashes[name], analyze, text)
        del text
        if unknown:
            uncertain.append(name)
        found = dict.fromkeys(found)
        symbols[name] = list(islice(found, 12))
        # Symbols are recorded; the same dict now dedups every key this file owns.
        path = Path(name)
        found[path.name] = found[path.stem] = None
        if name.endswith('.py'):
            parts = path.with_suffix('').parts
            if parts[-1] == '__init__':
                parts = parts[:-1]
            if parts:
                found['.'.join(parts)] = None
        for key in found:
            owners[key].append(name)
    graph = {}
    for name in names:
        # Popping frees each word set early; only keys with an owner are looked up.
        hits = set().union(*map(owners.get, owners.keys() & refs.pop(name)))
        hits.discard(name)
        graph[name] = [p for p in names if p in hits]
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
