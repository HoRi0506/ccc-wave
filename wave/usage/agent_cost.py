"""Standard API reference prices in 1e-7 USD per token. Never subscription charges.

https://developers.openai.com/api/docs/models/gpt-6.1-sol
https://platform.claude.com/docs/en/about-claude/pricing
"""
from dataclasses import dataclass
import json
import sys
from types import FunctionType, ModuleType

try:
    import ctypes
except ImportError:
    ctypes = None

try:
    import native_metrics as _native_metrics
    from native_metrics import call, count
except ImportError:
    _native_metrics = None
    call = count = None

_INPUT_CALL = call
_INPUT_LOAD = getattr(_native_metrics, '_load', None)
_INPUT_LIMIT = 2 ** 63
_INPUT_POINTER_TYPE = getattr(ctypes, '_CFuncPtr', ())
_INPUT_I64 = getattr(ctypes, 'c_int64', None)
_INPUT_ARGTYPES = (_INPUT_I64,) * 3


def _input_provenance():
    """Capture function types, globals and immutable code for later identity checks."""
    try:
        module, adapter, loader = _native_metrics, _INPUT_CALL, _INPUT_LOAD
        if (ctypes is None or not isinstance(module, ModuleType)
                or type(adapter) is not FunctionType
                or type(loader) is not FunctionType):
            return None
        namespace = vars(module)
        filename = module.__file__
        adapter_code, loader_code = adapter.__code__, loader.__code__
        if (adapter.__globals__ is not namespace
                or loader.__globals__ is not namespace
                or adapter_code.co_filename != filename
                or loader_code.co_filename != filename):
            return None
        return module, adapter, loader, adapter_code, loader_code, filename
    except Exception:
        return None


_INPUT_PROVENANCE = _input_provenance()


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
    ('claude', 'claude-opus-5-6'): ((0, Rates(40, 2, 200, 50, 80, require_writes=True)),),
    # write is the 5-minute cache write (1.25x input), hour the 1-hour write.
    ('claude', 'claude-sonnet-5-6'): ((0, Rates(20, 1, 100, 25, 40, require_writes=True)),),
}

# Sonnet 5.6 is scalar only: it has no native model id.
_MODEL_IDS = {
    ('codex', 'gpt-6.1-sol'): 1,
    ('claude', 'claude-opus-5-5'): 2,
    ('claude', 'claude-opus-5-6'): 2,
}


def estimate(role, usage):
    if not isinstance(role, dict) or not isinstance(usage, dict):
        return None
    identity = role.get('provider'), role.get('model')
    total = usage.get('input')
    if type(total) is not int or not all(isinstance(x, str) for x in identity):
        return None
    if identity == ('codex', 'gpt-6.1-terra'):
        from terra_rates import calculate
        written = usage.get('cache_write')
        return calculate(total, usage.get('cached'), usage.get('output'),
                         0 if written is None else written,
                         usage.get('cache_hour', 0))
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


def _trusted_input_adapter(adapter):
    """Recheck mutable adapter provenance and the loaded signed-i64 binding."""
    try:
        if _INPUT_PROVENANCE is None:
            return False
        module, original, loader, adapter_code, loader_code, filename = _INPUT_PROVENANCE
        if (_native_metrics is not module
                or module.__name__ != 'native_metrics'
                or sys.modules.get('native_metrics') is not module
                or adapter is not original or adapter is not _INPUT_CALL
                or module.call is not adapter
                or _INPUT_LOAD is not loader or module._load is not loader
                or module.__file__ != filename
                or adapter.__module__ != 'native_metrics'
                or loader.__module__ != 'native_metrics'
                or adapter.__code__ is not adapter_code
                or loader.__code__ is not loader_code):
            return False
        spec = module.__spec__
        if (spec is None or spec.name != 'native_metrics'
                or spec.origin != filename):
            return False
        loaded = loader()
        if not isinstance(loaded, dict):
            return False
        function = loaded.get('ccc_usage_input')
        return (isinstance(function, _INPUT_POINTER_TYPE)
                and function.restype is _INPUT_I64
                and tuple(function.argtypes or ()) == _INPUT_ARGTYPES)
    except Exception:
        return False


def normalized_input(provider, base, read, write=None):
    """Use verified native totals first, retaining Python-sized fallback totals."""
    if provider == 'codex':
        if (base is not None and (type(base) is not int or base < 0)
                or read is not None and (type(read) is not int or read < 0)):
            return None
        expected = None if base is not None and read is not None and read > base else base
        native_ready = (base is not None and read is not None
                        and base < _INPUT_LIMIT and read < _INPUT_LIMIT)
        written = -1
    elif provider == 'claude':
        if (type(base) is not int or base < 0
                or type(read) is not int or read < 0
                or type(write) is not int or write < 0):
            return None
        native_ready = base < _INPUT_LIMIT and read < _INPUT_LIMIT and write < _INPUT_LIMIT
        written = write
    else:
        return None
    adapter = call
    if adapter is not None and native_ready:
        try:
            result = adapter('ccc_usage_input', base, read, written)
        except Exception:
            pass
        else:
            if (provider == 'claude'
                    and type(result) is int and 0 <= result < _INPUT_LIMIT
                    and _trusted_input_adapter(adapter)):
                return result
    return expected if provider == 'codex' else sum((base, read, write))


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
        event = None
        try:
            peek = getattr(sys.modules.get('response_decode'), 'peek', None)
            decoder = getattr(sys.modules.get('transport'), 'decode', None)
            if peek is not None and decoder is not None:
                event = peek(raw, decoder)
        except Exception:
            event = None
        if event is None:
            event = json.loads(raw)
        detail = event['usage'].get('cache_creation')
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
