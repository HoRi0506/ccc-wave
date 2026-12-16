"""Real installed gates and test runners with isolated provider replies."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4


def exercise(home, binary):
    os.environ.update(HOME=str(home), CODEX_THREAD_ID='mixed-check', CCC_LIVE_SOCKET='')
    subprocess.run([binary, 'setup'], check=True, stdout=subprocess.DEVNULL)
    scripts = home/'Library/Application Support/CCC/wave/current/scripts'
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    import assignment, controller, flow, cgo_peer, language
    project = home/'source'
    project.mkdir()
    (project/'api.py').write_text('x=1\n')
    (project/'api.c').write_text('int x(void){ return 1; }\n')
    (project/'test_api.py').write_text('import unittest, api\nclass Check(unittest.TestCase):\n'
                                        '    def test_value(self): self.assertEqual(api.x, 2)\n')
    task = dict(id='api', files=['api.py','api.c'], kind='implement', size='small',
                question='change x to 2', done='both values equal two', skills='auto')
    plan = dict(mode='code', level='full', root=str(project), tasks=[task], repair=False)
    source, table, folder = home/'plan', home/'table', home/'run'
    source.write_text(json.dumps(plan))
    draft = assignment.draft(plan)
    table.write_text(json.dumps(draft))
    args = [str(source), str(table), draft['sha256']]
    calls = []

    def invoke(bundle, role, prompt, stop):
        calls.append(role['role'])
        result = dict(verdict='pass', findings=[])
        if role['role'] == 'work':
            result = dict(files={'api.py':'x=2\n', 'api.c':'int x(void){ return 2; }\n'})
        return uuid4().hex, result

    with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', invoke):
        assert language.scan(project)['test_readiness']['missing'] == ['CMakeLists.txt']
        assert assignment.command(['check-assign',*args])['test_readiness']['missing']
        try:
            controller.dispatch(['ready-assigned',*args,str(home/'unconfigured')])
        except ValueError as err:
            assert 'CMakeLists' in str(err)
        else:
            raise AssertionError('accepted missing C tests')
        assert not calls
        (project/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.16)\n'
            'project(Check C)\nenable_testing()\nadd_executable(check_api api.c main.c)\n'
            'add_subdirectory(native_tests)\n')
        (project/'native_tests').mkdir()
        (project/'native_tests/CMakeLists.txt').write_text(
            'add_test(NAME api_test COMMAND check_api)\n'
            'include(GoogleTest)\ngtest_discover_tests(check_api DISCOVERY_MODE PRE_TEST)\n')
        hints = language.scan(project)['test_readiness']['ctest']
        assert hints['directories'] == 2 and 'direct' in hints['hints']
        assert 'dynamic' in hints['hints']
        # Real CMake GoogleTest discovery with a minimal listing protocol fixture.
        (project/'main.c').write_text(r'''#include <stdio.h>
#include <string.h>
int x(void);
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--gtest_list_tests")) {
        puts("Demo.\n  ChecksValue");
        return 0;
    }
    return x()!=2;
}
''')
        assert not assignment.command(['check-assign',*args])['test_readiness']['missing']
        prepared = controller.dispatch(['ready-assigned',*args,str(folder)])
        result = controller.dispatch(['go',str(folder),prepared['head']])
        controller.dispatch(['finish-trusted',str(folder),prepared['head'],result['result_hash']])
        checks = json.loads((folder/'checks.json').read_text())
        assert checks['state'] == 'verified'
        assert {c['name'] for c in checks['checks'] if c.get('tests_passed')} == {
            'native/ctest', 'python/unittest'}
        assert any(c['name']=='native/ctest' and c['tests_passed']==2 for c in checks['checks'])
        print('PASS preflight zero model calls, corrected unittest and CTest passed')


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        exercise(Path(tmp).resolve(), Path(sys.argv[1]).resolve())
