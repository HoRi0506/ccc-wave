# CCC cache analysis

import cache_delta
import cache_usage


def compare(before, after):
    """Return usage summaries and fractional input and total savings."""
    before_summary = cache_usage.summarize(before)
    after_summary = cache_usage.summarize(after)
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
