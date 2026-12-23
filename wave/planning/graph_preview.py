"""Offline dependency rehearsal, never a dispatchable approval."""
from threading import Event
from assignment import order
from handoff import predecessors
from queue_callbacks import run_ready
from plan import require


def graph(tasks):
    require(isinstance(tasks, list) and 1 <= len(tasks) <= 8,
            'expected one to eight tasks')
    require(all(isinstance(task, dict) and set(task) <= {'id', 'depends_on'}
                for task in tasks), 'expected id and optional depends_on only')
    levels = order(tasks)
    ids = [task['id'] for task in tasks]
    return ids, levels, predecessors(tasks)


def preview(tasks):
    ids, levels, deps = graph(tasks)

    def simulate(lane, inputs):
        require(set(inputs) == set(deps[lane]), 'unexpected predecessor set')
        return dict(id=ids[lane-1], receives=[inputs[d]['id'] for d in deps[lane]])

    nodes = run_ready(deps, {}, simulate, Event())
    return dict(state='preview', dispatchable=False, model_calls=0,
                parallel_limit=2, levels=levels, nodes=nodes)
