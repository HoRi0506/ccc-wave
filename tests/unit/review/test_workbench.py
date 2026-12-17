"""Scope, correction budget and restored viewer regressions."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import bench
import bench_tests
from candidate import propose
from plan import prepare


class Workbench(unittest.TestCase):
    def setUp(self):
        self.task = dict(provider='codex',question='fix answer',
                         files=['main.py'],tests=['test_main.py'])
        self.sources = {'main.py':'value=0','test_main.py':'# test module'}
        self.peers = Mock()
        self.peers.call.side_effect = [
            {'read':list(self.sources)}, {'files':{'main.py':'value=1'}},
            {'files':{'main.py':'value=2'}}]

    def test_invalid_plans(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name, text in self.sources.items():
                (root/name).write_text(text)
            plan = dict(root=str(root),mode='code',level='full',repair=True,
                        workbench=True,tasks=[self.task])
            self.assertEqual(prepare(plan)[1],self.sources)
            for fields in [dict(repair=False),dict(workbench=1),dict(tasks=[self.task]*2),
                           dict(tasks=[dict(self.task,tests=[])]),
                           dict(tasks=[dict(self.task,tests=['main.py'])]),
                           dict(tasks=[dict(self.task,files=['../main.py'])])]:
                with self.assertRaises(ValueError):
                    prepare({**plan,**fields})

    def test_readonly_and_unread(self):
        with self.assertRaises(ValueError):
            bench.packet(self.task,self.sources,{'read':['test_main.py']})
        request = bench.packet(self.task,self.sources,{'read':['main.py']})
        for name in ['test_main.py','other.py']:
            with self.assertRaises(ValueError):
                bench.inputs(request,{'files':{name:'changed'}},self.sources)

    def test_second_failure_stops(self):
        with patch.object(bench,'check',return_value={'outcome':'assertion failed'}):
            with self.assertRaisesRegex(ValueError,'worker tests failed'):
                propose(self.peers,1,({},{}),self.task,self.sources,'instruction',True)
        self.peers.approve.assert_not_called()
        self.peers.next_turn.assert_called_once_with(1)

    def test_linux_missing_isolation_stops_before_tests(self):
        with patch.object(sys, 'platform', 'linux'), patch('linux_bench.Path.is_file', return_value=False), \
                patch.object(bench_tests.subprocess, 'Popen') as start:
            with self.assertRaisesRegex(ValueError, 'bubblewrap'):
                bench_tests.preflight()
            start.assert_not_called()

    @patch.object(sys, 'platform', 'darwin')
    def test_no_unsandboxed_fallback(self):
        scratch = lambda *args, **kwargs: tempfile.TemporaryDirectory()
        with patch.object(bench_tests,'TemporaryDirectory',new=scratch), \
                patch.object(bench_tests.subprocess,'Popen',side_effect=FileNotFoundError) as start:
            with self.assertRaises(FileNotFoundError):
                bench_tests.run(self.sources,self.task['tests'],lambda:False)
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0][0],'/usr/bin/sandbox-exec')
            with self.assertRaisesRegex(ValueError,'stop requested'):
                bench_tests.run(self.sources,self.task['tests'],lambda:True)
            start.assert_called_once()

    @patch.object(sys, 'platform', 'darwin')
    def test_viewer_owner_accepts_only_known_restore_flag(self):
        with patch.dict(sys.modules,{'dashboard':SimpleNamespace()}):
            import viewer_upgrade as upgrade
        path = Path('/example/ccc_dashboard')
        def proc_path(pid, buf, size):
            buf.value = bytes(path)
            return len(buf.value)
        proc = SimpleNamespace(proc_pidpath=proc_path)
        with patch.object(upgrade.ctypes,'CDLL',return_value=proc):
            for flag in ['', ' --restore', ' --restore --other', ' --other']:
                line = f'{upgrade.os.getuid()} {path} /viewer{flag}\n'.encode()
                with patch.object(upgrade.subprocess,'check_output',side_effect=[b'123',line]):
                    if flag in ('',' --restore'):
                        self.assertEqual(upgrade.owner(path,'/viewer/socket',49364),123)
                    else:
                        with self.assertRaises(ValueError):
                            upgrade.owner(path,'/viewer/socket',49364)
