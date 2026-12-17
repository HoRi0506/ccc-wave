"""Dashboard retry explanations derived from verified history."""

import re
from pathlib import Path

import plan
import public_labels

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

_REASONS = {
    "ko": {
        "scope": "범위 변경 재검토",
        "carry": "이전 검토 재사용",
        "empty": "이전 작업 없음",
        "work": "작업 재검토",
        "review": "검토 재확인",
        "approval": "승인 재확인",
        "first": "첫 실행",
    },
    "en": {
        "scope": "Scope change recheck",
        "carry": "Prior review reuse",
        "empty": "No previous work",
        "work": "Work recheck",
        "review": "Review recheck",
        "approval": "Approval recheck",
        "first": "First execution",
    },
    "ja": {
        "scope": "範囲変更の再確認",
        "carry": "以前のレビュー再利用",
        "empty": "前回の作業なし",
        "work": "作業の再確認",
        "review": "レビューの再確認",
        "approval": "承認の再確認",
        "first": "初回実行",
    },
}
_STATUSES = {"verified", "pending", "running", "revise", "anchor", "failed"}
_UNSAFE_TEXT = re.compile(
    r"[^A-Za-z0-9 \u1100-\u11ff\u3131-\u318e\uac00-\ud7a3"
    r"\u3005-\u3007\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]"
)
_STATUS_CODES = {"running": 1, "verified": 2, "failed": 3, "revise": 3, "anchor": 3}
_ODYSSEY_CODES = {"pending": 1, "revise": 2}
_RETRY_KEYS = (None, "work", "review", "approval", "empty", "first")


def _native(name, *args):
    if _native_call is None:
        return None
    try:
        value = _native_call(name, *(int(arg) for arg in args))
    except Exception:
        return None
    return value if type(value) is int else None


def _tasks(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("Invalid snapshot")
    settings = snapshot.get("plan")
    if not isinstance(settings, dict) or settings.get("mode") != "code":
        raise ValueError("Invalid mode")
    assignment = snapshot.get("assignment")
    if not isinstance(assignment, dict):
        raise ValueError("Invalid assignment")
    source = assignment.get("source")
    if not isinstance(source, dict):
        raise ValueError("Invalid source")
    tasks = source.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("Invalid tasks")
    for task in tasks:
        if not isinstance(task, dict) or "id" not in task:
            raise ValueError("Invalid task")
        if not isinstance(task.get("depends_on", []), list):
            raise ValueError("Invalid dependencies")
    return tasks


def _carried_lanes(snapshot, count):
    carry = snapshot["assignment"].get("carry", {})
    if not isinstance(carry, dict):
        raise ValueError("Invalid carry")
    if "lanes" in carry:
        lanes = carry["lanes"]
        if not isinstance(lanes, list):
            raise ValueError("Invalid lanes")
    elif "lane" in carry:
        lanes = [carry["lane"]]
    else:
        lanes = []
    if any(type(lane) is not int or not 1 <= lane <= count for lane in lanes):
        raise ValueError("Invalid lane")
    return set(lanes)


def _history_rows(frame, count):
    if not isinstance(frame, dict) or not isinstance(frame.get("rows"), list):
        raise ValueError("Invalid frame")
    rows = []
    for index, row in enumerate(frame["rows"]):
        if not isinstance(row, list) or not row or not isinstance(row[0], str):
            raise ValueError("Invalid row")
        stage = row[0].casefold()
        if stage not in {"odyssey", "work", "review"}:
            continue
        if len(row) < 4:
            raise ValueError("Invalid row")
        lane, turn, status = row[1:4]
        if type(lane) is not int or type(turn) is not int or turn < 0:
            raise ValueError("Invalid row coordinates")
        if not isinstance(status, str) or status not in _STATUSES:
            raise ValueError("Invalid status")
        if stage == "odyssey":
            if not 0 <= lane <= count:
                raise ValueError("Invalid lane")
        elif not 1 <= lane <= count:
            raise ValueError("Invalid lane")
        rows.append((turn, index, stage, lane, status))
    return rows


def _reason_fallback(rows, lane):
    attempts = [row for row in rows if row[2] in {"work", "review"} and row[3] == lane]
    active = [row for row in attempts if row[4] != "pending"]
    if active:
        latest = max(active)
        if latest[4] in {"failed", "revise", "anchor"}:
            return latest[2]
        if latest[2] == "review" and latest[4] == "verified":
            return "approval"
        return None
    odyssey = [row for row in rows if row[2] == "odyssey" and row[3] in {0, lane}]
    if odyssey and max(odyssey)[4] == "revise":
        return "empty"
    relevant = attempts + odyssey
    if relevant and all(row[4] == "pending" for row in relevant):
        return "first"
    if attempts and all(row[4] == "pending" for row in attempts):
        return "first"
    return None


def _reason(rows, lane):
    attempts = [row for row in rows if row[2] in {"work", "review"} and row[3] == lane]
    odyssey = [row for row in rows if row[2] == "odyssey" and row[3] in {0, lane}]
    latest = max(odyssey) if odyssey else None
    ody = 0 if latest is None else _ODYSSEY_CODES.get(latest[4], 3)
    if not attempts and ody == 1 and any(row[4] != "pending" for row in odyssey):
        return None  # Original policy: older non-pending Odyssey rows block "first".
    top = max((row for row in attempts if row[4] != "pending"), default=None)
    stage = 0 if top is None else (1 if top[2] == "work" else 2)
    status = 0 if top is None else _STATUS_CODES[top[4]]
    code = _native("ccc_retry", stage, status, ody, 1 if attempts else 0)
    if code is None or not 0 <= code < len(_RETRY_KEYS):
        return _reason_fallback(rows, lane)
    return _RETRY_KEYS[code]


def _prefix(reason, brief):
    if not isinstance(brief, str):
        return reason
    sanitized = " ".join(_UNSAFE_TEXT.sub(" ", brief).split())
    candidate = reason + " " + sanitized if sanitized else reason
    if len(candidate) <= 48 and public_labels.valid_brief(candidate):
        return candidate
    return reason


def decorate(folder, history, snapshot, briefs) -> list:
    """Return retry labels, preserving briefs when history cannot be verified.

    Folder and history are independently relative to the process working
    directory. Only the supplied history path is used to locate prior files.
    """
    original = list(briefs)
    try:
        history_path = Path(history).absolute()
        current_tasks = _tasks(snapshot)
        revision = snapshot.get("revision")
        if type(revision) is not int or not 2 <= revision <= 255:
            return original
        if len(original) != len(current_tasks):
            return original
        previous_path = history_path
        if revision >= 3:
            previous_path = history_path / ("revision-" + str(revision - 1))
        previous = plan.load(previous_path / "plan.json")
        frame = plan.load(previous_path / "frame.json")
        previous_tasks = _tasks(previous)
        if "previous_head" not in snapshot:
            return original
        if plan.digest(previous) != snapshot["previous_head"]:
            return original
        if len(previous_tasks) != len(current_tasks):
            return original
        rows = _history_rows(frame, len(current_tasks))
        carried = _carried_lanes(snapshot, len(current_tasks))
        scope_changed = (
            [task["id"] for task in current_tasks]
            != [task["id"] for task in previous_tasks]
            or any(
                current.get("depends_on", []) != previous_task.get("depends_on", [])
                for current, previous_task in zip(current_tasks, previous_tasks)
            )
        )
        locale = snapshot["plan"].get("locale", "ko")
        if not isinstance(locale, str):
            locale = "ko"
        locale = locale.lower().replace("_", "-").split("-", 1)[0]
        reasons = _REASONS.get(locale, _REASONS["ko"])
        result = []
        for lane, brief in enumerate(original, 1):
            if scope_changed:
                key = "scope"
            elif lane in carried:
                key = "carry"
            else:
                key = _reason(rows, lane)
            result.append(_prefix(reasons[key], brief) if key else brief)
        return result
    except Exception:
        # Unreadable or unverified history must not change public labels.
        return original
