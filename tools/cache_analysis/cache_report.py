# CCC cache analysis

import cache_delta
import cache_usage


def compare(before, after):
    """Return usage summaries and fractional input and total savings."""
    before_summary = cache_usage.summarize_auto(before)
    after_summary = cache_usage.summarize_auto(after)
    return {
        "before": before_summary,
        "after": after_summary,
        "input_saving": cache_delta.saving(
            before_summary["input"], after_summary["input"]
        ),
        "total_saving": cache_delta.saving(
            before_summary["input"] + before_summary["output"],
            after_summary["input"] + after_summary["output"],
        ),
    }


def by_provider(samples):
    """Summarize valid usage per present provider and count invalid rows.

    Each sample contains a provider and an optional usage dict. Writes are
    unknown if any valid row lacks write data, or there are no valid rows.
    """
    grouped = {}
    for sample in samples:
        grouped.setdefault(sample["provider"], []).append(sample.get("usage"))

    result = {}
    for provider, usages in grouped.items():
        rows = []
        missing = 0
        writes = 0
        writes_known = True
        for usage in usages:
            if not cache_usage.valid(usage):
                missing += 1
                continue
            rows.append((usage["input"], usage["cached"], usage["output"]))
            written = usage.get("cache_write")
            if written is None:
                writes_known = False
            else:
                writes += written

        summary = cache_usage.summarize_auto(rows)
        if not rows or not writes_known:
            writes = None
        summary.update(
            missing=missing,
            writes=writes,
            write_share=cache_delta.write_share(summary["input"], writes),
        )
        result[provider] = summary
    return result


def by_stage(samples):
    """Group samples by exact stage and summarize each group by provider.

    Accepts any iterable, including a one-shot generator. Every sample is
    kept, duplicates and order included, before delegating each stage's
    list to by_provider. Returns {} for no samples.
    """
    grouped = {}
    for sample in samples:
        grouped.setdefault(sample["stage"], []).append(sample)
    return {stage: by_provider(group) for stage, group in grouped.items()}
