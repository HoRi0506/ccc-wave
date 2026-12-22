"""Python declaration names via an optional, fully validated native scanner.

The native ABI returns a declaration count (or -1) and writes flat
[start, end_exclusive] byte offsets for declared words only, so no other word
is ever materialized in Python. The regex stays the source of truth: a native
result is used only when it equals every span the regex finds.
"""
import logging

LOG = logging.getLogger(__name__)
NATIVE_NAME = 'ccc_graph_decls'
MAX_NATIVE_BYTES = 81920


def bind(library, functions, ctypes):
    """Register the optional scanner; an older library may not export it."""
    function = getattr(library, NATIVE_NAME, None)
    if function is None:
        return
    function.argtypes = [ctypes.c_char_p, ctypes.c_int64,
                         ctypes.POINTER(ctypes.c_uint32), ctypes.c_int64]
    function.restype = ctypes.c_int64
    functions[NATIVE_NAME] = function


def _native_function():
    # Imported lazily because native_metrics loads this module to call bind.
    try:
        from native_metrics import _load
        functions = _load()
        return functions.get(NATIVE_NAME) if functions else None
    except Exception as error:  # optional accelerator boundary; regex remains
        # Only a missing accelerator is normal; a broken one must be visible.
        if not (isinstance(error, ModuleNotFoundError)
                and error.name == 'native_metrics'):
            LOG.warning('native declaration scanner unavailable, using regex: %s',
                        type(error).__name__)
        return None


def _decode(source, pattern, values):
    """Return names, or None unless values are exactly the regex spans.

    Equality with the ordered regex spans also proves range and order, and
    rejects missing or extra declarations.
    """
    names = []
    offsets = iter(values)
    for match in pattern.finditer(source):
        if (next(offsets, None), next(offsets, None)) != match.span(1):
            return None
        names.append(match.group(1))
    if next(offsets, None) is not None:
        return None
    return names


def _native_names(source, pattern):
    """Return validated names, or None when the regex must be used."""
    size = len(source)
    if not 1 <= size <= MAX_NATIVE_BYTES or not source.isascii():
        return None
    function = _native_function()
    if function is None:
        return None
    # The shortest declaration, such as 'fn a', takes four bytes.
    limit = (size + 1) // 4 + 1
    try:
        import ctypes
        output = (ctypes.c_uint32 * (2 * limit))()
        count = function(source.encode('ascii'), size, output, 2 * limit)
    except Exception as error:  # optional accelerator boundary; regex remains
        # The message could quote source text, so only the type is logged.
        LOG.warning('native declaration scanner failed, using regex: %s',
                    type(error).__name__)
        return None
    if type(count) is not int:
        LOG.warning('native declaration scanner returned a %s count, using regex',
                    type(count).__name__)
        return None
    if not 0 <= count <= limit:
        LOG.warning('native declaration scanner returned invalid count %d, '
                    'using regex', count)
        return None
    names = _decode(source, pattern, output[:2 * count])
    if names is None:
        LOG.warning('native declaration scanner returned wrong spans, using regex')
    return names


def declared_names(source, pattern):
    """Return exactly pattern.findall(source), natively scanned if possible.

    The caller owns the declaration pattern, whose only group is the name.
    """
    names = _native_names(source, pattern)
    return pattern.findall(source) if names is None else names
