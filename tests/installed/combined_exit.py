"""Process loss at the check boundary or after a persisted pass, before Clear."""
from pathlib import Path
import os
import signal
import sys


def child(scripts, phase, args):
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import checks, controller, flow
    assert args[:2] == ['wave', 'finish-additions-trusted']

    def interrupt(*a, **kw):
        if 'TEST_WATCHER_PID' in os.environ:
            watcher = int(os.environ['TEST_WATCHER_PID'])
            assert watcher == os.getppid() == os.getpgrp() and watcher > 1
            os.kill(watcher, signal.SIGKILL)
        os.kill(os.getpid(), signal.SIGKILL)
        signal.pause()

    if phase == 'during':
        commands = checks.commands

        def steps(*args):
            for command in commands(*args):
                yield command
                if (Path(sys.argv[-3])/'combined.json').is_file():
                    interrupt()

        checks.commands = steps
    else:
        assert phase == 'after'
        flow.finish = interrupt
    sys.exit(controller.main(args[1:]))


def harness(path, scripts, phase):
    path.write_text("from pathlib import Path\nimport sys\n"
                    f"sys.path.insert(0,{str(Path(__file__).resolve().parent)!r})\n"
                    "from combined_exit import child\n"
                    f"child(Path({str(scripts)!r}),{phase!r},sys.argv[1:])\n")


def exercise(home, root, args, first, reject):
    from contextlib import redirect_stdout
    import io
    import json
    from unittest.mock import patch
    import ccc_preview, controller
    from combined_watch import status
    from child_hold import lease

    parent = Path(args[1])
    runner = home/'combined_exit_runner.py'
    harness(runner, root/'scripts', 'during')
    from double_exit import lose_both
    if os.environ.get('TEST_DOUBLE_EXIT'):
        held = lose_both(runner, root/'scripts', args)
        assert held['state'] == 'anchor' and held['combined'] == 'interrupted', held
    # Use the real installed check path in a fresh process, without model calls.
    else:
        with patch.object(ccc_preview, '__file__', str(runner)), redirect_stdout(io.StringIO()) as output:
            assert controller.main(['watch-finish-additions-trusted', *args[1:]]) == 1
            assert json.loads(output.getvalue())['combined'] == 'interrupted'
    assert not (parent/'finished.json').exists()
    with lease(parent):
        assert status(parent) == 'checking'
        try:
            controller.dispatch(args)
        except ValueError:
            pass
        else:
            raise AssertionError('repeated check while lease active')
    close = ['finish-additions-trusted', *args[1:]]
    reject(lambda: controller.dispatch(close))
    with patch('checks.run', return_value=dict(state='sinking')):
        assert controller.dispatch(args)['state'] == 'sinking'
    assert status(parent) == 'failed'
    reject(first)
    reject(lambda: controller.dispatch(close))
    assert controller.dispatch(args)['state'] == 'verified'
    from combined_watch import recover
    reject(lambda: recover(parent, args[2], '0'*64))
    (parent/'STOP').touch()
    try:
        reject(lambda: recover(parent, *args[2:]))
    finally:
        (parent/'STOP').unlink()
    assert not (parent/'finished.json').exists()
    harness(runner, root/'scripts', 'after')
    if os.environ.get('TEST_DOUBLE_EXIT'):
        done = lose_both(runner, root/'scripts', args)
        # The fresh process has only the custom event socket. Restore the
        # test viewer's authenticated URL in the connected client and sync.
        assert done['recovered'] and done['delivery'] == 'pending', done
        with patch('checks.run', side_effect=AssertionError('duplicate checks')), \
                patch('cgo_peer.invoke', side_effect=AssertionError('duplicate provider')):
            delivered = controller.dispatch(['sync', str(parent)])
            assert delivered['replayed'] and delivered['delivery'] == 'confirmed', delivered
        return
    with patch.object(ccc_preview, '__file__', str(runner)), redirect_stdout(io.StringIO()) as output:
        assert controller.main(['watch-finish-additions-trusted', *args[1:]]) == 0
        result = json.loads(output.getvalue())
        assert result['recovered'] and result['model_calls'] == 0
        assert result['delivery'] == 'confirmed'
