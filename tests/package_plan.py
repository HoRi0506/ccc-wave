"""Disposable package fixture for live and scripted worker checks. No model calls."""
import json
from pathlib import Path
import sys


def write(root, name, content):
    path = root/name
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x') as stream:
        stream.write(content)


def prepare(root):
    write(root,'fleet/__init__.py','"""Fleet example."""\n')
    write(root,'fleet/common.py','def unique(items):\n    return list(dict.fromkeys(items))\n')
    tasks = []
    for side, provider, order in [('east','codex','ascending'),('west','claude','descending')]:
        base = f'fleet/{side}/'
        write(root,base+'__init__.py','"""Ordering helpers."""\n')
        src = base+'main.py'
        test = base+'test_main.py'
        write(root,src,'from ..common import unique\n\ndef ordered(items):\n    return unique(items)\n')
        expected = [1,2,3] if side=='east' else [3,2,1]
        write(root,test, f'''import unittest
from .main import ordered

class Ordering(unittest.TestCase):
    def test_order(self):
        items = [2, 1, 2, 3]
        self.assertEqual(ordered(items), {expected!r})
        self.assertEqual(items, [2, 1, 2, 3])
        self.assertEqual(ordered([]), [])
''')
        tasks.append(dict(provider=provider,files=[src],tests=[test],
                          context=['fleet/__init__.py','fleet/common.py',base+'__init__.py'],
                          question=f'In {src}, implement ordered(items) for lists of integers. '
                          f'Return distinct integers in {order} order without changing the input. '
                          'Keep the package relative import and call unique from the shared helper. '
                          'Read your source, test and helper. Only edit your main.py. The other lane '
                          'has a separate package. Shared context is immutable. No dependencies.'))
    return dict(mode='code',level='full',root=str(root),repair=True,workbench=True,
                titles=['자율 작업자 개발','병렬 패키지 격리 시험','동쪽 패키지 오름차순','서쪽 패키지 내림차순'],
                tasks=tasks)


if __name__=='__main__':
    folder = Path(sys.argv[1]).resolve(strict=True)
    with (folder/'package-plan').open('x') as stream:
        json.dump(prepare(folder/'packages'),stream)
