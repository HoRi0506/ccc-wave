"""A direct run path must not bypass the conversation binding after restart."""
import os
from pathlib import Path
import select
import tempfile
import unittest
from unittest.mock import patch

from plan import digest, save
import run_events
import session_scope


class ObservationScope(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name).resolve()
        env = patch.dict(os.environ, HOME=str(home), CODEX_THREAD_ID='original')
        env.start()
        self.addCleanup(env.stop)
        scopes = patch.object(session_scope, 'BASE', home/'scopes')
        scopes.start()
        self.addCleanup(scopes.stop)
        self.folder = home/'run'
        self.folder.mkdir(mode=0o700)
        self.workspace = home/'workspace'
        project = self.workspace/'project'
        project.mkdir(parents=True)
        self.select_project()
        plan = dict(root=str(project), mode='code')
        snap = dict(plan=plan, scope=session_scope.binding(plan, self.folder))
        save(self.folder/'plan.json', snap)
        save(self.folder/'runner.json', dict(pid=os.getpid(), phase='go', head=digest(snap)))
        save(self.folder/'frame.json', dict(seq=1, revision=1, rows=[]))

    def select_project(self):
        session_scope.configure('select', [str(self.workspace), 'project'])

    def test_direct_observation(self):
        commands = [(run_events.snapshot, ())]
        if hasattr(select, 'kqueue'):
            commands.extend([(run_events.await_runner, ()), (run_events.change, (0,))])
        for command, args in commands:
            with self.subTest(command=command.__name__):
                with patch.dict(os.environ, CODEX_THREAD_ID='other'):
                    with self.assertRaisesRegex(ValueError, 'session or selection changed'):
                        command(self.folder, *args)
                self.assertEqual(command(self.folder, *args)['runner'], 'interrupted')

    def test_selection_replaced_before_first_frame(self):
        (self.folder/'frame.json').unlink()
        self.assertEqual(run_events.snapshot(self.folder)['seq'], 0)
        session_scope.configure('clear-scope', [str(self.workspace)])
        self.select_project()
        with self.assertRaisesRegex(ValueError, 'session or selection changed'):
            run_events.snapshot(self.folder)

    @unittest.skipUnless(hasattr(select, 'kqueue'), 'requires kqueue')
    def test_selection_replaced_during_wait(self):
        original = run_events.observe

        def replace(folder, queue=None):
            if queue is not None:
                session_scope.configure('clear-scope', [str(self.workspace)])
                self.select_project()
            return original(folder, queue)

        with patch.object(run_events, 'observe', replace):
            with self.assertRaisesRegex(ValueError, 'session or selection changed'):
                run_events.await_runner(self.folder)

    def test_missing_plan(self):
        (self.folder/'plan.json').unlink()
        with self.assertRaises(ValueError):
            run_events.snapshot(self.folder)
