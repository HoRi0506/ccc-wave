"""Make a local, reproducible Linux installer archive. Does not publish."""
import argparse
import hashlib
from pathlib import Path
import re
from archive_bytes import encode
from linux_bundle import TARGETS, verify_elf


def package(source, arch, directory):
    version = re.search(r'^version = "([0-9.]+)"', Path('Cargo.toml').read_text(), re.M)[1]
    data = source.read_bytes()
    verify_elf(data, arch)
    payload = encode({f'ccc-wave/{version}/bin/ccc-wave': (data, 0o700)})
    directory.mkdir(exist_ok=True, parents=True)
    output = directory / f'ccc-wave-{version}-linux-{arch}.tar.gz'
    output.write_bytes(payload)
    print(hashlib.sha256(payload).hexdigest(), output.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('arch', choices=TARGETS)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    package(args.source, args.arch, args.directory)
