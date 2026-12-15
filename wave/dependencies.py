"""Dispatch ready lanes only. A predecessor completes after its passing review."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from handoff import stages
from plan import digest, require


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
    groups = schedule(record, len(tasks))
    accepted = dict(peers.carried) if record and 'carry' in record else {}
    for lane in accepted:
        for stage, role in zip(('work','review'),peers.planned[lane-1]):
            peers.event(stage,'verified',lane,role)
    with ThreadPoolExecutor(max_workers=max(map(len, groups))) as pool:
        for group in groups:
            futures = {}
            try:
                for lane in group:
                    if lane in accepted:
                        continue
                    task = with_inputs(record, lane, tasks[lane-1], accepted)
                    futures[pool.submit(worker, lane, task)] = lane
                for future in as_completed(futures):
                    accepted[futures[future]] = future.result()
            except BaseException:
                peers.cancel.set()
                for future in futures:
                    future.cancel()
                raise
    return [accepted[i] for i in range(1, len(tasks)+1)]
