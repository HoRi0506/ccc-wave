"""Offline dependency rehearsal, never a dispatchable approval."""
from assignment import order
from plan import require


def graph(tasks):
    require(isinstance(tasks, list) and 1 <= len(tasks) <= 8,
            'expected one to eight tasks')
    require(all(isinstance(task, dict) and set(task) <= {'id', 'depends_on'}
                for task in tasks), 'expected id and optional depends_on only')
    levels = order(tasks)
    ids = [task['id'] for task in tasks]
    numbers = {key: index for index, key in enumerate(ids, 1)}
    deps = {index: tuple(numbers[key] for key in task.get('depends_on', []))
            for index, task in enumerate(tasks, 1)}
    return ids, levels, deps


def preview(tasks):
    ids, levels, deps = graph(tasks)
    nodes = [dict(id=ids[i-1], receives=[ids[d-1] for d in deps[i]]) for i in deps]
    return dict(state='preview', dispatchable=False, model_calls=0,
                parallel_limit=2, levels=levels, nodes=nodes)
