"""Revision-local cache counters. Do not persist raw prompts or usage records."""

_COMPUTE = object()


def _combined_totals(totals_module, samples, old):
    if old is not None and (type(old) is not list or len(old) != 3):
        return None
    try:
        if not totals_module._native_ready() or not totals_module._plain_rows(samples):
            return None
        rows = totals_module._native_rows(samples, cache_write=True)
        sums = totals_module._native_sums(rows, (0, 2, 3))
    except Exception:
        return None
    if sums is None:
        return None
    inp, cached, writes = sums
    counts = [inp, cached] if inp is not None and cached is not None else [None, None]
    return counts, writes


def observe(pulse, role, usage, previous_calls, *, saving=_COMPUTE):
    """Accumulate counters; a precomputed signed saving replaces cache_saving."""
    if __package__:
        from .call_cost import cache_saving
        from . import usage_totals
    else:
        from call_cost import cache_saving
        import usage_totals
    provider = role.get('provider')
    if provider not in ('codex', 'claude'):
        return
    if 'provider_cache' not in pulse and previous_calls:
        # Resuming an older revision without counters cannot yield a complete sum.
        return
    counters = pulse.setdefault('provider_cache', [None, None])
    index = 0 if provider == 'codex' else 1
    old = counters[index]
    if __package__:
        from .cache_writes import write_total
    else:
        from cache_writes import write_total
    writes = pulse.setdefault('provider_writes', [None, None])
    samples = [usage]
    if old is not None:
        samples.append(dict(input=old[0], cached=old[1], cache_write=writes[index]))
    combined = None
    if (type(pulse) is dict and type(role) is dict
            and type(counters) is list and type(writes) is list):
        combined = _combined_totals(usage_totals, samples, old)
    if combined is None:
        writes[index] = write_total(samples)
        counts = usage_totals.add_usage(None if old is None else old[:2], usage)
    else:
        counts, writes[index] = combined
    saved = cache_saving(role, usage) if saving is _COMPUTE else saving
    if counts[0] is None or saved is None or (old and old[2] is None):
        saved = None
    elif old:
        saved += old[2]
    counters[index] = [*counts, saved]
