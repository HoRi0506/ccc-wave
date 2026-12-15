"""Exercise the public approval boundary without invoking a package manager."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'wave'))
import tool_probe
import tool_setup
import tool_paths


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base/'project with spaces'
        self.root.mkdir()
        (self.root/'app.py').write_text('x = 42')
        self.prefix = self.base/'tools'
        self.bin = self.base/'bin'
        self.bin.mkdir()
        for name in ['npm','node','brew']:
            path = self.bin/name
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o700)
        for item in (patch.object(tool_paths,'BASE',self.prefix),
                     patch.object(tool_setup,'BASE',self.prefix),
                     patch.object(tool_setup,'ensure_private',lambda:self.prefix.mkdir(exist_ok=True)),
                     patch.dict(os.environ,PATH=str(self.bin))):
            item.start()
            self.addCleanup(item.stop)
        self.missing = patch.object(tool_setup,'probe',side_effect=lambda *a,**kw: {'state':'missing'})
        self.missing.start()
        self.addCleanup(self.missing.stop)

    def test_plan_has_no_installation_side_effect(self):
        with patch('subprocess.run') as launch:
            report = tool_setup.describe(self.root)
            self.assertFalse(self.prefix.exists())
            self.assertNotIn('approval',report)
            self.assertEqual(report['actions'],[])
            launch.assert_not_called()

    def test_python_hints(self):
        self.assertNotIn('pytest',tool_probe.inspect(self.root)[1])
        (self.root/'test_demo.py').write_text('def test_ok(): pass')
        (self.root/'pyproject.toml').write_text('[tool.ruff]')
        ids = tool_probe.inspect(self.root)[1]
        self.assertEqual(ids, ['node','pyright','pytest','python3','ruff'])

    def test_restrict_and_bind_selection(self):
        token = tool_setup.describe(self.root,['pyright'])['approval']
        with patch('subprocess.run') as launch:
            for selection in [[],['node'],['pyright','node'],['pyright','pyright'],['-r'],['not-a-tool']]:
                with self.assertRaises(ValueError):
                    tool_setup.apply(self.root,selection,token)
            with self.assertRaises(ValueError):
                tool_setup.apply(self.root,['pyright'],'')
            (self.root/'go.mod').touch()
            with self.assertRaises(ValueError):
                tool_setup.apply(self.root,['pyright'],token)
            launch.assert_not_called()

    def test_installer_changed(self):
        token = tool_setup.describe(self.root,['pyright'])['approval']
        (self.bin/'npm').write_text('#!/bin/sh\nexit 127\n')
        with self.assertRaises(ValueError):
            tool_setup.apply(self.root,['pyright'],token)

    def test_project_binary_rejected(self):
        fake = self.root/'npm'
        fake.write_text('#!/bin/sh\nexit 8')
        fake.chmod(0o700)
        with patch.dict(os.environ,PATH=str(self.root)+':'+str(self.bin)):
            report = tool_setup.describe(self.root,['pyright'])
            self.assertEqual(report['actions'][0][0],str(self.bin/'npm'))

    def test_recheck_even_on_zero_exit(self):
        token = tool_setup.describe(self.root,['pyright'])['approval']
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0)) as launch:
            result = tool_setup.apply(self.root,['pyright'],token)
        self.assertEqual(result['state'],'anchor')
        self.assertEqual(launch.call_count,1)
        self.assertNotIn(str(self.root),str(launch.call_args))
        self.assertFalse(launch.call_args.kwargs.get('shell',False))

    def test_version_checks(self):
        with patch.object(tool_probe,'find',return_value='/bin/echo'), patch('subprocess.run') as run:
            run.return_value.returncode = 0
            self.assertEqual(tool_probe.probe(self.root,'go')['state'],'verified')
            self.assertEqual(run.call_args.args[0],['/bin/echo','version'])
            self.assertEqual(tool_probe.probe(self.root,'rust-analyzer')['state'],'found')
            run.return_value.returncode = 1
            self.assertEqual(tool_probe.probe(self.root,'rust-analyzer')['state'],'unavailable')

    def test_missing_manager(self):
        with patch.object(tool_setup,'find',return_value=None):
            self.assertEqual(tool_setup.recipe(self.root,'pyright')[0],[])
            self.assertEqual(tool_setup.recipe(self.root,'jdk')[0],[])

    def test_failed_install_stops(self):
        (self.root/'pytest.ini').touch()
        ids = ['pyright','pytest']
        token = tool_setup.describe(self.root,ids)['approval']
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],5)) as launch:
            result = tool_setup.apply(self.root,ids,token)
        self.assertEqual(result['state'],'anchor')
        self.assertEqual(result['exit_codes'],[5])
        self.assertFalse((self.prefix/'pyright').exists())
        self.assertFalse((self.prefix/'pytest').exists())
        self.assertEqual(len(result['failed_paths']),1)
        self.assertEqual(launch.call_count,1)

    def test_text_fallback_not_lsp(self):
        with patch.object(tool_probe,'find',return_value='/bin/echo'), patch.object(
                tool_probe.language,'query',return_value={'engine':'text','reason':'server_failed'}):
            self.assertEqual(tool_probe.probe(self.root,'pyright',True)['state'],'unverified')

    def test_no_empty_verified(self):
        (self.root/'app.py').unlink()
        with patch('builtins.print'):
            self.assertNotEqual(tool_setup.main(['verify-tools',str(self.root)]),0)


if __name__ == '__main__':
    unittest.main()
