"""Dispatch ready lanes only. A predecessor completes after its passing review."""
from memory_pressure import live_capacity
from session_capacity import extra_slot, parallel_limit
from queue_callbacks import run_ready
from handoff import stages, predecessors
from plan import digest, require
from dispatch_signal import scheduler_context


def schedule(record, count):
    table = record['draft']['table'] if record else None
    return stages(table, count)


def with_inputs(record, lane, task, accepted):
    if not record:
        return task
    nodes = record['draft']['table']['nodes']
    dependencies = nodes[lane-1]['depends_on']
    if not dependencies:
        return task
    inputs = {}
    for index, node in enumerate(nodes, 1):
        if node['id'] in dependencies:
            require(index in accepted, 'missing reviewed predecessor')
            files = accepted[index]['files']
            inputs[node['id']] = dict(files=files, sha256=digest(files))
    require(set(inputs)==set(dependencies), 'invalid handoff')
    return dict(task, reviewed_inputs=inputs)


def dispatch(peers, tasks, worker, record):
    schedule(record, len(tasks))  # Enforce the live assignment limit and graph contract.
    table = record['draft']['table'] if record else None
    limit = (parallel_limit() if table is not None
             and type(table.get('max_parallel')) is int
             and table['max_parallel'] == 3 else 2)
    deps = (predecessors(table['nodes']) if record else
            {i: () for i in range(1, len(tasks)+1)})
    accepted = dict(peers.carried) if record and 'carry' in record else {}
    for lane in accepted:
        for stage, role in zip(('work','review'),peers.planned[lane-1]):
            peers.event(stage,'verified',lane,role)

    def execute(lane, inputs):
        task = with_inputs(record, lane, tasks[lane-1], inputs)
        return worker(lane, task)

    # Only an assigned run owns a durable queue journal in its run folder.
    with scheduler_context(peers, assigned=bool(record)):
        return run_ready(deps, accepted, execute, peers.cancel,
                         capacity=live_capacity, slot=extra_slot, limit=limit)
