"""Offline Git change census. Only aggregate counts leave this process."""
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acceptance.edit_overlap import measure

SUFFIXES = (b'.rs', b'.py', b'.rb', b'.js', b'.ts', b'.c', b'.cpp', b'.h', b'.java', b'.go')
ENV = dict(os.environ, GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0')


def census(root, count):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root, env=ENV)
    head = git('rev-parse','HEAD').strip().decode()
    log = git('log','--first-parent','--no-merges','--no-renames','--no-abbrev',
              '--raw','-z','--format=%x00COMMIT%x00',f'-{count}',head)
    totals = dict(head=head, source_changes=0, eligible=0, repeated=0, files=0, bytes=0,
                  duplicates=0, saved_bytes=0, excluded=0)
    with subprocess.Popen(['git','cat-file','--batch'], cwd=root,env=ENV,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            for change in log.split(b'\0COMMIT\0')[1:]:
                fields = change.strip(b'\n\0').split(b'\0')
                ids = []
                for raw,name in zip(fields[::2],fields[1::2]):
                    _,mode,_,oid,status = raw.strip().split()
                    if status in (b'A',b'M') and mode.startswith(b'100') and name.endswith(SUFFIXES):
                        ids.append(oid)
                if not ids:
                    continue
                totals['source_changes'] += 1
                if not 2 <= len(ids) <= 8:
                    continue
                files = {}
                for index,oid in enumerate(ids):
                    proc.stdin.write(oid+b'\n')
                    proc.stdin.flush()
                    header = proc.stdout.readline().split()
                    if len(header) != 3 or header[1] != b'blob':
                        raise ValueError('missing local Git object')
                    length = int(header[2])
                    if length > 65536:
                        while length:
                            part = proc.stdout.read(min(length,65536))
                            if not part:
                                raise EOFError()
                            length -= len(part)
                        proc.stdout.read(1)
                        break
                    data = proc.stdout.read(length)
                    if proc.stdout.read(1) != b'\n':
                        raise ValueError('broken batch')
                    try:
                        files[index] = data.decode()
                    except UnicodeDecodeError:
                        break
                if len(files) != len(ids) or sum(len(t.encode()) for t in files.values()) >= 128000:
                    totals['excluded'] += 1
                    continue
                totals['eligible'] += 1
                result = measure(files)
                totals['repeated'] += int(result['duplicates'] > 0)
                for key,value in result.items():
                    totals[key] += value
        finally:
            proc.stdin.close()
    return totals


if __name__ == '__main__':
    print(json.dumps(census(Path(sys.argv[1]),int(sys.argv[2]))))
