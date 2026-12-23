"""Compare installed native exports with their callable Python bindings."""

import ctypes
from pathlib import Path
import re
import subprocess
import uuid


_NAME = re.compile(r"ccc_[A-Za-z0-9_]+", re.ASCII)
_FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*", re.ASCII)
_TYPES = (
    ("i", ctypes.c_int64),
    ("b", ctypes.c_char_p),
    ("p", ctypes.POINTER(ctypes.c_int64)),
    ("u", ctypes.POINTER(ctypes.c_uint32)),
    ("v", ctypes.c_void_p),
)
_REQUIRED_TESTS = (
    "source_abi::source_mutations::mutated_source_copies_fail_for_specific_reasons",
    "source_abi::source_mutations::snapshot_rejects_symbolic_links",
)


# CFUNCTYPE caches by prototype, so identity matches only this exact callback.
# Kept out of _TYPES because it is valid as an argument, never as a return.
_CALLBACK = ctypes.CFUNCTYPE(ctypes.c_int64, ctypes.c_int64, ctypes.c_int64)


def _type_code(value):
    if value is _CALLBACK:
        return "f"
    for code, native_type in _TYPES:
        if value is native_type:
            return code
    raise ValueError("Missing or unsupported ctypes type: {!r}".format(value))


def _return_code(value):
    for code, native_type in _TYPES:
        if value is native_type:
            return code
    if not isinstance(value, type) or not issubclass(value, ctypes.Structure):
        raise ValueError("Missing or unsupported return type: {!r}".format(value))
    fields = getattr(value, "_fields_", None)
    if not isinstance(fields, (list, tuple)) or not fields:
        raise ValueError("Structure return requires nonempty field metadata")
    width = ctypes.sizeof(ctypes.c_int64)
    if (
        ctypes.sizeof(value) != len(fields) * width
        or ctypes.alignment(value) != ctypes.alignment(ctypes.c_int64)
    ):
        raise ValueError("Structure return has an invalid size or alignment")
    names = []
    for index, field in enumerate(fields):
        if not isinstance(field, (list, tuple)) or len(field) != 2:
            raise ValueError("Malformed structure field or forbidden bitfield")
        name, field_type = field
        if (
            not isinstance(name, str)
            or _FIELD_NAME.fullmatch(name) is None
            or name in names
            or field_type is not ctypes.c_int64
        ):
            raise ValueError("Invalid structure field: {!r}".format(field))
        descriptor = getattr(value, name, None)
        if (
            getattr(descriptor, "offset", None) != index * width
            or getattr(descriptor, "size", None) != width
        ):
            raise ValueError("Structure field has an invalid layout: " + name)
        names.append(name)
    return ",".join(names)


def _signature(name, function):
    try:
        arguments = getattr(function, "argtypes", None)
        if not isinstance(arguments, (list, tuple)):
            raise ValueError("Missing or malformed argtypes")
        argument_codes = "".join(_type_code(argument) for argument in arguments)
        return_code = _return_code(getattr(function, "restype", None))
        return argument_codes + ">" + return_code
    except (AttributeError, TypeError, ValueError) as error:
        raise RuntimeError(
            "Invalid native signature for {}: {}".format(name, error)
        ) from error


def _captured(arguments, label):
    try:
        return subprocess.run(
            arguments,
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8",
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            "{} failed ({})\nstdout:\n{}\nstderr:\n{}".format(
                label, error.returncode, error.stdout, error.stderr,
            )
        ) from error


def _run_tests(root, source):
    tests = Path(root) / "binding-audit-tests-{}".format(uuid.uuid4().hex)
    _captured(
        [
            "rustc", "--edition=2024", "-D", "warnings", "--test",
            str(source), "-o", str(tests),
        ],
        "Binding audit test compilation",
    )
    listed = _captured([str(tests), "--list"], "Binding audit test listing")
    suffix = ": test"
    names = set()
    for line in listed.stdout.splitlines():
        if line.endswith(suffix):
            names.add(line[:-len(suffix)])
    missing = [name for name in _REQUIRED_TESTS if name not in names]
    if missing:
        raise RuntimeError(
            "Binding audit tests not found: {}\nlisted:\n{}".format(
                ", ".join(missing), listed.stdout,
            )
        )
    subprocess.run([str(tests)], check=True)


def build(root):
    destination = Path(root) / "binding-audit"
    source = Path(__file__).resolve().with_suffix(".rs")
    _captured(
        ["rustc", "--edition=2024", str(source), "-o", str(destination)],
        "Binding audit compilation",
    )
    subprocess.run(
        [
            str(destination), "--check-source",
            str(Path(__file__).resolve().parents[2]), str(root),
        ],
        check=True,
    )
    _run_tests(root, source)
    return destination


def _wire(functions):
    if not isinstance(functions, dict):
        raise RuntimeError("Binding audit requires a native function dictionary")
    if not functions:
        raise RuntimeError("Binding audit found no native bindings")
    signatures = {}
    for name, function in functions.items():
        if not isinstance(name, str) or _NAME.fullmatch(name) is None:
            raise RuntimeError("Malformed native binding name: {!r}".format(name))
        if not callable(function):
            raise RuntimeError("Native binding is not callable: " + name)
        signatures[name] = _signature(name, function)
    return "".join(
        "{}\t{}\n".format(name, signatures[name]) for name in sorted(signatures)
    ), len(signatures)


def _verify(helper, library, functions, commit=None):
    wire, count = _wire(functions)
    arguments = [str(helper), str(library)]
    if commit is not None:
        arguments.append(commit)
    result = subprocess.run(
        arguments, input=wire,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", check=False,
    )
    if result.returncode != 0:
        label = "Binding audit" if commit is None else "Prior binding audit " + commit
        raise RuntimeError(
            "{} failed ({})\nstdout:\n{}\nstderr:\n{}".format(
                label, result.returncode, result.stdout, result.stderr,
            )
        )
    return count


def verify(helper, native_metrics):
    functions = native_metrics._load()
    count = _verify(helper, native_metrics._library_path(), functions)
    print("PASS: binding audit ({} callable ccc_* bindings)".format(count))


def verify_prior(helper, native_metrics, prior_library, commit):
    if not isinstance(commit, str) or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise RuntimeError("Prior binding audit requires a full commit string")
    library = Path(prior_library)
    if not library.is_absolute():
        raise RuntimeError("Prior binding audit requires an absolute library path")
    library = str(library)
    lib = ctypes.CDLL(library)
    functions = native_metrics._bind(lib)
    count = _verify(helper, library, functions, commit)
    print("PASS: prior binding audit ({}: {} callable ccc_* bindings)".format(commit, count))
