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


def _by_provider_python(usages):
    """Replay a provider using the original Python implementation."""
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
    return summary


def _native_provider(usages):
    """Return a complete native summary, or None to replay the provider."""
    if len(usages) < 256 or any(type(usage) is not dict for usage in usages):
        return None
    try:
        import ctypes
        import struct

        functions = cache_usage.native_metrics._load()
        if not isinstance(functions, dict):
            return None
        function = functions.get("ccc_provider_usage")
        counts_type = getattr(function, "restype", None)
        if not isinstance(counts_type, type) or not issubclass(
            counts_type, ctypes.Structure
        ):
            return None
        names = ("input", "output", "cached", "written")
        fields = getattr(counts_type, "_fields_", None)
        if not isinstance(fields, (list, tuple)) or tuple(fields) != tuple(
            (name, ctypes.c_int64) for name in names
        ):
            return None
        if ctypes.sizeof(counts_type) != 32:
            return None

        buffer = (ctypes.c_int64 * (256 * 4))()
        packer = struct.Struct("=qqqq")
        total_input = total_output = total_cached = total_written = 0
        writes_known = True
        limit = 10**12
        for start in range(0, len(usages), 256):
            count = min(256, len(usages) - start)
            unknown = False
            for index in range(count):
                usage = usages[start + index]
                incoming = usage.get("input")
                cached = usage.get("cached")
                outgoing = usage.get("output")
                if any(type(value) is not int for value in (incoming, cached, outgoing)):
                    return None
                written = usage.get("cache_write")
                if written is None:
                    unknown = True
                    written = -1
                elif type(written) is not int or written < 0:
                    return None
                packer.pack_into(
                    buffer, index * packer.size, incoming, cached, outgoing, written
                )

            reply = function(count, buffer)
            if type(reply) is not counts_type:
                return None
            values = tuple(getattr(reply, name) for name in names)
            if any(type(value) is not int for value in values):
                return None
            part_input, part_output, part_cached, part_written = values
            if (
                not all(0 <= value <= limit for value in values[:3])
                or not -1 <= part_written <= limit
                or part_cached > part_input
                or (part_written >= 0 and part_written > part_input - part_cached)
                or (part_written == -1) != unknown
            ):
                return None
            total_input += part_input
            total_output += part_output
            total_cached += part_cached
            if part_written == -1:
                writes_known = False
            else:
                total_written += part_written

        writes = total_written if writes_known else None
        summary = cache_usage._summary(total_input, total_cached, total_output)
        summary.update(
            missing=0,
            writes=writes,
            write_share=cache_delta.write_share(total_input, writes),
        )
        return summary
    except Exception:
        return None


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
        summary = _native_provider(usages)
        if summary is None:
            summary = _by_provider_python(usages)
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
