"""Compare two CCC plan calls within one revision without returning prompt data."""
import cache_usage


def compare_plan(samples, receipts):
    pair = [s for s in samples if s['stage'] in ('plan', 'confirm')]
    if [s['stage'] for s in pair] != ['plan', 'confirm'] or len(receipts) != 2:
        return None
    first, second = pair
    a, b = receipts
    if not a.get('role') or not a.get('request') or not first.get('key'):
        return None
    if a['role'] != b.get('role') or a['request'] != b.get('request'):
        return None
    if first['key'] != second.get('key') or first.get('size') != second.get('size'):
        return None
    for sample in pair:
        if any(sample.get(k) != a['role'][k] for k in ('model', 'provider')):
            return None
        if sample.get('lane') != 0 or not cache_usage.valid(sample.get('usage')):
            return None
    def stats(item):
        u = item['usage']
        return cache_usage.summarize_auto([(u['input'], u['cached'], u['output'])])
    return dict(plan=stats(first), confirm=stats(second))
