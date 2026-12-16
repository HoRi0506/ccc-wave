"""CCC orchestrator decision support."""


def measure(old, new):
    """Compare prompt size between two equal-length lists of (prompt, tokens).

    Bytes are UTF-8 totals. token_delta is the new minus old token sum only
    when every token count on both sides is known; otherwise None. Tokens are
    never estimated and inputs are not mutated.
    """
    old_bytes = sum(len(prompt.encode("utf-8")) for prompt, _ in old)
    new_bytes = sum(len(prompt.encode("utf-8")) for prompt, _ in new)
    old_tokens = [tokens for _, tokens in old]
    new_tokens = [tokens for _, tokens in new]
    if None in old_tokens or None in new_tokens:
        token_delta = None
    else:
        token_delta = sum(new_tokens) - sum(old_tokens)
    return {
        "old_bytes": old_bytes,
        "new_bytes": new_bytes,
        "byte_delta": new_bytes - old_bytes,
        "token_delta": token_delta,
    }
