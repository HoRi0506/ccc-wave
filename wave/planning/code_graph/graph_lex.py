"""Language-specific lexical analysis with an optional, validated native scanner."""
import logging
from pathlib import Path
import re

from python_decls import declared_names
from python_edges import imports

LOG = logging.getLogger(__name__)
NATIVE_NAME = 'ccc_graph_lex'
MAX_NATIVE_BYTES = 81920

KEYWORDS = ('class', 'struct', 'interface', 'enum', 'fn', 'def', 'trait', 'type', 'function')
DECL = re.compile(r'\b(?:' + '|'.join(KEYWORDS) + r')\s+(\w+)')
C_FUNC = re.compile(r'^\s*(?:[\w:*&<>]+\s+)+(\w+)\s*\([^;{}]*\)\s*[{;]', re.M)
WORD = re.compile(r'\b\w+\b')

# Keep preprocessor header names but avoid treating ordinary strings or
# comments as file references. This is a hint, not a full language parser.
NON_CODE = re.compile(
    r'(?P<header>^[ \t]*#[ \t]*include[ \t]*["<](?P<name>[^">\n]+)[">])'
    r'|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\\n])*"', re.M)

# JNI can bind via name mangling or runtime registration. A lexical
# match cannot establish that every native implementation is present.
JNI = re.compile(
    r'\bnative\s+[\w.$<>[\]]+\s+\w+\s*\(|\bSystem\s*\.\s*load(?:Library)?\s*\(')

STRIPPED_SUFFIXES = frozenset(
    ('.c', '.h', '.cpp', '.hpp', '.cc', '.hxx', '.cxx', '.java', '.rs'))
C_FUNC_SUFFIXES = frozenset(('.c', '.h', '.cpp', '.hpp', '.cc', '.java'))
NON_WORD_BYTES = bytes(
    value for value in range(256)
    if value >= 128 or not (chr(value).isalnum() or chr(value) == '_'))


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
            LOG.warning('native lexer unavailable, using regex: %r', error)
        return None


# KEYWORDS stays an ordered tuple for DECL; this is its membership lookup.
_KEYWORD_LOOKUP = frozenset(KEYWORDS)


def _decode(source, data, values):
    """Return (symbols, words), or None unless the spans are exactly right."""
    words, symbols = [], []
    previous, previous_end, captured = '', -1, 0
    size = len(source)
    # One shared iterator yields consecutive triples; len(values) is 3 * count.
    it = iter(values)
    for start, end, flag in zip(it, it, it):
        if not previous_end < start < end <= size:
            return None
        # DECL consumes its capture, so a captured keyword starts no new match.
        expected = (not captured and previous in _KEYWORD_LOOKUP
                    and source[previous_end:start].isspace())
        if flag != expected:
            return None
        word = source[start:end]
        words.append(word)
        if flag:
            symbols.append(word)
        previous, previous_end, captured = word, end, flag
    # Spans are disjoint with gaps, so equality with all word bytes proves
    # that every span is a maximal word and that none is missing.
    if ''.join(words).encode('ascii') != data.translate(None, NON_WORD_BYTES):
        return None
    return symbols, set(words)


def _native_scan(source):
    """Return validated (symbols, words), or None when regex must be used."""
    size = len(source)
    if not 1 <= size <= MAX_NATIVE_BYTES or not source.isascii():
        return None
    function = _native_function()
    if function is None:
        return None
    data = source.encode('ascii')
    limit = (size + 1) // 2
    try:
        import ctypes
        output = (ctypes.c_uint32 * (3 * limit))()
        count = function(data, size, output, 3 * limit)
    except Exception as error:  # optional accelerator boundary; regex remains
        LOG.warning('native lexer failed, using regex: %r', error)
        return None
    if type(count) is not int or not 0 <= count <= limit:
        LOG.warning('native lexer returned invalid count %r, using regex', count)
        return None
    result = _decode(source, data, output[:3 * count])
    if result is None:
        LOG.warning('native lexer returned malformed spans, using regex')
    return result


def _scan(source):
    result = _native_scan(source)
    if result is None:
        return DECL.findall(source), set(WORD.findall(source))
    return result


def _strip_non_code(source):
    headers = set()

    def strip_token(match):
        if match.group('header'):
            headers.add(Path(match.group('name')).name)
        return ' '

    return NON_CODE.sub(strip_token, source), headers


def _analyze_python(source):
    # Dependencies come from imports, so only declarations are scanned here.
    symbols = declared_names(source, DECL)
    deps = imports(source, qualified=True)
    if deps is None:
        return symbols, set(), True
    return symbols, set(deps), False


def _analyze_stripped(suffix, source):
    source, headers = _strip_non_code(source)
    symbols, words = _scan(source)
    if suffix in C_FUNC_SUFFIXES:
        symbols += C_FUNC.findall(source)
    words.update(headers)
    return symbols, words, suffix == '.java' and bool(JNI.search(source))


def _analyze_generic(source):
    symbols, words = _scan(source)
    return symbols, words, False


def analyze(name, source):
    """Return (declared symbols, referenced keys, uncertain) for one file."""
    suffix = Path(name).suffix
    if suffix == '.py':
        return _analyze_python(source)
    if suffix in STRIPPED_SUFFIXES:
        return _analyze_stripped(suffix, source)
    return _analyze_generic(source)
