"""Adversarial scalar return regression for the installed provider gates."""
import sys
from pathlib import Path
from threading import Event
from tempfile import TemporaryDirectory
from unittest.mock import patch


class UntrustedInt(int):
    def __eq__(self, other):
        raise AssertionError("compared an unvalidated result")

    def __ne__(self, other):
        raise AssertionError("compared an unvalidated result")


def check(root):
    sys.path.insert(0, str(root))
    import native_metrics
    import provider_gate
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        cancel = Event()
        with patch.object(native_metrics, 'call', return_value=UntrustedInt(1)) as call:
            cancel.set()
            assert not provider_gate.launch_ready(cancel, folder)
            assert not provider_gate.reply_ready(cancel, folder, {})
            cancel.clear()
            assert provider_gate.launch_ready(cancel, folder)
            assert not provider_gate.reply_ready(cancel, folder, [])
            assert provider_gate.reply_ready(cancel, folder, {})
            (folder / 'STOP').touch()
            assert not provider_gate.launch_ready(cancel, folder)
            assert not provider_gate.reply_ready(cancel, folder, {})
            assert call.called
    print('PASS exact scalar type on launch, cancellation, STOP and reply')


if __name__ == '__main__':
    check(Path(sys.argv[1]))
