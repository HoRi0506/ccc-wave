"""Lossless references between long, read-only worker inputs."""

NOTE = (' Each source_append entry names a separate read-only file whose exact text '
        'is sources[base] followed by suffix, without any added separator.')


def compact_suffixes(body):
    """Keep all targets literal and never introduce chains or ambiguous references."""
    if {'source_copy_of', 'source_append', 'tasks', 'previous', 'candidate'} & body.keys():
        return body
    sources = body.get('sources')
    task = body.get('task')
    if not isinstance(sources, dict) or not isinstance(task, dict):
        return body
    files = task.get('files')
    if not isinstance(files, list) or not files or not all(isinstance(f, str) for f in files):
        return body
    targets = set(files)
    if len(targets) != len(files) or not targets.issubset(sources):
        return body
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in sources.items()):
        return body
    candidates = sorted((k for k in sources if k not in targets and len(sources[k]) >= 4096),
                        key=lambda k: (len(sources[k]), k))
    bases = {}
    refs = {}
    for name in candidates:
        text = sources[name]
        bucket = bases.setdefault(text[:128], [])
        for base in bucket:
            original = sources[base]
            if len(original) < len(text) and text.startswith(original):
                refs[name] = dict(base=base, suffix=text[len(original):])
                break
        else:
            bucket.append(name)
    if not refs:
        return body
    return dict(body, sources={k: v for k, v in sources.items() if k not in refs},
                source_append=refs)
