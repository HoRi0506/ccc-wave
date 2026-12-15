"""Deterministic archive for the local build."""

import gzip
import io
import tarfile


def encode(items: dict[str, tuple[bytes, int]]) -> bytes:
    """Return a deterministic gzip-compressed tar archive of the items."""
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode="w") as archive:
        for path in sorted(items):
            data, mode = items[path]
            info = tarfile.TarInfo(name=path)
            info.size = len(data)
            info.mode = mode
            archive.addfile(info, io.BytesIO(data))

    gzip_buffer = io.BytesIO()
    with gzip.GzipFile(
        filename="",
        mode="wb",
        compresslevel=8,
        fileobj=gzip_buffer,
        mtime=0,
    ) as compressed:
        compressed.write(tar_buffer.getvalue())
    return gzip_buffer.getvalue()
