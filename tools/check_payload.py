"""Compare a trusted local Wave runtime archive to the current source overlay."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

import bundle
from payload_diff import compare


def archive_files(path):
    digests = {}
    with tarfile.open(path) as archive:
        for member in archive:
            if not member.name.startswith('payload/'):
                continue
            name = member.name[len('payload/'):]
            if member.isdir():
                continue
            if not member.isfile() or name in digests:
                raise ValueError('unexpected or duplicate package member')
            digests[name] = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
        if digests != json.loads(archive.extractfile('manifest.json').read()):
            raise ValueError('package manifest mismatch')
    return digests


def audit(path, dashboard):
    actual = archive_files(path)
    items = bundle.contents(dashboard)
    expected = json.loads(items['manifest.json'][0])
    if dashboard is None:
        # Portable CI can verify the overlay but cannot rebuild the external Rust viewer.
        viewer = 'target/ccc-shared/ccc_dashboard'
        if viewer in actual:
            expected[viewer] = actual[viewer]
    return compare(expected, actual)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--dashboard', type=Path)
    group.add_argument('--overlay-only', action='store_true')
    args = parser.parse_args()
    result = audit(args.archive, args.dashboard)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(any(result.values())))
