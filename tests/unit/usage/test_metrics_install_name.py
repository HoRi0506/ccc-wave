"""Verify metrics compiler arguments without invoking a compiler."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import metrics_build


INSTALL_NAME = 'link-arg=-Wl,-install_name,@rpath/libccc_metrics.dylib'
LIBRARY = b'\xcf\xfa\xed\xfemocked metrics library'


class MetricsInstallNameTests(unittest.TestCase):
    def compile_command(self, platform, arch=None, environment=None):
        def write_library(command, **kwargs):
            output = Path(command[command.index('-o') + 1])
            output.write_bytes(LIBRARY)

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'lib.rs'
            source.write_text('', encoding='utf-8')
            with (
                patch.object(metrics_build, 'SOURCE', source),
                patch.object(metrics_build.sys, 'platform', platform),
                patch.dict(metrics_build.os.environ, environment or {}, clear=True),
                patch.object(metrics_build.subprocess, 'run', side_effect=write_library) as run,
            ):
                if arch is None:
                    data = metrics_build.compile_library()
                else:
                    data = metrics_build.linux_library(arch)
                self.assertEqual(data, LIBRARY)
                run.assert_called_once()
                command = run.call_args.args[0]
                output = Path(command[command.index('-o') + 1])
                self.assertEqual(run.call_args.kwargs, {
                    'check': True,
                    'cwd': str(output.parent),
                    'stdin': subprocess.DEVNULL,
                })
                self.assertEqual(command[0], 'rustc')
                self.assertEqual(command[-1], str(source))
                remaps = metrics_build.remap_args()
                start = command.index('--remap-path-prefix')
                self.assertEqual(command[start:start + len(remaps)], remaps)
                return command

    def test_native_macos_sets_deterministic_install_name(self):
        command = self.compile_command('darwin')
        self.assertEqual(command.count(INSTALL_NAME), 1)
        self.assertEqual(command[command.index(INSTALL_NAME) - 1], '-C')
        self.assertNotIn('--target', command)

    def test_native_linux_omits_macos_install_name(self):
        command = self.compile_command('linux')
        self.assertNotIn(INSTALL_NAME, command)
        self.assertNotIn('--target', command)

    def test_explicit_linux_targets_preserve_linker_configuration(self):
        for platform in ('darwin', 'linux'):
            for arch, triple in metrics_build.LINUX_TRIPLES.items():
                for linker in (None, '/toolchains/' + triple + '-gcc'):
                    with self.subTest(platform=platform, arch=arch, linker=linker):
                        name = 'CARGO_TARGET_' + triple.upper().replace('-', '_') + '_LINKER'
                        environment = {name: linker} if linker else {}
                        command = self.compile_command(platform, arch, environment)
                        target = command.index('--target')
                        self.assertEqual(command[target + 1], triple)
                        self.assertNotIn(INSTALL_NAME, command)
                        if linker:
                            index = command.index('linker=' + linker)
                            self.assertEqual(command[index - 1], '-C')
                        else:
                            self.assertFalse(any(arg.startswith('linker=') for arg in command))
