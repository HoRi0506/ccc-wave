"""Isolated helper for resource_watch: block on one event, then write one byte.

Run as a file with -I -S -B: only the standard library and installed siblings
are importable. Any failure ends the process without the ready byte.
"""

import ctypes
import fcntl
import os
import sys
import threading
from pathlib import Path

READY = b"1"
_PRESSURE_NORMAL = 1
_HANDLER = ctypes.CFUNCTYPE(None, ctypes.c_void_p)
# libdispatch may call these at any time until the process ends.
_LIVE_CALLBACKS = []


def _exit_with_parent():
    """The parent holds the other end of stdin, so EOF means it is gone."""
    try:
        while os.read(0, 1):
            pass
    finally:
        os._exit(0)


def wait_slot():
    import runner_lock

    folder = Path.home() / "Library/Application Support/CCC/parallel-slot"
    descriptor = runner_lock._open_validated(folder / ".runner.lock", create=False)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_SH)
        # Release before signalling so the consumer can take the slot at once.
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def _libdispatch():
    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    pointer, word = ctypes.c_void_p, ctypes.c_size_t
    signatures = {
        "dispatch_get_global_queue": (pointer, [ctypes.c_ssize_t, word]),
        "dispatch_source_create": (pointer, [pointer, word, word, pointer]),
        "dispatch_source_set_event_handler_f": (None, [pointer, _HANDLER]),
        "dispatch_source_set_registration_handler_f": (None, [pointer, _HANDLER]),
        "dispatch_resume": (None, [pointer]),
    }
    for name, (result, arguments) in signatures.items():
        function = getattr(library, name)
        function.restype = result
        function.argtypes = arguments
    return library


def _pressure_type(library):
    """Address of the opaque DISPATCH_SOURCE_TYPE_MEMORYPRESSURE object."""
    symbol = ctypes.c_char.in_dll(library, "_dispatch_source_type_memorypressure")
    return ctypes.addressof(symbol)


def _level(memory_pressure):
    try:
        return memory_pressure.mac_level()
    except OSError as error:
        # Unknown is not normal; the registered event can still arrive.
        print(f"memory level unavailable: {error}", file=sys.stderr)
        return None


def wait_memory():
    if sys.platform.startswith("linux"):
        import linux_memory_wake

        return linux_memory_wake.wait_memory()

    import memory_pressure

    library = _libdispatch()
    registered, ready = threading.Event(), threading.Event()
    on_registered = _HANDLER(lambda _context: registered.set())
    on_normal = _HANDLER(lambda _context: ready.set())
    _LIVE_CALLBACKS.extend((on_registered, on_normal))
    source = library.dispatch_source_create(
        _pressure_type(library),
        0,
        _PRESSURE_NORMAL,
        library.dispatch_get_global_queue(0, 0),
    )
    if not source:
        raise OSError("memory pressure source unavailable")
    library.dispatch_source_set_registration_handler_f(source, on_registered)
    library.dispatch_source_set_event_handler_f(source, on_normal)
    library.dispatch_resume(source)
    # Registration is asynchronous: checking the level only afterwards means a
    # return to normal is seen either here or by the event handler.
    registered.wait()
    if _level(memory_pressure) != _PRESSURE_NORMAL:
        ready.wait()


_WAITERS = {"slot": wait_slot, "memory": wait_memory}


def main(arguments):
    if len(arguments) != 1 or arguments[0] not in _WAITERS:
        return 2
    threading.Thread(target=_exit_with_parent, daemon=True).start()
    _WAITERS[arguments[0]]()
    os.write(1, READY)
    return 0


if __name__ == "__main__":
    # Isolated mode omits the script directory, where installed siblings live.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    # Skip interpreter teardown: libdispatch may still be running a callback.
    os._exit(main(sys.argv[1:]))
