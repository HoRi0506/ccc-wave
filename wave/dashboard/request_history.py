"""Display-only link from a revised plan to a rejected first run.

외부 어댑터가 명시적인 재계획을 지정한 경우에만 호출하는 순수 판정 함수입니다.
권한 검사나 파일 접근은 하지 않으며, Python 3.9 표준 라이브러리만 사용합니다.
선택적인 native_metrics가 있으면 최종 조건 결합만 위임하고, 없으면 Python으로 판정합니다.
구조가 잘못된 입력(JSON 형태가 맞지 않는 값)에는 예외 대신 False를 반환합니다.
"""

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

_MODES = ('code', 'research')


def _native(name, *args):
    """정수 인자로 native 정책을 호출하고, 사용할 수 없으면 None을 반환합니다."""
    if _native_call is None:
        return None
    try:
        value = _native_call(name, *(int(arg) for arg in args))
    except Exception:
        return None
    return value if type(value) is int else None


def _nonempty(value):
    """strip 후 길이가 양수인 문자열인지 확인합니다."""
    return isinstance(value, str) and len(value.strip()) > 0


def _is_int(value):
    """bool을 제외한 정확한 int인지 확인합니다."""
    return type(value) is int


def _scope_ok(scope):
    # session은 비지 않은 문자열, selection은 dict 또는 None (내부는 검증하지 않음).
    if not isinstance(scope, dict) or 'selection' not in scope:
        return False
    selection = scope['selection']
    return (_nonempty(scope.get('session'))
            and (selection is None or isinstance(selection, dict)))


def _plan_ok(plan):
    # mode는 'code' 또는 'research'. code는 비지 않은 root 필수, research는 root 키 금지.
    if not isinstance(plan, dict):
        return False
    mode = plan.get('mode')
    if not isinstance(mode, str) or mode not in _MODES:
        return False
    if mode == 'code':
        return _nonempty(plan.get('root'))
    return 'root' not in plan


def _titles_ok(titles, tasks):
    size = max(4,len(tasks)+2) if isinstance(tasks,list) else 4
    return (isinstance(titles, list) and len(titles) == size <= 10
            and all(isinstance(t, str) for t in titles)
            and _nonempty(titles[0]) and _nonempty(titles[1]))


def _snapshot_ok(snap):
    return (isinstance(snap, dict) and _scope_ok(snap.get('scope'))
            and _plan_ok(snap.get('plan')) and _titles_ok(snap.get('titles'), snap['plan'].get('tasks')))


def _row_ok(row):
    # [stage, lane, turn, status, model, effort] 6칸, 타입 엄격 검사.
    if not isinstance(row, list) or len(row) != 6:
        return False
    stage, lane, turn, status, model, effort = row
    return (isinstance(stage, str) and _is_int(lane) and _is_int(turn)
            and isinstance(status, str) and isinstance(model, str)
            and isinstance(effort, str))


def _frame_ok(frame):
    if not isinstance(frame, dict):
        return False
    revision = frame.get('revision')
    if not _is_int(revision) or not 1 <= revision < 255:
        return False
    if 'demo' not in frame or frame['demo'] is not False:
        return False
    rows = frame.get('rows')
    if not isinstance(rows, list) or not all(_row_ok(r) for r in rows):
        return False
    if any(r[3] == 'running' for r in rows):
        return False
    results = [r for r in rows if r[0] == 'result']
    return (len(results) == 1 and results[0][1] == 0
            and results[0][3] in ('anchor', 'failed', 'revise'))


def eligible(previous, current, frame):
    """이전 실행과 현재 재계획을 표시용으로 연결할 수 있으면 True를 반환합니다."""
    if not (_snapshot_ok(previous) and _snapshot_ok(current)):
        return False
    if not _frame_ok(frame):
        return False
    number = previous.get('revision', 1)
    if not _is_int(number):
        return False
    p_plan, c_plan = previous['plan'], current['plan']
    # scope는 추가 키를 허용하되 dict 전체가 동일해야 합니다.
    # research 모드는 root가 없으므로 root 조건을 참으로 둡니다(혼합 모드는 mode 조건이 거짓).
    # 앞 두 제목만 같아야 하며 뒤 칸(작업 제목)은 달라도 됩니다.
    checks = (
        frame['revision'] == number,
        previous['scope'] == current['scope'],
        p_plan['mode'] == c_plan['mode'],
        p_plan['mode'] != 'code' or p_plan['root'] == c_plan.get('root'),
        previous['titles'][:2] == current['titles'][:2],
    )
    result = _native('ccc_history', *checks)
    if result in (0, 1):
        return result == 1
    return all(checks)
