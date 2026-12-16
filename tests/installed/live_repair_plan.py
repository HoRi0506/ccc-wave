"""Prepare a disposable two-provider red/green drill. Never launch providers."""
import json
from pathlib import Path
import sys

CASES = [
    ('codex','quota','available','value >= 1','value > 1',[(0,False),(1,True),(2,True)]),
    ('claude','window','in_window','0 <= value < 10','0 <= value <= 10',
     [(-1,False),(0,True),(9,True),(10,False)])
]


def prepare(folder):
    project = folder/'example'
    project.mkdir(mode=0o700)
    tasks = []
    for provider, mod, func, condition, fault, cases in CASES:
        name, test = mod+'.py', 'test_'+mod+'.py'
        (project/name).write_text(f'def {func}(value):\n    raise NotImplementedError\n')
        body = f'import unittest\nfrom {mod} import {func}\n\nclass Limits(unittest.TestCase):\n'
        for i,(value,expected) in enumerate(cases):
            body += f'    def test_case_{i}(self):\n        self.assertIs({func}({value}), {expected})\n'
        (project/test).write_text(body)
        question = (
            'Controlled red then green acceptance drill on a disposable Python fixture. '
            f'Select both {name} and {test}. Edit only {name}. Keep the signature. '
            f'Final requirement for all plain integers: {func}(value) returns bool for {condition}. '
            f'RED only when no previous proposal or test_report is present: deliberately implement '
            f'return {fault} to exercise the boundary failure. The host must reject that proposal '
            'via real unittest before review. GREEN on receiving previous and test_report: '
            'fix the boundary to satisfy the final requirement. Only the green candidate enters '
            'cross-review and isolated integration. Reviewers judge final behavior only. '
            'No imports, extra code, test changes or external dependencies.')
        tasks.append(dict(provider=provider,question=question,files=[name],tests=[test]))
    return dict(mode='code',level='full',root=str(project),repair=True,workbench=True,
                titles=['자율 작업자 개발','실제 실패 회수와 수정','사용량 경계값 수정','범위 끝값 수정'],tasks=tasks)


if __name__=='__main__':
    folder = Path(sys.argv[1]).resolve(strict=True)
    with (folder/'plan').open('x') as stream:
        json.dump(prepare(folder),stream)
