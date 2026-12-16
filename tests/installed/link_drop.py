"""Interrupt only the test client's established loopback SSE connection."""
from contextlib import contextmanager
from http.client import HTTPConnection
import socket
from unittest.mock import patch


@contextmanager
def disconnected_viewer():
    import delivery
    cuts = []

    class CutAfterHeaders(HTTPConnection):
        def getresponse(self):
            response = super().getresponse()
            try:
                assert self.host == '127.0.0.1' and response.status == 200
                with socket.socket(fileno=socket.dup(response.fileno())) as stream:
                    stream.shutdown(socket.SHUT_RDWR)
                cuts.append(True)
            finally:
                response.close()
            raise ConnectionResetError('interrupted after SSE headers')

    with patch.object(delivery, 'HTTPConnection', CutAfterHeaders):
        yield cuts
