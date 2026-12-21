"""Read-only macOS event listener. No model commands or writes to admission state."""
from pathlib import Path
import sys


def listen(parent, ticket):
    from addition_queue import can_start, index
    from completion import locked
    from contextlib import ExitStack
    from extensions import latest
    from plan import load
    from queue_events import watch

    plan = load(parent/'plan.json')['plan']
    while True:
        with ExitStack() as stack:
            with locked(parent):
                count, pending = index(parent)
                if ticket not in pending or (parent/'finished.json').exists():
                    return
                paths = [parent]
                if count:
                    base = parent/f'addition-{count}'
                    paths.extend({base, latest(base)})
                wait = stack.enter_context(watch(paths, owner_pipe=sys.stdin.fileno()))
                active = count and not (latest(base)/'finished.json').is_file()
                if can_start(parent, plan, active, pending.index(ticket)) != 'wait':
                    return
                if (parent/'interrupted.json').exists():
                    return
                if any(row[3] in ('anchor','failed') for row in load(parent/'frame.json')['rows']):
                    return
            wait()


if __name__ == '__main__':
    scripts = Path(__file__).resolve().parent
    sys.path[:0] = [str(scripts), str(scripts.parent)]
    try:
        listen(Path(sys.argv[1]), sys.stdin.readline().strip())
    except BrokenPipeError:
        sys.exit(1)
