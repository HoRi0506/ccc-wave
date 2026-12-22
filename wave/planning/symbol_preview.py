"""Advisory references for explicitly named files in a trusted workspace."""
import hashlib
import re
from pathlib import Path

import language
import symbol_evidence
from plan import require
from session_scope import active, allowed
from symbol_selection import classify


def snapshot(root, names):
    remaining = 2 * 1024**2
    hashes = {}
    for name in names:
        rel = Path(name)
        path = root / rel
        require(not rel.is_absolute() and str(rel) == name and rel.suffix in language.EXT
                and all(language.allowed(p) and p not in ('archive', 'archives', 'cache', 'staged')
                        for p in rel.parts)
                and path.resolve(strict=True) == path and path.is_file(), 'invalid source path')
        with path.open('rb') as stream:
            data = stream.read(min(81920, remaining) + 1)
        require(len(data) <= min(81920, remaining), 'narrow candidate files')
        remaining -= len(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    return hashes


def command(args):
    graph = bool(args) and args[0] == '--graph'
    if graph:
        args = args[1:]
        require(6 <= len(args) <= 16, 'expected --graph with 1 to 11 candidates')
    require(6 <= len(args) <= 132 and args[4] == '--',
            'expected ROOT FILE LINE COLUMN -- CANDIDATE...')
    root, target, line, col = Path(args[0]), args[1], int(args[2]), int(args[3])
    require(root.is_absolute() and root.is_dir() and root.resolve() == root
            and root not in (root.parent, Path.home()), 'expected canonical project directory')
    allowed(root, active())
    candidates = args[5:]
    names = [target, *candidates]
    require(len(names) == len(set(names)), 'duplicate source')
    hashes = snapshot(root, names)
    path = root / target
    row, offset = language.position(path.read_text(encoding='utf-8'), line, col)
    require(re.match(r'\w', row[offset:]), 'select a symbol')
    symbol = symbol_evidence.word_at(row, offset) if graph else None
    env = language.environment(root)
    pool = [root / name for name in candidates]
    answer = language.query(root, target, 'references', line, col, env, pool=pool)
    hits, semantic = [], []
    if answer['engine'] == 'lsp':
        hits = answer['result']
        require(isinstance(hits, list), 'invalid reference list')
        inspected = hits[:symbol_evidence.MAX_HITS] if graph else hits
        semantic = [hit.get('uri') for hit in inspected if isinstance(hit, dict)]
        if graph:
            semantic = [uri for uri in semantic if isinstance(uri, str)]
        engine, matches, limited = language.fallback(root, path, row, offset, env, pool)
        limited = limited or len(hits) >= 100
    else:
        engine, matches, limited = answer['engine'], answer['result'], answer['limited']
    require(snapshot(root, names) == hashes, 'source changed during lookup')
    refs, extra, review = classify(candidates, semantic, [m['path'] for m in matches], limited)
    result = dict(state='advisory', required=[target], semantic=refs, additional=extra,
                  review_before_omitting=review, limited=limited, source_sha256=hashes,
                  engine=answer['engine'], lexical_engine=engine, reason=answer.get('reason'),
                  model_calls=0)
    if graph:
        incomplete = limited or answer['engine'] != 'lsp' or answer.get('limited')
        result.update(symbol_evidence.build(
            symbol, dict(path=target, line=line, column=col), hits, refs, incomplete))
    return result
