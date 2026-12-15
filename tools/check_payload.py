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
    items = bundle.contents()
    expected = json.loads(items['manifest.json'][0])
    expected['target/ccc-shared/ccc_dashboard'] = hashlib.sha256(dashboard.read_bytes()).hexdigest()
    return compare(expected, archive_files(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--dashboard', type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.archive, args.dashboard)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(any(result.values())))
