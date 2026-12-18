"""Optional struct-returning counts export and owned ctypes row buffers."""

import struct

_SYMBOL = "ccc_sum_batch"
_COUNT_LIMIT = 10 ** 12
_ROW_STRUCT = struct.Struct('=qqqq')


def pack_rows(rows, row_count, ctypes):
    """Validate and pack rows directly into one owned c_int64 array.

    The count is a snapshot supplied by the adapter. Both the number packed
    and the final list length must match it before the buffer can be used.
    """
    if type(rows) is not list or type(row_count) is not int:
        return None
    if not 0 <= row_count <= 2 ** 63 - 1 or len(rows) != row_count:
        return None
    try:
        if ctypes.sizeof(ctypes.c_int64) != 8:
            return None
        array = (ctypes.c_int64 * (row_count * 4))()
        pack_into = _ROW_STRUCT.pack_into
        packed = 0
        for row in rows:
            if packed >= row_count or type(row) is not tuple or len(row) != 4:
                return None
            first, second, third, fourth = row
            if (type(first) is not int or type(second) is not int
                    or type(third) is not int or type(fourth) is not int):
                return None
            pack_into(array, packed * 32, first, second, third, fourth)
            packed += 1
        if packed != row_count or len(rows) != row_count:
            return None
        return array
    except (struct.error, TypeError, ValueError, OverflowError, MemoryError):
        return None


def prepare_rows(rows, row_count, ctypes, valid_rows):
    """Pack tiny and large inputs directly; retain validation for 3..63 rows."""
    if 1 <= row_count <= 2 or row_count >= 64:
        return pack_rows(rows, row_count, ctypes)
    if not valid_rows(rows):
        return None
    cells = [cell for row in rows for cell in row]
    if len(cells) != row_count * 4 or len(rows) != row_count:
        return None
    return (ctypes.c_int64 * len(cells))(*cells)


def _sum_scalar(rows, fields, row_count, array, call):
    """Retain the owned buffer and check list size before each scalar call."""
    results = []
    for field in fields:
        if len(rows) != row_count:
            return None
        result = call("ccc_sum", field, row_count, array)
        if result is None:
            return None
        results.append(result)
    return tuple(results)


def sum_rows(rows, fields, row_count, ctypes, load, valid_rows, valid_array, call):
    """Prepare one owned buffer and borrow it for synchronous native calls."""
    functions = load()
    if functions is None:
        return None
    array = prepare_rows(rows, row_count, ctypes, valid_rows)
    if array is None or not valid_array(array, row_count):
        return None
    if len(rows) != row_count:
        return None
    try:
        results = sum_columns(functions, fields, row_count, array)
    except Exception:
        results = None
    if results is not None:
        return results
    return _sum_scalar(rows, fields, row_count, array, call)


def bind(library, functions, ctypes):
    """Bind the optional export without disabling any existing exports."""
    try:
        function = getattr(library, _SYMBOL, None)
        if function is None:
            return

        class Counts(ctypes.Structure):
            _fields_ = [
                ("input", ctypes.c_int64),
                ("output", ctypes.c_int64),
                ("cached", ctypes.c_int64),
                ("written", ctypes.c_int64),
            ]

        function.argtypes = [ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)]
        function.restype = Counts
        functions[_SYMBOL] = function
    except Exception:
        return


def sum_columns(functions, fields, row_count, array):
    """Borrow the adapter's validated buffer, returning None to request fallback.

    Only exact tuples of two through four exact field indices use batching.
    The adapter retains ownership of the array throughout the synchronous call.
    """
    if type(fields) is not tuple:
        return None
    field_count = len(fields)
    if not 2 <= field_count <= 4:
        return None
    for field in fields:
        if type(field) is not int or not 0 <= field < 4:
            return None
    try:
        function = functions.get(_SYMBOL)
        if function is None:
            return None
        result = function(row_count, array)
        if type(result) is not function.restype:
            return None
        values = (result.input, result.output, result.cached, result.written)
        for value in values:
            if type(value) is not int or not -1 <= value <= _COUNT_LIMIT:
                return None
        if fields == (0, 1, 2):
            return (values[0], values[1], values[2])
        if fields == (0, 2, 3):
            return (values[0], values[2], values[3])
        if fields == (0, 2):
            return (values[0], values[2])
        if field_count == 2:
            return (values[fields[0]], values[fields[1]])
        if field_count == 3:
            return (values[fields[0]], values[fields[1]], values[fields[2]])
        return (values[fields[0]], values[fields[1]],
                values[fields[2]], values[fields[3]])
    except Exception:
        return None
