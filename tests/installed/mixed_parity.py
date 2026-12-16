"""Only use on reviewed, trusted clamp candidates in an isolated test project."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory


def check(files):
    assert set(files) == {'limit.py', 'limit.c'}
    inputs = [-2147483648, -2147483647, *range(-100,101), 2147483646, 2147483647]
    expected = [max(0, min(10,x)) for x in inputs]
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in files.items():
            (root/name).write_text(body)
        (root/'driver.c').write_text('''#include <stdio.h>
int clamp(int);
int main(void) {
    int x;
    while (scanf("%d", &x) == 1) printf("%d\\n", clamp(x));
    return 0;
}
''')
        subprocess.run(['cc','-Wall','-Werror','-ftrapv','limit.c','driver.c','-o','check'],
                       cwd=root, check=True)
        result = subprocess.check_output([str(root/'check')], cwd=root,
                                         input='\n'.join(map(str,inputs)), text=True)
        assert list(map(int,result.splitlines())) == expected
        clamp = runpy.run_path(str(root/'limit.py'))['clamp']
        assert [clamp(x) for x in inputs] == expected
    return len(inputs)


if __name__ == '__main__':
    if not __debug__ or sys.argv[1] != '--trusted':
        raise ValueError('Requires reviewed code and assertions')
    print(check(json.loads(Path(sys.argv[2]).read_bytes())['files']))
