"""Completion delivery contract."""

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

_HEX = frozenset('0123456789abcdef')
_TERMINAL = frozenset({'anchor', 'verified', 'failed', 'revise'})
_EXPECTED_STATUS = frozenset({'verified', 'anchor'})
_CONFLICT = 'conflict'
_MISSING = 'missing'
_CONFIRMED = 'confirmed'


def _is_int(x):
    return type(x) is int


def _is_hex16(x):
    return isinstance(x, str) and len(x) == 16 and all(c in _HEX for c in x)


def _valid_frame(f):
    if not isinstance(f, dict):
        return False
    if not _is_hex16(f.get('id')) or not _is_hex16(f.get('session')):
        return False
    if 'demo' not in f or f['demo'] is not False:
        return False
    rev = f.get('revision')
    if not _is_int(rev) or not 1 <= rev <= 255:
        return False
    seq = f.get('seq')
    if not _is_int(seq) or seq < 1:
        return False
    rows = f.get('rows')
    if not isinstance(rows, list):
        return False
    results = 0
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            return False
        stage, lane, turn, status, model, effort = row
        if not (_is_int(lane) and lane >= 0 and _is_int(turn) and turn >= 0):
            return False
        if not all(isinstance(v, str) for v in (stage, status, model, effort)):
            return False
        if stage == 'result':
            results += 1
            if results > 1 or lane != 0 or turn != 0:
                return False
    return True


def _result(frame):
    for row in frame['rows']:
        if row[0] == 'result':
            return row
    return None


def _delivery(present, result, older):
    if _native_call is not None:
        try:
            code = _native_call('ccc_delivery', present, result, older)
        except Exception:
            code = None
        if type(code) is int and 0 <= code <= 2:
            return (_MISSING, _CONFIRMED, _CONFLICT)[code]
    if not present:
        return _MISSING
    if result == 2:
        return _CONFLICT
    if older:
        return _MISSING
    if result == 1:
        return _CONFIRMED
    return _CONFLICT


def _match(snapshot, expected):
    # 1. expected
    if not _valid_frame(expected):
        return _CONFLICT
    exp_result = _result(expected)
    if exp_result is None or exp_result[3] not in _EXPECTED_STATUS:
        return _CONFLICT
    status = exp_result[3]
    exp_id = expected['id']
    exp_rev = expected['revision']
    # 2. snapshot structure
    if not isinstance(snapshot, dict):
        return _CONFLICT
    entries = snapshot.get('entries')
    if not isinstance(entries, list):
        return _CONFLICT
    frames = []
    for entry in entries:
        if not isinstance(entry, dict):
            return _CONFLICT
        frame = entry.get('frame')
        if not isinstance(frame, dict):
            return _CONFLICT
        fid = frame.get('id')
        if not _is_hex16(fid):
            return _CONFLICT
        if fid == exp_id:
            frames.append(frame)
    # 3. same-id frames
    seen = set()
    for frame in frames:
        if not _valid_frame(frame):
            return _CONFLICT
        if frame['session'] != expected['session']:
            return _CONFLICT
        rev = frame['revision']
        if rev > exp_rev or rev in seen:
            return _CONFLICT
        seen.add(rev)
    # 4. same revision only
    same = [f for f in frames if f['revision'] == exp_rev]
    if not same:
        return _delivery(0, 0, 0)
    current = same[0]
    row = _result(current)
    # 5-7. Describe the frame and delegate the delivery decision.
    result = 0
    if row is not None:
        if row[3] in _TERMINAL and row[3] != status:
            result = 2
        elif row[3] == status:
            result = 1
    older = int(current['seq'] < expected['seq'])
    return _delivery(1, result, older)


def match(snapshot, expected):
    try:
        return _match(snapshot, expected)
    except Exception:
        return _CONFLICT
