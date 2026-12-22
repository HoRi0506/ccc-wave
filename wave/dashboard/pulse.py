"""Bounded public statistics. No paths, prompts, provider identifiers or raw errors."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

from plan import load
from usage_totals import totals


def supported(endpoint, live=None):
    if not endpoint:
        return False
    from dashboard import shared_viewer
    viewer = shared_viewer(expected_endpoint=endpoint)
    if not viewer:
        return False
    client = HTTPConnection('127.0.0.1',urlsplit(viewer[0]).port,timeout=1)
    try:
        client.request('GET','/')
        with client.getresponse() as reply:
            if reply.status != 200 or reply.getheader('X-CCC-Pulse') != '1':
                return False
            if reply.getheader('X-CCC-Flow') == '1':
                if reply.getheader('X-CCC-Reuse') != '1':
                    return 3
                if reply.getheader('X-CCC-Graph') == '1':
                    if live is not None:
                        live.extended_targets = reply.getheader('X-CCC-UsageNames') == '1'
                        live.supports_target_names = reply.getheader('X-CCC-TargetNames') == '1'
                        live.supports_extensions = reply.getheader('X-CCC-Extensions') == '1'
                        live.supports_hour = reply.getheader('X-CCC-CacheHour') == '1'
                        live.supports_cache = reply.getheader('X-CCC-ProviderCache') == '1'
                        live.supports_prior = reply.getheader('X-CCC-Prior') == '1'
                        live.supports_costs = reply.getheader('X-CCC-Costs') == '1'
                        live.supports_tests = reply.getheader('X-CCC-Tests') == '1'
                        live.supports_structure = reply.getheader('X-CCC-Structure') == '1'
                        live.supports_memory = reply.getheader('X-CCC-Memory') == '1'
                        live.supports_handoff = reply.getheader('X-CCC-Handoff') == '1'
                        live.supports_counts = reply.getheader('X-CCC-Counts') == '1'
                        live.supports_recovery = reply.getheader('X-CCC-Recovery') == '1'
                        live.supports_carried = reply.getheader('X-CCC-Carried') == '1'
                        live.supports_skills = reply.getheader('X-CCC-Skills') == '1'
                        live.supports_briefs = reply.getheader('X-CCC-Briefs') == '1'
                        live.supports_profiles = reply.getheader('X-CCC-Profiles') == '1'
                    return 6
                return 5 if reply.getheader('X-CCC-Orchestrator') == '1' else 4
            return 2 if reply.getheader('X-CCC-Targets') == '1' else 1
    except (OSError, HTTPException):
        return False
    finally:
        client.close()

@contextmanager
def wire(live):
    original = live.data.get('pulse')
    try:
        _project(live)
        yield
    finally:
        if original is not None:
            live.data['pulse'] = original


def _project(live):
    # Old viewers reject unknown keys. Preserve the full local record either way.
    from cgo_live import MAX_BYTES
    pulse = live.data.get('pulse')
    profiles = None
    if pulse:
        pulse = dict(pulse)
        pulse.pop('measured_cost_calls',None)
        pulse.pop('provider_writes', None)
        pulse.pop('role_cache', None)
        sample = pulse.pop('rss_sample', None)
        profiles = pulse.pop('profiles', None)
        pulse.pop('memory', None)
        live.data['pulse'] = pulse
        if not getattr(live, 'supports_handoff', False):
            pulse.pop('handoff', None)
        if not getattr(live, 'supports_counts', False):
            pulse.pop('call_counts', None)
        if not getattr(live, 'supports_recovery', False):
            pulse.pop('automatic_recovery', None)
        if not getattr(live,'supports_extensions',False):
            pulse.pop('parent',None)
        if not getattr(live,'supports_cache',False) or getattr(live,'supports_pulse',0)!=6:
            pulse.pop('provider_cache',None)
        elif 'provider_cache' in pulse and not getattr(live, 'supports_hour', False):
            codex, claude = pulse['provider_cache']
            if claude and claude[2] is not None and claude[2] < -10 * claude[0]:
                pulse['provider_cache'] = [codex, [*claude[:2], None]]
        if not getattr(live,'supports_prior',False):
            pulse.pop('prior_cost',None)
        if 'targets' in pulse:
            limit = 61 if getattr(live,'extended_targets',False) else 59
            if not getattr(live,'supports_target_names',False):
                limit = 39
            pulse['targets'] = [[d,20 if k>limit else k,n] for d,k,n in pulse['targets']]
    level = getattr(live,'supports_pulse',0)
    if pulse and (level != 6 or not getattr(live,'supports_skills', False)):
        pulse.pop('skills', None)
    if pulse and (level != 6 or not getattr(live,'supports_structure', False)):
        pulse.pop('structure', None)
    if level == 6:
        if pulse is not None:
            fields = {'costs':'supports_costs', 'carried':'supports_carried', 'briefs':'supports_briefs',
                      'tests_passed':'supports_tests'}
            public = {k:v for k,v in pulse.items()
                      if k not in fields or getattr(live,fields[k],False)}
            live.data['pulse'] = public
            if getattr(live, 'supports_profiles', False):
                from agent_profiles import visible
                shown = visible(profiles, live.data.get('rows'))
                if shown:
                    public['profiles'] = shown
            # Profiles are the first optional field to give up space.
            if 'profiles' in public and len(live._encode()) > 8192:
                del public['profiles']
            if 'structure' in public and len(live._encode()) > 8192:
                del public['structure']
            if getattr(live, 'supports_memory', False):
                from resource_summary import summarize
                memory = summarize(sample)
                if memory:
                    public['memory'] = memory
                    if 'profiles' in public and len(live._encode()) > 8192:
                        del public['profiles']
                    if 'structure' in public and len(live._encode()) > 8192:
                        del public['structure']
                    if len(live._encode()) > 8192:
                        del public['memory']
            if 'skills' in public and len(live._encode()) > 8192:
                del public['skills']
            if 'provider_cache' in public and len(live._encode()) > 8192:
                del public['provider_cache']
            if 'briefs' in public and len(live._encode()) > 8192:
                del public['briefs']
            if 'costs' in public and len(live._encode()) > 8192:
                del public['costs']
        return
    if pulse and level == 5:
        live.data['pulse'] = {k:v for k,v in pulse.items() if k not in ('locale','deps','briefs','carried','tests_passed','costs')}
    if pulse and level != 5:
        omit = {'orchestrator','locale','deps','briefs','carried','tests_passed','costs'}
        if level != 4:
            omit.add('reuse')
        if level not in (3,4):
            omit.update(('precedence','interruption'))
        if level not in (2,3,4):
            omit.add('targets')
        live.data['pulse'] = {k:v for k,v in pulse.items() if k not in omit}
    if pulse and level == 5 and 'orchestrator' in pulse and len(live._encode())+3 > MAX_BYTES:
        live.data['pulse'] = {k:v for k,v in live.data['pulse'].items() if k != 'orchestrator'}
    if pulse and (not level or len(live._encode())+3 > MAX_BYTES):
        live.data.pop('pulse')


def update(frame, reason=None):
    pulse = frame['pulse']
    if reason:
        pulse['reason'] = reason
    now = time.time_ns()//1000000
    timings = pulse['timings']
    for i,row in enumerate(frame['rows']):
        if i >= len(timings):
            timings.append([None,None])
        elapsed,start = timings[i]
        if row[3]=='running' and start is None:
            timings[i] = [None,now]
        elif row[3]!='running' and start is not None:
            timings[i] = [max(0,now-start),None]


def initialize(live, prior, plan):
    live.supports_skills = False
    live.supports_briefs = False
    live.supports_pulse = supported(live.socket, live)
    live.data['pulse'] = dict(prior.get('pulse') or {}) or dict(
        usage=[None]*3, audit='pending' if plan['mode']=='code' else 'na',
        reason='none', timings=[])
    if not prior:
        live.data['pulse']['call_counts'] = [0, 0, 0]
    if 'locale' in plan:
        live.data['pulse']['locale'] = plan['locale']
    # Each live command may start in a new turn with a different chat model.
    from orchestrator_profile import current
    profile = current()
    if profile:
        live.data['pulse']['orchestrator'] = profile
    if plan['mode']=='code':
        from target_scope import describe
        live.data['pulse']['targets'] = [describe(t['files'],names=getattr(live,'supports_target_names',False)) for t in plan['tasks']]

@contextmanager
def measure(peers, stage, role, lane):
    from call_cost import estimate, accumulate
    from cost_pair import pair
    key = (stage,lane,peers.turn(stage,lane))
    from cgo_usage import record
    from response_decode import scope
    from run_resources import observing
    with observing(peers), TemporaryDirectory(dir=peers.folder) as tmp:
        path = Path(tmp)/'sample'
        try:
            with scope(), record(path, 'plan' if stage=='odyssey' else stage, None, role):
                yield
        finally:
            try:
                sample = load(path)['usage']
            except (OSError, ValueError, KeyError):
                sample = None
            # One native call yields cost and signed saving; None keeps the scalar paths.
            costs = pair(role, sample)
            with peers.lock:
                pulse = peers.live.data['pulse']
                from role_cache import observe as observe_role_cache
                observe_role_cache(pulse, role, stage, sample, peers.measured)
                from provider_cache import observe
                if costs is None:
                    observe(pulse,role,sample,peers.measured)
                    accumulate(peers.live.data,key,estimate(role,sample))
                else:
                    observe(pulse,role,sample,peers.measured,saving=costs[1])
                    accumulate(peers.live.data,key,costs[0])
                pulse['measured_cost_calls'] = peers.measured + 1
                samples = [sample]
                if peers.measured:
                    samples.append(dict(zip(('input','output','cached'),pulse['usage'])))
                counts = totals(samples)
                pulse['usage'] = [counts[k] for k in ('input','output','cached')]
                peers.measured += 1


def test_total(report):
    if report.get('state')!='verified':
        return 0
    return sum(item['tests_passed'] for item in report.get('checks',[])
               if item.get('state')=='verified' and type(item.get('tests_passed')) is int
               and item['tests_passed']>0)
