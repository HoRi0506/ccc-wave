"""Compare selected direct dependencies against local, real definition lookups."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[2]


def rust_client(base):
    """Measure a ready offline index separately from production cold lookups."""
    class Indexed(base):
        def call(self, method, params):
            if method == 'initialize':
                params['capabilities']['experimental'] = {'serverStatusNotification': True}
                params['initializationOptions'] = {
                    'cargo': {'offline': True, 'buildScripts': {'enable': False}},
                    'procMacro': {'enable': False}, 'checkOnSave': False}
            if method == 'textDocument/definition':
                while True:
                    msg = self.receive()
                    if msg.get('method') == 'experimental/serverStatus' and msg['params']['quiescent']:
                        break
                    if 'id' in msg and 'method' in msg:
                        self.reply(msg)
            return super().call(method, params)
    return Indexed


def probe(root, target, references, noise=(), server=None):
    from acceptance.reference_overlap import compare
    from repo_map import command
    from language import query
    files = [*references.values(), *noise]
    mapped = command([str(root), '2097152', target, '--', *files])['selected'][1:]
    lines = (root/target).read_text().splitlines()
    found, unavailable = set(), []
    for token in references:
        line = next(i for i, text in enumerate(lines) if token in text)
        col = lines[line].index(token)+2
        row = query(root, target, 'definition', line+1, col,
                    env=dict(os.environ, CARGO_NET_OFFLINE='true'), server=server)
        if row['engine'] != 'lsp':
            unavailable.append(row['reason'])
            continue
        result = row['result']
        for loc in result if isinstance(result, list) else [result]:
            found.add(loc.get('uri') or loc['targetUri'])
    return dict(compare(files[:len(references)], mapped, None if unavailable else found),
                unavailable=unavailable, resolved=sorted(found))


def benchmark(args):
    import lsp_client
    yield 'python', probe(PROJECT/'wave/usage', 'provider_cache.py',
                          {'cache_saving':'call_cost.py', 'add_usage':'usage_totals.py'},
                          ['repeat_questions.py'], args.pyright)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for path in ['Cargo.toml', 'Cargo.lock']:
            shutil.copy(PROJECT/path, root)
        shutil.copytree(PROJECT/'src', root/'src')
        with patch.object(lsp_client, 'Client', rust_client(lsp_client.Client)):
            yield 'rust_indexed', probe(root, 'src/main.rs',
                                         {x:f'src/{x}.rs' for x in ('args','doctor','runtime')})
    yield 'c', probe(args.json_c.resolve(), 'json_object_iterator.h',
                     {'json_types.h':'json_types.h'}, ['json_c_version.h'])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        path = 'boost/date_time/'
        (root/path).mkdir(parents=True)
        for file in ['iso_format.hpp', 'parse_format_base.hpp', 'compiler_config.hpp']:
            shutil.copy(args.boost_include/path/file, root/path)
        (root/'compile_flags.txt').write_text(f'-xc++\n-I{root}\n')
        yield 'cpp', probe(root, path+'iso_format.hpp',
                           {'parse_format_base.hpp':path+'parse_format_base.hpp'},
                           [path+'compiler_config.hpp'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('scripts', type=Path)
    parser.add_argument('--json-c', required=True, type=Path)
    parser.add_argument('--boost-include', required=True, type=Path)
    parser.add_argument('--pyright')
    args = parser.parse_args()
    sys.path[:0] = [str(args.scripts/'wave'), str(args.scripts), str(PROJECT/'tests')]
    print(json.dumps(dict(benchmark(args))))
