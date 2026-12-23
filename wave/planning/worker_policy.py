"""User-owned limits for portable assignment. No credentials or automatic probing."""
import fcntl
import json
import os
import secrets
import stat
from pathlib import Path

import codex_catalog
import model_eligibility
from plan import load, require, selection
from worker_choice import choose

PATH = Path.home()/'Library/Application Support/CCC/worker-policy.json'
_POLICY_KEYS = {'small', 'large', 'allow_fallback', 'availability', 'codex', 'claude'}
_PROFILE_KEYS = {'provider', 'model', 'effort'}
_MODELS = ('gpt-6.1-sol', 'gpt-6.2-sol')
_EFFORT_PAIRS = (('high', 'medium'), ('xhigh', 'high'))


def defaults():
    return dict(small='claude',large='codex',allow_fallback=False,
                availability=dict(codex='unknown',claude='unknown'),
                codex=selection('codex'),claude=selection('claude'))


def _validate(policy, expected_model):
    require(isinstance(policy,dict) and policy.keys()==_POLICY_KEYS,
            'invalid worker policy')
    for size in ('small','large'):
        require(policy[size] in ('codex','claude'),'invalid preferred provider')
    for provider in ('codex','claude'):
        role = policy[provider]
        model = expected_model if provider == 'codex' else selection('claude')['model']
        require(isinstance(role,dict) and role.keys()==_PROFILE_KEYS
                and role['provider']==provider and role['model']==model,
                'unsupported model profile')
    require((policy['codex']['effort'],policy['claude']['effort']) in
            _EFFORT_PAIRS, 'unsupported effort pair')
    status = policy['availability']
    require(type(policy['allow_fallback']) is bool and isinstance(status,dict)
            and set(status)=={'codex','claude'}
            and all(value in ('ready','unknown','unavailable') for value in status.values()),
            'invalid worker eligibility')
    return policy


def validate(policy):
    return _validate(policy, selection('codex')['model'])


def _upgrade_legacy(policy):
    if isinstance(policy, dict) and isinstance(policy.get('claude'), dict):
        if policy['claude'].get('model') == 'claude-opus-5-5':
            policy['claude']['model'] = 'claude-opus-5-6'
    return policy


def read():
    """Load policy, upgrading only the legacy Claude model in memory."""
    if not os.path.lexists(PATH):
        return defaults()
    return validate(_upgrade_legacy(read_raw()))


def _check_file(info):
    require(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid()
            and not info.st_mode & 0o022 and info.st_nlink==1
            and info.st_size<=4096, 'unsafe policy file')


def read_raw():
    _check_file(PATH.lstat())
    return load(PATH)


def _signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _snapshot(directory):
    try:
        before = os.stat(PATH.name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None, None
    _check_file(before)
    descriptor = os.open(PATH.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
    try:
        opened = os.fstat(descriptor)
        _check_file(opened)
        require(_signature(before)==_signature(opened), 'policy changed while reading')
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            data = stream.read(4097)
        after = os.fstat(descriptor)
        require(len(data)<=4096 and _signature(opened)==_signature(after),
                'policy changed while reading')
        from research import unique_keys
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique_keys), (_signature(after), data)
    finally:
        os.close(descriptor)


def _check_parent(directory):
    info = os.fstat(directory)
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid()
            and not info.st_mode & 0o077, 'unsafe policy directory')
    current = PATH.parent.lstat()
    require(stat.S_ISDIR(current.st_mode)
            and (current.st_dev,current.st_ino)==(info.st_dev,info.st_ino)
            and current.st_uid==os.getuid() and not current.st_mode & 0o077,
            'policy directory changed')


def set_profile(model, codex_effort, claude_effort):
    """Atomically update an explicitly supported offline worker profile."""
    require(type(model) is str and model in _MODELS, 'unsupported model profile')
    require(type(codex_effort) is str and type(claude_effort) is str
            and (codex_effort,claude_effort) in _EFFORT_PAIRS,
            'unsupported effort pair')
    options = codex_catalog.available()
    if options is not None:
        require(model_eligibility.choose(options,model)==model,
                'unsupported model profile')
        require(codex_effort in options[model], 'unsupported effort pair')

    PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent = PATH.parent.lstat()
    require(stat.S_ISDIR(parent.st_mode) and parent.st_uid==os.getuid()
            and not parent.st_mode & 0o077, 'unsafe policy directory')
    directory = os.open(PATH.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = None
    try:
        require((parent.st_dev,parent.st_ino)==
                (os.fstat(directory).st_dev,os.fstat(directory).st_ino),
                'policy directory changed')
        fcntl.flock(directory, fcntl.LOCK_EX)
        _check_parent(directory)
        existing, original = _snapshot(directory)
        if original is None:
            effective = validate(defaults())
        else:
            require(isinstance(existing,dict)
                    and isinstance(existing.get('codex'),dict)
                    and type(existing['codex'].get('model')) is str
                    and existing['codex']['model'] in _MODELS,
                    'unsupported model profile')
            effective = _validate(_upgrade_legacy(existing), existing['codex']['model'])
        effective['codex'] = dict(effective['codex'], model=model, effort=codex_effort)
        effective['claude'] = dict(effective['claude'], effort=claude_effort)
        _validate(effective, model)
        data = (json.dumps(effective, ensure_ascii=False, indent=2)+'\n').encode('utf-8')
        require(len(data)<=4096, 'policy file too large')

        name = '.'+PATH.name+'.'+secrets.token_hex(16)+'.tmp'
        descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory)
        temporary = name
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, 'wb', closefd=False) as stream:
                require(stream.write(data)==len(data), 'incomplete policy write')
                stream.flush()
                os.fsync(descriptor)
        finally:
            os.close(descriptor)

        _check_parent(directory)
        _, current = _snapshot(directory)
        require(current==original, 'policy changed before publication')
        os.replace(temporary, PATH.name, src_dir_fd=directory, dst_dir_fd=directory)
        temporary = None
        os.fsync(directory)
        _check_parent(directory)
        saved, _ = _snapshot(directory)
        require(saved==effective, 'policy changed after publication')
        return _validate(saved, model)
    finally:
        try:
            if temporary is not None:
                os.unlink(temporary, dir_fd=directory)
        finally:
            os.close(directory)


def select_rank(policy, choices):
    return choose([pair['worker']['provider'] for pair in choices],
                  policy['availability'],policy['allow_fallback'])
