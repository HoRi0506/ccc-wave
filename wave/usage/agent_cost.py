"""Standard API reference prices in 1e-7 USD per token. Never subscription charges.

https://developers.openai.com/api/docs/models/gpt-6.1-sol
https://platform.claude.com/docs/en/about-claude/pricing
"""
from dataclasses import dataclass
import json

try:
    from native_metrics import call, count
except ImportError:
    call = count = None


@dataclass(frozen=True)
class Rates:
    input: int
    read: int
    output: int
    write: int
    hour: int = 0
    require_writes: bool = False

    def calculate(self, total, cached, output, written=0, hour=0):
        for count in (total, cached, output, written, hour):
            if type(count) is not int or not 0 <= count <= 1_000_000_000:
                return None
        if cached + written > total or hour > written or (hour and not self.hour):
            return None
        return (self.input * (total - cached - written) + self.read * cached
                + self.write * (written - hour) + self.hour * hour + self.output * output)


# Last tier whose minimum inclusive input count is met wins.
PRICES = {
    ('codex', 'gpt-6.1-sol'): ((0, Rates(20, 1, 100, 25)), (272001, Rates(40, 2, 150, 50))),
    ('claude', 'claude-opus-5-5'): ((0, Rates(40, 2, 200, 50, 80, require_writes=True)),),
}

_MODEL_IDS = {
    ('codex', 'gpt-6.1-sol'): 1,
    ('claude', 'claude-opus-5-5'): 2,
}


def estimate(role, usage):
    if not isinstance(role, dict) or not isinstance(usage, dict):
        return None
    identity = role.get('provider'), role.get('model')
    total = usage.get('input')
    if type(total) is not int or not all(isinstance(x, str) for x in identity):
        return None
    for minimum, rates in reversed(PRICES.get(identity, ())):
        if total >= minimum:
            written = usage.get('cache_write')
            if written is None and not rates.require_writes:
                written = 0
            cached = usage.get('cached')
            output = usage.get('output')
            hour = usage.get('cache_hour', 0)
            if call is not None:
                model = _MODEL_IDS.get(identity)
                if model is not None:
                    result = call('ccc_cost', model, count(total), count(cached),
                                  count(output), count(written), count(hour))
                    if result is not None:
                        return None if result == -1 else result
            return rates.calculate(total, cached, output, written, hour)
    return None


def normalized_input(provider, base, read, write=None):
    """Normalize decoded input counts while preserving Python-sized totals."""
    if provider == 'codex':
        parts = (base, read)
        if any(n is not None and (type(n) is not int or n < 0) for n in parts):
            return None
        expected = None if base is not None and read is not None and read > base else base
        written = -1
    elif provider == 'claude':
        parts = (base, read, write)
        if not all(type(n) is int and n >= 0 for n in parts):
            return None
        expected = sum(parts)
        written = write
    else:
        return None
    if call is not None and all(type(n) is int and 0 <= n < 2 ** 63 for n in parts):
        try:
            result = call('ccc_usage_input', base, read, written)
        except Exception:
            pass
        else:
            if type(result) is int and 0 <= result < 2 ** 63 and result == expected:
                return result
    return expected


def _claude_cache(short, hour, written):
    """Keep Python equality semantics and reject inconsistent native results."""
    expected = hour if short + hour == written else None
    if call is not None and all(
            type(n) is int and -(2 ** 63) <= n < 2 ** 63
            for n in (short, hour, written)):
        result = call('ccc_claude_cache', short, hour, written)
        if type(result) is int and result == (-1 if expected is None else expected):
            return None if result == -1 else result
    return expected


def extend(provider, raw, counts):
    """Retain only validated TTL counts. Older responses lack a split."""
    if provider != 'claude':
        return
    try:
        detail = json.loads(raw)['usage'].get('cache_creation')
        if detail is None:
            return
        short = detail.get('ephemeral_5m_input_tokens', 0)
        hour = detail.get('ephemeral_1h_input_tokens', 0)
        if all(type(n) is int and n >= 0 for n in (short, hour)):
            validated = _claude_cache(short, hour, counts['cache_write'])
            if validated is not None:
                counts['cache_hour'] = validated
                return
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        pass
    counts['cache_hour'] = None
