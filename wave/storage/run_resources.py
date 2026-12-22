"""Event samples only. Never store process names, command lines or raw PID lists."""
from contextvars import ContextVar
from contextlib import contextmanager
import os
import stat
import subprocess

from plan import load, require
from rss_tree import tree_rss
from usage_totals import totals

_observer = ContextVar('resource_observer', default=None)


@contextmanager
def observing(peers):
    token = _observer.set(peers)
    try:
        yield
    finally:
        _observer.reset(token)


def sample():
    peers = _observer.get()
    if peers is None:
        return
    try:
        proc = subprocess.Popen(['/bin/ps', '-axo', 'pid=,ppid=,rss='],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        data, _ = proc.communicate()
        if proc.returncode:
            return
        rows = [tuple(map(int, row.split())) for row in data.splitlines() if row.strip()]
        size = tree_rss([r for r in rows if r[0] != proc.pid], os.getpid())
        if size is not None:
            with peers.lock:
                pulse = peers.live.data['pulse']
                peak, count = pulse.get('rss_sample', [0, 0])
                pulse['rss_sample'] = [max(peak, size), count + 1]
    except (OSError, ValueError, TypeError, IndexError, subprocess.SubprocessError):
        return


def _provider_written(providers, writes, index):
    from cache_writes import write_total
    try:
        from native_metrics import call
    except Exception:
        call = None
    limit = 10**12

    def chunks():
        samples = []
        for row, w in zip(providers, writes):
            if row[index] is None:
                continue
            samples.append(dict(input=row[index][0], cached=row[index][1],
                                cache_write=w[index] if type(w) is list and len(w) == 2 else None))
            if len(samples) == 256:
                yield samples
                samples = []
        if samples:
            yield samples

    total = None
    for samples in chunks():
        part = write_total(samples)
        if type(part) is not int or not 0 <= part <= limit:
            return None
        if total is None:
            total = part
            continue
        try:
            merged = call('ccc_merge_count', total, part) if call is not None else None
        except Exception:
            merged = None
        if type(merged) is int and (merged == -1 or merged > limit):
            return None
        if total > limit - part:
            return None
        if type(merged) is not int or merged < 0:
            merged = total + part
        total = merged
    return total


def report(folder):
    from run_snapshot import private_dir
    private_dir(folder)
    require((folder/'plan.json').is_file() and (folder/'frame.json').is_file(), 'expected run')
    from cache_report import cache_report
    from role_cache import summarize
    usage, peaks, providers, writes = [], [], [], []
    role_frames = []
    count = size = allocated = samples = 0
    pending = [folder]
    visited = 0
    while pending:
        path = pending.pop()
        private_dir(path)
        if path == folder or (path.name.startswith(('revision-', 'addition-'))
                              and (path/'plan.json').is_file()):
            if (path/'frame.json').is_file():
                pulse = load(path/'frame.json').get('pulse', {})
                role_frames.append({'role_cache': pulse['role_cache']} if 'role_cache' in pulse else {})
                writes.append(pulse.get('provider_writes'))
                providers.append(pulse.get('provider_cache'))
                usage.append(dict(zip(('input','output','cached'), pulse.get('usage', []))))
                if 'rss_sample' in pulse:
                    peak, n = pulse['rss_sample']
                    require(all(type(x) is int and x >= 0 for x in (peak,n)), 'invalid measurement')
                    peaks.append(peak)
                    samples += n
        for child in path.iterdir():
            visited += 1
            require(visited <= 32768, 'run too large for resource summary')
            info = child.lstat()
            if stat.S_ISDIR(info.st_mode):
                pending.append(child)
            elif stat.S_ISREG(info.st_mode):
                count += 1
                size += info.st_size
                allocated += info.st_blocks * 512
    from cache_diagnosis import diagnose
    cache = cache_report(providers)
    for index, name in enumerate(('codex', 'claude')):
        if cache[name] is None:
            continue
        cache[name]['written'] = _provider_written(providers, writes, index)
    result = dict(state='observed', runs=len(usage), tokens=totals(usage),
                  provider_cache=cache,
                  cache_diagnosis={name: diagnose(row) for name, row in cache.items()},
                  sampled_max_tree_rss_bytes=max(peaks,default=None), samples=samples,
                  files=count, bytes=size, allocated_bytes=allocated, model_calls=0)
    roles = summarize(role_frames)
    if roles is not None:
        result['role_cache'] = roles
    return result
