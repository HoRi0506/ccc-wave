"""Compare installed native exports with their callable Python bindings."""

from pathlib import Path
import re
import subprocess


_NAME = re.compile(r"ccc_[A-Za-z0-9_]+", re.ASCII)


def build(root):
    destination = Path(root) / "binding-audit"
    source = Path(__file__).resolve().with_suffix(".rs")
    try:
        subprocess.run(
            ["rustc", "--edition=2024", str(source), "-o", str(destination)],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8",
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            "Binding audit compilation failed ({})\nstdout:\n{}\nstderr:\n{}".format(
                error.returncode, error.stdout, error.stderr,
            )
        ) from error
    return destination


def verify(helper, native_metrics):
    functions = native_metrics._load()
    if not isinstance(functions, dict):
        raise RuntimeError("Binding audit requires a native function dictionary")
    if not functions:
        raise RuntimeError("Binding audit found no native bindings")
    for name, function in functions.items():
        if not isinstance(name, str) or _NAME.fullmatch(name) is None:
            raise RuntimeError("Malformed native binding name: {!r}".format(name))
        if not callable(function):
            raise RuntimeError("Native binding is not callable: " + name)
    result = subprocess.run(
        [str(helper), str(native_metrics._library_path())],
        input="".join(name + "\n" for name in sorted(functions)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Binding audit failed ({})\nstdout:\n{}\nstderr:\n{}".format(
                result.returncode, result.stdout, result.stderr,
            )
        )
    print("PASS: binding audit ({} callable ccc_* bindings)".format(len(functions)))
