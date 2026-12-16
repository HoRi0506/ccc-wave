"""Small labelled examples for measuring transitive file selection, not LSP accuracy."""
import json
from pathlib import Path
import sys
import tempfile

CASES = [
    ('python', 'main.py', 'import service', {'service.py':'from schema import Item',
                                         'schema.py':'class Item: pass'}, 'noise.py'),
    ('python', 'main.py', 'from pkg.helper import run',
     {'pkg/helper.py':'def run(): pass'}, 'noise.py'),
    ('c', 'main.c', '#include "api.h"\n// noise', {'api.h':'#include "types.h"',
                                                   'types.h':'typedef int counter;'}, 'noise.h'),
    ('c', 'app.c', 'int f(void) { return sum(2); }', {'numbers.h':'int sum(int);'}, 'noise.h'),
    ('cpp', 'main.cpp', 'int main(){return calc();} // noise',
     {'math.hpp':'int calc();'}, 'noise.cpp'),
    ('cpp', 'app.cpp', '#include "lib/run.hpp"', {'lib/run.hpp':'class Runner {};'}, 'noise.h'),
    ('java', 'Main.java', 'class Main { Leaf item; String label = "Noise"; }',
     {'Leaf.java':'class Leaf {}'}, 'Noise.java'),
    ('java', 'M.java', 'class M extends Base {}',
     {'Base.java':'class Base implements API {}', 'API.java':'interface API {}'}, 'Noise.java'),
    ('rust', 'lib.rs', 'mod logic; // noise', {'logic.rs':'pub fn add() {}'}, 'noise.rs'),
    ('rust', 'main.rs', 'use crate::worker::start;', {'worker.rs':'pub fn start() {}'}, 'noise.rs'),
]


def benchmark():
    from acceptance.map_quality import measure
    from repo_map import command
    rows = {}
    for lang, name, body, deps, noise in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for file, data in {name:body, **deps, noise:''}.items():
                (root/file).parent.mkdir(exist_ok=True)
                (root/file).write_text(data)
            result = command([str(root), '2097152', name, '--', *deps, noise])
            rows.setdefault(lang, []).append((list(deps), result['selected'][1:]))
    return {k: measure(v) for k,v in rows.items()}


if __name__ == '__main__':
    scripts = Path(sys.argv[1]).resolve(strict=True)
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(Path(__file__).resolve().parents[1])]
    print(json.dumps(benchmark()))
