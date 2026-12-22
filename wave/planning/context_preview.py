"""Bounded local advice for flat Python modules. Never edits an approved plan."""
import hashlib
from pathlib import Path

from context_reach import select
from language import allowed
from plan import require
from python_edges import imports
from session_scope import active, allowed as check_scope


def preview(root, required, candidates):
    base = Path(root)
    require(base.is_absolute() and base.is_dir() and base.resolve() == base,
            'use a canonical project root')
    check_scope(base, active())
    paths = required + candidates
    require(required and 1 <= len(paths) <= 128 and len(set(paths)) == len(paths),
            'select 1 to 128 unique files including at least one required file')
    graph, names, sizes, hashes = {}, {}, {}, {}
    remaining = 2 * 1024**2
    parent = Path(paths[0]).parent
    for name in paths:
        path = Path(name)
        require(not path.is_absolute() and path.parent == parent and str(path) == name
                and all(allowed(part) and part not in ('archive','archives','staged','cache')
                        for part in path.parts)
                and path.suffix == '.py' and path.stem.isidentifier()
                and path.stem != '__init__', 'expected one flat Python directory')
        item = base/path
        require(item.resolve(strict=True) == item and item.is_file(), 'invalid module')
        with item.open('rb') as stream:
            data = stream.read(min(remaining, 81920)+1)
        require(len(data) <= min(remaining, 81920), 'narrow context candidates')
        remaining -= len(data)
        names[path.stem] = name
        sizes[name] = len(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
        try:
            graph[path.stem] = imports(data.decode('utf-8-sig'))
        except (UnicodeError, ValueError, RecursionError, OverflowError):
            graph[path.stem] = None
    selected = select(graph, [Path(name).stem for name in required])
    keep = {names[key] for key in selected}
    return dict(state='advisory', required=required, model_calls=0,
                suggested=[p for p in candidates if p in keep],
                review_before_omitting=[p for p in candidates if p not in keep],
                uncertain=any(graph[key] is None for key in selected),
                source_sha256=hashes, input_bytes=sum(sizes.values()),
                selected_bytes=sum(sizes[p] for p in keep))


def command(args):
    if args and args[0] == '--scip':
        from scip_evidence import command as scip_command
        return scip_command(args[1:])
    require('--' in args and len(args) >= 3, 'expected ROOT FILE... -- CANDIDATE...')
    index = args.index('--')
    return preview(args[0], args[1:index], args[index+1:])
