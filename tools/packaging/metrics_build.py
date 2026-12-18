"""Compile the std-only ccc_metrics Rust cdylib and add it to package items."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'src' / 'lib.rs'
SHARED = 'payload/target/ccc-shared/'
MAC_KEY = SHARED + 'libccc_metrics.dylib'
LINUX_KEY = SHARED + 'libccc_metrics.so'
LINUX_TRIPLES = {'arm64': 'aarch64-unknown-linux-gnu', 'x86_64': 'x86_64-unknown-linux-gnu'}
MACHO_MAGIC = (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe')


def remap_args():
    """Hide local repository and home paths; later mappings take precedence."""
    args = []
    for source, target in ((Path.home(), '/ccc-home'), (ROOT, '/ccc')):
        args += ['--remap-path-prefix', '{}={}'.format(source, target)]
    return args


def linker_args(triple):
    name = 'CARGO_TARGET_' + triple.upper().replace('-', '_') + '_LINKER'
    linker = os.environ.get(name)
    return ['-C', 'linker=' + linker] if linker else []


def compile_library(triple=None):
    """Run rustc without a shell into a temporary directory and return the bytes."""
    if not SOURCE.is_file():
        raise ValueError('missing Rust source ' + str(SOURCE))
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / 'libccc_metrics'
        command = ['rustc', '--edition=2024', '--crate-type', 'cdylib',
                   '--crate-name', 'ccc_metrics', '-C', 'opt-level=3',
                   '-C', 'panic=abort', '-C', 'strip=symbols'] + remap_args()
        if triple:
            command += ['--target', triple] + linker_args(triple)
        elif sys.platform == 'darwin':
            command += ['-C', 'link-arg=-Wl,-install_name,@rpath/libccc_metrics.dylib']
        command += ['-o', str(output), str(SOURCE)]
        subprocess.run(command, check=True, cwd=directory, stdin=subprocess.DEVNULL)
        data = output.read_bytes()
    if not data:
        raise ValueError('rustc produced an empty metrics library')
    return data


def mac_library():
    data = compile_library()
    if data[:4] not in MACHO_MAGIC:
        raise ValueError('Expected macOS Mach-O metrics library')
    return data


def linux_library(arch):
    return compile_library(LINUX_TRIPLES[arch])


def refresh_manifest(items):
    manifest = {name[len('payload/'):]: hashlib.sha256(body).hexdigest()
                for name, (body, _) in items.items() if name.startswith('payload/')}
    mode = items.get('manifest.json', (b'', 0o600))[1]
    items['manifest.json'] = json.dumps(manifest, sort_keys=True).encode(), mode


def add_library(items, key, stale, data):
    """Replace the opposite platform library with data and refresh the manifest."""
    items.pop(stale, None)
    items[key] = data, 0o700
    refresh_manifest(items)
    return items
