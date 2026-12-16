"""Revision-local cache counters. Do not persist raw prompts or usage records."""


def observe(pulse, role, usage, previous_calls):
    from call_cost import cache_saving
    from usage_totals import add_usage
    provider = role.get('provider')
    if provider not in ('codex', 'claude'):
        return
    if 'provider_cache' not in pulse and previous_calls:
        # Resuming an older revision without counters cannot yield a complete sum.
        return
    counters = pulse.setdefault('provider_cache', [None, None])
    index = 0 if provider == 'codex' else 1
    old = counters[index]
    from cache_writes import write_total
    writes = pulse.setdefault('provider_writes', [None, None])
    samples = [usage]
    if old is not None:
        samples.append(dict(input=old[0], cached=old[1], cache_write=writes[index]))
    writes[index] = write_total(samples)
    counts = add_usage(None if old is None else old[:2], usage)
    saved = cache_saving(role, usage)
    if counts[0] is None or saved is None or (old and old[2] is None):
        saved = None
    elif old:
        saved += old[2]
    counters[index] = [*counts, saved]
