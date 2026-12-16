"""CCC orchestrator decision support."""


def arrange(sources, files):
    """Return sources ordered lexically within read-only and writable groups."""
    writable_names = set(files)
    if (
        not files
        or len(writable_names) != len(files)
        or not writable_names.issubset(sources)
    ):
        return dict(sources)

    ordered_names = sorted(
        sources, key=lambda name: (name in writable_names, name)
    )
    return {name: sources[name] for name in ordered_names}


def experimental_packet(packet):
    """Compare only key order on large, unaliased single-worker test packets."""
    import json
    envelope = json.loads(packet)
    body = envelope['input']
    if ('source_copy_of' in body or 'tasks' in body or len(packet) < 4096):
        return packet
    body['sources'] = arrange(body['sources'], body['task']['files'])
    return json.dumps(envelope, ensure_ascii=False, separators=(',', ':')).encode()
