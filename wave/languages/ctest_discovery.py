"""Bounded CMake inventory. No expansion, configure step, or test execution."""
from collections import deque
from pathlib import Path
import re

from ctest_signals import classify

MAX_FILES = 32
MAX_BYTES = 65536
COMMAND = re.compile(r'(?m)^[ \t]*([A-Za-z_][A-Za-z_0-9]*)\s*\(')
BRACKET = re.compile(r'\[(=*)\[')
CHILD = re.compile(r'\s*(?:"([A-Za-z0-9_./ +\-]+)"|([A-Za-z0-9_./+\-]+))(?=\s|\))')


def mask(text):
    """Hide comments and string contents without changing command offsets."""
    chars = list(text)
    i = 0
    while i < len(text):
        start = i
        comment = text[i] == '#'
        opening = BRACKET.match(text, i+int(comment))
        if opening:
            end = ']' + opening[1] + ']'
            close = text.find(end, opening.end())
            i = len(text) if close < 0 else close + len(end)
        elif comment:
            close = text.find('\n', i)
            i = len(text) if close < 0 else close
        elif text[i] == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == chr(92) else 1
            i = min(i+1, len(text))
        else:
            i += 1
            continue
        chars[start:i] = ' ' * (i-start)
    return ''.join(chars)


def subdirectory(base, text, offset):
    match = CHILD.match(text, offset)
    if not match:
        return None
    path = Path(match[1] or match[2])
    if path.is_absolute() or '..' in path.parts or len(path.parts) > 16:
        return None
    for part in path.parts:
        if part.startswith('.') or part in ('build','target','node_modules','.git'):
            return None
        base = base/part
        if base.is_symlink() or not base.is_dir():
            return None
    return base


def discover(root):
    pending, visited = deque([root]), {root}
    hints = set()
    limited = False
    while pending:
        folder = pending.popleft()
        path = folder/'CMakeLists.txt'
        try:
            if path.is_symlink() or not path.is_file():
                limited = True
                continue
            with path.open('rb') as stream:
                raw = stream.read(MAX_BYTES+1)
        except OSError:
            limited = True
            continue
        limited |= len(raw) > MAX_BYTES
        text = raw[:MAX_BYTES].decode('utf-8', errors='replace')
        commands = set()
        for match in COMMAND.finditer(mask(text)):
            name = match[1].lower()
            commands.add(name)
            if name == 'include' and re.match(r'\s*CTest\s*\)',text[match.end():],re.I):
                commands.add('enable_testing')
            if name != 'add_subdirectory':
                continue
            try:
                child = subdirectory(folder, text, match.end())
            except OSError:
                child = None
            if child is None or len(visited) >= MAX_FILES:
                limited = True
            elif child not in visited:
                visited.add(child)
                pending.append(child)
        hints.update(classify(commands))
    return dict(hints=sorted(hints), limited=limited, directories=len(visited))
