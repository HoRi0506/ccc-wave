"""Validate bounded SCIP JSON evidence against a scoped source snapshot."""
import hashlib
import json
import math
from pathlib import Path
import sys

from session_scope import active, allowed as check_scope
from symbol_preview import snapshot


_ERROR = 'invalid SCIP evidence'
_MISSING = object()
_MAX_DEPTH = 64


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def _object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _reject(value):
    raise ValueError(_ERROR)


def _float(value):
    number = float(value)
    _require(math.isfinite(number))
    return number


def _alias(item, camel, snake, default=_MISSING):
    _require(not (camel in item and snake in item))
    return item.get(camel, item.get(snake, default))


def _positive(value):
    _require(value.isascii() and value.isdecimal())
    number = int(value)
    _require(number > 0)
    return number - 1


def _boundaries(text):
    result = []
    lines = text.split('\n')
    for index, line in enumerate(lines):
        if index < len(lines) - 1 and line.endswith('\r'):
            line = line[:-1]
        points, offset = {0}, 0
        for character in line:
            offset += 2 if ord(character) > 0xffff else 1
            points.add(offset)
        result.append(points)
    return result


def _check_nesting(text):
    """Bound container nesting before invoking the interpreter's JSON parser."""
    depth, quoted, escaped = 0, False, False
    for character in text:
        if quoted:
            if escaped:
                escaped = False
            elif character == '\\':
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in '[{':
            depth += 1
            _require(depth <= _MAX_DEPTH)
        elif character in ']}':
            depth -= 1
            _require(depth >= 0)
    _require(depth == 0 and not quoted)


def _read():
    _require(not sys.stdin.isatty())
    data = sys.stdin.buffer.read(1048577)
    _require(type(data) is bytes and len(data) <= 1048576)
    text = data.decode('utf-8')
    _check_nesting(text)
    return json.loads(text, object_pairs_hook=_object,
                      parse_constant=_reject, parse_float=_float)


def _command(args):
    _require(isinstance(args, (list, tuple)) and len(args) >= 5)
    _require(all(type(value) is str for value in args) and args[4] == '--')
    root = Path(args[0])
    _require(root.is_absolute() and root.is_dir() and root.resolve() == root
             and root != Path(root.anchor) and root != Path.home().resolve())
    check_scope(root, active())
    names = [args[1]] + list(args[5:])
    _require(1 <= len(names) <= 12 and all(names)
             and len(set(names)) == len(names))
    cursor_line, cursor_column = _positive(args[2]), _positive(args[3])
    hashes = snapshot(root, names).copy()
    payload = _read()
    _require(type(payload) is dict)
    documents = payload.get('documents')
    _require(type(documents) is list and len(documents) == len(names))
    seen, occurrences, total = set(), [], 0
    target_boundaries = None
    for document in documents:
        _require(type(document) is dict)
        name = _alias(document, 'relativePath', 'relative_path')
        _require(type(name) is str and name in names and name not in seen)
        seen.add(name)
        encoding = _alias(document, 'positionEncoding', 'position_encoding')
        _require((type(encoding) is int and encoding == 2)
                 or (type(encoding) is str
                     and encoding == 'UTF16CodeUnitOffsetFromLineStart'))
        text = document.get('text')
        _require(type(text) is str)
        _require(hashlib.sha256(text.encode('utf-8')).hexdigest() == hashes[name])
        boundaries = _boundaries(text)
        if name == names[0]:
            target_boundaries = boundaries
        items = document.get('occurrences')
        _require(type(items) is list)
        total += len(items)
        _require(total <= 4096)
        for item in items:
            _require(type(item) is dict)
            symbol = item.get('symbol')
            roles = _alias(item, 'symbolRoles', 'symbol_roles', 0)
            span = item.get('range')
            _require(type(symbol) is str and bool(symbol))
            _require(type(roles) is int and roles >= 0)
            _require(type(span) is list and len(span) == 3
                     and all(type(value) is int for value in span))
            line, start, end = span
            _require(0 <= line < len(boundaries) and 0 <= start < end)
            _require(start in boundaries[line] and end in boundaries[line])
            occurrences.append((name, symbol, roles, line, start, end))
    _require(seen == set(names) and target_boundaries is not None)
    _require(cursor_line < len(target_boundaries)
             and cursor_column in target_boundaries[cursor_line])
    definitions = [item for item in occurrences
                   if item[0] == names[0] and item[2] & 1
                   and item[3] == cursor_line and item[4] <= cursor_column < item[5]]
    _require(len(definitions) == 1)
    symbol = definitions[0][1]
    positions = {(name, line + 1, start + 1)
                 for name, found, roles, line, start, end in occurrences
                 if found == symbol and not roles & 1
                 and (not symbol.startswith('local ') or name == names[0])}
    order = {name: index for index, name in enumerate(names)}
    positions = sorted(positions, key=lambda item: (order[item[0]], item[1], item[2]))
    result = dict(state='advisory', engine='scip', dispatchable=False, model_calls=0,
                  source_sha256=hashes,
                  references=[dict(path=name, line=line, column=column)
                              for name, line, column in positions[:100]],
                  limited=len(positions) > 100)
    _require(snapshot(root, names) == hashes)
    return result


def command(args):
    try:
        return _command(args)
    except (ValueError, OSError, RuntimeError, OverflowError, AttributeError):
        raise ValueError(_ERROR) from None
