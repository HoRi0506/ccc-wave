"""Check map selection on synthetic sources. Only --live sends eight model calls."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

from live_worker_compare import run_samples


def fixture(language):
    # Each task needs a value defined in a separate file.
    definitions = {
        'rs': ('main.rs', 'limits.rs', 'mod limits;\nfn value() -> i32 { 0 }',
               'pub const CAP: i32 = 713;', 'const ITEM_{}: i32 = {};'),
        'c': ('main.c', 'limits_local.h', '#include "limits_local.h"\nint value(void) { return 0; }',
              '#define CAP 521', '#define ITEM_{} {}'),
        'cpp': ('main.cpp', 'quota.hpp', '#include "quota.hpp"\nint value() { return 0; }',
                'constexpr int CAP = 401;', 'constexpr int ITEM_{} = {};'),
        'java': ('Main.java', 'Limits.java',
                 'class Main extends Limits { int value() { return 0; } }',
                 'class Limits { static final int CAP = 317; }',
                 'class Item{} {{ static final int N = {}; }}'),
    }
    target, needed, source, limit, fmt = definitions[language]
    files = {target: source+'\n', needed: limit+'\n'}
    for i in range(4):
        files[f'extra{i}.{language}'] = ''.join(
            fmt.format(n, n*7919 % 3001)+'\n' for n in range(i*40, (i+1)*40))
    return target, needed, files


def packets(language):
    from acceptance.language_selection import score
    from flow import PROPOSE
    from prompt_bytes import prompt_bytes
    from repo_map import command

    target, needed, sources = fixture(language)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for name, text in sources.items():
            (root/name).write_text(text)
        report = command([str(root), '2097152', target, '--', *list(sources)[1:]])
    selected = report['selected']
    metrics = score(sources, selected, [target, needed])
    if report['uncertain'] or metrics['missing'] or len(selected) >= len(sources):
        raise ValueError((language, metrics, selected))
    print(json.dumps(dict(language=language, selected=selected, **metrics)), flush=True)

    def make(names):
        task = dict(files=[target], context=[k for k in names if k != target],
                    question=f'Only in {target}, replace 0 with the decimal literal value of CAP '
                             'from the supplied dependency. Preserve everything else.')
        return prompt_bytes(PROPOSE+' No tools. Only JSON.',
                            dict(task=task, sources={k:sources[k] for k in names}))

    return dict(A=make(sources), B=make(selected))


def answer(language):
    target, _, sources = fixture(language)
    value = {'rs':'713', 'c':'521', 'cpp':'401', 'java':'317'}[language]
    return {'files': {target:sources[target].replace('0', value)}}


def compare(provider, pairs):
    order = 'ABBABAAB' if provider == 'codex' else 'BAABABBA'
    expected = []

    def packet(label, index):
        expected.append(answer(LANGUAGES[index]))
        return pairs[index][label]

    run_samples(provider, order, packet, lambda reply: reply == expected.pop())


LANGUAGES = ('rs', 'c', 'cpp', 'java')
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('--live', choices=['codex', 'claude'])
    args = parser.parse_args()
    scripts = args.scripts.resolve(strict=True)
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(Path(__file__).resolve().parents[1])]
    pairs = [packets(language) for language in LANGUAGES]
    if args.live:
        compare(args.live, pairs)
