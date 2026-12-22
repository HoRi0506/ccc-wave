from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[3]
for folder in sorted({str(p.parent) for p in (ROOT/'wave').rglob('*.py')}):
    if folder not in sys.path:
        sys.path.append(folder)

import agent_profiles
import peers as peers_module
import pulse

SOL = dict(provider='codex', model='gpt-6.1-sol', effort='high')
TERRA = dict(provider='codex', model='gpt-6.1-terra', effort='medium')
OPUS = dict(provider='claude', model='claude-opus-5-6', effort='xhigh')
PROFILE = ['work', 1, 0, 'gpt-6.1-sol', 'high', 'gpt-6.1-terra']
ROW = ['work', 1, 0, 'running', 'sol', 'medium']


def dummy(rows, roles=None, turn=0):
    live = SimpleNamespace(data=dict(rows=rows, pulse={}))
    return SimpleNamespace(live=live, planned_roles=roles, turn=lambda stage, lane: turn)


class RecordTests(unittest.TestCase):
    def test_planned_and_dispatched_are_separate(self):
        peer = dummy([ROW], [[SOL, OPUS]])
        agent_profiles.record(peer, 'work', 1, 'running', TERRA)
        self.assertEqual(peer.live.data['pulse']['profiles'], [PROFILE])

    def test_planned_seats_and_unknowns(self):
        roles = [[SOL, OPUS]]
        for stage in ('review', 'final'):
            self.assertEqual(agent_profiles.planned(roles, stage, 1), ['claude-opus-5-6', 'xhigh'])
        for stage, lane in (('odyssey', 1), ('confirm', 1), ('final', 0), ('work', 2), ('work', None)):
            self.assertEqual(agent_profiles.planned(roles, stage, lane), ['', ''])
        for bad in (None, [None], [[]], [[dict(SOL, model='private')]], [[dict(SOL, effort='low')]]):
            self.assertEqual(agent_profiles.planned(bad, 'work', 1), ['', ''])

    def test_verified_is_stable_and_rerun_replaces_by_key(self):
        peer = dummy([ROW], [[SOL, OPUS]])
        agent_profiles.record(peer, 'work', 1, 'running', TERRA)
        agent_profiles.record(peer, 'work', 1, 'verified', OPUS)
        self.assertEqual(peer.live.data['pulse']['profiles'], [PROFILE])
        agent_profiles.record(peer, 'work', 1, 'running', SOL)
        self.assertEqual(peer.live.data['pulse']['profiles'], [[*PROFILE[:5], 'gpt-6.1-sol']])
        peer.live.data['rows'].append(['work', 1, 1, 'running', 'sol', 'medium'])
        peer.turn = lambda stage, lane: 1
        agent_profiles.record(peer, 'work', 1, 'running', TERRA)
        self.assertEqual([p[:3] for p in peer.live.data['pulse']['profiles']],
                         [['work', 1, 0], ['work', 1, 1]])

    def test_unknown_dispatch_records_nothing_and_clears_stale_key(self):
        bad = (dict(SOL, model='/private/path'), dict(SOL, model=[]), dict(SOL, effort='low'),
               dict(SOL, provider='claude'), {}, None)
        for role in bad:
            with self.subTest(role=role):
                peer = dummy([ROW], [[SOL, OPUS]])
                peer.live.data['pulse']['profiles'] = [list(PROFILE)]
                agent_profiles.record(peer, 'work', 1, 'running', role)
                self.assertNotIn('profiles', peer.live.data['pulse'])

    def test_other_stages_missing_rows_and_dummy_peers_are_safe(self):
        peer = dummy([])
        agent_profiles.record(peer, 'work', 1, 'running', SOL)
        agent_profiles.record(peer, 'checks', 0, 'running', SOL)
        self.assertEqual(peer.live.data['pulse'], {})
        for item in (None, SimpleNamespace(), SimpleNamespace(live=SimpleNamespace(data={}))):
            agent_profiles.record(item, 'work', 1, 'running', SOL)
        peer = dummy([ROW])
        del peer.planned_roles
        agent_profiles.record(peer, 'work', 1, 'running', SOL)
        self.assertEqual(peer.live.data['pulse']['profiles'], [['work', 1, 0, '', '', 'gpt-6.1-sol']])

    def test_visible_filters_invalid_and_mismatched_profiles(self):
        self.assertEqual(agent_profiles.visible([PROFILE], [ROW]), [PROFILE])
        bad = [[*PROFILE[:5], 'secret'], [*PROFILE[:3], '', 'high', PROFILE[5]], PROFILE[:5],
               [*PROFILE[:5], 'claude-opus-5-6'], ['work', True, *PROFILE[2:]],
               ['work', 2, *PROFILE[2:]], None]
        for item in bad:
            with self.subTest(item=item):
                self.assertEqual(agent_profiles.visible([item], [ROW]), [])
        self.assertEqual(agent_profiles.visible(None, [ROW]), [])
        self.assertEqual(agent_profiles.visible([PROFILE], None), [])


class Live(SimpleNamespace):
    def _encode(self):
        return json.dumps(self.data).encode()


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.memory = None
        stubs = {'cgo_live': SimpleNamespace(MAX_BYTES=8192),
                 'resource_summary': SimpleNamespace(summarize=lambda sample: self.memory)}
        patcher = patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def live(self, level=6, **flags):
        data = dict(rows=[list(ROW)], pulse=dict(reason='none', profiles=[list(PROFILE)]))
        return Live(data=data, supports_pulse=level, **flags)

    def project(self, live):
        before = json.dumps(live.data)
        with pulse.wire(live):
            shown = dict(live.data.get('pulse') or {})
        self.assertEqual(json.loads(before), live.data)
        return shown

    def test_capable_viewer_receives_profiles(self):
        self.assertEqual(self.project(self.live(supports_profiles=True))['profiles'], [PROFILE])

    def test_legacy_viewers_never_receive_profiles(self):
        self.assertNotIn('profiles', self.project(self.live()))
        for level in range(6):
            with self.subTest(level=level):
                self.assertNotIn('profiles', self.project(self.live(level, supports_profiles=True)))

    def full(self, extra=0):
        live = self.live(supports_profiles=True, supports_structure=True, supports_memory=True)
        live.data['pulse']['structure'] = ''
        live.data['pulse']['structure'] = 'x' * (8192 - len(live._encode()) + extra)
        return live

    def test_profiles_are_dropped_first_at_the_size_limit(self):
        self.assertIn('profiles', self.project(self.full()))
        shown = self.project(self.full(1))
        self.assertNotIn('profiles', shown)
        self.assertIn('structure', shown)

    def test_memory_displaces_profiles_before_structure(self):
        self.memory = 'mm'
        shown = self.project(self.full())
        self.assertNotIn('profiles', shown)
        self.assertIn('structure', shown)
        self.assertEqual(shown['memory'], 'mm')

    def test_header_enables_support(self):
        for value in ('1', '0', None):
            headers = {'X-CCC-Pulse':'1', 'X-CCC-Flow':'1', 'X-CCC-Reuse':'1',
                       'X-CCC-Graph':'1', 'X-CCC-Profiles':value}
            client = MagicMock()
            reply = client.getresponse.return_value.__enter__.return_value
            reply.status = 200
            reply.getheader.side_effect = headers.get
            viewer = SimpleNamespace(shared_viewer=lambda expected_endpoint: ['http://127.0.0.1:1234'])
            live = SimpleNamespace()
            with self.subTest(value=value), patch.dict(sys.modules, {'dashboard':viewer}), \
                    patch.object(pulse, 'HTTPConnection', return_value=client):
                self.assertEqual(pulse.supported('endpoint', live), 6)
                self.assertIs(live.supports_profiles, value == '1')


class EventTests(unittest.TestCase):
    def test_event_records_dispatch_after_row_update(self):
        data = dict(id='id', revision=1, limit=4, seq=0, calls=0, rows=[],
                    pulse=dict(reason='none', timings=[]))

        def update(*row):
            data['rows'][:] = [r for r in data['rows'] if r[:3] != list(row[:3])] + [list(row)]

        peer = peers_module.Peers.__new__(peers_module.Peers)
        peer.lock, peer.turns, peer.calls, peer.reason = threading.Lock(), {}, 0, None
        peer.folder = peer.frame = Path('unused')
        peer.planned_roles = [[SOL, OPUS]]
        peer.live = SimpleNamespace(data=data, socket=None, _update=update)
        stubs = {'ccc_diagnostics': SimpleNamespace(event=lambda *args: None),
                 'plan_feedback': SimpleNamespace(project=lambda *args: None),
                 'completion': SimpleNamespace(persist=lambda *args: None)}
        with patch.dict(sys.modules, stubs), patch.object(peers_module, 'refresh'), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(peer.event('work', 'running', 1, TERRA), 1)
            peer.event('work', 'verified', 1, TERRA)
        self.assertEqual(data['pulse']['profiles'], [PROFILE])


if __name__ == '__main__':
    unittest.main()
