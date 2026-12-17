"""Build a Linux overlay in an isolated staging directory, preserving the Mac seed."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from archive_bytes import encode
from bundle import contents
from metrics_build import LINUX_KEY, MAC_KEY, add_library, linux_library

TARGETS = {'arm64': 183, 'x86_64': 62}
BINARIES = {
    'ccc-build/debug/ccc-orchestrator': 'ccc-orchestrator',
    'ccc-build/debug/examples/rust_structure_audit': 'examples/rust_structure_audit',
    'ccc-shared/ccc_dashboard': 'examples/ccc_dashboard',
}


def verify_elf(data, arch):
    if (data[:6] != b'\x7fELF\x02\x01'
            or int.from_bytes(data[18:20], 'little') != TARGETS[arch]):
        raise ValueError('Expected 64-bit Linux ELF for ' + arch)
    # Ubuntu 22.04 uses glibc 2.35. Check all embedded tools as well as the CLI.
    versions = re.findall(rb'GLIBC_(\d+)\.(\d+)(?:\.(\d+))?\x00', data)
    if any((int(major), int(minor)) > (2, 35) for major, minor, _ in versions):
        raise ValueError('Requires glibc newer than Ubuntu 22.04')
    if any(marker in data for marker in (b'/Volumes/ssd/', b'/Volumes/Macintosh HD/', b'/home/' + Path.home().name.encode() + b'/')):
        raise ValueError('Local build paths in artifact. Remap paths and build with wave.')


def build(root, arch, output):
    items = contents(root/'examples/ccc_dashboard')
    for name, relative in BINARIES.items():
        data = (root/relative).read_bytes()
        verify_elf(data, arch)
        items['payload/target/'+name] = data, 0o700
    add_library(items, LINUX_KEY, MAC_KEY, linux_library(arch))
    for name, (data, mode) in list(items.items()):
        if name.startswith('payload/target/'):
            verify_elf(data, arch)
        elif name.endswith(('.py', '.md')):
            data = data.replace(b'/private/tmp', b'/tmp')
            if name in ('manage.py', 'payload/scripts/dashboard.py'):
                if b"sys.platform" not in data or b"'darwin'" not in data:
                    raise ValueError('Unexpected platform gate in ' + name)
                data = data.replace(b"'darwin'", b"'linux'").replace(b'(3,9)', b'(3,10)')
                data = data.replace(b'Requires macOS, Python 3.9+', b'Requires Linux, Python 3.10+')
            if name == 'manage.py':
                data = data.replace(b'dest.chmod(0o700)', b"dest.chmod(0o700)\n    (dest/'target/ccc-shared').chmod(0o700)")
            if name.endswith('SKILL.md') and b'portable.md' in data:
                data = data.replace(b'## 0.0.16 ', 'Linux 환경에서는 Rust도 portable.md를 사용한다. Python workbench는 Ubuntu 22.04 / 24.04의 Bubblewrap 격리 사전 검사 통과 시에만 사용한다.\n\n## 0.0.16 '.encode())
            items[name] = data, mode
    manifest = {k[8:]: hashlib.sha256(b).hexdigest()
                for k,(b,_) in items.items() if k.startswith('payload/')}
    items['manifest.json'] = json.dumps(manifest, sort_keys=True).encode(), 0o600
    output.write_bytes(encode(items))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('arch', choices=TARGETS)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.root, args.arch, args.output)
