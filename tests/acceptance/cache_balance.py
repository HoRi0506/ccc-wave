_EXPECTED_ORDERS = (tuple("ABBABAAB"), tuple("BAABABBA"))


def _is_exact_int(value):
    return type(value) is int


def weighted(rows):
    """Sum cached and input tokens per label for a valid A/B row sequence.

    rows is a list of (label, input_tokens, cached_tokens) triples. The labels,
    compared by value as a tuple, must spell ABBABAAB or BAABABBA. Token counts
    must be exact ints with input_tokens > 0 and 0 <= cached_tokens <= input_tokens.
    Returns {"A": (cached_sum, input_sum), "B": (cached_sum, input_sum)}, or None
    if any check fails. The input is not mutated.
    """
    labels = tuple(label for label, _, _ in rows)
    if labels not in _EXPECTED_ORDERS:
        return None
    totals = {"A": [0, 0], "B": [0, 0]}
    for label, input_tokens, cached_tokens in rows:
        if not (_is_exact_int(input_tokens) and _is_exact_int(cached_tokens)):
            return None
        if input_tokens <= 0 or cached_tokens < 0 or cached_tokens > input_tokens:
            return None
        key = "A" if label == "A" else "B"
        totals[key][0] += cached_tokens
        totals[key][1] += input_tokens
    return {key: (cached, total) for key, (cached, total) in totals.items()}
