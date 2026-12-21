"""User-owned limits for portable assignment. No credentials or automatic probing."""
import os
from pathlib import Path

from plan import load, require, selection
from worker_choice import choose

PATH = Path.home()/'Library/Application Support/CCC/worker-policy.json'


def defaults():
    return dict(small='claude',large='codex',allow_fallback=False,
                availability=dict(codex='unknown',claude='unknown'),
                codex=selection('codex'),claude=selection('claude'))


def validate(policy):
    require(isinstance(policy,dict) and policy.keys()==defaults().keys(),'invalid worker policy')
    for size in ('small','large'):
        require(policy[size] in ('codex','claude'),'invalid preferred provider')
    for provider in ('codex','claude'):
        role = policy[provider]
        require(isinstance(role,dict) and role.keys()==selection(provider).keys()
                and role['provider']==provider and role['model']==selection(provider)['model'],
                'unsupported model profile')
    require((policy['codex']['effort'],policy['claude']['effort']) in
            (('high','medium'),('xhigh','high')), 'unsupported effort pair')
    status = policy['availability']
    require(type(policy['allow_fallback']) is bool and isinstance(status,dict)
            and set(status)=={'codex','claude'}
            and all(value in ('ready','unknown','unavailable') for value in status.values()),
            'invalid worker eligibility')
    return policy


def read():
    """Load policy, upgrading only the legacy Claude model in memory."""
    if not os.path.lexists(PATH):
        return defaults()
    policy = read_raw()
    if isinstance(policy, dict) and isinstance(policy.get('claude'), dict):
        if policy['claude'].get('model') == 'claude-opus-5-5':
            policy['claude']['model'] = 'claude-opus-5-6'
    return validate(policy)


def read_raw():
    info = PATH.lstat()
    require(info.st_uid==os.getuid() and not info.st_mode & 0o022
            and info.st_nlink==1 and info.st_size<=4096,'unsafe policy file')
    return load(PATH)


def select_rank(policy, choices):
    return choose([pair['worker']['provider'] for pair in choices],
                  policy['availability'],policy['allow_fallback'])
