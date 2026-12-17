"""Advisory structure review for non-Python sources (linear heuristics, no I/O)."""

import os

FILE_LIMIT = 250
FUNCTION_LIMIT = 60
SIGNATURE_LIMIT = 1024

RUST = frozenset({".rs"})
JS_FAMILY = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"})
C_FAMILY = frozenset({".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".java"})
NON_PYTHON = RUST | JS_FAMILY | C_FAMILY
SUPPORTED = NON_PYTHON | {".py"}

REJECT_WORDS = frozenset({
    "if", "else", "for", "while", "do", "switch", "case", "catch", "try",
    "return", "new", "delete", "throw", "goto", "sizeof", "synchronized",
    "typedef", "using", "namespace", "foreach", "default",
})
PREFIX_EXTRA = frozenset(" \t*&[]<>:,@~")


def _ident(ch):
    return ch.isalnum() or ch in "_$"


def _blank(text, start, end):
    return "".join("\n" if c == "\n" else " " for c in text[start:end])


def _rust_char(text, i):
    n = len(text)
    return (i + 2 < n and text[i + 2] == "'") or (i + 1 < n and text[i + 1] == "\\")


def _string_end(text, i, quote, multiline):
    n = len(text)
    j = i + 1
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == quote:
            return j + 1
        if c == "\n" and not multiline:
            return j
        j += 1
    return n


def _mask(text, rust):
    """Replace comments and quoted literals with spaces, keeping newlines."""
    out = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif ch == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(_blank(text, i, j))
            i = j
        elif ch in "\"'`" and not (ch == "'" and rust and not _rust_char(text, i)):
            multiline = ch == "`" or (rust and ch == '"')
            j = _string_end(text, i, ch, multiline)
            out.append(_blank(text, i, j))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _skip(line, i, end, chars):
    while i < end and line[i] in chars:
        i += 1
    return i


def _skip_back(line, j, chars):
    while j > 0 and line[j - 1] in chars:
        j -= 1
    return j


def _ident_end(line, i, end):
    while i < end and _ident(line[i]):
        i += 1
    return i


def _find_word(line, word, end):
    start = 0
    while True:
        at = line.find(word, start, end)
        if at < 0:
            return -1
        after = at + len(word)
        if (at == 0 or not _ident(line[at - 1])) and after < end and not _ident(line[after]):
            return after
        start = after


def _keyword_name(line, end, keyword):
    """Name following `fn` or `function`, followed by `(` or generics."""
    after = _find_word(line, keyword, end)
    if after < 0:
        return None
    i = _skip(line, after, end, " \t*")
    j = _ident_end(line, i, end)
    if j == i or line[i].isdigit():
        return None
    k = _skip(line, j, end, " \t")
    if k < end and line[k] in "(<" and line.find(")", k, end) >= 0:
        return line[i:j]
    return None


def _skip_generic(line, j):
    depth = 0
    k = j
    while k > 0:
        c = line[k - 1]
        if c == ">":
            depth += 1
        elif c == "<":
            depth -= 1
            if depth == 0:
                return k - 1
        k -= 1
    return 0


def _valid_prefix(line, end):
    words = []
    current = []
    for k in range(end + 1):
        c = line[k] if k < end else " "
        if _ident(c):
            current.append(c)
        elif c not in PREFIX_EXTRA:
            return False
        elif current:
            words.append("".join(current))
            current = []
    return bool(words) and not any(w in REJECT_WORDS for w in words)


def _c_name(line, end):
    """Name of a C, C++ or Java style definition with a type prefix."""
    paren = line.find("(", 0, end)
    if paren <= 0 or line.find(")", paren, end) < 0:
        return None
    j = _skip_back(line, paren, " \t")
    if j > 0 and line[j - 1] == ">":
        j = _skip_back(line, _skip_generic(line, j), " \t")
    i = j
    while i > 0 and _ident(line[i - 1]):
        i -= 1
    if i == j or line[i].isdigit():
        return None
    name = line[i:j]
    if name in REJECT_WORDS or not _valid_prefix(line, i):
        return None
    return name


def _signature_name(line, ext):
    if len(line) > SIGNATURE_LIMIT:
        return None
    stripped = line.rstrip()
    if not stripped.endswith("{"):
        return None
    end = len(stripped) - 1
    if ext in RUST:
        return _keyword_name(line, end, "fn")
    if ext in JS_FAMILY:
        return _keyword_name(line, end, "function")
    return _c_name(line, end)


def _long_functions(path, lines, ext):
    found = set()
    stack = []
    for number, line in enumerate(lines):
        name = _signature_name(line, ext)
        opener = line.rfind("{") if name else -1
        for index, ch in enumerate(line):
            if ch == "{":
                stack.append((name, number) if index == opener else None)
            elif ch == "}" and stack:
                entry = stack.pop()
                if entry and number - entry[1] + 1 > FUNCTION_LIMIT:
                    found.add("%s:%s" % (path, entry[0]))
    return found


def _analyze(path, source, ext):
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return False, set()
    lines = _mask(text, ext in RUST).split("\n")
    if text.endswith("\n"):
        lines.pop()
    return len(lines) > FILE_LIMIT, _long_functions(path, lines, ext)


def extend(report, changes):
    """Return a new report merging non-Python structure findings."""
    result = dict(report) if report else {}
    large_files = set(result.get("large_files") or [])
    large_functions = set(result.get("large_functions") or [])
    checked = 0
    for path, source in (changes or {}).items():
        ext = os.path.splitext(str(path))[1].lower()
        if ext not in SUPPORTED:
            continue
        checked += 1
        if ext not in NON_PYTHON or not isinstance(source, str):
            continue
        big, functions = _analyze(path, source, ext)
        if big:
            large_files.add(path)
        large_functions.update(functions)
    result["large_files"] = sorted(large_files, key=str)
    result["large_functions"] = sorted(large_functions, key=str)
    result["new_cycles"] = list(result.get("new_cycles") or [])
    result["unparsed"] = list(result.get("unparsed") or [])
    result["checked_files"] = checked
    return result
