"""Compare installed usage files and native results without importing usage code."""

from pathlib import Path


_FILES = (
    "event_summary.py", "reply_patterns.py", "message_phase.py", "phase_filter.py",
)


def _read_file(path, role):
    try:
        return path.read_bytes()
    except FileNotFoundError as error:
        raise RuntimeError("Installed usage parity: missing {} file: {}".format(
            role, path)) from error
    except OSError as error:
        raise RuntimeError("Installed usage parity: cannot read {} file: {}".format(
            role, path)) from error


def verify_files(scripts):
    source = Path(__file__).resolve().parents[2] / "wave" / "usage"
    installed = Path(scripts) / "wave"
    for name in _FILES:
        source_path = source / name
        installed_path = installed / name
        if _read_file(source_path, "source") != _read_file(installed_path, "installed"):
            raise RuntimeError(
                "Installed usage parity: byte mismatch: {} versus {}".format(
                    source_path, installed_path))


def _expected_turn(tags):
    if not 1 <= len(tags) <= 8192:
        return -1
    if any(tag > 1 for tag in tags):
        return -1
    positions = [index + 1 for index, tag in enumerate(tags) if tag == 1]
    return positions[0] if len(positions) == 1 else 0


def _expected_phase(tags):
    if not 1 <= len(tags) <= 8192:
        return -1
    if any(tag > 3 for tag in tags):
        return -1
    if all(tag == 0 for tag in tags):
        return 0
    if tags[-1] == 2 and all(tag == 1 for tag in tags[:-1]):
        return len(tags)
    return -2


def _cases():
    for value in range(256):
        yield "single tag {}".format(value), bytes((value,))
    for length in (0, 1, 2, 3, 63, 64, 8192, 8193):
        for value in range(5):
            yield "uniform tag {}".format(value), bytes((value,)) * length
        if not length:
            continue
        for position in sorted({0, length // 2, length - 1}):
            yield "unique turn at {}".format(position + 1), (
                b"\x00" * position + b"\x01" + b"\x00" * (length - position - 1))
        yield "final phase", b"\x01" * (length - 1) + b"\x02"
        yield "zero prefix then final", b"\x00" * (length - 1) + b"\x02"
        yield "invalid tail after turns", b"\x01" * (length - 1) + b"\xff"
        if length < 2:
            continue
        yield "duplicate endpoints", b"\x01" + b"\x00" * (length - 2) + b"\x01"
        yield "rejected then invalid tail", b"\x02" + b"\x00" * (length - 2) + b"\x04"
        yield "reserved then invalid tail", b"\x03" + b"\x00" * (length - 2) + b"\x04"
        yield "reserved before final", b"\x03" + b"\x01" * (length - 2) + b"\x02"
        yield "final before trailing zero", b"\x01" * (length - 2) + b"\x02\x00"
        yield "zero before phased final", b"\x00" + b"\x01" * (length - 2) + b"\x02"


def verify_runtime(native_metrics):
    functions = native_metrics._load()
    if not isinstance(functions, dict):
        raise RuntimeError("Installed usage parity: native metrics did not load a dictionary")
    checks = (
        ("ccc_turn_index", _expected_turn),
        ("ccc_message_phase", _expected_phase),
    )
    for name, expected in checks:
        if not callable(functions.get(name)):
            raise RuntimeError("Installed usage parity: required native function missing: " + name)
    for name, expected in checks:
        function = functions[name]
        for label, tags in _cases():
            wanted = expected(tags)
            actual = function(tags, len(tags))
            context = "{} ({}; length {})".format(name, label, len(tags))
            if type(actual) is not int:
                raise RuntimeError("Installed usage parity: {} returned {}, expected int".format(
                    context, type(actual).__name__))
            if actual != wanted:
                raise RuntimeError("Installed usage parity: {}: expected {}, got {}".format(
                    context, wanted, actual))
    print("PASS: installed usage parity")
