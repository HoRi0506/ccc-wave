"""Optional struct-returning counts export and owned ctypes row buffers."""

import ctypes
import struct

_SYMBOL = "ccc_sum_batch"
_REPORT_SYMBOL = "ccc_report_pairs"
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
    """Pack nonempty inputs directly; retain validation for zero rows."""
    if row_count > 0:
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
    """Bind each optional export independently with its own return ABI."""
    try:
        function = getattr(library, "ccc_cache_detail", None)
        if function is not None:
            class CacheDetail(ctypes.Structure):
                _fields_ = [
                    ("state", ctypes.c_int64),
                    ("uncached", ctypes.c_int64),
                    ("fresh", ctypes.c_int64),
                ]
            function.argtypes = [ctypes.c_int64, ctypes.c_int64, ctypes.c_int64]
            function.restype = CacheDetail
            functions["ccc_cache_detail"] = function
    except Exception:
        pass
    for symbol in ("ccc_cost_sum", "ccc_storage_groups"):
        try:
            function = getattr(library, symbol, None)
            if function is not None:
                function.argtypes = [
                    ctypes.c_int64, ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)]
                function.restype = ctypes.c_int64
                functions[symbol] = function
        except Exception:
            continue
    try:
        class Counts(ctypes.Structure):
            _fields_ = [
                ("input", ctypes.c_int64),
                ("output", ctypes.c_int64),
                ("cached", ctypes.c_int64),
                ("written", ctypes.c_int64),
            ]
    except Exception:
        return
    for symbol in (_SYMBOL, _REPORT_SYMBOL, "ccc_cache_triples",
                   "ccc_provider_usage"):
        try:
            function = getattr(library, symbol, None)
            if function is None:
                continue
            function.argtypes = [ctypes.c_int64, ctypes.POINTER(ctypes.c_int64)]
            function.restype = Counts
            functions[symbol] = function
        except Exception:
            continue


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


def _merge_report(function, row_count, array, present, totals, limit):
    result = function(row_count, array)
    if type(result) is not function.restype:
        return False
    values = (result.input, result.output, result.cached, result.written)
    for offset, bit in ((0, 1), (2, 2)):
        total, cached = values[offset], values[offset + 1]
        if type(total) is not int or type(cached) is not int:
            return False
        if not present & bit:
            if (total, cached) != (-1, -1):
                return False
            continue
        if not 0 <= cached <= total <= limit:
            return False
        total += max(totals[offset], 0)
        cached += max(totals[offset + 1], 0)
        if total > limit or cached > limit:
            return False
        totals[offset], totals[offset + 1] = total, cached
    return True


def report_pairs(rows, functions, limit):
    """Pack both providers once into a reused, synchronously borrowed buffer."""
    try:
        function = functions.get(_REPORT_SYMBOL)
        if function is None or type(rows) is not list:
            return None
        row_count = len(rows)
        if not row_count or ctypes.sizeof(ctypes.c_int64) != 8:
            return None
        array = (ctypes.c_int64 * (256 * 4))()
        pack_into = _ROW_STRUCT.pack_into
        totals = [-1, -1, -1, -1]
        packed = processed = present = 0
        for summary in rows:
            if (processed >= row_count or type(summary) is not list
                    or len(summary) != 2):
                return None
            ci = cc = ai = ac = -1
            slot = summary[0]
            if slot is not None:
                if type(slot) is not list or len(slot) != 3:
                    return None
                ci, cc = slot[0], slot[1]
                if type(ci) is not int or type(cc) is not int or ci < 0 or cc < 0:
                    return None
                present |= 1
            slot = summary[1]
            if slot is not None:
                if type(slot) is not list or len(slot) != 3:
                    return None
                ai, ac = slot[0], slot[1]
                if type(ai) is not int or type(ac) is not int or ai < 0 or ac < 0:
                    return None
                present |= 2
            pack_into(array, packed * 32, ci, cc, ai, ac)
            packed += 1
            processed += 1
            if packed == 256:
                if not _merge_report(function, packed, array, present, totals, limit):
                    return None
                packed = present = 0
        if processed != row_count or len(rows) != row_count:
            return None
        if packed and not _merge_report(function, packed, array, present, totals, limit):
            return None
        return tuple(totals)
    except Exception:
        return None
