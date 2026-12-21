"""Validate optional native effects before consuming a plain completion batch."""


def settle_effects(batch, running, results, error, native_call, *, after):
    """Consume a validated _snapshot batch with failures or a prior error.

    Return None on an unavailable or invalid decision so the caller retains its
    existing settle/collect behavior. No cancellation probe is needed here.
    """
    done_mask = failed_mask = success_mask = order = first = count = effects = 0
    for lane, _, exc in batch:
        bit = 1 << (lane - 1)
        done_mask |= bit
        if exc is None:
            success_mask |= bit
            order |= lane << (4 * count)
            count += 1
            effect = 1
        else:
            failed_mask |= bit
            if error is None and first == 0:
                first = lane
                effect = 2
            else:
                effect = 3
        effects |= effect << (24 + 2 * (lane - 1))
    if not failed_mask and error is None:
        return None
    expected = (order | (success_mask << 8) | (first << 16)
                | (2 << 20) | (2 << 22) | effects)
    try:
        packed = native_call("ccc_settle_effects", done_mask, failed_mask,
                             int(error is not None))
    except Exception:
        # Optional native failures retain the original decision and collect path.
        return None
    # Equality checks every field, absent lanes, cancellation actions and high bits.
    if type(packed) is not int or packed != expected:
        return None
    for lane, future, exc in batch:
        effect = (packed >> (24 + 2 * (lane - 1))) & 3
        running.pop(future)
        if effect == 1:
            results[lane] = future.result()
        elif effect == 2:
            error = exc
        elif effect == 3:
            continue
    return error, ((packed >> 20) & 3) if after else 0
