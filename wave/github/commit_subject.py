"""Korean commit subjects.

Pure helpers to compose and validate commit subject lines of the form
``kind: summary`` where the summary contains at least one precomposed
Hangul syllable.
"""

__all__ = ["KINDS", "compose", "validate"]

KINDS = frozenset(
    (
        "fix",
        "feat",
        "refactor",
        "docs",
        "test",
        "chore",
        "perf",
        "build",
        "ci",
        "style",
        "revert",
    )
)

_SEPARATOR = ": "


def _require_str(value, name):
    if type(value) is not str:
        raise ValueError("%s must be str" % name)


def _has_hangul_syllable(text):
    for ch in text:
        if "\uac00" <= ch <= "\ud7a3":
            return True
    return False


def _check_kind(kind):
    _require_str(kind, "kind")
    if kind not in KINDS:
        raise ValueError("invalid kind")


def _check_summary(summary):
    _require_str(summary, "summary")
    if not summary:
        raise ValueError("summary must be nonempty")
    if not summary.isprintable():
        raise ValueError("summary must be printable")
    if summary.strip() != summary:
        raise ValueError("summary must not have surrounding whitespace")
    if not _has_hangul_syllable(summary):
        raise ValueError("summary must contain a Hangul syllable")


def compose(kind, summary):
    """Return ``kind + ': ' + summary`` or raise ValueError."""
    _check_kind(kind)
    _check_summary(summary)
    return kind + _SEPARATOR + summary


def validate(subject):
    """Return ``subject`` unchanged if compose could produce it, else raise ValueError."""
    _require_str(subject, "subject")
    index = subject.find(_SEPARATOR)
    if index < 0:
        raise ValueError("missing separator")
    kind = subject[:index]
    summary = subject[index + len(_SEPARATOR):]
    if compose(kind, summary) != subject:
        raise ValueError("invalid subject")
    return subject
